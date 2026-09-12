"""Convert user-approved retrieval decisions into benchmark configuration."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--database", default="runs/retrieval-cohort-10papers-v1/index/literature.db")
    args = parser.parse_args()
    source = json.loads(args.source.read_text(encoding="utf-8"))
    decisions = source["decisions"]
    if any(item.get("status") != "approved" for item in decisions):
        raise ValueError("source contains non-approved decisions")
    retrieval_queries = {
        "draft-01": "APRES problem scientific paper writing peer review inconsistent feedback",
        "draft-02": "APRES large language model revise paper preserve core scientific content",
        "draft-03": "AutoSurvey goal automatically generate scientific literature surveys retrieval outline drafting refinement",
        "draft-04": "AutoSurvey organize survey structure topic clustering outline subsection drafting",
        "draft-05": "AutoSynthesis end-to-end multi-agent automated meta-analysis evidence synthesis",
        "draft-06": "AutoSynthesis evidence synthesis automate search screening eligibility extraction effect sizes meta-analysis",
        "draft-07": "Beaver agent harness scientific literature curation multimodal evidence provenance",
        "draft-08": "Beaver scientific literature curation task multimodal evidence cross-source reasoning structured normalization traceability",
        "draft-09": "DeepSurvey improve analysis depth citation reliability retrieval outline planning synthesis refinement memory",
        "draft-10": "DeepSurvey workflow literature retrieval outline planning content synthesis post-processing",
        "draft-11": "PaperQA2 scientific knowledge synthesis capabilities factual accuracy citations contradiction detection",
        "draft-12": "PaperQA2 general question answering benchmarks unsuitable scientific research evaluation expert real literature multi-step evidence",
        "draft-13": "ReproAgent implementation contract transform research paper into executable code planning generation audit run verification repair",
        "draft-14": "ReproAgent challenges reproduction fidelity missing obligations unsupported implementation choices interface failures",
        "draft-15": "ScientistOne Chain-of-Evidence autonomous research claims traceable evidence integrity audit",
        "draft-16": "ScientistOne end-to-end autonomous research outputs solutions algorithm innovations experiments manuscripts",
        "draft-17": "Story2Proposal research story structured scientific manuscript contract governed multi-agent",
        "draft-18": "Story2Proposal high-level research concept manuscript contributions claims experiments structure visual artifacts",
        "draft-19": "STRUCTSURVEY structured agentic retrieval survey generation entities relations taxonomies domain graph",
        "draft-20": "STRUCTSURVEY organize retrieved papers coherent conceptual structure evolving domain graph methods tasks research directions",
    }
    queries = [
        {
            "id": item["id"].replace("draft-", "q"),
            "query": item["query"],
            "category": "paper_method",
            "paper": item["paper"],
            "retrieval_query": retrieval_queries[item["id"]],
            "relevant_ids": item["relevant_ids"],
        }
        for item in decisions
    ]
    result = {
        "version": "retrieval-benchmark-cohort-10papers-v1",
        "database": args.database,
        "description": "User-approved retrieval benchmark over the 10-paper cohort.",
        "annotation_source": str(args.source),
        "paper_count": len({item["paper"] for item in decisions}),
        "query_count": len(queries),
        "queries": queries,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"queries": len(queries), "papers": result["paper_count"], "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
