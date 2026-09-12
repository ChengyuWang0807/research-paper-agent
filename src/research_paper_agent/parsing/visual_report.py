from __future__ import annotations

import html
import json
import os
from pathlib import Path
from urllib.parse import quote


def render_table(table: dict) -> str:
    cells = {(c["row"], c["column"]): c for c in table["cells"]}
    body = []
    for row in range(table["rows"]):
        line = []
        for col in range(table["columns"]):
            cell = cells.get((row, col))
            if cell is not None:
                tag = "th" if cell["header"] else "td"
                line.append(f'<{tag} rowspan="{cell["rowspan"]}" colspan="{cell["colspan"]}">'
                            f'{html.escape(cell["text"])}</{tag}>')
        body.append("<tr>" + "".join(line) + "</tr>")
    return '<div class="table-scroll"><table>' + "".join(body) + "</table></div>"


def write_report(output: Path, results: list[dict]) -> Path:
    def esc(value: object) -> str:
        return html.escape(str(value))

    def link(path: str) -> str:
        return quote(Path(os.path.relpath(path, output)).as_posix(), safe="/.-_")

    sections = []
    for item in results:
        result = item.get("extraction")
        result = result if isinstance(result, dict) else {}
        status = item.get("status", "prepared")
        details = ""
        if result.get("table") and not item.get("validation_errors"):
            details += render_table(result["table"])
        if result.get("formula"):
            details += '<h3>LaTeX 转录</h3><pre>' + esc(result["formula"].get("latex", "")) + '</pre>'
        details += '<h3>可见内容转录</h3><pre>' + esc(result.get("transcription", "尚未识别")) + '</pre>'
        details += '<h3>模型解释（非原文）</h3><p>' + esc(result.get("interpretation", "")) + '</p>'
        uncertainties = result.get("uncertainties", [])
        issues = item.get("validation_errors", []) + (uncertainties if isinstance(uncertainties, list) else [str(uncertainties)])
        details += '<h3>问题 / 待核验</h3><pre>' + esc("\n".join(issues) or "无自动报错；仍需人工核验") + '</pre>'
        details += '<details><summary>结构化结果</summary><pre>' + esc(json.dumps(result, ensure_ascii=False, indent=2)) + '</pre></details>'
        traces = ' '.join(f'<a href="{link(p)}">Trace {i+1}</a>' for i, p in enumerate(item.get("traces", [])))
        source = item["source"]
        sections.append(f'''<section id="{esc(item['id'])}">
<header><h2>{esc(source['paper_name'])} · {esc(item['id'])}</h2>
<p>PDF 第 {source['page']} 页 · {esc(item['content_type'])} · {esc(status)} · 人工审核：pending</p>
<p>裁剪坐标：{esc(source['bbox'])} · {item.get('elapsed_seconds', 0):.1f}s · {traces}</p></header>
<div class="comparison"><div><a href="{link(source['asset_ref'])}"><img alt="原文裁剪图" src="{link(source['asset_ref'])}"></a>
<p><a href="{link(source['page_asset_ref'])}">完整页面</a></p></div><div class="result">{details}</div></div></section>''')
    count = sum(r.get("status") == "extracted" for r in results)
    doc = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>论文视觉识别 · 原图对照</title><style>
*{box-sizing:border-box}body{margin:0;font:15px/1.6 system-ui,sans-serif;color:#24292f;background:#fff}
main{max-width:1560px;margin:auto;padding:24px}h1{font-size:26px}h2{font-size:19px;margin:0}
h3{font-size:15px;margin:16px 0 6px}p{margin:6px 0;color:#505a64}a{color:#136eac}
section{padding:24px 0;border-top:2px solid #d9e2e6}header{margin-bottom:14px}
.comparison{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:24px}
img{width:100%;height:auto;border:1px solid #d9e2e6}pre{white-space:pre-wrap;overflow-wrap:anywhere;
background:#f5f7f9;padding:12px;font:13px/1.6 ui-monospace,monospace;max-height:500px;overflow:auto}
.result{min-width:0}.table-scroll{overflow:auto;max-height:560px}table{border-collapse:collapse;font-size:12px;width:100%}
td,th{border:1px solid #ccd6db;padding:5px;white-space:pre-wrap;min-width:55px}th{background:#e3f1ed}
details{margin-top:16px}nav{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}
@media(max-width:800px){main{padding:14px}.comparison{grid-template-columns:1fr}h1{font-size:22px}}
</style><main><h1>论文视觉识别 · 原图对照</h1>'''
    doc += f'<p>{len(results)} 个区域 · {count} 个通过结构检查 · 全部待人工核验</p>'
    doc += '<p>蓝图、表格和公式的模型转录不等于原始文本；本页不是已审核的论文结论。</p><nav>'
    doc += "".join(f'<a href="#{esc(r["id"])}">{esc(r["id"])}</a>' for r in results) + '</nav>'
    path = output / 'report.html'
    path.write_text(doc + ''.join(sections) + '</main></html>', encoding='utf-8')
    return path
