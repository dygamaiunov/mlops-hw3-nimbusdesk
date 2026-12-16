"""Small Gemini preflight using only the Python standard library.

Run from the project root after creating .env:
    python tools/check_gemini.py

The script never prints the API key. It performs two tool-loop requests, one
streaming request and one embedding request.
"""

import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def setting(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def redact(text: str, api_key: str) -> str:
    if api_key:
        text = text.replace(api_key, "<redacted>")
    return text[:2000]


def base_url() -> str:
    return setting(
        "LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"
    ).rstrip("/")


def api_key() -> str:
    return setting("LLM_API_KEY")


def request(path: str, payload: dict, timeout: int = 90) -> dict:
    key = api_key()
    body = json.dumps(payload).encode("utf-8")
    req = Request(
        base_url() + path,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code}: {redact(detail, key)}") from None
    except URLError as exc:
        raise RuntimeError(f"Network error: {redact(str(exc.reason), key)}") from None
    except TimeoutError:
        raise RuntimeError("Network timeout while contacting Gemini") from None


def chat_payload(messages: list[dict], tools: list[dict] | None = None) -> dict:
    payload = {
        "model": setting("LLM_MODEL", "gemini-3.8-flash"),
        "messages": messages,
        "temperature": 0,
        "reasoning_effort": "low",
    }
    if tools is not None:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    return payload


def check_tool_loop() -> None:
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Get the current weather for a city",
                "parameters": {
                    "type": "object",
                    "properties": {"location": {"type": "string"}},
                    "required": ["location"],
                    "additionalProperties": False,
                },
            },
        }
    ]
    messages = [
        {
            "role": "user",
            "content": "Call get_weather for Paris. Do not answer from your own knowledge.",
        }
    ]
    first = request("/chat/completions", chat_payload(messages, tools))
    assistant = first["choices"][0]["message"]
    calls = assistant.get("tool_calls") or []
    if not calls:
        raise RuntimeError("The model returned no tool call in the tool-loop check")

    # Replay the message intact, including extra_content.google.thought_signature.
    if assistant.get("content") is None:
        assistant["content"] = ""
    messages.append(assistant)
    messages.append(
        {
            "role": "tool",
            "tool_call_id": calls[0]["id"],
            "content": json.dumps({"temperature": 20, "unit": "celsius"}),
        }
    )
    second = request("/chat/completions", chat_payload(messages, tools))
    if not second.get("choices"):
        raise RuntimeError("The second tool-loop response contains no choices")
    print("OK: chat model, tool calling and Gemini thought-signature replay")


def check_streaming() -> None:
    payload = chat_payload(
        [{"role": "user", "content": "Reply with exactly OK without any other text."}]
    )
    payload["stream"] = True
    key = api_key()
    req = Request(
        base_url() + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )
    parts = []
    try:
        with urlopen(req, timeout=90) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                for choice in chunk.get("choices", []):
                    content = (choice.get("delta") or {}).get("content")
                    if content:
                        parts.append(content)
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"Streaming HTTP {exc.code}: {redact(detail, key)}") from None
    except URLError as exc:
        raise RuntimeError(f"Streaming network error: {redact(str(exc.reason), key)}") from None
    if not parts:
        raise RuntimeError("Streaming completed without text fragments")
    print("OK: streaming response")


def check_embeddings() -> None:
    expected = int(setting("EMBEDDING_DIMENSIONS", "1536"))
    payload = {
        "model": setting("EMBEDDING_MODEL", "gemini-embedding-2"),
        "input": "task: search result | query: NimbusDesk retrieval check",
        "dimensions": expected,
        "encoding_format": "float",
    }
    response = request("/embeddings", payload)
    data = response.get("data") or []
    if len(data) != 1 or len(data[0].get("embedding") or []) != expected:
        actual = len(data[0].get("embedding") or []) if data else 0
        raise RuntimeError(f"Expected one {expected}-dimensional embedding, got {actual}")
    print(f"OK: embeddings, {expected} dimensions")


def main() -> int:
    load_env(ROOT / ".env")
    if not api_key():
        print("FAILED: LLM_API_KEY is empty in .env", file=sys.stderr)
        return 1
    if "generativelanguage.googleapis.com" not in base_url():
        print("FAILED: LLM_BASE_URL does not point to the Gemini OpenAI endpoint", file=sys.stderr)
        return 1
    print("Gemini preflight: four small API requests; the key is not displayed")
    try:
        check_tool_loop()
        check_streaming()
        check_embeddings()
    except (RuntimeError, KeyError, IndexError, ValueError, json.JSONDecodeError) as exc:
        print(f"FAILED: {redact(str(exc), api_key())}", file=sys.stderr)
        return 1
    print("Gemini preflight completed successfully")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
