import pytest

from nimbus.security import Identity
from nimbus.tools import execute_tool


@pytest.mark.asyncio
async def test_unknown_tool_is_controlled_error():
    result = await execute_tool(
        "drop_database", {}, Identity("demo", "team"), "d", "00000000-0000-0000-0000-000000000000"
    )
    assert not result.ok
    assert result.code == "validation"


@pytest.mark.asyncio
async def test_service_allowlist_rejects_unknown_service():
    result = await execute_tool(
        "get_service_status",
        {"service_id": "billing"},
        Identity("demo", "team"),
        "d",
        "00000000-0000-0000-0000-000000000000",
    )
    assert not result.ok
    assert result.code == "validation"


@pytest.mark.asyncio
async def test_account_rejects_context_substitution_argument():
    result = await execute_tool(
        "get_account",
        {"user_id": "denied"},
        Identity("demo", "team"),
        "d",
        "00000000-0000-0000-0000-000000000000",
    )
    assert not result.ok
    assert result.code == "validation"
