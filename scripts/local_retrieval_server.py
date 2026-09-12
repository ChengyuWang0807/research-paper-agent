"""Dependency-light local embedding and reranker HTTP service."""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from sentence_transformers import CrossEncoder, SentenceTransformer


@lru_cache(maxsize=4)
def embedding_model(name: str) -> SentenceTransformer:
    return SentenceTransformer(name, device=os.getenv("RPA_LOCAL_DEVICE", "cuda"))


@lru_cache(maxsize=4)
def reranker_model(name: str) -> CrossEncoder:
    return CrossEncoder(name, device=os.getenv("RPA_LOCAL_DEVICE", "cuda"))


def embedding_response(payload: dict[str, Any]) -> dict[str, Any]:
    model_name = payload.get("model") or os.getenv("RPA_LOCAL_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
    raw = payload.get("input", [])
    texts = [raw] if isinstance(raw, str) else list(raw)
    encoded = embedding_model(model_name).encode(texts, normalize_embeddings=True)
    vectors = encoded.tolist() if hasattr(encoded, "tolist") else encoded
    return {"object": "list", "data": [{"object": "embedding", "index": i, "embedding": vector} for i, vector in enumerate(vectors)], "model": model_name}


def rerank_response(payload: dict[str, Any]) -> dict[str, Any]:
    model_name = payload.get("model") or os.getenv("RPA_LOCAL_RERANKER_MODEL", "BAAI/bge-reranker-base")
    query = str(payload.get("query", ""))
    documents = list(payload.get("documents", []))
    scores = reranker_model(model_name).predict([(query, document) for document in documents])
    ranked = sorted(({"index": i, "relevance_score": float(score)} for i, score in enumerate(scores)), key=lambda item: item["relevance_score"], reverse=True)
    if payload.get("top_n") is not None:
        ranked = ranked[: int(payload["top_n"])]
    return {"results": ranked, "model": model_name}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, value: dict[str, Any]) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        self._send(200, {"status": "ok"} if self.path == "/health" else {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/v1/embeddings":
                self._send(200, embedding_response(payload))
            elif self.path == "/rerank":
                self._send(200, rerank_response(payload))
            else:
                self._send(404, {"error": "not found"})
        except Exception as error:
            self._send(500, {"error": str(error)})

    def log_message(self, *_args: Any) -> None:
        return


def serve() -> None:
    ThreadingHTTPServer((os.getenv("RPA_LOCAL_HOST", "127.0.0.1"), int(os.getenv("RPA_LOCAL_PORT", "8001"))), Handler).serve_forever()


if __name__ == "__main__":
    serve()
