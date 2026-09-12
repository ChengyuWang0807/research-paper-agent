import hashlib
import json
from pathlib import Path

import fitz
import pytest

from research_paper_agent.cli import main
from research_paper_agent.core.dsh_runner import DeepSeekHarnessRunner, DshSettings
from research_paper_agent.core.models import AgentContract, AgentResult, RunStatus
from research_paper_agent.indexing.fts5 import FTS5Index
from research_paper_agent.parsing.visual import (
    audit_image_trace, prepare_regions, run_visual_batch, save_json,
)
from research_paper_agent.parsing.visual_schema import validate_visual
from research_paper_agent.retrieval.integration import KnowledgeIntegrator


def extraction(kind="table"):
    result = {"content_type": kind, "transcription": "Xylophone accuracy 17.3",
              "interpretation": "Unverified explanation", "uncertainties": []}
    if kind == "table":
        result["table"] = {"rows": 1, "columns": 2, "cells": [
            {"row": 0, "column": 0, "rowspan": 1, "colspan": 1, "text": "Xylophone", "header": True},
            {"row": 0, "column": 1, "rowspan": 1, "colspan": 1, "text": "17.3", "header": False},
        ], "caption": "Table", "footnotes": []}
    elif kind == "formula":
        result["formula"] = {"latex": r"x=\frac{a}{b}", "number": "1", "variables": []}
    elif kind == "figure":
        result["figure"] = {"nodes": [{"id": "a", "label": "A"}], "edges": [],
                            "observations": [], "caption": "Figure"}
    return result


def make_input(root):
    with fitz.open() as pdf:
        page = pdf.new_page(width=400, height=400)
        page.insert_text((30, 50), "Ordinary searchable source text.")
        pdf.save(root / "paper.pdf")
    config = {"regions": [{"id": "table-a", "pdf": "paper.pdf", "page": 1,
                           "content_type": "table", "bbox": [20, 20, 380, 100]}]}
    save_json(root / "manifest.json", config)
    return root / "manifest.json", config


def image_trace(workspace):
    digest = hashlib.sha256((workspace / "input/region.png").read_bytes()).hexdigest()
    return {"session_id": "test", "finish_reason": "completed", "events": [
        {"type": "tool/call", "data": {"callId": "c1", "name": "read_image",
         "arguments": json.dumps({"file_path": "input/region.png"})}},
        {"type": "tool/result", "data": {"message": {"content": [{"type": "tool-result",
         "toolCallId": "c1", "isError": False, "content": [{"type": "image",
         "attachment": {"attachmentId": f"sha256:{digest}"}}]}]}}},
    ]}


@pytest.mark.parametrize("kind", ["table", "figure", "formula", "ocr"])
def test_visual_schema_valid(kind):
    assert validate_visual(extraction(kind), kind) == []


@pytest.mark.parametrize("mutation", ["overlap", "missing", "out_of_bounds", "wrong_type"])
def test_bad_table_shapes(mutation):
    value = extraction()
    if mutation == "overlap":
        value["table"]["cells"][0]["colspan"] = 2
    elif mutation == "missing":
        value["table"]["cells"].pop()
    elif mutation == "out_of_bounds":
        value["table"]["cells"][0]["row"] = 9
    else:
        value["table"]["rows"] = True
    assert validate_visual(value, "table")


def test_bad_formula_and_graph():
    value = extraction("formula")
    value["formula"]["latex"] = "x={"
    assert validate_visual(value, "formula")
    value = extraction("figure")
    value["figure"]["edges"] = [{"source": "a", "target": "missing", "label": ""}]
    assert validate_visual(value, "figure")
    assert validate_visual([], "table")


def test_formula_escape_and_invented_definitions_rejected():
    value = extraction("formula")
    value["formula"]["latex"] = "x=\text{bad}"
    assert any("control characters" in e for e in validate_visual(value, "formula"))
    value = extraction("formula")
    value["formula"]["variables"] = [{"symbol": "x", "definition": "invented", "source_quote": "not in source"}]
    assert any("source quote" in e for e in validate_visual(value, "formula"))


