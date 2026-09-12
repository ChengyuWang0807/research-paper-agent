from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable


class ZvecIndex:
    """Small adapter around Zvec; import is delayed so keyword-only installs still work."""

    def __init__(self, root: str | Path, dimension: int | None, embed: Callable[[list[str]], list[list[float]]]) -> None:
        self.root = Path(root)
        self.dimension = dimension
        self.embed = embed
        self.root.parent.mkdir(parents=True, exist_ok=True)
        self._collection = None

    def _load(self) -> Any:
        if self._collection is not None:
            return self._collection
        try:
            import zvec
        except ImportError as error:
            raise RuntimeError("Zvec is optional. Install with 'pip install -e .[retrieval]'.") from error
        # Zvec's public API has changed across prereleases; keep construction in one adapter.
        if hasattr(zvec, "open") and self.root.exists() and any(self.root.iterdir()):
            try:
                self._collection = zvec.open(str(self.root), **({"dimension": self.dimension} if self.dimension else {}))
            except TypeError:
                self._collection = zvec.open(str(self.root))
        elif hasattr(zvec, "create_and_open"):
            schema = zvec.CollectionSchema(
                "paper_chunks",
                fields=[zvec.FieldSchema("payload", zvec.DataType.STRING)],
                vectors=[zvec.VectorSchema("vector", zvec.DataType.VECTOR_FP32, self.dimension or 0)],
            )
            self._collection = zvec.create_and_open(str(self.root), schema)
        elif hasattr(zvec, "Collection"):
            try:
                self._collection = zvec.Collection(str(self.root), **({"dimension": self.dimension} if self.dimension else {}))
            except TypeError:
                self._collection = zvec.Collection(str(self.root))
        else:
            raise RuntimeError("Unsupported Zvec version: no open/Collection API found")
        return self._collection

    def add(self, chunks: list[dict[str, Any]]) -> None:
        collection = self._load()
        vectors = self.embed([str(chunk["content"]) for chunk in chunks])
        self.add_vectors(chunks, vectors, collection=collection)

    def add_vectors(self, chunks: list[dict[str, Any]], vectors: list[list[float]], collection: Any | None = None) -> None:
        collection = collection or self._load()
        if len(chunks) != len(vectors):
            raise ValueError("chunk/vector count mismatch")
        records = [{"id": chunk["chunk_id"], "vectors": {"vector": vector}, "fields": {"payload": json.dumps(chunk, ensure_ascii=False)}} for chunk, vector in zip(chunks, vectors)]
        try:
            import zvec
            records = [zvec.Doc(**record) for record in records]
        except (ImportError, TypeError):
            pass
        for method_name in ("upsert", "insert", "add"):
            method = getattr(collection, method_name, None)
            if callable(method):
                method(records)
                return
        raise RuntimeError("Unsupported Zvec collection: no upsert/insert/add method found")

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search an existing collection; exact method names vary by Zvec release."""
        vector = self.embed([query])[0]
        return self.search_vector(vector, limit)

    def search_vector(self, vector: list[float], limit: int = 20) -> list[dict[str, Any]]:
        """Search with a precomputed vector so sharded indexes reuse one query embedding."""
        collection = self._load()
        for method_name in ("search", "query", "knn_search"):
            method = getattr(collection, method_name, None)
            if not callable(method):
                continue
            try:
                import zvec
                raw = method(queries=zvec.Query(field_name="vector", vector=vector), topk=limit)
            except TypeError:
                raw = method(vector, limit)
            return [self._normalize_hit(item) for item in raw]
        raise RuntimeError("Unsupported Zvec collection: no search/query/knn_search method found")

    @staticmethod
    def _normalize_hit(item: Any) -> dict[str, Any]:
        if isinstance(item, dict):
            payload = item.get("payload", item)
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except json.JSONDecodeError:
                    payload = {"content": payload}
            score = item.get("score")
            distance = item.get("distance")
            return dict(
                payload,
                semantic_score=score if score is not None else (-float(distance) if distance is not None else None),
                semantic_distance=distance,
            )
        payload = getattr(item, "payload", None) or getattr(item, "fields", {})
        if isinstance(payload, dict) and "payload" in payload:
            payload = payload["payload"]
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = {"content": payload}
        score = getattr(item, "score", None)
        distance = getattr(item, "distance", None)
        return dict(
            payload,
            semantic_score=score if score is not None else (-float(distance) if distance is not None else None),
            semantic_distance=distance,
        )
