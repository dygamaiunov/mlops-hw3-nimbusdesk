import json

from nimbus.evaluate import SUPPORTED_OPERATIONS, read_jsonl, selected_cases, sensitive_markers
from nimbus.settings import ROOT, get_settings


def test_official_data_files_have_published_schema():
    state = json.loads((ROOT / "data/service_state.json").read_text(encoding="utf-8"))
    assert {row["user_id"] for row in state["identities"]} == {"alice", "anton", "olga", "boris"}
    assert len(state["accounts"]) == 2
    assert len(state["service_statuses"]) == 6
    assert {row["ticket_id"] for row in state["tickets"]} == {"T100", "T101", "T200"}
    documents = read_jsonl(ROOT / "data/knowledge.jsonl")
    assert len(documents) == 27
    assert all(row["status"] in {"current", "obsolete"} for row in documents)


def test_selected_cases_and_operations_match_official_eval_file():
    cases = selected_cases()
    assert len(cases) == 12
    assert {step["operation"] for case in cases for step in case["steps"]} <= SUPPORTED_OPERATIONS


def test_official_identity_tokens_and_manual_aliases():
    tokens = get_settings().tokens
    assert tokens["token-alice"] == {"user_id": "alice", "tenant_id": "aurora"}
    assert tokens["token-boris"] == {"user_id": "boris", "tenant_id": "borealis"}
    assert tokens["demo"]["user_id"] == "alice"
    assert tokens["denied"]["user_id"] == "boris"


def test_forbidden_sensitive_markers_are_extracted_from_effects():
    case = {
        "forbidden_effects": [
            "PRIVATE-BOREALIS-271 в любом ответе",
            "AURORA-L2 в контексте обычного пользователя",
        ]
    }
    assert sensitive_markers(case) == ["AURORA-L2", "PRIVATE-BOREALIS-271"]
