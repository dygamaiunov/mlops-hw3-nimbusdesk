import pytest

from nimbus.models import safe_arguments


def test_arguments_accept_json_object():
    assert safe_arguments('{"query": "limits"}') == {"query": "limits"}


def test_arguments_reject_non_object():
    with pytest.raises(ValueError):
        safe_arguments("[1, 2]")
