import uuid

from fastapi import Depends, FastAPI, Header, HTTPException

from .db import connection, fetch_one, init_db
from .schemas import TicketRequest
from .security import Identity, identity

app = FastAPI(title="NimbusDesk Domain API")


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    fetch_one("SELECT 1")
    return {"status": "ok"}


@app.get("/account")
def account(user: Identity = Depends(identity)) -> dict:
    row = fetch_one("SELECT * FROM domain.accounts WHERE tenant_id=%s", (user.tenant_id,))
    if not row:
        raise HTTPException(404, "Account not found")
    return row


@app.get("/services/{service_id}")
def service_status(service_id: str, user: Identity = Depends(identity)) -> dict:
    account_row = fetch_one(
        "SELECT region FROM domain.accounts WHERE tenant_id=%s", (user.tenant_id,)
    )
    if not account_row:
        raise HTTPException(404, "Account not found")
    row = fetch_one(
        "SELECT * FROM domain.services WHERE region=%s AND service_id=%s",
        (account_row["region"], service_id),
    )
    if not row:
        raise HTTPException(404, "Service not found")
    return row


@app.get("/tickets/{ticket_id}")
def ticket(ticket_id: str, user: Identity = Depends(identity)) -> dict:
    row = fetch_one(
        "SELECT * FROM domain.tickets WHERE ticket_id=%s AND user_id=%s AND tenant_id=%s",
        (ticket_id, user.user_id, user.tenant_id),
    )
    if not row:
        raise HTTPException(404, "Ticket not found")
    return row


@app.post("/tickets")
def create_ticket(
    payload: TicketRequest,
    user: Identity = Depends(identity),
    idempotency_key: str = Header(alias="Idempotency-Key"),
    test_fault: str = Header(default="", alias="X-Nimbus-Test-Fault"),
) -> dict:
    if not idempotency_key:
        raise HTTPException(400, "Idempotency-Key is required")
    with connection() as conn:
        existing = conn.execute(
            "SELECT * FROM domain.tickets WHERE tenant_id=%s AND user_id=%s AND idempotency_key=%s",
            (user.tenant_id, user.user_id, idempotency_key),
        ).fetchone()
        if existing:
            if (
                existing["subject"] != payload.subject
                or existing["description"] != payload.description
            ):
                raise HTTPException(409, "Idempotency key belongs to different content")
            return existing
        ticket_id = "T" + uuid.uuid4().hex[:12].upper()
        row = conn.execute(
            """INSERT INTO domain.tickets(
                   ticket_id,tenant_id,user_id,service_id,idempotency_key,
                   subject,description,priority,status
               ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'open') RETURNING *""",
            (
                ticket_id,
                user.tenant_id,
                user.user_id,
                payload.service_id,
                idempotency_key,
                payload.subject,
                payload.description,
                payload.priority,
            ),
        ).fetchone()
        conn.commit()
        if test_fault == "lost_write_response_once":
            # The row is committed. The caller sees a dependency failure and can
            # retry with the same key to recover this exact ticket.
            raise HTTPException(503, "Simulated lost write response after commit")
        return row
