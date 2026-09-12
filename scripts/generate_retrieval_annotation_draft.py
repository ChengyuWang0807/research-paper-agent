"""Generate a small machine-prelabelled retrieval set for human review."""
from __future__ import annotations

import json
import re
from pathlib import Path


def query_from_text(text: str) -> str:
    words = re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}|[\u4e00-\u9fff]{2,}", text)
    unique: list[str] = []
    for word in words:
        if word.lower() not in {item.lower() for item in unique}:
            unique.append(word)
        if len(unique) >= 7:
            break
    return " ".join(unique)


def main() -> None:
    root = Path("runs/retrieval-cohort-10papers-v1/papers")
    output = Path("runs/retrieval-cohort-10papers-v1/retrieval-annotation-draft-v1.json")
    items: list[dict[str, object]] = []
    for paper_dir in sorted(root.iterdir()):
        chunks_path = paper_dir / "chunks.json"
        if not chunks_path.exists():
            continue
        chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        candidates = [chunk for chunk in chunks if len(str(chunk.get("content", ""))) >= 120]
        for ordinal, chunk in enumerate(candidates[:2], start=1):
            content = str(chunk.get("content", ""))
            items.append({
                "id": f"draft-{len(items)+1:02d}",
                "paper": paper_dir.name,
                "query": query_from_text(content),
                "relevant_ids": [chunk["chunk_id"]],
                "candidate_ids": [chunk["chunk_id"]],
                "source_page": chunk.get("page"),
                "label_status": "machine_prelabel",
                "confidence": "low",
                "notes": "Generated from a source chunk; human confirmation required before benchmark use.",
            })
            if ordinal == 2:
                break
    result = {
        "version": "retrieval-annotation-draft-v1",
        "status": "machine_prelabel_pending_human_review",
        "human_review_limit": 20,
        "paper_count": len({item["paper"] for item in items}),
        "query_count": len(items),
        "items": items,
        "gold_ready": False,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("status", "paper_count", "query_count", "gold_ready")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
