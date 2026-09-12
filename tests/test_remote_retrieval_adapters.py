from __future__ import annotations

import json

from research_paper_agent.embedding.openai_compatible import OpenAICompatibleEmbedding
from research_paper_agent.retrieval.reranker import OpenAICompatibleReranker


class FakeResponse:
    def __init__(self, value: dict):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.value).encode("utf-8")


def test_embedding_uses_explicit_endpoint_and_sorts_index(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["timeout"] = timeout
        seen["payload"] = json.loads(request.data)
        return FakeResponse({"data": [{"index": 1, "embedding": [2.0]}, {"index": 0, "embedding": [1.0]}]})

    monkeypatch.setattr("research_paper_agent.embedding.openai_compatible.urlopen", fake_urlopen)
    client = OpenAICompatibleEmbedding("http://embedding/v1", "qwen3-embedding-8b", endpoint="http://custom/embed")
    assert client(["a", "b"]) == [[1.0], [2.0]]
    assert seen["url"] == "http://custom/embed"
    assert seen["payload"] == {"model": "qwen3-embedding-8b", "input": ["a", "b"]}


def test_reranker_parses_results_and_preserves_candidate_metadata(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["payload"] = json.loads(request.data)
        return FakeResponse({"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "score": 0.1}]})

    monkeypatch.setattr("research_paper_agent.retrieval.reranker.urlopen", fake_urlopen)
    client = OpenAICompatibleReranker("http://reranker/v1", api_key="test")
    result = client.rerank("q", [{"chunk_id": "a", "content": "A"}, {"chunk_id": "b", "content": "B"}])
    assert [item["chunk_id"] for item in result] == ["b", "a"]
    assert result[0]["reranker_score"] == 0.9
    assert result[0]["final_rank"] == 1
    assert seen["url"] == "http://reranker/v1/rerank"
    assert seen["payload"]["documents"] == ["A", "B"]


def test_reranker_rejects_missing_candidate_score(monkeypatch):
    monkeypatch.setattr(
        "research_paper_agent.retrieval.reranker.urlopen",
        lambda request, timeout: FakeResponse({"results": [{"index": 0, "score": 1.0}]}),
    )
    client = OpenAICompatibleReranker("http://reranker")
    try:
        client.rerank("q", [{"chunk_id": "a", "content": "A"}, {"chunk_id": "b", "content": "B"}])
    except ValueError as error:
        assert "every candidate" in str(error)
    else:
        raise AssertionError("missing candidate score should fail closed")
