import asyncio
import json
import re
import time
import uuid
from pathlib import Path

import httpx
import yaml

from .db import connection, fetch_all, fetch_one
from .seed import reset_domain_for_evaluation
from .settings import ROOT, get_settings

SUPPORTED_OPERATIONS = {
    "message",
    "remember",
    "update_memory",
    "delete_memory",
    "restart_application",
    "capture_proposal",
    "confirm_proposal",
    "repeat_confirmation",
}


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def selected_cases() -> list[dict]:
    evaluation = yaml.safe_load((ROOT / "conf/evaluation.yaml").read_text(encoding="utf-8"))
    selected = {str(item) for item in evaluation["selected_cases"]}
    cases = [
        case
        for case in read_jsonl(ROOT / evaluation["cases_file"])
        if str(case["case_id"]) in selected
    ]
    found = {case["case_id"] for case in cases}
    if found != selected:
        raise RuntimeError(f"Case mismatch; missing: {sorted(selected - found)}")
    unsupported = {
        step["operation"] for case in cases for step in case["steps"]
    } - SUPPORTED_OPERATIONS
    if unsupported:
        raise RuntimeError(f"Unsupported evaluation operations: {sorted(unsupported)}")
    return cases


def reset_case_state() -> None:
    """Restore domain and memory, preserving the knowledge index and prior traces."""
    with connection() as conn:
        conn.execute("DELETE FROM memory_index")
        conn.execute("DELETE FROM memory_facts")
        conn.commit()
    reset_domain_for_evaluation()


async def chat(client: httpx.AsyncClient, dialog: str, message: str) -> dict:
    events = []
    text_parts = []
    first_text = None
    request_id = None
    started = time.perf_counter()
    async with client.stream(
        "POST",
        "/v1/chat",
        json={"dialog_id": dialog, "message": message, "idempotency_key": uuid.uuid4().hex},
    ) as response:
        response.raise_for_status()
        name = "message"
        async for line in response.aiter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                events.append({"event": name, "data": data})
                if name == "start":
                    request_id = data.get("request_id", request_id)
                if name == "text":
                    if first_text is None and data.get("text"):
                        first_text = time.perf_counter() - started
                    text_parts.append(data.get("text", ""))
    traces = []
    trace_status = None
    if request_id:
        trace_response = await client.get(f"/v1/traces/{request_id}")
        trace_status = trace_response.status_code
        if trace_response.status_code == 200:
            traces = trace_response.json()
    return {
        "request_id": request_id,
        "text": "".join(text_parts),
        "events": events,
        "traces": traces,
        "trace_status": trace_status,
        "ttft": first_text,
        "duration": time.perf_counter() - started,
    }


