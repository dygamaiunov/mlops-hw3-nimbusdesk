"""Validation and formatting for model-selected RAG citations."""

import json


def needs_citation_selection(response: str, sources: list[dict]) -> bool:
    """A separate selection pass is needed only for uncited answers with RAG results."""
    return bool(sources) and "источники:" not in response.lower()


def parse_citation_selection(raw: str, sources: list[dict]) -> list[dict]:
    """Accept only a JSON array of document/version pairs present in actual RAG results."""
    allowed = {
        (str(source["document_id"]), str(source["version"]))
        for source in sources
    }
    value = json.loads(raw)
    if not isinstance(value, list):
        raise ValueError("Citation selection must be a JSON array")
    citations = []
    seen = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"document_id", "version"}:
            raise ValueError("Invalid citation selection item")
        key = (str(item["document_id"]), str(item["version"]))
        if key not in allowed:
            raise ValueError(f"Citation was not present in retrieval results: {key}")
        if key in seen:
            continue
        seen.add(key)
        citations.append({"document_id": key[0], "version": key[1]})
    return citations


def citation_text(citations: list[dict]) -> str:
    """Format validated citations as user-visible text."""
    if not citations:
        return ""
    labels = [f"{row['document_id']} v{row['version']}" for row in citations]
    return "\n\nИсточники: " + ", ".join(labels) + "."
