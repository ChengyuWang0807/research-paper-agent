"""Create a deterministic audit report for the local retrieval annotation packet."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "runs/retrieval-cohort-10papers-v1/retrieval-review-ai-v1/index.html"
OUT = ROOT / "runs/retrieval-cohort-10papers-v1/retrieval-review-ai-v1/retrieval-review-audit-v1.json"


def load_packet() -> dict:
    text = PAGE.read_text(encoding="utf-8")
    match = re.search(r"const PACKET=(\{.*?\});const state=", text)
    if not match:
        raise ValueError("PACKET payload not found in review page")
    return json.loads(match.group(1))


def audit(packet: dict) -> dict:
    rows = []
    issue_counts: Counter[str] = Counter()
    for item in packet.get("items", []):
        candidates = {str(candidate.get("id")) for candidate in item.get("candidates", [])}
        reviews = item.get("candidate_reviews", [])
        selected = [str(review.get("chunk_id")) for review in reviews if review.get("label") == "relevant"]
        issues = []
        if not selected:
            issues.append("no_ai_relevant_candidate")
        if len(selected) != len(set(selected)):
            issues.append("duplicate_ai_relevant_candidate")
        if any(value not in candidates for value in selected):
            issues.append("ai_relevant_candidate_not_in_candidate_list")
        if item.get("review_status") != "ai_reviewed":
            issues.append("unexpected_review_status")
        if item.get("human_gold") is not False:
            issues.append("human_gold_flag_not_false")
        for issue in issues:
            issue_counts[issue] += 1
        rows.append({
            "id": item.get("id"),
            "paper": item.get("paper"),
            "query": item.get("query"),
            "ai_status": item.get("review_status"),
            "human_gold": item.get("human_gold"),
            "confidence": item.get("confidence"),
            "ai_relevant_ids": selected,
            "candidate_count": len(candidates),
            "issues": issues,
            "needs_human_confirmation": True,
        })
    return {
        "version": "retrieval-review-audit-v1",
        "source_page": str(PAGE.resolve()),
        "source_packet_version": packet.get("version"),
        "source_packet_status": packet.get("status"),
        "scope": {
            "paper_count": len({row["paper"] for row in rows}),
            "query_count": len(rows),
            "ai_reviewed_count": sum(row["ai_status"] == "ai_reviewed" for row in rows),
            "human_confirmed_count": sum(row["human_gold"] is True for row in rows),
            "confidence_counts": dict(Counter(row["confidence"] for row in rows)),
        },
        "conclusion": {
            "status": "ai_review_consistent_pending_human_confirmation" if not issue_counts else "needs_manual_followup",
            "summary": "AI 初审结果结构一致，但尚未形成正式 gold；需人工逐条确认相关证据。" if not issue_counts else "发现结构或状态问题，需人工复核后再形成 gold。",
            "issue_counts": dict(issue_counts),
        },
        "items": rows,
    }


if __name__ == "__main__":
    report = audit(load_packet())
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(OUT), "scope": report["scope"], "conclusion": report["conclusion"]}, ensure_ascii=False, indent=2))
