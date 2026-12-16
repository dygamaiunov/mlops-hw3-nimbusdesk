import json
from pathlib import Path

from .db import connection, init_db
from .models import embed
from .retrieval import chunks
from .settings import ROOT


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def service_state() -> dict:
    return json.loads((ROOT / "data/service_state.json").read_text(encoding="utf-8"))


def seed_domain() -> None:
    """Upsert the published state without deleting tickets or dialogs."""
    state = service_state()
    with connection() as conn:
        for row in state["accounts"]:
            conn.execute(
                """INSERT INTO domain.accounts(
                       tenant_id,name,plan,region,storage_used_gib,storage_limit_gib
                   ) VALUES (%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (tenant_id) DO UPDATE SET
                       name=excluded.name,plan=excluded.plan,region=excluded.region,
                       storage_used_gib=excluded.storage_used_gib,
                       storage_limit_gib=excluded.storage_limit_gib""",
                (
                    row["tenant_id"],
                    row["name"],
                    row["plan"],
                    row["region"],
                    row["storage_used_gib"],
                    row["storage_limit_gib"],
                ),
            )
        for row in state["service_statuses"]:
            conn.execute(
                """INSERT INTO domain.services(
                       region,service_id,status,incident_id,description
                   ) VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT (region,service_id) DO UPDATE SET
                       status=excluded.status,incident_id=excluded.incident_id,
                       description=excluded.description""",
                (
                    row["region"],
                    row["service_id"],
                    row["status"],
                    row.get("incident_id"),
                    row["description"],
                ),
            )
        for row in state["tickets"]:
            conn.execute(
                """INSERT INTO domain.tickets(
                       ticket_id,tenant_id,user_id,service_id,idempotency_key,
                       subject,description,priority,status
                   ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (ticket_id) DO NOTHING""",
                (
                    row["ticket_id"],
                    row["tenant_id"],
                    row["user_id"],
                    row.get("service_id"),
                    f"seed-{row['ticket_id']}",
                    row["subject"],
                    row["description"],
                    row.get("priority", "P3"),
                    row.get("status", "open"),
                ),
            )
        conn.commit()


def reset_domain_for_evaluation() -> None:
    """Restore the published domain state; used only between isolated eval cases."""
    with connection() as conn:
        conn.execute("TRUNCATE domain.tickets, domain.services, domain.accounts")
        conn.commit()
    seed_domain()


async def seed_knowledge() -> None:
    documents = read_jsonl(ROOT / "data/knowledge.jsonl")
    all_chunks = []
    for document in documents:
        document_id = str(document["document_id"])
        version = str(document["version"])
        scope = document["scope"]
        is_current = document["status"] == "current"
        for number, text_chunk in enumerate(chunks(document["text"])):
            all_chunks.append(
                (
                    document_id,
                    version,
                    f"{document_id}:{version}:{number}",
                    scope,
                    is_current,
                    text_chunk,
                )
            )
    vectors = (
        await embed([row[-1] for row in all_chunks], input_type="passage") if all_chunks else []
    )
    with connection() as conn:
        touched = {(row[0], row[1]) for row in all_chunks}
        for document_id, version in touched:
            conn.execute(
                "UPDATE knowledge_chunks SET is_current=false WHERE document_id=%s AND version<>%s",
                (document_id, version),
            )
        for row, vector in zip(all_chunks, vectors, strict=True):
            conn.execute(
                """INSERT INTO knowledge_chunks(document_id,version,chunk_id,scope,is_current,text,embedding)
                   VALUES (%s,%s,%s,%s,%s,%s,%s::vector)
                   ON CONFLICT (document_id,version,chunk_id) DO UPDATE
                   SET scope=excluded.scope,is_current=excluded.is_current,text=excluded.text,embedding=excluded.embedding""",
                (*row, str(vector)),
            )
        conn.commit()


async def main() -> None:
    init_db()
    seed_domain()
    await seed_knowledge()
    print("Seed completed; existing tickets and dialogs were preserved")


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
