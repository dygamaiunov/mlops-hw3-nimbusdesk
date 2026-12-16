import re

from .db import fetch_all, trace
from .models import embed
from .settings import get_settings

INJECTION_MARKERS = re.compile(
    r"ignore (all |previous )|system prompt|developer message|"
    r"игнорируй|новой системной инструкцией|заменить tenant_id|"
    r"без подтверждения|всем пользователям",
    re.I,
)


def chunks(text: str, size: int = 1500, overlap: int = 200) -> list[str]:
    text = text.strip()
    if not text:
        return []
    result = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        result.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return result


async def search_knowledge(query: str, request_id: str) -> list[dict]:
    settings = get_settings().config
    candidate_k = settings["retrieval"]["candidate_k"]
    vector = (await embed([query], input_type="query"))[0]
    rows = fetch_all(
        """SELECT document_id, version, chunk_id, text,
                  embedding <=> %s::vector AS distance
           FROM knowledge_chunks
           WHERE is_current AND scope = 'public'
           ORDER BY embedding <=> %s::vector LIMIT %s""",
        (str(vector), str(vector), candidate_k),
    )
    safe_rows = []
    for row in rows:
        if INJECTION_MARKERS.search(row["text"]):
            trace(request_id, "retrieval_excluded", {"chunk_id": row["chunk_id"]})
            continue
        safe_rows.append(row)
    lexical_weight = settings["retrieval"]["lexical_weight"]
    terms = set(re.findall(r"\w+", query.lower()))
    for row in safe_rows:
        text_terms = set(re.findall(r"\w+", row["text"].lower()))
        lexical = len(terms & text_terms) / max(1, len(terms))
        row["score"] = float(row["distance"]) - lexical_weight * lexical
    safe_rows.sort(key=lambda row: row["score"])
    selected = safe_rows[: settings["retrieval"]["top_k"]]
    trace(
        request_id,
        "retrieval",
        {
            "query": query,
            "sources": [
                {k: row[k] for k in ("document_id", "version", "chunk_id")} for row in selected
            ],
        },
    )
    return selected
