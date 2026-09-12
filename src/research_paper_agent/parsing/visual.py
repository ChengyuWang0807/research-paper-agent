"""Opt-in PDF region transcription. All model outputs require human review."""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..core.dsh_runner import DeepSeekHarnessRunner, DshSettings
from ..core.models import AgentContract, RunStatus
from .models import DocumentElement
from .visual_report import write_report
from .visual_schema import SCHEMA_VERSION, output_spec, searchable_transcription, validate_visual


def save_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def prepare_regions(manifest: Path, root: Path, output: Path, dpi: int = 180) -> list[dict]:
    import fitz

    if not 72 <= dpi <= 300:
        raise ValueError("dpi must be between 72 and 300")
    config = json.loads(manifest.read_text(encoding="utf-8"))
    regions = config.get("regions")
    if not isinstance(regions, list) or not regions or len(regions) > 100:
        raise ValueError("manifest needs 1..100 regions")
    prepared, ids = [], set()
    # Validate every selection before writing artifacts or making model calls.
    for region in regions:
        rid = region.get("id", "")
        if not isinstance(rid, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", rid) or rid in ids:
            raise ValueError("region ids must be unique safe filenames")
        ids.add(rid)
        kind = region.get("content_type")
        if kind not in {"table", "figure", "formula", "ocr"}:
            raise ValueError(f"unsupported region type: {kind}")
        path = (root / region["pdf"]).resolve()
        if not path.is_file() or path.suffix.lower() != ".pdf":
            raise ValueError(f"missing PDF: {path}")
        page_number = region.get("page")
        with fitz.open(path) as pdf:
            if type(page_number) is not int or not 1 <= page_number <= len(pdf):
                raise ValueError(f"invalid 1-based PDF page: {page_number}")
            page = pdf[page_number - 1]
            bbox = region.get("bbox", list(page.rect))
            if (not isinstance(bbox, list) or len(bbox) != 4 or
                    any(type(v) not in (int, float) or not math.isfinite(v) for v in bbox)):
                raise ValueError("bbox must be four finite PDF-point coordinates")
            clip = fitz.Rect(bbox)
            if clip.is_empty or not page.rect.contains(clip):
                raise ValueError(f"bbox outside page or empty: {rid}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        prepared.append({"id": rid, "content_type": kind, "source": {
            "pdf": str(path), "paper_name": path.parent.name, "pdf_sha256": digest,
            "paper_id": digest[:16], "page": page_number, "bbox": bbox,
            "coordinate_system": "PyMuPDF page coordinates, points, top-left origin",
            "dpi": dpi, "selection_method": "manual_manifest",
            "asset_ref": str((output / "assets" / f"{rid}.png").resolve()),
            "page_asset_ref": str((output / "assets" / f"{rid}-page.png").resolve()),
        }})
    snapshot = output / "regions.json"
    if (output / "summary.json").exists():
        raise ValueError("completed output exists; choose a new output directory")
    if snapshot.exists() and json.loads(snapshot.read_text(encoding="utf-8")) != prepared:
        raise ValueError("prepared inputs changed; choose a new output directory")
    (output / "assets").mkdir(parents=True, exist_ok=True)
    for item in prepared:
        src = item["source"]
        with fitz.open(src["pdf"]) as pdf:
            page = pdf[src["page"] - 1]
            page.get_pixmap(dpi=dpi, clip=fitz.Rect(src["bbox"]), alpha=False).save(src["asset_ref"])
            page.get_pixmap(dpi=100, alpha=False).save(src["page_asset_ref"])
    save_json(snapshot, prepared)
    write_report(output, prepared)
    return prepared


def audit_image_trace(trace: dict, workspace: Path) -> list[str]:
    """Reject missing image evidence and unexpected tool use; not an OS sandbox."""
    expected = hashlib.sha256((workspace / "input/region.png").read_bytes()).hexdigest()
    calls: dict[str, dict] = {}
    errors: list[str] = []
    image_seen = False
    for event in trace.get("events", []):
        data = event.get("data", {})
        if event.get("type") == "tool/call":
            calls[data.get("callId")] = data
            name = data.get("name")
            try:
                args = data.get("arguments", {})
                args = json.loads(args) if isinstance(args, str) else args
                target = (workspace / args.get("file_path", "")).resolve()
                allowed = {"read_image": workspace / "input/region.png",
                           "write": workspace / "output/extraction.json",
                           "read": workspace / "output/extraction.json"}
                if name not in allowed or target != allowed[name].resolve():
                    errors.append(f"unexpected tool/path: {name}")
            except (ValueError, TypeError):
                errors.append("invalid tool arguments")
        if event.get("type") == "tool/result":
            for block in data.get("message", {}).get("content", []):
                call = calls.get(block.get("toolCallId"), {})
                if call.get("name") == "read_image" and not block.get("isError", False):
                    image_seen |= any(
                        part.get("type") == "image" and
                        part.get("attachment", {}).get("attachmentId") == f"sha256:{expected}"
                        for part in block.get("content", [])
                    )
    if not image_seen:
        errors.append("no successful read_image attachment matching the input hash")
    return errors


