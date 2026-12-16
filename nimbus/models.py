import json
from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from .settings import get_settings

GEMINI_HOST = "generativelanguage.googleapis.com"


def is_gemini(settings) -> bool:
    return GEMINI_HOST in settings.llm_base_url


def client() -> AsyncOpenAI:
    settings = get_settings()
    return AsyncOpenAI(
        api_key=settings.llm_api_key or "not-required-for-local-server",
        base_url=settings.llm_base_url,
        timeout=settings.request_timeout_seconds,
    )


def format_embedding_input(text: str, input_type: str, settings) -> str:
    """Apply Gemini Embedding 2 retrieval formatting without changing stored text."""
    if not is_gemini(settings) or settings.embedding_model != "gemini-embedding-2":
        return text
    if input_type == "query":
        return f"task: search result | query: {text}"
    return f"title: none | text: {text}"


async def embed(texts: list[str], input_type: str) -> list[list[float]]:
    settings = get_settings()
    inputs = [format_embedding_input(text, input_type, settings) for text in texts]
    options = {}
    if not is_gemini(settings):
        options["extra_body"] = {"input_type": input_type}
    response = await client().embeddings.create(
        model=settings.embedding_model,
        input=inputs,
        dimensions=settings.embedding_dimensions,
        encoding_format="float",
        **options,
    )
    vectors = [item.embedding for item in response.data]
    expected = settings.embedding_dimensions
    if len(vectors) != len(texts) or any(len(vector) != expected for vector in vectors):
        actual = [len(vector) for vector in vectors]
        raise ValueError(
            f"Embedding response mismatch: expected {len(texts)} vectors of "
            f"{expected} dimensions, got lengths {actual}"
        )
    return vectors


def generation_options(settings) -> dict:
    if is_gemini(settings):
        return {"reasoning_effort": "low"}
    return {}


async def plan(messages: list[dict], tools: list[dict]) -> dict:
    settings = get_settings()
    response = await client().chat.completions.create(
        model=settings.llm_model,
        messages=messages,
        tools=tools,
        tool_choice="auto",
        temperature=0,
        **generation_options(settings),
    )
    message = response.choices[0].message
    # Keep provider-specific fields such as Gemini's extra_content.google.thought_signature.
    # Rebuilding tool_calls without this field breaks the next step of a Gemini tool loop.
    assistant_message = message.model_dump(exclude_none=True)
    assistant_message["content"] = message.content or ""
    return {
        "content": message.content or "",
        "assistant_message": assistant_message,
        "tool_calls": [
            {
                "id": call.id,
                "name": call.function.name,
                "arguments": call.function.arguments,
            }
            for call in (message.tool_calls or [])
        ],
    }


async def stream_answer(messages: list[dict]) -> AsyncIterator[str]:
    settings = get_settings()
    stream = await client().chat.completions.create(
        model=settings.llm_model,
        messages=messages,
        temperature=0.2,
        stream=True,
        **generation_options(settings),
    )
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


def safe_arguments(raw: str | dict) -> dict:
    if isinstance(raw, dict):
        return raw
    value = json.loads(raw or "{}")
    if not isinstance(value, dict):
        raise ValueError("Tool arguments must be a JSON object")
    return value
