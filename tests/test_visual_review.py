import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("visual_review", ROOT / "scripts/prepare_visual_review.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_all_reference_drafts():
    drafts = MODULE.read_json(ROOT / "config/visual-reference-drafts.json")
    cohort = MODULE.read_json(ROOT / "config/visual-cohort.json")
    MODULE.validate_drafts(drafts, {"items": cohort["regions"]})
    assert sum(v.get("priority", False) for v in drafts["items"].values()) == 5
    assert sum(c[0] == "formula" for v in drafts["items"].values() for c in v["checks"]) == 8
    for region in cohort["regions"]:
        if region["content_type"] == "formula":
            assert any(c[0] == "quote" for c in drafts["items"][region["id"]]["checks"])


@pytest.fixture
def packet_files(tmp_path):
    source = tmp_path / "source.pdf"
    source.write_bytes(b"test source")
    crop = tmp_path / "crop.png"
    crop.write_bytes(b"test crop")
    import hashlib
    items = [{"id": f"r{n}", "source": {"pdf": str(source),
              "pdf_sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "asset_ref": str(crop)},
              "checks": [{"id": f"r{n}:c1", "dimension": "cell", "expected": "0.5"}]}
             for n in range(40)]
    MODULE.verify_sources(items)
    packet = {"items": items, "purpose": "reference_review_only"}
    packet["packet_sha256"] = MODULE.digest(packet)
    decisions = {"purpose": "reference_review_only", "packet_sha256": packet["packet_sha256"],
                 "reviewer": "fixture reviewer", "decisions": [
                     {"id": i["id"], "status": "pending", "notes": "", "reviewed_at": None}
                     for i in items]}
    paths = (tmp_path / "packet.json", tmp_path / "decisions.json", tmp_path / "out")
    MODULE.write_json(paths[0], packet)
    MODULE.write_json(paths[1], decisions)
    return paths, packet, decisions


def test_partial_review_does_not_approve_evidence(packet_files):
    paths, packet, decisions = packet_files
    decisions["decisions"][0].update(status="approved", reviewed_at="2026-09-09T00:00:00Z")
    MODULE.write_json(paths[1], decisions)
    result = MODULE.import_decisions(*paths)
    assert result["status"] == "partially_reviewed"
    assert result["production_evidence_approved"] == 0
    out = MODULE.read_json(paths[2] / "reviewed_references.json")
    assert out["items"][0]["gold"] is not None
    assert out["items"][1]["gold"] is None
    assert out["holdout_frozen"] is False
    assert MODULE.read_json(paths[0]) == packet
    with pytest.raises(ValueError, match="output exists"):
        MODULE.import_decisions(*paths)


@pytest.mark.parametrize("mutation", ["wrong_hash", "wrong_purpose", "missing_reviewer", "duplicate_id",
                                     "empty_revision", "invalid_status", "missing_timestamp", "crop_changed", "packet_changed"])
def test_reject_invalid_reference_review(packet_files, mutation):
    paths, packet, decisions = packet_files
    if mutation == "wrong_hash":
        decisions["packet_sha256"] = "wrong"
    elif mutation == "wrong_purpose":
        decisions["purpose"] = "approve_evidence"
    elif mutation == "missing_reviewer":
        decisions["reviewer"] = " "
    elif mutation == "duplicate_id":
        decisions["decisions"][1]["id"] = "r0"
    elif mutation == "empty_revision":
        decisions["decisions"][0].update(status="needs_changes", notes=" ")
    elif mutation == "invalid_status":
        decisions["decisions"][0]["status"] = "pass"
    elif mutation == "missing_timestamp":
        decisions["decisions"][0]["status"] = "approved"
    elif mutation == "crop_changed":
        Path(packet["items"][0]["source"]["asset_ref"]).write_bytes(b"changed")
    else:
        packet["items"][0]["checks"][0]["expected"] = "fake"
        MODULE.write_json(paths[0], packet)
    MODULE.write_json(paths[1], decisions)
    with pytest.raises(ValueError):
        MODULE.import_decisions(*paths)
    assert not paths[2].exists()


def test_draft_validation_rejects_missing_points():
    drafts = MODULE.read_json(ROOT / "config/visual-reference-drafts.json")
    cohort = MODULE.read_json(ROOT / "config/visual-cohort.json")
    drafts["items"]["ds-eq8"]["checks"] = []
    with pytest.raises(ValueError):
        MODULE.validate_drafts(drafts, {"items": cohort["regions"]})


def test_no_reference_data_in_worker_contract():
    contract_root = ROOT / "src/research_paper_agent/agents/visual_worker"
    for path in contract_root.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert "visual-reference-drafts" not in text
            assert "reference_packet" not in text
