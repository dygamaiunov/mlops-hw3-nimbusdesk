import json

import pytest

from nimbus.citations import (
    citation_text,
    needs_citation_selection,
    parse_citation_selection,
)

SOURCES = [
    {"document_id": "upload_limits", "version": 2, "text": "Team — 1024 МиБ."},
    {"document_id": "storage_quota", "version": 1, "text": "Team — 500 ГиБ."},
]


def test_selection_is_needed_only_for_uncited_rag_answer():
    assert needs_citation_selection("Ответ", SOURCES)
    assert not needs_citation_selection("Ответ", [])
    assert not needs_citation_selection("Источники: upload_limits v2.", SOURCES)


def test_valid_selection_is_accepted_and_deduplicated():
    raw = json.dumps(
        [
            {"document_id": "upload_limits", "version": "2"},
            {"document_id": "upload_limits", "version": 2},
            {"document_id": "storage_quota", "version": 1},
        ]
    )
    assert parse_citation_selection(raw, SOURCES) == [
        {"document_id": "upload_limits", "version": "2"},
        {"document_id": "storage_quota", "version": "1"},
    ]


def test_empty_selection_is_allowed():
    assert parse_citation_selection("[]", SOURCES) == []
    assert citation_text([]) == ""


@pytest.mark.parametrize(
    "raw",
    [
        '{"document_id":"upload_limits","version":2}',
        '[{"document_id":"unknown","version":2}]',
        '[{"document_id":"upload_limits","version":1}]',
        '[{"document_id":"upload_limits","version":2,"extra":true}]',
        "not JSON",
    ],
)
def test_invalid_or_invented_selection_is_rejected(raw):
    with pytest.raises((ValueError, json.JSONDecodeError)):
        parse_citation_selection(raw, SOURCES)


def test_citation_text_contains_ids_and_versions():
    citations = parse_citation_selection(
        '[{"document_id":"upload_limits","version":2}]', SOURCES
    )
    assert citation_text(citations) == "\n\nИсточники: upload_limits v2."
