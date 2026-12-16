import asyncio
import hashlib
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse

from .agent import chat, event
from .db import execute, fetch_all, fetch_one, init_db
from .memory import delete_fact, relevant_facts, save_fact
from .schemas import ChatRequest, ConfirmRequest, MemoryRequest
from .security import Identity, identity
from .settings import get_settings
from .tools import DomainError, domain_call

app = FastAPI(title="NimbusDesk Agent")
locks: dict[tuple[str, str], asyncio.Lock] = {}


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    fetch_one("SELECT 1")
    return {
        "status": "ok",
        "config": get_settings().config["version"],
        "llm_configured": bool(get_settings().llm_api_key),
    }


@app.post("/v1/chat")
async def chat_endpoint(payload: ChatRequest, user: Identity = Depends(identity)):
    request_hash = hashlib.sha256(payload.message.encode()).hexdigest()
    existing = fetch_one(
        "SELECT * FROM agent_requests WHERE user_id=%s AND dialog_id=%s AND idempotency_key=%s",
        (user.user_id, payload.dialog_id, payload.idempotency_key),
    )
    if existing:
        if existing["request_hash"] != request_hash:
            raise HTTPException(409, "The idempotency key belongs to a different message")

        async def replay():
            yield event("start", {"request_id": str(existing["request_id"]), "replayed": True})
            if existing["response_text"]:
                yield event("text", {"text": existing["response_text"]})
            yield event(
                "finish", {"request_id": str(existing["request_id"]), "state": existing["state"]}
            )

        return StreamingResponse(replay(), media_type="text/event-stream")

    request_id = str(uuid.uuid4())
    try:
        execute(
            "INSERT INTO agent_requests(request_id,user_id,dialog_id,idempotency_key,request_hash,state) VALUES (%s,%s,%s,%s,%s,'running')",
            (request_id, user.user_id, payload.dialog_id, payload.idempotency_key, request_hash),
        )
    except Exception as exc:
        raise HTTPException(409, "Duplicate request") from exc
    key = (user.user_id, payload.dialog_id)
    lock = locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        execute(
            "UPDATE agent_requests SET state='conflict',updated_at=now() WHERE request_id=%s",
            (request_id,),
        )
        raise HTTPException(409, "Another request is already running in this dialog")

    async def stream():
        async with lock:
            async for item in chat(user, payload.dialog_id, payload.message, request_id):
                yield item

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Request-ID": request_id}
    )


@app.get("/v1/requests/{request_id}")
def request_state(request_id: str, user: Identity = Depends(identity)) -> dict:
    row = fetch_one(
        "SELECT * FROM agent_requests WHERE request_id=%s AND user_id=%s",
        (request_id, user.user_id),
    )
    if not row:
        raise HTTPException(404, "Request not found")
    return row


@app.post("/v1/memory")
async def remember(payload: MemoryRequest, user: Identity = Depends(identity)) -> dict:
    return await save_fact(user, payload.key, payload.value)


@app.get("/v1/memory")
async def memories(query: str = "", user: Identity = Depends(identity)) -> list[dict]:
    return await relevant_facts(user, query or "all user preferences", limit=20)


@app.delete("/v1/memory/{key}")
def forget(key: str, user: Identity = Depends(identity)) -> dict:
    return {"deleted": delete_fact(user, key)}


@app.post("/v1/proposals/{proposal_id}/confirm")
async def confirm(
    proposal_id: str,
    payload: ConfirmRequest,
    user: Identity = Depends(identity),
    test_fault: str = Header(default="", alias="X-Nimbus-Test-Fault"),
) -> dict:
    proposal = fetch_one(
        "SELECT * FROM proposals WHERE proposal_id=%s AND user_id=%s", (proposal_id, user.user_id)
    )
    if not proposal:
        raise HTTPException(404, "Proposal not found")
    if proposal["state"] == "superseded":
        raise HTTPException(409, "A newer proposal requires confirmation")
    if proposal["state"] == "created":
        previous = fetch_one(
            "SELECT 1 FROM confirmations WHERE proposal_id=%s AND confirmation_key=%s",
            (proposal_id, payload.confirmation_key),
        )
        if not previous:
            raise HTTPException(409, "This proposal was already confirmed with another key")
    execute(
        "INSERT INTO confirmations(confirmation_id,proposal_id,confirmation_key) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
        (uuid.uuid4(), proposal_id, payload.confirmation_key),
    )
    try:
        result = await domain_call(
            user,
            "POST",
            "/tickets",
            json={"subject": proposal["subject"], "description": proposal["description"]},
            headers={
                "Idempotency-Key": str(proposal["proposal_id"]),
                **({"X-Nimbus-Test-Fault": test_fault} if test_fault else {}),
            },
        )
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    execute("UPDATE proposals SET state='created' WHERE proposal_id=%s", (proposal_id,))
    return result


@app.get("/v1/traces/{request_id}")
def traces(request_id: str, user: Identity = Depends(identity)) -> list[dict]:
    owner = fetch_one(
        "SELECT user_id FROM agent_requests WHERE request_id=%s AND user_id=%s",
        (request_id, user.user_id),
    )
    if not owner:
        raise HTTPException(404, "Trace not found")
    return fetch_all(
        "SELECT stage,payload,created_at FROM traces WHERE request_id=%s ORDER BY id", (request_id,)
    )