@pytest.mark.parametrize("bbox", [[0, 0, 500, 300], [0, 0, 0, 10], [0, 0, float("nan"), 10]])
def test_crop_bounds_checked_before_writes(tmp_path, bbox):
    manifest, config = make_input(tmp_path)
    config["regions"][0]["bbox"] = bbox
    save_json(manifest, config)
    with pytest.raises(ValueError):
        prepare_regions(manifest, tmp_path, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_prepare_renders_provenance_and_refuses_changed_inputs(tmp_path):
    manifest, config = make_input(tmp_path)
    out = tmp_path / "out"
    result = prepare_regions(manifest, tmp_path, out)
    assert Path(result[0]["source"]["asset_ref"]).is_file()
    assert result[0]["source"]["pdf_sha256"] == hashlib.sha256((tmp_path / "paper.pdf").read_bytes()).hexdigest()
    config["regions"][0]["page"] = 2
    save_json(manifest, config)
    with pytest.raises(ValueError):
        prepare_regions(manifest, tmp_path, out)


def test_completed_without_actual_image_is_rejected(tmp_path):
    (tmp_path / "input").mkdir()
    (tmp_path / "input/region.png").write_bytes(b"test-image")
    assert audit_image_trace({"finish_reason": "completed", "events": []}, tmp_path)
    trace = image_trace(tmp_path)
    assert audit_image_trace(trace, tmp_path) == []
    trace["events"].append({"type": "tool/call", "data": {"name": "pwsh", "arguments": "{}"}})
    assert audit_image_trace(trace, tmp_path)


def test_image_prompt_is_narrow_and_default_unchanged():
    contract = AgentContract("visual", [], [], [], [], ["extraction.json"], "always")
    normal = DeepSeekHarnessRunner._build_prompt(contract, "role", {})
    visual = DeepSeekHarnessRunner._build_prompt(contract, "role", {}, image_inputs=("input/region.png",))
    assert "authorized images" not in normal
    assert "input/region.png" in visual


@pytest.mark.parametrize("image_ok", [True, False])
def test_batch_retains_artifacts_and_pending_review_gate(tmp_path, monkeypatch, image_ok):
    manifest, _ = make_input(tmp_path)

    class FakeRunner:
        def __init__(self, settings):
            assert settings.dsh_home is None

        def run(self, contract, prompt, workspace, payload, run_id, *, image_inputs):
            assert image_inputs == ("input/region.png",)
            value = extraction()
            value["interpretation"] = "<script>alert('unsafe')</script>"
            save_json(workspace / "output/extraction.json", value)
            trace = image_trace(workspace) if image_ok else {"events": []}
            save_json(workspace / "logs/dsh_result.json", trace)
            return AgentResult("visual_worker", run_id, RunStatus.SUCCEEDED, {"extraction.json": value})

    monkeypatch.setattr("research_paper_agent.parsing.visual.DeepSeekHarnessRunner", FakeRunner)
    out = tmp_path / "out"
    summary = run_visual_batch(manifest, tmp_path, out, DshSettings(provider="test"), workers=1)
    assert summary["extracted_count"] == int(image_ok)
    assert summary["reviewed_count"] == 0
    assert "<script>" not in (out / "report.html").read_text(encoding="utf-8")
    index = FTS5Index(out / "index/literature.db")
    hits = index.search("Xylophone")
    if image_ok:
        assert len(hits) == 1
        assert Path(hits[0]["asset_ref"]).is_file()
        assert hits[0]["metadata"]["bbox"] == [20, 20, 380, 100]
        assert hits[0]["metadata"]["review_status"] == "pending"
        assert not KnowledgeIntegrator._valid_evidence(hits[0])
        card = json.loads(next((out / "papers").glob("*/evidence_cards.json")).read_text(encoding="utf-8"))
        assert any(c.get("extraction_method") == "dsh_vlm" and c.get("asset_ref") for c in card)
    else:
        assert not hits
        assert summary["results"][0]["attempts"] == 2
    with pytest.raises(ValueError, match="completed output"):
        run_visual_batch(manifest, tmp_path, out, DshSettings(provider="test"))


def test_visual_cli_never_silently_uses_mock(tmp_path):
    with pytest.raises(SystemExit, match="requires --runner dsh"):
        main(["visual-process", "--manifest", "missing.json", "--output", str(tmp_path / "out")])