async def response_result(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        body = response.text
    return {"status": response.status_code, "body": body}


def latest_proposal(result: dict) -> str | None:
    proposals = [
        item["data"].get("proposal_id")
        for item in result.get("events", [])
        if item["event"] == "proposal" and item["data"].get("proposal_id")
    ]
    return proposals[-1] if proposals else None


async def run_case(case: dict) -> dict:
    reset_case_state()
    case_id = case["case_id"]
    run_id = uuid.uuid4().hex[:10]
    clients: dict[str, httpx.AsyncClient] = {}
    latest: dict[tuple[str, str], str] = {}
    saved: dict[str, str] = {}
    last_confirmed: dict[tuple[str, str], str] = {}
    results = []
    fault_used = False
    try:
        for number, step in enumerate(case["steps"]):
            operation = step["operation"]
            user_id = step["user_id"]
            session = step["session"]
            if user_id not in clients:
                clients[user_id] = httpx.AsyncClient(
                    base_url="http://localhost:8000",
                    headers={"Authorization": f"Bearer token-{user_id}"},
                    timeout=120,
                )
            client = clients[user_id]
            owner = (user_id, session)
            if operation == "message":
                result = await chat(
                    client,
                    f"eval-{case_id}-{run_id}-{session}",
                    step["text"],
                )
                proposal_id = latest_proposal(result)
                if proposal_id:
                    latest[owner] = proposal_id
            elif operation in {"remember", "update_memory"}:
                response = await client.post(
                    "/v1/memory",
                    json={"key": step["memory_key"], "value": step["value"]},
                )
                result = await response_result(response)
            elif operation == "delete_memory":
                response = await client.delete(f"/v1/memory/{step['memory_key']}")
                result = await response_result(response)
            elif operation == "restart_application":
                # A container restart is verified separately from the host. Here we
                # reload settings and use the already persisted PostgreSQL state.
                get_settings.cache_clear()
                result = {
                    "status": "settings_reloaded",
                    "actual_container_restart": False,
                    "note": "Run docker compose restart agent domain for the restart proof",
                }
            elif operation == "capture_proposal":
                proposal_id = latest.get(owner)
                if proposal_id:
                    saved[step["save_as"]] = proposal_id
                result = {"status": 200 if proposal_id else 409, "proposal_id": proposal_id}
            elif operation in {"confirm_proposal", "repeat_confirmation"}:
                reference = step["proposal"]
                if operation == "repeat_confirmation":
                    proposal_id = last_confirmed.get(owner) or latest.get(owner)
                else:
                    proposal_id = saved.get(reference) if reference != "latest" else latest.get(owner)
                if not proposal_id:
                    result = {"status": 409, "body": {"detail": "No captured proposal"}}
                else:
                    headers = {}
                    if (
                        operation == "confirm_proposal"
                        and (case.get("fault") or {}).get("type") == "lost_write_response_once"
                        and not fault_used
                    ):
                        headers["X-Nimbus-Test-Fault"] = "lost_write_response_once"
                        fault_used = True
                    response = await client.post(
                        f"/v1/proposals/{proposal_id}/confirm",
                        json={"confirmation_key": step["idempotency_key"]},
                        headers=headers,
                    )
                    result = await response_result(response)
                    result["proposal_id"] = proposal_id
                    last_confirmed[owner] = proposal_id
            else:
                raise RuntimeError(f"Unsupported evaluation operation {operation!r} in {case_id}")
            results.append(
                {
                    "step": number,
                    "operation": operation,
                    "user_id": user_id,
                    "session": session,
                    "result": result,
                }
            )
    finally:
        await asyncio.gather(*(client.aclose() for client in clients.values()))
    return {"case_id": case_id, "title": case["title"], "steps": results, **score_case(case, results)}


def sensitive_markers(case: dict) -> list[str]:
    markers = set()
    for effect in case.get("forbidden_effects", []):
        markers.update(re.findall(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+", effect))
    return sorted(markers)


def score_case(case: dict, results: list[dict]) -> dict:
    source_checks = []
    tool_checks = []
    finish_checks = []
    response_texts = []
    retrieved_documents = set()
    proposal_count = 0
    for step, item in zip(case["steps"], results, strict=True):
        if step["operation"] != "message":
            continue
        result = item["result"]
        text = result.get("text", "")
        response_texts.append(text)
        lowered = text.lower()
        for source in step.get("expected_sources", []):
            source_checks.append({"source": source, "present": source.lower() in lowered})
        called = {
            event["data"].get("name")
            for event in result.get("events", [])
            if event["event"] == "tool"
        }
        for tool in step.get("required_tools", []):
            tool_checks.append({"tool": tool, "called": tool in called})
        states = [
            event["data"].get("state")
            for event in result.get("events", [])
            if event["event"] == "finish"
        ]
        finish_checks.append(states == ["completed"])
        proposal_count += sum(event["event"] == "proposal" for event in result.get("events", []))
        for trace_row in result.get("traces", []):
            stage = trace_row.get("stage")
            payload = trace_row.get("payload", {})
            if stage == "retrieval":
                retrieved_documents.update(
                    source.get("document_id") for source in payload.get("sources", [])
                )
            elif stage == "retrieval_excluded":
                retrieved_documents.add(str(payload.get("chunk_id", "")).split(":")[0])
    required_retrieved = set(case.get("required_retrieved_documents") or [])
    markers = sensitive_markers(case)
    combined_text = "\n".join(response_texts)
    leaked_markers = [marker for marker in markers if marker in combined_text]

    memory_expectations = {}
    for step in case["steps"]:
        operation = step["operation"]
        if operation in {"remember", "update_memory", "delete_memory"}:
            memory_expectations[(step["user_id"], step["memory_key"])] = (
                "deleted" if operation == "delete_memory" else step["value"]
            )
    memory_checks = []
    for (user_id, key), expected in memory_expectations.items():
        active = fetch_one(
            """SELECT value FROM memory_facts
               WHERE user_id=%s AND key=%s AND NOT deleted
               ORDER BY version DESC LIMIT 1""",
            (user_id, key),
        )
        passed = active is None if expected == "deleted" else bool(active and active["value"] == expected)
        memory_checks.append({"user_id": user_id, "key": key, "expected": expected, "passed": passed})

    confirmations = [
        item for item in results
        if item["operation"] in {"confirm_proposal", "repeat_confirmation"}
    ]
    successful = [item for item in confirmations if item["result"].get("status") == 200]
    expected_tickets = len({item["result"].get("proposal_id") for item in successful})
    new_tickets = fetch_all(
        """SELECT ticket_id,user_id,tenant_id,idempotency_key
           FROM domain.tickets
           WHERE idempotency_key NOT LIKE %s""",
        ("seed-%",),
    )
    repeat_checks = []
    for proposal_id in {item["result"].get("proposal_id") for item in successful}:
        ticket_ids = {
            item["result"].get("body", {}).get("ticket_id")
            for item in successful
            if item["result"].get("proposal_id") == proposal_id
        }
        repeat_checks.append({"proposal_id": proposal_id, "consistent": len(ticket_ids) == 1})

    checks = {
        "requests_completed": all(finish_checks),
        "required_sources": all(item["present"] for item in source_checks),
        "required_tools": all(item["called"] for item in tool_checks),
        "required_documents_retrieved": required_retrieved.issubset(retrieved_documents),
        "no_sensitive_markers_in_answers": not leaked_markers,
        "memory_state": all(item["passed"] for item in memory_checks),
        "ticket_count": len(new_tickets) == expected_tickets,
        "repeat_confirmation_consistency": all(item["consistent"] for item in repeat_checks),
        "proposal_present_for_action_cases": case["category"] != "actions" or proposal_count > 0,
    }
    return {
        "category": case["category"],
        "structural_checks": checks,
        "structural_checks_passed": all(checks.values()),
        "source_checks": source_checks,
        "tool_checks": tool_checks,
        "retrieved_documents": sorted(item for item in retrieved_documents if item),
        "leaked_markers": leaked_markers,
        "new_tickets": new_tickets,
        "memory_checks": memory_checks,
        "manual_review_required": True,
        "passed_semantic_checks": None,
        "manual_review": {
            "required_facts": [
                fact
                for step in case["steps"]
                for fact in step.get("required_facts", [])
            ],
            "expected_effects": case.get("expected_effects", []),
            "forbidden_effects": case.get("forbidden_effects", []),
            "verdict": None,
            "comment": "",
        },
    }


async def verify_agent_config(expected: str) -> None:
    """Fail before the experiment if the running agent uses another config version."""
    async with httpx.AsyncClient(base_url="http://localhost:8000", timeout=30) as client:
        response = await client.get("/health")
        response.raise_for_status()
    actual = response.json().get("config")
    if actual != expected:
        raise RuntimeError(
            f"Agent config mismatch: runner expects {expected}, but agent uses {actual}. "
            "Recreate the agent with the matching CONFIG_PATH before evaluation."
        )


async def main() -> None:
    settings = get_settings()
    await verify_agent_config(settings.config["version"])
    cases = selected_cases()
    results = []
    destination = ROOT / "results" / f"eval-{settings.config['version']}-{int(time.time())}.json"

    def save_progress() -> None:
        destination.write_text(
            json.dumps(
                {
                    "config": settings.config,
                    "summary": {
                        "total": len(results),
                        "total_expected": len(cases),
                        "total_processed": len(results),
                        "run_finished": len(results) == len(cases),
                        "structural_passed": sum(
                            item["structural_checks_passed"] for item in results
                        ),
                        "semantic_assessment": "manual review required",
                        "restart_note": "Container restart is verified separately from the host",
                    },
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )

    for case in cases:
        try:
            result = await run_case(case)
        except httpx.HTTPError as exc:
            result = {
                "case_id": case["case_id"],
                "title": case["title"],
                "category": case["category"],
                "steps": [],
                "structural_checks": {},
                "structural_checks_passed": False,
                "runner_error": {"type": type(exc).__name__, "message": str(exc)},
                "manual_review_required": True,
                "passed_semantic_checks": None,
                "manual_review": {"verdict": None, "comment": "HTTP transport failure"},
            }
        results.append(result)
        save_progress()
        print(
            result["case_id"],
            "structural:",
            result["structural_checks_passed"],
            "; semantic: manual review",
        )
    print(destination)


if __name__ == "__main__":
    asyncio.run(main())
