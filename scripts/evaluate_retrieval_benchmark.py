"""Run reproducible BM25/semantic/RRF retrieval comparisons on a labelled query set."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from research_paper_agent.evaluation.retrieval_eval import evaluate_retriever
from research_paper_agent.indexing.fts5 import FTS5Index
from research_paper_agent.retrieval.hybrid import HybridRetriever
from research_paper_agent.retrieval.reranker import reranker_from_environment
from research_paper_agent.retrieval.semantic import semantic_from_environment


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def timed_search(search, query: str, limit: int):
    start = time.perf_counter()
    result = search(query, limit=limit, candidate_limit=max(30, limit))
    elapsed_ms = (time.perf_counter() - start) * 1000
    return result, elapsed_ms


def fts_safe_query(query: str) -> str:
    """Quote lexical terms so punctuation cannot become FTS5 operators."""
    terms = re.findall(r"[\w]+(?:[-'][\w]+)*", query, flags=re.UNICODE)
    return " ".join(f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms) or '""'


def run(path: Path, output: Path, limit: int) -> dict:
    spec = load_json(path)
    database = (ROOT / spec["database"]).resolve()
    if not database.is_file():
        raise FileNotFoundError(database)
    queries = spec["queries"]
    index = FTS5Index(database)
    labelled = [{"query": item["query"], "relevant_ids": item["relevant_ids"]} for item in queries]

    def evaluate_pipeline(name: str, retriever: HybridRetriever) -> dict:
        timings: list[float] = []

        def search(query: str, *, limit: int = limit, candidate_limit: int = 30, record_timing: bool = True):
            result, elapsed = timed_search(
                lambda q, **kwargs: retriever.search(
                    q, lexical_query=fts_safe_query(next(
                        item.get("retrieval_query", item["query"])
                        for item in queries if item["query"] == q
                    )), **kwargs), query, limit
            )
            if record_timing:
                timings.append(elapsed)
            return result

        report = evaluate_retriever(search, labelled, ks=(1, 5, 10))
        category_rows = []
        for category in sorted({item["category"] for item in queries}):
            subset = [item for item in queries if item["category"] == category]
            category_report = evaluate_retriever(
                lambda query, *, limit=limit, candidate_limit=30: search(
                    query, limit=limit, candidate_limit=candidate_limit, record_timing=False
                ),
                [{"query": item["query"], "relevant_ids": item["relevant_ids"]} for item in subset],
                ks=(5,),
            )
            category_rows.append({"category": category, "query_count": len(subset), **category_report["metrics"]})
        return {
            "status": "completed",
            "metrics": report["metrics"],
            "category_metrics": category_rows,
            "latency_ms": {
                "mean": sum(timings) / len(timings) if timings else None,
                "p95": sorted(timings)[max(0, int(len(timings) * 0.95) - 1)] if timings else None,
            },
            "rows": report["rows"],
        }

    semantic = semantic_from_environment(database)
    reranker = reranker_from_environment()
    pipelines: dict[str, dict] = {"bm25": evaluate_pipeline("bm25", HybridRetriever(index))}
    semantic_configured = semantic is not None
    reranker_configured = bool(getattr(reranker, "enabled", False))
    if semantic_configured:
        try:
            hybrid = HybridRetriever(index, semantic=semantic)
            pipelines["bm25_semantic_rrf"] = evaluate_pipeline("bm25_semantic_rrf", hybrid)
            if reranker_configured:
                pipelines["bm25_semantic_rrf_reranker"] = evaluate_pipeline(
                    "bm25_semantic_rrf_reranker", HybridRetriever(index, semantic=semantic, reranker=reranker)
                )
        except Exception as error:
            pipelines["bm25_semantic_rrf"] = {"status": "blocked", "error": str(error)}
            if reranker_configured:
                pipelines["bm25_semantic_rrf_reranker"] = {"status": "blocked", "error": str(error)}
    else:
        pipelines["bm25_semantic_rrf"] = {
            "status": "blocked",
            "reason": "RPA_ENABLE_SEMANTIC_INDEX, RPA_EMBEDDING_BASE_URL and a built Zvec index are required",
        }
        pipelines["bm25_semantic_rrf_reranker"] = {
            "status": "blocked",
            "reason": "semantic RRF pipeline is blocked; configure embedding service and build Zvec indexes first",
        }
    if semantic_configured and not reranker_configured:
        pipelines["bm25_semantic_rrf_reranker"] = {
            "status": "blocked",
            "reason": "RPA_RERANKER_BASE_URL is not configured",
        }
    comparisons = {}
    baseline_metrics = pipelines["bm25"]["metrics"]
    for name, pipeline in pipelines.items():
        if name == "bm25" or pipeline.get("status") != "completed":
            continue
        comparisons[f"{name}_vs_bm25"] = {
            metric: pipeline["metrics"][metric] - baseline_metrics[metric]
            for metric in baseline_metrics
        }
    result = {
        "benchmark": spec["version"],
        "database": str(database),
        "query_count": len(queries),
        "limit": limit,
        "baseline": "bm25",
        "metrics": pipelines["bm25"]["metrics"],
        "category_metrics": pipelines["bm25"]["category_metrics"],
        "latency_ms": pipelines["bm25"]["latency_ms"],
        "semantic_status": "configured" if semantic_configured else "blocked_no_embedding_endpoint",
        "reranker_status": "configured" if reranker_configured else "disabled_no_reranker_endpoint",
        "semantic_note": "Only completed pipelines on the same corpus/query set are comparable; blocked pipelines must not be reported as uplift.",
        "pipelines": pipelines,
        "absolute_metric_delta": comparisons,
        "rows": pipelines["bm25"]["rows"],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", type=Path, default=ROOT / "config/retrieval-benchmark-v1.json")
    parser.add_argument("--output", type=Path, default=ROOT / "runs/retrieval-benchmark-v1/bm25.json")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    print(json.dumps(run(args.queries, args.output, args.limit), ensure_ascii=False, indent=2))
