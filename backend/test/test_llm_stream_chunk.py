"""LLM 流式 chunk 解析与用例生成队列测试。"""

from app.services.llm_service import _normalize_stream_chunk


def test_normalize_stream_chunk_string():
    assert _normalize_stream_chunk("hello") == "hello"


def test_normalize_stream_chunk_list_of_text_dicts():
    content = [{"type": "text", "text": "ab"}, {"type": "text", "text": "cd"}]
    assert _normalize_stream_chunk(content) == "abcd"


def test_normalize_stream_chunk_empty():
    assert _normalize_stream_chunk(None) == ""
    assert _normalize_stream_chunk([]) == ""
