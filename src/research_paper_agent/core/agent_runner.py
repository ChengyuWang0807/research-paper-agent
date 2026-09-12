from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Protocol

from .models import AgentContract, AgentResult, RunStatus


class AgentRunner(Protocol):
    def run(self, contract: AgentContract, system_prompt: str, workspace: Path, payload: dict[str, Any], run_id: str) -> AgentResult: ...


class MockAgentRunner:
    """Deterministic harness used to validate orchestration before model integration."""

    def run(self, contract: AgentContract, system_prompt: str, workspace: Path, payload: dict[str, Any], run_id: str) -> AgentResult:
        del system_prompt
        outputs = self._build_outputs(contract.agent_id, payload, workspace)
        for filename in contract.required_outputs:
            value = outputs.get(filename)
            if value is None:
                return AgentResult(contract.agent_id, run_id, RunStatus.FAILED, issues=[{"type": "missing_output", "filename": filename}])
            (workspace / "output" / filename).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        return AgentResult(contract.agent_id, run_id, RunStatus.SUCCEEDED, outputs)

    def _build_outputs(self, agent_id: str, payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
        if agent_id == "research_starter":
            return {"task_brief.json": {"topic": payload["topic"], "research_questions": [f"{payload['topic']} 的核心方法、证据和局限是什么？"], "scope": {"paper_count": len(payload.get("paper_paths", []))}, "status": "awaiting_human_confirmation"}}
        if agent_id == "paper_worker":
            paper_path = payload["paper_path"]
            if Path(paper_path).is_file() and Path(paper_path).suffix.lower() == ".pdf":
                from ..literature_processor import LiteratureProcessor

                processor = LiteratureProcessor(Path(payload.get("project_root", workspace)) / "data" / "literature")
                return processor.process(paper_path, workspace / "output")
            paper_id = hashlib.sha256(paper_path.encode("utf-8")).hexdigest()[:12]
            return {"paper_card.json": {"paper_id": paper_id, "source_path": paper_path, "title": Path(paper_path).stem, "processing_status": "mock_parsed"}, "evidence_cards.json": [], "parse_report.json": {"paper_id": paper_id, "quality": 1.0, "note": "Mock Harness does not parse PDF contents."}}
        if agent_id == "literature_supervisor":
            workers = payload.get("worker_results", [])
            return {"literature_package.json": {
                "paper_count": len(workers),
                "papers": [item["paper_card.json"] for item in workers],
                "evidence_card_count": sum(len(item["evidence_cards.json"]) for item in workers),
                "indexes": {"fts5": str((Path(payload.get("project_root", workspace)) / "data" / "literature" / "literature.db").resolve())},
                "coverage": {"workers_succeeded": len(workers), "workers_failed": 0},
            }}
        if agent_id == "knowledge_synthesizer":
            from ..retrieval.integration import KnowledgeIntegrator

            index_path = Path(payload.get("project_root", workspace)) / "data" / "literature" / "literature.db"
            previous = payload.get("previous_output") or {}
            outputs = previous.get("outputs", previous) if isinstance(previous, dict) else {}
            literature = outputs.get("literature_package.json", {}) if isinstance(outputs, dict) else {}
            research_questions = []
            prior = payload.get("prior_task_brief") or {}
            if isinstance(prior, dict):
                research_questions = prior.get("research_questions", [])
            if not research_questions and payload.get("topic"):
                research_questions = [f"{payload['topic']} 的核心方法、证据和局限是什么？"]
            package = payload.get("retrieval_package")
            if not isinstance(package, dict) or package.get("status") == "unavailable":
                result = KnowledgeIntegrator(index_path).integrate(
                    payload["topic"],
                    research_questions,
                    candidate_limit=30,
                    evidence_limit=8,
                )
                package = result.to_dict()
            package["source_artifact"] = payload.get("previous_artifact")
            package["literature_package"] = {
                "paper_count": literature.get("paper_count", 0),
                "indexes": literature.get("indexes", {}),
            }
            return {"knowledge_pack.json": package}
        if agent_id == "paper_writer":
            return {"writing_package.json": self._build_writing_package(payload)}
        if agent_id == "citation_auditor":
            return {"audit_report.json": self._build_audit_report(payload)}
        raise ValueError(f"unsupported mock agent: {agent_id}")

    @staticmethod
    def _knowledge_pack(payload: dict[str, Any]) -> dict[str, Any]:
        previous = payload.get("previous_output") or {}
        outputs = previous.get("outputs", previous) if isinstance(previous, dict) else {}
        package = outputs.get("knowledge_pack.json", {}) if isinstance(outputs, dict) else {}
        return package if isinstance(package, dict) else {}

    @classmethod
    def _build_writing_package(cls, payload: dict[str, Any]) -> dict[str, Any]:
        package = cls._knowledge_pack(payload)
        evidence = [item for item in package.get("evidence_set", []) if isinstance(item, dict)]
        claims: list[dict[str, Any]] = []
        paragraphs: list[str] = []
        for index, item in enumerate(evidence[:8], start=1):
            evidence_id = item.get("evidence_id") or item.get("chunk_id")
            source = str(item.get("source_text") or item.get("content") or "").strip()
            if not evidence_id or not source:
                continue
            claim_id = f"claim-{index:03d}"
            claims.append({"claim_id": claim_id, "text": source, "evidence_ids": [evidence_id]})
            paragraphs.append(f"{source} [{evidence_id}]")
        unresolved = [
            {"plan_id": item.get("plan_id"), "sub_question": item.get("sub_question")}
            for item in package.get("subquestion_results", [])
            if not item.get("evidence_ids")
        ]
        return {
            "title": payload["topic"],
            "outline": ["引言", "相关工作", "讨论", "结论"],
            "draft": "\n\n".join(paragraphs),
            "claim_evidence_map": claims,
            "evidence_context": evidence[:8],
            "unresolved_evidence_needs": unresolved,
            "source_knowledge_pack": package.get("source_artifact"),
        }

    @classmethod
    def _build_audit_report(cls, payload: dict[str, Any]) -> dict[str, Any]:
        previous = payload.get("previous_output") or {}
        outputs = previous.get("outputs", previous) if isinstance(previous, dict) else {}
        writing = outputs.get("writing_package.json", {}) if isinstance(outputs, dict) else {}
        package = cls._knowledge_pack({"previous_output": payload.get("knowledge_output")})
        evidence = package.get("evidence_set", []) if isinstance(package, dict) else []
        if not evidence and isinstance(writing, dict):
            evidence = writing.get("evidence_context", [])
        evidence_by_id = {str(item.get("evidence_id")): item for item in evidence if isinstance(item, dict) and item.get("evidence_id")}
        issues: list[dict[str, Any]] = []
        for claim in writing.get("claim_evidence_map", []) if isinstance(writing, dict) else []:
            ids = claim.get("evidence_ids", [])
            if not ids:
                issues.append({"type": "unsupported_claim", "claim_id": claim.get("claim_id")})
            for evidence_id in ids:
                if str(evidence_id) not in evidence_by_id:
                    issues.append({"type": "missing_evidence", "claim_id": claim.get("claim_id"), "evidence_id": evidence_id})
        unresolved = writing.get("unresolved_evidence_needs", []) if isinstance(writing, dict) else []
        if unresolved:
            issues.append({"type": "unresolved_evidence_needs", "count": len(unresolved)})
        if not (writing.get("claim_evidence_map", []) if isinstance(writing, dict) else []):
            issues.append({"type": "empty_draft", "reason": "no evidence-grounded claims were produced"})
        return {"passed": not issues, "citation_issues": issues, "checked_claim_count": len(writing.get("claim_evidence_map", [])) if isinstance(writing, dict) else 0, "note": "Deterministic citation existence audit; entailment remains human review."}
