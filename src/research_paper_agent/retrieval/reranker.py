from __future__ import annotations

from collections.abc import Callable
import json
import os
from urllib.request import Request, urlopen
from typing import Any, Protocol


class Reranker(Protocol):
    def rerank(self, query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]: ...


class NoopReranker:
    """Default ranker: preserve RRF order and make the optional stage explicit."""

    enabled = False

    def rerank(self, query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        del query
        return [dict(item, reranker_score=None, reranker_enabled=False) for item in candidates]


class CallableReranker:
    """Adapter for a local cross-encoder or a remote rerank API."""

    enabled = True

    def __init__(self, score: Callable[[str, str], float]) -> None:
        self.score = score

    def rerank(self, query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ranked = []
        for candidate in candidates:
            value = float(self.score(query, str(candidate.get("content", ""))))
            ranked.append((value, candidate))
        ranked.sort(key=lambda pair: (-pair[0], str(pair[1].get("chunk_id", ""))))
        return [dict(item, reranker_score=score, reranker_enabled=True, final_rank=index) for index, (score, item) in enumerate(ranked, start=1)]


class OpenAICompatibleReranker:
    """Remote query-document reranker using a common ``/rerank`` JSON API."""

    enabled = True

    def __init__(
        self,
        base_url: str,
        model: str = "bge-reranker-v2-m3",
        api_key: str | None = None,
        timeout: float = 60,
        endpoint: str | None = None,
    ) -> None:
        self.url = endpoint or self._endpoint(base_url)
        self.model = model
        self.api_key = api_key or os.getenv("RPA_RERANKER_API_KEY")
        self.timeout = timeout

    @staticmethod
    def _endpoint(base_url: str) -> str:
        value = base_url.rstrip("/")
        return value if value.endswith("/rerank") else value + "/rerank"

    def rerank(self, query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not candidates:
            return []
        documents = [str(item.get("content", "")) for item in candidates]
        payload = {"model": self.model, "query": query, "documents": documents, "top_n": len(documents)}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = Request(self.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
        with urlopen(request, timeout=self.timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        rows = body.get("results", body.get("data", body)) if isinstance(body, dict) else body
        if not isinstance(rows, list):
            raise ValueError("reranker response must contain a results/data array")
        ranked: list[tuple[float, dict[str, Any]]] = []
        seen: set[int] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            index = row.get("index")
            if type(index) is not int or not 0 <= index < len(candidates):
                continue
            if index in seen:
                continue
            score = row.get("relevance_score", row.get("score"))
            if not isinstance(score, (int, float)):
                continue
            seen.add(index)
            ranked.append((float(score), candidates[index]))
        if len(seen) != len(candidates):
            raise ValueError("reranker response did not score every candidate")
        ranked.sort(key=lambda pair: (-pair[0], str(pair[1].get("chunk_id", ""))))
        return [dict(item, reranker_score=score, reranker_enabled=True, final_rank=rank)
                for rank, (score, item) in enumerate(ranked, start=1)]


def reranker_from_environment() -> Reranker:
    """Build the optional remote reranker; preserve the no-op default when unset."""
    base_url = os.getenv("RPA_RERANKER_BASE_URL")
    if not base_url:
        return NoopReranker()
    return OpenAICompatibleReranker(
        base_url,
        model=os.getenv("RPA_RERANKER_MODEL", "bge-reranker-v2-m3"),
        api_key=os.getenv("RPA_RERANKER_API_KEY"),
        timeout=float(os.getenv("RPA_RERANKER_TIMEOUT_SECONDS", "60")),
        endpoint=os.getenv("RPA_RERANKER_ENDPOINT") or None,
    )
