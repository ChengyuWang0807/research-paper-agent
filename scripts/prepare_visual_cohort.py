"""Prepare split-aware crop previews; no model calls, evaluation or approval."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from research_paper_agent.parsing.visual import prepare_regions, save_json  # noqa: E402


def resolve_cohort(root: Path, config: dict) -> dict[str, list[dict]]:
    papers = config["papers"]
    if Counter(papers.values()) != {"development": 4, "holdout_candidate": 6}:
        raise ValueError("expected 4 development papers and 6 holdout candidates")
    if len(config["regions"]) != 40:
        raise ValueError("expected 40 regions")
    paths = {}
    hashes = set()
    for paper in papers:
        matches = [p for p in (root / "paper").glob("*/*/paper.pdf") if p.parent.name == paper]
        if len(matches) != 1:
            raise ValueError(f"expected exactly one PDF for {paper}")
        digest = hashlib.sha256(matches[0].read_bytes()).hexdigest()
        if digest in hashes:
            raise ValueError("duplicate PDF bytes across named papers")
        hashes.add(digest)
        paths[paper] = matches[0].relative_to(root).as_posix()
    splits: dict[str, list[dict]] = {"development": [], "holdout_candidate": []}
    ids = set()
    represented = set()
    for region in config["regions"]:
        rid = region["id"]
        if rid in ids:
            raise ValueError(f"duplicate region id: {rid}")
        ids.add(rid)
        paper = region["paper"]
        if paper not in papers:
            raise ValueError(f"unknown paper: {paper}")
        represented.add(paper)
        splits[papers[paper]].append(dict(region, pdf=paths[paper]))
    if represented != set(papers):
        raise ValueError("every selected paper must have a region")
    if {k: len(v) for k, v in splits.items()} != {"development": 16, "holdout_candidate": 24}:
        raise ValueError("expected 16 development regions and 24 holdout candidates")
    return splits


def gallery(output: Path, config: dict, prepared: dict[str, list[dict]]) -> None:
    esc = html.escape
    labels = {"development": "开发集", "holdout_candidate": "独立测试候选集"}
    rows = []
    annotation = []
    for paper, split in config["papers"].items():
        selected = [r for r in config["regions"] if r["paper"] == paper]
        rows.append(f'<section><h2>{esc(paper)} <small>{labels[split]} · {len(selected)} 区</small></h2><div class="grid">')
        for region in selected:
            rid = region["id"]
            source = next(p["source"] for p in prepared[split] if p["id"] == rid)
            crop = f'{split}/assets/{rid}.png'
            page = f'{split}/assets/{rid}-page.png'
            rows.append(f'<article id="{esc(rid)}"><h3>{esc(rid)} · PDF 第 {region["page"]} 页 · {esc(region["content_type"])}</h3>'
                        f'<a href="{crop}"><img src="{crop}" alt="{esc(rid)} 原文区域"></a>'
                        f'<p>{esc(region["focus"])}</p><p>坐标：{esc(str(region["bbox"]))}</p>'
                        f'<a href="{page}">完整页面</a> · <a href="{crop}">原尺寸裁剪</a></article>')
            annotation.append({"id": rid, "paper": paper, "split": split, "source": source,
                               "content_type": region["content_type"], "crop_review_status": "pending",
                               "annotation_status": "pending", "reviewer": None, "reviewed_at": None,
                               "gold": None, "notes": ""})
        rows.append('</div></section>')
    document = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>视觉测试扩展 · 10 篇论文</title><style>
*{box-sizing:border-box}body{margin:0;color:#243138;background:white;font:15px/1.6 system-ui,sans-serif}
main{max-width:1440px;margin:auto;padding:24px}h1{font-size:26px;margin:0 0 8px}h2{font-size:21px}h3{font-size:15px;margin:0 0 10px}
small{font-size:13px;font-weight:400;color:#526771}p{margin:8px 0;overflow-wrap:anywhere}a{color:#126a9b}
section{border-top:2px solid #d9e5e9;margin-top:28px;padding-top:12px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:22px}
article{border:1px solid #d8e0e4;border-radius:4px;padding:14px;min-width:0}img{display:block;width:100%;height:auto}
.status{border-left:4px solid #218576;padding:8px 14px;background:#f0f7f4}nav{display:flex;flex-wrap:wrap;gap:16px;margin:16px 0}
@media(max-width:760px){main{padding:14px}.grid{grid-template-columns:1fr}h1{font-size:22px}}
</style><main><h1>视觉测试扩展 · 10 篇论文</h1>
<div class="status"><p>4 篇开发集 / 16 区 · 6 篇独立测试候选 / 24 区</p>
<p>仅选样与原图预览，未对新增区域调用模型。全部待裁剪确认和人工标注，测试集尚未冻结。</p></div>
<nav><a href="development/report.html">开发集逐区预览</a><a href="holdout_candidate/report.html">测试候选逐区预览</a>
<a href="annotations.template.json">待标注模板</a><a href="cohort_summary.json">清单摘要</a></nav>'''
    (output / "index.html").write_text(document + ''.join(rows) + '</main></html>', encoding='utf-8')
    save_json(output / "annotations.template.json", {"status": "not_annotated", "items": annotation})


def prepare_cohort(root: Path, manifest: Path, output: Path) -> dict:
    root, output = root.resolve(), output.resolve()
    config = json.loads(manifest.read_text(encoding="utf-8"))
    splits = resolve_cohort(root, config)
    if output.exists():
        raise ValueError("output exists; use a new directory to preserve earlier selections")
    prepared = {}
    for split, regions in splits.items():
        split_manifest = output / f'{split}.json'
        save_json(split_manifest, {"split": split, "status": config["status"], "regions": regions})
        prepared[split] = prepare_regions(split_manifest, root, output / split)
    summary = {
        "version": config["version"], "status": config["status"],
        "cohort_manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "paper_count": len(config["papers"]), "region_count": sum(map(len, splits.values())),
        "type_counts": dict(Counter(r["content_type"] for r in config["regions"])),
        "model_calls_this_preparation": 0, "human_reviewed_regions": 0,
        "split_counts": {k: {"papers": list(dict.fromkeys(r["paper"] for r in v)), "regions": len(v)} for k, v in splits.items()},
        "original_pilot_regions": 12, "new_regions": 28,
        "limitations": ["Manual crop selection; not an automatic layout benchmark",
                        "Holdout candidates are not frozen or annotated",
                        "Existing 12 pilot regions were already used for prompt development",
                        "No scanned-page OCR samples; not all papers contain all content types"],
        "preview": str(output / 'index.html'),
    }
    save_json(output / 'cohort_summary.json', summary)
    gallery(output, config, prepared)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--manifest', type=Path, default=ROOT / 'config/visual-cohort.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(prepare_cohort(args.root, args.manifest, args.output), ensure_ascii=False, indent=2))
