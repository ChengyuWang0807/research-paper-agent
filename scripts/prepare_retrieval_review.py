"""Create a standalone browser page for reviewing retrieval prelabels."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--draft", type=Path, default=Path("runs/retrieval-cohort-10papers-v1/retrieval-annotation-draft-v1.json"))
    parser.add_argument("--output", type=Path, default=Path("runs/retrieval-cohort-10papers-v1/retrieval-review-v1"))
    args = parser.parse_args()
    draft = json.loads(args.draft.read_text(encoding="utf-8"))
    chunks = {}
    for path in Path("runs/retrieval-cohort-10papers-v1/papers").glob("*/chunks.json"):
        for chunk in json.loads(path.read_text(encoding="utf-8")):
            chunks[chunk["chunk_id"]] = chunk
    all_chunks = list(chunks.values())
    items = []
    for item in draft["items"]:
        terms = {x.lower() for x in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,}", item["query"])}
        paper_id = str(item.get("relevant_ids", [""])[0]).split("-chunk-", 1)[0]
        scored = []
        for value in all_chunks:
            if value.get("paper_id") != paper_id:
                continue
            text = str(value.get("content", ""))
            score = sum(1 for term in terms if term in text.lower())
            scored.append((score, len(text), value))
        scored.sort(key=lambda row: (-row[0], -row[1], row[2].get("chunk_id", "")))
        candidates = [{"id": value["chunk_id"], "page": value.get("page"), "content": value.get("content", "")} for _, _, value in scored[:5]]
        items.append(item | {"candidate_ids": [c["id"] for c in candidates], "candidates": candidates})
    packet = {"version": "retrieval-review-v1", "status": draft.get("status", "pending_human_review"), "human_gold": draft.get("gold_ready", False), "items": items}
    template = """<!doctype html><meta charset='utf-8'><title>Retrieval annotation review</title>
<style>body{font:15px system-ui;max-width:1100px;margin:24px auto;color:#222}header{position:sticky;top:0;background:white;padding:12px 0;border-bottom:1px solid #ddd;z-index:2}.item{border:1px solid #ccc;padding:16px;margin:16px 0}.query{font-size:18px;font-weight:700}.candidate{background:#f6f6f6;padding:12px;margin:10px 0;white-space:pre-wrap}.actions{display:flex;gap:12px;align-items:center;margin-top:12px}button,select{padding:8px 12px}textarea{width:100%;min-height:50px}</style>
<header><b>检索标注审核</b> <span id='progress'></span><p>当前为 AI 初审结果，未形成正式 gold。查看改写后的问题和证据片段；只有你确认后才会进入人工确认记录。</p><button onclick='exportData()'>导出 JSON</button></header><main id='app'></main>
<script>const PACKET=__PACKET__;const state=JSON.parse(localStorage.getItem('retrieval-review')||'{}');
function render(){app.innerHTML=PACKET.items.map((x,i)=>{const s=state[x.id]||{status:'pending',relevant_ids:[]};return `<section class='item'><div><b>${i+1}/${PACKET.items.length} · ${x.paper}</b></div><div class='query'>Query：${esc(x.query)}</div><div>勾选所有能直接回答这个 query 的片段。没有合适片段就不勾选并选择“需修改”。</div>${x.candidates.map(c=>`<div class='candidate'><label><input type='checkbox' ${s.relevant_ids.includes(c.id)?'checked':''} onchange='toggle("${x.id}","${c.id}",this.checked)'> <b>第 ${c.page||'?'} 页</b> · ${c.id}</label>\n${esc(c.content)}</div>`).join('')}<div class='actions'>状态 <select onchange='setStatus("${x.id}",this.value)'><option value='pending' ${s.status==='pending'?'selected':''}>待处理</option><option value='approved' ${s.status==='approved'?'selected':''}>确认</option><option value='needs_changes' ${s.status==='needs_changes'?'selected':''}>需修改</option><option value='deferred' ${s.status==='deferred'?'selected':''}>暂缓</option></select></div><textarea placeholder='备注（可选）' onchange='setNote("${x.id}",this.value)'>${esc(s.notes||'')}</textarea></section>`}).join('');progress.textContent=`已处理 ${Object.values(state).filter(x=>x.status&&x.status!=='pending').length}/${PACKET.items.length}`}
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}function ensure(id){return state[id]||(state[id]={status:'pending',relevant_ids:[]})}function toggle(id,c,on){const s=ensure(id);s.relevant_ids=on?[...new Set([...s.relevant_ids,c])]:s.relevant_ids.filter(x=>x!==c);save()}function setStatus(id,v){ensure(id).status=v;save()}function setNote(id,v){ensure(id).notes=v;save()}function save(){localStorage.setItem('retrieval-review',JSON.stringify(state));render()}function exportData(){const decisions=PACKET.items.map(x=>{const s=ensure(x.id);return {id:x.id,paper:x.paper,query:x.query,status:s.status,relevant_ids:s.relevant_ids,notes:s.notes||''}});const blob=new Blob([JSON.stringify({purpose:'retrieval_annotation_review',version:PACKET.version,decisions},null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='retrieval-annotation-decisions.json';a.click()}render();</script>"""
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "index.html").write_text(template.replace("__PACKET__", json.dumps(packet, ensure_ascii=False).replace("<", "\\u003c")), encoding="utf-8")
    print(args.output / "index.html")


if __name__ == "__main__":
    main()
