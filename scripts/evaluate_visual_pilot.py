"""Offline spot checks and retrieval checks. Does not approve model evidence."""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from research_paper_agent.indexing.fts5 import FTS5Index  # noqa: E402
from research_paper_agent.parsing.visual import save_json  # noqa: E402
from research_paper_agent.parsing.visual_schema import validate_visual  # noqa: E402
from research_paper_agent.retrieval.integration import KnowledgeIntegrator  # noqa: E402


def normalized_latex(text):
    # Only presentation differences; not a general mathematical equivalence test.
    text = re.sub(r"\s+", "", text.replace(r"\dfrac", r"\frac").replace(r"\left", "").replace(r"\right", ""))
    return re.sub(r"([_^])\{([A-Za-z0-9])\}", r"\1\2", text)


def evaluate(run: Path, checks_path: Path) -> dict:
    config = json.loads(checks_path.read_text(encoding="utf-8"))
    results = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (run / "results").glob("*.json")}
    if not results:
        raise ValueError("no visual results found")
    checks = []
    for rid, result in results.items():
        src = result["source"]
        if src["pdf_sha256"] != config["source_hashes"].get(src["paper_name"]):
            raise ValueError(f"reference PDF hash mismatch: {rid}")
    for group in ("table_cells", "merged_headers"):
        for expected in config[group]:
            result = results.get(expected["region"], {})
            cells = (result.get("extraction") or {}).get("table", {}).get("cells", [])
            cell = next((c for c in cells if c["row"] == expected["row"] and c["column"] == expected["column"]), {})
            passed = result.get("status") == "extracted" and all(cell.get(k) == v for k, v in expected.items() if k != "region")
            checks.append({"group": group, "expected": expected, "actual": cell, "passed": passed})
    for expected in config["formula_latex"]:
        result = results.get(expected["region"], {})
        actual = (result.get("extraction") or {}).get("formula", {}).get("latex", "")
        checks.append({"group": "formula_latex", "expected": expected, "actual": actual,
                       "passed": result.get("status") == "extracted" and normalized_latex(actual) == normalized_latex(expected["latex"])})
    for expected in config["figure_edges"]:
        result = results.get(expected["region"], {})
        figure = (result.get("extraction") or {}).get("figure", {})
        labels = {n["id"]: n["label"] for n in figure.get("nodes", [])}
        pairs = [(labels.get(e["source"]), labels.get(e["target"])) for e in figure.get("edges", [])]
        checks.append({"group": "figure_edges", "expected": expected,
                       "passed": result.get("status") == "extracted" and (expected["source"], expected["target"]) in pairs})
    index = FTS5Index(run / "index/literature.db")
    retrieval = []
    for query, kind, target in [("Recall", "table", "ds-table2"), ("Cohen", "formula", "ds-eq1"),
                                 ("Subgraph", "figure", "ss-figure1")]:
        hits = index.search(query, limit=50, content_type=kind)
        matched = [h for h in hits if h.get("element_id") == f"visual-{target}"]
        retrieval.append({"query": query, "target": target, "found": bool(matched),
                          "asset_exists": bool(matched) and Path(matched[0]["asset_ref"]).is_file(),
                          "blocked_from_unreviewed_synthesis": bool(matched) and not KnowledgeIntegrator._valid_evidence(matched[0])})
    report = {"scope": config["description"], "reviewed_count": 0,
              "checks_passed": sum(c["passed"] for c in checks), "checks_total": len(checks),
              "checks": checks, "retrieval": retrieval,
              "current_schema_issues": {rid: validate_visual(r.get("extraction"), r["content_type"]) for rid, r in results.items()}}
    save_json(run / "evaluation.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--checks", type=Path, default=ROOT / "config/visual-pilot-checks.json")
    args = parser.parse_args()
    report = evaluate(args.run.resolve(), args.checks)
    print(json.dumps(report, ensure_ascii=True, indent=2))
