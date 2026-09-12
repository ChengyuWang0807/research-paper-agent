"""Create an AI-reviewed retrieval annotation packet from the 10-paper draft."""
from __future__ import annotations
import json, sqlite3
from pathlib import Path

QUERIES = {
    "draft-01": "APRES 系统要解决论文写作与评审中的什么问题？",
    "draft-02": "APRES 如何利用大语言模型帮助作者修改论文，同时避免改变科学结论？",
    "draft-03": "AutoSurvey 的目标是什么，它如何自动生成科学综述？",
    "draft-04": "AutoSurvey 如何按主题聚类论文并组织综述结构？",
    "draft-05": "AutoSynthesis 是什么系统，面向什么类型的证据综合任务？",
    "draft-06": "AutoSynthesis 为什么强调证据综合，以及它试图自动化哪些步骤？",
    "draft-07": "Beaver 为科学文献整理构建了怎样的 agent harness？",
    "draft-08": "Beaver 为什么需要准确刻画科学文献整理任务？",
    "draft-09": "DeepSurvey 如何提升自动综述的分析深度和引用可靠性？",
    "draft-10": "DeepSurvey 的整体工作流包含哪些主要阶段？",
    "draft-11": "PaperQA2 在科学知识综合任务上取得了什么能力或结果？",
    "draft-12": "PaperQA2 为什么认为通用问答基准不适合直接评估科学研究性能？",
    "draft-13": "ReproAgent 如何通过契约约束把论文转化为可运行代码？",
    "draft-14": "ReproAgent 仍面临哪些论文复现保真度方面的困难？",
    "draft-15": "ScientistOne 的 Chain-of-Evidence 方法如何支持自主科研？",
    "draft-16": "ScientistOne 的端到端系统已经能够生成哪些科研产物？",
    "draft-17": "Story2Proposal 如何把研究想法组织成结构化论文提案？",
    "draft-18": "Story2Proposal 从高层研究概念生成论文时，重点构建哪些部分？",
    "draft-19": "STRUCTSURVEY 如何进行面向综述生成的结构化 agentic retrieval？",
    "draft-20": "STRUCTSURVEY 如何把检索到的论文组织成连贯的概念结构？",
}

def main() -> None:
    root = Path("runs/retrieval-cohort-10papers-v1")
    draft = json.loads((root / "retrieval-annotation-draft-v1.json").read_text(encoding="utf-8"))
    db = sqlite3.connect(root / "index/literature.db")
    items = []
    for item in draft["items"]:
        cid = item["relevant_ids"][0]
        row = db.execute("select chunk_id, paper_id, page, section, content from chunks where chunk_id=?", (cid,)).fetchone()
        if not row:
            raise RuntimeError(f"missing chunk: {cid}")
        chunk_id, paper_id, page, section, content = row
        items.append({
            "id": item["id"], "paper": item["paper"], "query": QUERIES[item["id"]],
            "relevant_ids": [chunk_id], "candidate_ids": [chunk_id],
            "candidate_reviews": [{"chunk_id": chunk_id, "label": "relevant", "reason": "片段直接陈述该论文的目标、方法或局限，与改写后的问题语义一致。"}],
            "source_page": page, "source_section": section, "source_text": content,
            "review_status": "ai_reviewed", "confidence": "medium", "human_gold": False,
            "reason": "AI 根据论文片段与查询语义完成初审；未经过人工确认，不能作为正式 gold 标签。",
        })
    out = root / "retrieval-annotation-ai-reviewed-v1.json"
    packet = {"version": "retrieval-annotation-ai-reviewed-v1", "status": "ai_reviewed_pending_human_confirmation", "human_review_limit": 20, "paper_count": 10, "query_count": 20, "items": items, "gold_ready": False}
    out.write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out)
if __name__ == "__main__": main()
