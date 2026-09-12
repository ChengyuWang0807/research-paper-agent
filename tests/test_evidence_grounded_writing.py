import json
from pathlib import Path

from research_paper_agent.core.agent_runner import MockAgentRunner
from research_paper_agent.core.models import AgentContract, RunStatus


def contract(agent_id: str, output: str) -> AgentContract:
    return AgentContract(
        agent_id=agent_id,
        responsibility=[],
        readable_inputs=[],
        writable_outputs=[output],
        allowed_tools=[],
        required_outputs=[output],
        human_review="never",
    )


def test_mock_writer_carries_evidence_ids_and_unresolved_needs(tmp_path: Path) -> None:
    runner = MockAgentRunner()
    workspace = tmp_path / "writer"
    (workspace / "output").mkdir(parents=True)
    knowledge = {
        "evidence_set": [
            {
                "evidence_id": "paper-a-chunk-1",
                "paper_id": "paper-a",
                "page": 2,
                "source_text": "The method improves citation recall.",
            }
        ],
        "subquestion_results": [
            {"plan_id": "p1", "sub_question": "method evidence", "evidence_ids": ["paper-a-chunk-1"]},
            {"plan_id": "p2", "sub_question": "limitations", "evidence_ids": []},
        ],
    }
    result = runner.run(
        contract("paper_writer", "writing_package.json"),
        "",
        workspace,
        {"topic": "Test topic", "previous_output": {"outputs": {"knowledge_pack.json": knowledge}}},
        "run-1",
    )
    assert result.status is RunStatus.SUCCEEDED
    package = result.outputs["writing_package.json"]
    assert package["claim_evidence_map"][0]["evidence_ids"] == ["paper-a-chunk-1"]
    assert package["unresolved_evidence_needs"][0]["plan_id"] == "p2"
    assert "[paper-a-chunk-1]" in package["draft"]


def test_mock_auditor_flags_missing_citations(tmp_path: Path) -> None:
    runner = MockAgentRunner()
    workspace = tmp_path / "auditor"
    (workspace / "output").mkdir(parents=True)
    writing = {
        "writing_package.json": {
            "claim_evidence_map": [
                {"claim_id": "claim-001", "text": "unsupported", "evidence_ids": ["missing-id"]}
            ],
            "evidence_context": [],
        }
    }
    result = runner.run(
        contract("citation_auditor", "audit_report.json"),
        "",
        workspace,
        {"topic": "Test topic", "previous_output": {"outputs": writing}},
        "run-2",
    )
    report = result.outputs["audit_report.json"]
    assert report["passed"] is False
    assert report["citation_issues"] == [
        {"type": "missing_evidence", "claim_id": "claim-001", "evidence_id": "missing-id"}
    ]
    json.loads((workspace / "output" / "audit_report.json").read_text(encoding="utf-8"))


def test_mock_auditor_rejects_empty_draft_with_unresolved_needs(tmp_path: Path) -> None:
    runner = MockAgentRunner()
    workspace = tmp_path / "auditor-empty"
    (workspace / "output").mkdir(parents=True)
    result = runner.run(
        contract("citation_auditor", "audit_report.json"),
        "",
        workspace,
        {
            "topic": "Test topic",
            "previous_output": {
                "outputs": {
                    "writing_package.json": {
                        "claim_evidence_map": [],
                        "unresolved_evidence_needs": [{"plan_id": "p1"}],
                        "evidence_context": [],
                    }
                }
            },
        },
        "run-3",
    )
    report = result.outputs["audit_report.json"]
    assert report["passed"] is False
    assert {item["type"] for item in report["citation_issues"]} == {
        "unresolved_evidence_needs",
        "empty_draft",
    }
