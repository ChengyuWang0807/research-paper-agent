"""Build an isolated full-text and optional semantic corpus for the 10-paper cohort."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from research_paper_agent.literature_processor import LiteratureProcessor


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("runs/retrieval-cohort-10papers-v1"))
    parser.add_argument("--zvec-root", type=Path, default=Path("data/literature/zvec-cohort-10papers-v1"))
    args = parser.parse_args()
    root = Path("paper")
    names = ["DeepSurvey", "STRUCTSURVEY", "PaperQA2", "AutoSurvey", "AutoSynthesis", "Beaver", "ScientistOne", "ReproAgent", "APRES", "Story2Proposal"]
    pdfs = {path.parent.name: path for path in root.rglob("paper.pdf")}
    missing = [name for name in names if name not in pdfs]
    if missing:
        raise FileNotFoundError(f"Missing cohort PDFs: {missing}")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("RPA_ZVEC_ROOT", str(args.zvec_root.resolve()))
    processor = LiteratureProcessor(output / "index")
    rows = []
    for name in names:
        paper_output = output / "papers" / name
        result = processor.process(pdfs[name], paper_output)
        report = result["parse_report.json"]
        rows.append({"name": name, "pdf": str(pdfs[name].resolve()), "paper_id": report["paper_id"], "chunk_count": report["chunk_count"], "semantic_index": report["semantic_index"]})
    summary = {"status": "completed", "paper_count": len(rows), "chunk_count": sum(row["chunk_count"] for row in rows), "papers": rows, "query_labels": "not_created"}
    (output / "cohort_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
