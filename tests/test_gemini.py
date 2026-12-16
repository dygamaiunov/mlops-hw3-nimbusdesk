from types import SimpleNamespace

import pytest

from nimbus.models import format_embedding_input, generation_options, plan


def gemini_settings():
    return SimpleNamespace(
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        llm_model="gemini-3.8-flash",
        embedding_model="gemini-embedding-2",
        request_timeout_seconds=90,
    )


def test_gemini_embedding_query_format():
    text = format_embedding_input("file limit", "query", gemini_settings())
    assert text == "task: search result | query: file limit"


def test_gemini_embedding_document_format():
    text = format_embedding_input("Team allows 1024 MiB", "passage", gemini_settings())
    assert text == "title: none | text: Team allows 1024 MiB"


def test_gemini_uses_low_reasoning_effort():
    assert generation_options(gemini_settings()) == {"reasoning_effort": "low"}


@pytest.mark.asyncio
async def test_plan_preserves_gemini_thought_signature(monkeypatch):
    signature = {"google": {"thought_signature": "signed-tool-call"}}
    call = SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(name="get_account", arguments="{}"),
    )
    message = SimpleNamespace(
        content=None,
        tool_calls=[call],
        model_dump=lambda exclude_none: {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "get_account", "arguments": "{}"},
                    "extra_content": signature,
                }
            ],
        },
    )
    response = SimpleNamespace(choices=[SimpleNamespace(message=message)])

    class Completions:
        async def create(self, **kwargs):
            return response

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=Completions()),
    )
    monkeypatch.setattr("nimbus.models.client", lambda: fake_client)
    monkeypatch.setattr("nimbus.models.get_settings", gemini_settings)

    decision = await plan([{"role": "user", "content": "tariff"}], [])
    assert decision["content"] == ""
    assert decision["assistant_message"]["content"] == ""
    assert decision["assistant_message"]["tool_calls"][0]["extra_content"] == signature
