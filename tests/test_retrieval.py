from nimbus.retrieval import chunks


def test_chunks_cover_text_without_empty_chunks():
    parts = chunks("abcdefgh", size=4, overlap=1)
    assert parts == ["abcd", "defg", "gh"]
    assert chunks("") == []


def test_chunks_do_not_loop_on_short_text():
    assert chunks("abc", size=10, overlap=2) == ["abc"]
