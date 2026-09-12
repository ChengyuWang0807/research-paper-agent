import scripts.local_retrieval_server as server


class FakeEmbedding:
    def encode(self, texts, normalize_embeddings=True):
        assert normalize_embeddings is True
        return [[float(len(text)), 1.0] for text in texts]


class FakeReranker:
    def predict(self, pairs):
        return [float(len(document)) for _, document in pairs]


def test_local_embedding_protocol(monkeypatch):
    monkeypatch.setattr(server, "embedding_model", lambda name: FakeEmbedding())
    response = server.embedding_response({"input": ["a", "bb"]})
    assert response["data"][1]["embedding"] == [2.0, 1.0]


def test_local_rerank_protocol(monkeypatch):
    monkeypatch.setattr(server, "reranker_model", lambda name: FakeReranker())
    response = server.rerank_response({"query": "q", "documents": ["a", "long"]})
    assert [item["index"] for item in response["results"]] == [1, 0]
