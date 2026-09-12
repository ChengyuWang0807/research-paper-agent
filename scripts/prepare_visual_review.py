"""Build reference-only review packet, or import explicit human decisions offline."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
DIMENSIONS = {"structure", "cell", "footnote", "formula", "definition", "quote",
              "relation", "observation", "boundary"}
DECISIONS = {"pending", "approved", "needs_changes", "deferred"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def validate_drafts(drafts, annotations):
    ids = [item["id"] for item in annotations["items"]]
    if len(ids) != 40 or len(set(ids)) != 40 or set(drafts["items"]) != set(ids):
        raise ValueError("reference drafts must cover exactly the 40 cohort regions")
    if drafts["status"] != "draft_pending_human_review":
        raise ValueError("expected unapproved reference drafts")
    for rid, value in drafts["items"].items():
        if not isinstance(value.get("checks"), list) or len(value["checks"]) < 3:
            raise ValueError(f"at least three reference points required: {rid}")
        for check in value["checks"]:
            if (not isinstance(check, list) or len(check) != 2 or check[0] not in DIMENSIONS
                    or not isinstance(check[1], str) or not check[1].strip()):
                raise ValueError(f"invalid reference point: {rid}")


def verify_sources(items):
    checked = {}
    for item in items:
        source = item["source"]
        path = Path(source["pdf"])
        if path not in checked:
            checked[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        if checked[path] != source["pdf_sha256"]:
            raise ValueError(f"PDF hash mismatch: {item['id']}")
        crop_hash = hashlib.sha256(Path(source["asset_ref"]).read_bytes()).hexdigest()
        if "crop_sha256" in item and item["crop_sha256"] != crop_hash:
            raise ValueError(f"crop hash mismatch: {item['id']}")
        item["crop_sha256"] = crop_hash


def build_packet(cohort: Path, drafts_path: Path, output: Path):
    if output.exists():
        raise ValueError("output exists; choose a new directory")
    annotations, drafts = read_json(cohort / "annotations.template.json"), read_json(drafts_path)
    validate_drafts(drafts, annotations)
    items = annotations["items"]
    verify_sources(items)
    for item in items:
        ref = drafts["items"][item["id"]]
        item["reference_status"] = "draft_pending_human_review"
        item["priority"] = ref.get("priority", False)
        item["source_warning"] = ref.get("source_warning", "")
        item["checks"] = [{"id": f"{item['id']}:c{n}", "dimension": dim, "expected": text}
                          for n, (dim, text) in enumerate(ref["checks"], 1)]
        item["crop_url"] = Path(item["source"]["asset_ref"]).as_uri()
        item["page_url"] = Path(item["source"]["page_asset_ref"]).as_uri()
    rubric = (ROOT / "docs/visual-evaluation-rubric.md").read_text(encoding="utf-8")
    packet = {"version": drafts["version"], "scope": drafts["scope"],
              "purpose": "reference_review_only", "created_at": datetime.now(timezone.utc).isoformat(),
              "reference_drafts_sha256": digest(drafts),
              "cohort_manifest_sha256": read_json(cohort / "cohort_summary.json")["cohort_manifest_sha256"],
              "rubric_sha256": hashlib.sha256(rubric.encode()).hexdigest(),
              "model_calls": 0, "holdout_frozen": False, "items": items}
    packet["packet_sha256"] = digest(packet)
    output.mkdir(parents=True)
    write_json(output / "reference_packet.json", packet)
    (output / "rubric.md").write_text(rubric, encoding="utf-8")
    refresh_page(output)
    return {"regions": len(items), "checks": sum(len(i["checks"]) for i in items),
            "priority_regions": sum(i["priority"] for i in items), "model_calls": 0,
            "preview": str(output / "index.html")}


def refresh_page(output: Path):
    packet = read_json(output / "reference_packet.json")
    if digest({k: v for k, v in packet.items() if k != "packet_sha256"}) != packet["packet_sha256"]:
        raise ValueError("packet integrity mismatch")
    vendor = ROOT / "scripts/vendor/mathjax-3.2.2"
    local = output / "vendor/mathjax-3.2.2"
    local.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(vendor / "es5/tex-svg.js", local / "tex-svg.js")
    shutil.copyfile(vendor / "LICENSE", local / "LICENSE")
    template = (ROOT / "scripts/templates/visual_reference_review.html").read_text(encoding="utf-8")
    embedded = json.dumps(packet, ensure_ascii=False).replace("<", "\\u003c")
    (output / "index.html").write_text(template.replace("__PACKET_JSON__", embedded), encoding="utf-8")
    return {"preview": str(output / "index.html"), "packet_sha256": packet["packet_sha256"]}


def import_decisions(packet_path: Path, decisions_path: Path, output: Path):
    if output.exists():
        raise ValueError("output exists; preserve earlier review records")
    packet, decisions = read_json(packet_path), read_json(decisions_path)
    payload = {k: v for k, v in packet.items() if k != "packet_sha256"}
    if digest(payload) != packet["packet_sha256"]:
        raise ValueError("packet integrity mismatch")
    if (decisions.get("purpose") != "reference_review_only"
            or decisions.get("packet_sha256") != packet["packet_sha256"]):
        raise ValueError("decisions do not belong to this reference packet")
    reviewer = decisions.get("reviewer")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer is required")
    records = decisions.get("decisions")
    expected_ids = {i["id"] for i in packet["items"]}
    if (not isinstance(records, list) or len(records) != len(expected_ids)
            or any(not isinstance(r, dict) for r in records)
            or {r.get("id") for r in records} != expected_ids):
        raise ValueError("expected exactly one decision for each region")
    by_id = {r["id"]: r for r in records}
    for row in records:
        if row.get("status") not in DECISIONS or not isinstance(row.get("notes"), str):
            raise ValueError("invalid decision status or notes")
        if row["status"] == "needs_changes" and not row["notes"].strip():
            raise ValueError("revision needs a note")
        if row["status"] != "pending":
            timestamp = row.get("reviewed_at")
            if not isinstance(timestamp, str):
                raise ValueError("reviewed_at is required")
            stamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                raise ValueError("reviewed_at requires timezone")
    verify_sources(packet["items"])
    now = datetime.now(timezone.utc).isoformat()
    for item in packet["items"]:
        row = by_id[item["id"]]
        item["reference_status"] = row["status"]
        item["reference_review"] = dict(row, reviewer=reviewer.strip())
        # Deliberately do not touch evidence approvals, indexing or workflow state.
        item["gold"] = {"scope": "selected_checkpoints_only", "checks": item["checks"]} if row["status"] == "approved" else None
    counts = dict(Counter(r["status"] for r in records))
    reviewed = {"purpose": "reference_review_only", "source_packet_sha256": packet["packet_sha256"],
                "decisions_sha256": digest(decisions), "imported_at": now,
                "status": "reference_review_complete" if counts.get("approved") == 40 else "partially_reviewed",
                "decision_counts": counts, "holdout_frozen": False,
                "production_evidence_approved": 0, "items": packet["items"]}
    output.mkdir(parents=True)
    write_json(output / "reviewed_references.json", reviewed)
    write_json(output / "decisions.original.json", decisions)
    return {k: reviewed[k] for k in ("status", "decision_counts", "production_evidence_approved")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("prepare")
    build.add_argument("--cohort", type=Path, default=ROOT / "runs/visual-cohort-10papers-v2")
    build.add_argument("--drafts", type=Path, default=ROOT / "config/visual-reference-drafts.json")
    build.add_argument("--output", type=Path, required=True)
    review = sub.add_parser("import")
    review.add_argument("--packet", type=Path, required=True)
    review.add_argument("--decisions", type=Path, required=True)
    review.add_argument("--output", type=Path, required=True)
    refresh = sub.add_parser("refresh-page")
    refresh.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        result = build_packet(args.cohort, args.drafts, args.output)
    elif args.command == "refresh-page":
        result = refresh_page(args.output)
    else:
        result = import_decisions(args.packet, args.decisions, args.output)
    print(json.dumps(result, ensure_ascii=True, indent=2))
