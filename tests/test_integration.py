"""Integration contracts use PostgreSQL but never call an external model."""

import os
import uuid

import pytest
from fastapi.testclient import TestClient

from nimbus.api import app
from nimbus.db import connection, execute
from nimbus.domain import app as domain_app
from nimbus.memory import relevant_facts, save_fact
from nimbus.security import Identity

pytestmark = pytest.mark.skipif(
    os.getenv("NIMBUS_TEST_DB") != "1", reason="Requires the local Docker test stand"
)


def test_ticket_is_not_visible_to_another_user():
    with TestClient(app) as client:
        proposal_id = uuid.uuid4()
        execute(
            "INSERT INTO proposals(proposal_id,user_id,dialog_id,subject,description,content_hash) VALUES (%s,'alice',%s,'test','test','hash')",
            (proposal_id, f"test-{uuid.uuid4()}"),
        )
        created = client.post(
            f"/v1/proposals/{proposal_id}/confirm",
            json={"confirmation_key": uuid.uuid4().hex},
            headers={"Authorization": "Bearer demo"},
        )
        created.raise_for_status()
        ticket_id = created.json()["ticket_id"]
        with TestClient(domain_app) as domain_client:
            denied = domain_client.get(
                f"/tickets/{ticket_id}", headers={"Authorization": "Bearer denied"}
            )
        assert denied.status_code == 404
        execute("DELETE FROM domain.tickets WHERE ticket_id=%s", (ticket_id,))


@pytest.mark.asyncio
async def test_memory_is_isolated_by_owner(monkeypatch):
    async def fake_embed(texts, input_type):
        return [[0.1] * 1536 for _ in texts]

    monkeypatch.setattr("nimbus.memory.embed", fake_embed)
    key = f"test-{uuid.uuid4()}"
    await save_fact(Identity("demo", "team"), key, "private fact")
    demo_rows = await relevant_facts(Identity("demo", "team"), "private", limit=20)
    denied_rows = await relevant_facts(Identity("denied", "other"), "private", limit=20)
    assert any(row["key"] == key for row in demo_rows)
    assert all(row["key"] != key for row in denied_rows)
    with connection() as conn:
        conn.execute("DELETE FROM memory_facts WHERE key=%s", (key,))
        conn.commit()