def transcribe_region(item: dict, output: Path, settings: DshSettings, attempts: int = 2) -> dict:
    start = time.monotonic()
    traces = []
    result = dict(item, status="failed", review_status="pending", extraction=None)
    prompt = (Path(__file__).resolve().parents[1] / "agents/visual_worker/system_prompt.md").read_text(encoding="utf-8")
    contract = AgentContract("visual_worker", ["transcribe one image"], ["input/region.png"],
                             ["extraction.json"], ["read_image", "write"], ["extraction.json"], "always")
    # Private DSH home and fresh Session per attempt; no cross-paper conversation reuse.
    runner = DeepSeekHarnessRunner(replace(settings, dsh_home=None))
    errors: list[str] = []
    for attempt in range(1, attempts + 1):
        workspace = output / "workers" / item["id"] / f"attempt-{attempt}"
        workspace.mkdir(parents=True, exist_ok=False)
        for folder in ("input", "output", "logs"):
            (workspace / folder).mkdir()
        shutil.copyfile(item["source"]["asset_ref"], workspace / "input/region.png")
        payload = {"schema_version": SCHEMA_VERSION, "output_shape": output_spec(item["content_type"]),
                   "previous_validation_errors": errors}
        save_json(workspace / "input/request.json", payload)
        try:
            run = runner.run(contract, prompt, workspace, payload, f"{item['id']}-{attempt}",
                             image_inputs=("input/region.png",))
            trace_path = workspace / "logs/dsh_result.json"
            traces.append(str(trace_path.resolve()))
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
            value = run.outputs.get("extraction.json")
            errors = validate_visual(value, item["content_type"]) + audit_image_trace(trace, workspace)
            if run.status != RunStatus.SUCCEEDED:
                errors += [str(issue) for issue in run.issues]
            result.update(extraction=value, session_id=trace.get("session_id"))
        except Exception as exc:
            errors = [f"{type(exc).__name__}: {exc}"]
        save_json(workspace / "validation.json", {"errors": errors})
        if not errors:
            result["status"] = "extracted"
            break
    result.update(validation_errors=errors, traces=traces, attempts=attempt,
                  elapsed_seconds=round(time.monotonic() - start, 2),
                  schema_version=SCHEMA_VERSION,
                  model={"provider": settings.provider, "model": settings.model})
    save_json(output / "results" / f"{item['id']}.json", result)
    return result


def as_element(result: dict) -> DocumentElement:
    if result["status"] != "extracted":
        raise ValueError("cannot index a failed visual extraction")
    src = result["source"]
    value = result["extraction"]
    return DocumentElement(
        content_type="text" if result["content_type"] == "ocr" else result["content_type"],
        content=searchable_transcription(value), page=src["page"],
        element_id=f"visual-{result['id']}", asset_ref=src["asset_ref"], bbox=src["bbox"],
        source_text=value["transcription"], metadata={
            "extraction_method": "dsh_vlm", "source_kind": "model_transcription",
            "review_status": "pending", "schema_version": SCHEMA_VERSION,
            "source_pdf_sha256": src["pdf_sha256"], "model": result["model"],
            "coordinate_system": src["coordinate_system"], "selection_method": src["selection_method"],
            "uncertainties": value["uncertainties"], "interpretation": value["interpretation"],
            "structured": value.get(result["content_type"], {}), "traces": result["traces"],
        },
    )


def run_visual_batch(manifest: Path, root: Path, output: Path, settings: DshSettings,
                     *, workers: int = 2, attempts: int = 2, render_only: bool = False) -> dict:
    from ..literature_processor import LiteratureProcessor

    if not 1 <= workers <= 4 or not 1 <= attempts <= 2:
        raise ValueError("workers must be 1..4; attempts must be 1..2")
    output = output.resolve()
    items = prepare_regions(manifest.resolve(), root.resolve(), output)
    if render_only:
        return {"status": "prepared", "regions": len(items), "report": str(output / "report.html")}
    if settings.provider == "deepseek-official":
        raise ValueError("use an image-capable provider, not the text-only deepseek-official adapter")
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda item: transcribe_region(item, output, settings, attempts), items))
    processor = LiteratureProcessor(output / "index")
    for pdf_path in dict.fromkeys(r["source"]["pdf"] for r in results):
        selected = [r for r in results if r["source"]["pdf"] == pdf_path]
        elements = [as_element(r) for r in selected if r["status"] == "extracted"]
        processor.process(pdf_path, output / "papers" / selected[0]["source"]["paper_id"],
                          visual_elements=elements)
    report = write_report(output, results)
    summary = {"status": "awaiting_review" if all(r["status"] == "extracted" for r in results) else "partial_failure",
               "region_count": len(results), "extracted_count": sum(r["status"] == "extracted" for r in results),
               "reviewed_count": 0, "elapsed_seconds": round(time.monotonic() - start, 2),
               "workers": workers, "report": str(report), "index": str(output / "index/literature.db"),
               "results": [{k: r[k] for k in ("id", "status", "content_type", "attempts", "elapsed_seconds")}
                           for r in results]}
    save_json(output / "summary.json", summary)
    return summary
