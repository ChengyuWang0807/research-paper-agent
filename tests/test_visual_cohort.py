import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "prepare_visual_cohort", ROOT / "scripts/prepare_visual_cohort.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


@pytest.fixture
def cohort(tmp_path):
    config = json.loads((ROOT / "config/visual-cohort.json").read_text(encoding="utf-8"))
    for name in config["papers"]:
        path = tmp_path / "paper" / "category" / name / "paper.pdf"
        path.parent.mkdir(parents=True)
        path.write_bytes(name.encode())
    return tmp_path, config


def test_cohort_split_and_pilot_preservation(cohort):
    root, config = cohort
    splits = MODULE.resolve_cohort(root, config)
    assert {k: len(v) for k, v in splits.items()} == {
        "development": 16, "holdout_candidate": 24,
    }
    dev = {r["paper"] for r in splits["development"]}
    holdout = {r["paper"] for r in splits["holdout_candidate"]}
    assert len(dev) == 4 and len(holdout) == 6
    assert not dev & holdout
    assert Counter(r["content_type"] for r in config["regions"]) == {
        "table": 14, "figure": 18, "formula": 8,
    }
    pilot = json.loads((ROOT / "config/visual-pilot.json").read_text(encoding="utf-8"))
    actual = {r["id"]: r for r in config["regions"]}
    for original in pilot["regions"]:
        region = actual[original["id"]]
        assert config["papers"][region["paper"]] == "development"
        assert region["paper"] == Path(original["pdf"]).parent.name
        for key in ("page", "bbox", "content_type"):
            assert region[key] == original[key]


@pytest.mark.parametrize("problem", ["duplicate_id", "unknown_paper", "duplicate_pdf", "missing_pdf", "split_size"])
def test_reject_invalid_cohort(cohort, problem):
    root, config = cohort
    names = list(config["papers"])
    if problem == "duplicate_id":
        config["regions"][1]["id"] = config["regions"][0]["id"]
    elif problem == "unknown_paper":
        config["regions"][0]["paper"] = "unknown"
    elif problem == "duplicate_pdf":
        (root / "paper/category" / names[1] / "paper.pdf").write_bytes(names[0].encode())
    elif problem == "missing_pdf":
        (root / "paper/category" / names[0] / "paper.pdf").unlink()
    else:
        candidate = next(p for p, split in config["papers"].items() if split == "holdout_candidate")
        config["regions"][0]["paper"] = candidate
    with pytest.raises(ValueError):
        MODULE.resolve_cohort(root, config)


def test_existing_output_is_preserved(cohort):
    root, config = cohort
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    output = root / "existing"
    output.mkdir()
    marker = output / "original.txt"
    marker.write_text("preserve", encoding="utf-8")
    with pytest.raises(ValueError, match="output exists"):
        MODULE.prepare_cohort(root, manifest, output)
    assert marker.read_text(encoding="utf-8") == "preserve"
