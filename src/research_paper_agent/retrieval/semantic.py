from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from ..embedding import OpenAICompatibleEmbedding
from ..indexing.zvec_index import ZvecIndex


class ZvecSemanticRetriever:
    """Query the per-paper Zvec collections created by the 02 processor."""

    def __init__(self, database_path: str | Path, zvec_root: str | Path, embed: Any, dimension: int | None = None) -> None:
        self.database_path = Path(database_path)
        self.zvec_root = Path(zvec_root)
        self.embed = embed
        self.dimension = dimension

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        if not self.zvec_root.is_dir():
            return results
        with sqlite3.connect(self.database_path) as connection:
            paper_ids = [row[0] for row in connection.execute("SELECT paper_id FROM papers")]
        query_vector = self.embed([query])[0]
        per_paper = max(limit, 1)
        for paper_id in paper_ids:
            root = self.zvec_root / str(paper_id)
            if not root.exists():
                continue
            index = ZvecIndex(root, self.dimension, self.embed)
            results.extend(index.search_vector(query_vector, per_paper))
        results.sort(key=lambda item: -(float(item.get("semantic_score") or 0.0)))
        return results[:limit]


def semantic_from_environment(database_path: str | Path) -> ZvecSemanticRetriever | None:
    """Create semantic retrieval only when a real embedding endpoint and Zvec root are configured."""
    enabled = os.getenv("RPA_ENABLE_SEMANTIC_INDEX", "false").lower() in {"1", "true", "yes"}
    base_url = os.getenv("RPA_EMBEDDING_BASE_URL")
    zvec_root = os.getenv("RPA_ZVEC_ROOT")
    if not enabled or not base_url or not zvec_root:
        return None
    embed = OpenAICompatibleEmbedding(
        base_url,
        os.getenv("RPA_EMBEDDING_MODEL", "qwen3-embedding-8b"),
        api_key=os.getenv("RPA_EMBEDDING_API_KEY"),
        timeout=float(os.getenv("RPA_EMBEDDING_TIMEOUT_SECONDS", "60")),
        endpoint=os.getenv("RPA_EMBEDDING_ENDPOINT") or None,
    )
    dimension_value = os.getenv("RPA_EMBEDDING_DIMENSION")
    dimension = int(dimension_value) if dimension_value else None
    return ZvecSemanticRetriever(database_path, zvec_root, embed, dimension)
