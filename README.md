# Research-Paper-Agent

一个以结构化 Handoff 驱动的多 Agent 科研论文工作流最小框架。

当前 MVP 先验证框架本身，而不是直接承诺完整论文生成能力：

```text
01 研究启动 -> 02 文献处理 -> 03 知识整合 -> 05 写作与审计
                         06 系统可靠性全程支撑
```

核心约束：

- `workflow.py` 是统一流程入口，Agent 不自行推进全局状态。
- 每次 Agent Run 拥有独立的 `input/`、`scratch/`、`output/` 和 `logs/`。
- Agent 能看到的数据、工具、输出和人工审核策略由 `agent.yaml` 声明。
- 阶段之间只传版本化 Handoff 和正式产物引用，不传完整聊天历史。
- 文献 Worker 可以并发运行，但不能直接修改共享状态。
- 当前使用确定性的 Mock Harness，后续通过 `AgentRunner` 接口接入真实开源 Harness。

## 快速开始

### 先看完整工作流

根目录的 `workflow.py` 现在是面向用户的统一入口。它内部保留清晰的 01～06 阶段说明，底层状态、并发和持久化由 `Orchestrator` 负责。

```powershell
python workflow.py overview
```

### 一条命令启动调试任务

`demo` 会创建任务并运行到下一个人工审核门，输出中会直接告诉你下一条命令：

```powershell
python workflow.py demo `
  --task-id debug-001 `
  --topic "测试科研论文工作流"
```

带真实 PDF：

```powershell
python workflow.py demo `
  --task-id debug-paper-001 `
  --topic "测试文献处理和证据召回" `
  --paper "D:\papers\paper-a.pdf"
```

审核后继续：

```powershell
python workflow.py approve --task-id debug-001 --comment "批准研究边界"
python workflow.py run --task-id debug-001
python workflow.py status --task-id debug-001
```

因此调试时只需要记住四个入口：

```text
overview  查看完整阶段图
demo      创建任务并跑到审核门
approve   通过当前审核门
run       从当前 stage_index 继续
status    查看当前状态
```

查看一条任务的完整运行映射（stage run、session、工作区、handoff）：

```powershell
python workflow.py inspect --task-id debug-001
```

这会把 DSH 风格的 `Task -> Workspace -> Stage Run -> Session -> Artifact` 关系一次打印出来。

按不同视角调试同一任务：

```powershell
python workflow.py sessions --task-id debug-001
python workflow.py artifacts --task-id debug-001
python workflow.py stage-runs --task-id debug-001 --stage 02_literature
python workflow.py replay --task-id debug-001 --run-id <run-id>
```

`sessions` 用于检查多轮会话是否被复用；`artifacts` 用于检查阶段交付；`stage-runs` 用于检查某个大模块的所有执行记录；`replay` 用于复盘一次 Agent Run 的输入、输出和 DSH 日志。

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

python workflow.py init --task-id demo-001 --topic "Agent Harness 可靠性综述"
python workflow.py run --task-id demo-001
python workflow.py approve --task-id demo-001 --comment "研究边界确认"
python workflow.py run --task-id demo-001
```

安装 DSH 适配器并运行真实模型（需要 `DEEPSEEK_API_KEY`）：

```powershell
pip install -e ".[dsh]"
$env:DEEPSEEK_API_KEY = "你的密钥"
python workflow.py --runner dsh run --task-id demo-001
```

`--runner dsh` 使用 DeepSeek Harness Python SDK，通过 JSON-RPC stdio 启动运行时；每次 Agent Run 使用自己的 `cwd`、`session_root` 和日志目录。默认的 `mock` 模式不需要 SDK 或密钥。

### 使用其他 OpenAI-compatible 模型

DSH 的 Harness 与模型 Provider 解耦。Qwen/vLLM 使用 `llm-pi-ai` 的自定义 Provider，并通过 SDK `patches` 覆盖模型配置。`input: [text, image]` 声明图片输入能力；内置 `deepseek-official` 适配器固定为纯文本，不能用于这条视觉链路。

```powershell
pip install -e ".[dsh]"
$env:RPA_VLLM_API_KEY = "vllm-local"
$env:RPA_DSH_API_KEY_ENV = "RPA_VLLM_API_KEY"
$env:RPA_DSH_BASE_URL = "https://ai-platform-service-deploy.agentsocean.com/innova-gateway/image-deployment/jiaosc1/qwen36-35b-a3b/v1"
$env:RPA_DSH_PROVIDER = "qwen-vllm"
$env:RPA_DSH_MODEL = "qwen36-35b-a3b"
$env:RPA_DSH_MAX_TOKENS = "8192"
Remove-Item Env:RPA_DSH_CORDIS -ErrorAction SilentlyContinue
$env:RPA_DSH_PATCH = (Resolve-Path "config/dsh/qwen-vllm.patch.yml").Path
python workflow.py --runner dsh run --task-id demo-001
```

在项目根目录执行以上命令，`demo-001` 需已创建且处于可运行状态。`.env.example` 只是模板，不会自动导出环境变量。`8192` 限制单次输出长度；密钥只通过环境变量传入，不写入模型配置。

推荐使用 [qwen-vllm.patch.yml](config/dsh/qwen-vllm.patch.yml)，保留 SDK profile 的工具、图片附件存储和会话能力。旧版完整 [qwen-vllm.cordis.yml](config/dsh/qwen-vllm.cordis.yml) 仅保留兼容用途，不要同时设置 `RPA_DSH_CORDIS` 和 `RPA_DSH_PATCH`。运行时必须支持 `llm-pi-ai` 和图片附件；不支持时应升级，而不是退回纯文本适配器假装支持图片。

2026-09-09 本机 SDK/runtime `0.1.2a3` 使用该 patch 已完成同图复测：`read_image` 返回非错误图片附件，模型正确读取验证码及 Alpha=17.3、Beta=42.8。产物在 `runs/vision-dsh-retest-20260909-143336/`。长方形被误判为正方形，因此这只是视觉链路验证，不是复杂表格、公式或科研图理解的质量评测，也不表示 02 阶段已经自动调用视觉解析。

### 02 视觉识别小闭环（显式启用）

先完成上节 Qwen 环境变量配置，再从项目根目录运行。需要 DSH 和 PyMuPDF；本地 PDF 不随源码发布，缺少文件时应修改清单中的路径。

```powershell
# 不调用模型，先查看裁剪是否完整；可省略 --runner dsh。
python workflow.py visual-process --manifest config/visual-pilot.json `
  --output runs/my-visual-pilot --render-only

# 使用同一未执行的预览目录；运行完成后再次测试应换一个输出目录。
$env:RPA_DSH_MAX_TOKENS = "16384"
$env:RPA_DSH_TIMEOUT_SECONDS = "180"
python workflow.py --runner dsh visual-process --manifest config/visual-pilot.json `
  --output runs/my-visual-pilot --workers 2 --attempts 2

# 离线抽查与检索验证，不再调用模型，不代表人工批准。
python scripts/evaluate_visual_pilot.py --run runs/my-visual-pilot
```

`report.html` 可直接用浏览器打开，无需启动服务器。左侧为原文图片，右侧为表格预览、LaTeX 转录、可见文本、独立解释和待核验问题；Trace 链接对应原始 DSH 事件。`summary.json` 汇总耗时和运行状态，`evaluation.json` 保存有限抽查结果。

```text
runs/my-visual-pilot/
  assets/                  # 区域 PNG 与整页预览
  regions.json             # PDF SHA256、页码、裁剪坐标、图像引用
  workers/<region>/attempt-N/
    input/region.png       # 每次尝试的唯一授权视觉输入
    output/extraction.json # 未修改的模型结构化结果
    logs/dsh_result.json   # Session、模型回复、工具事件
    validation.json        # JSON 结构与图片读取审计
    dsh_home/              # 独立会话、附件存储
  results/                 # 每个区域最终状态和模型产物
  papers/<paper-id>/       # DocumentIR、Chunk、evidence_cards、解析报告
  index/literature.db      # 本次隔离的候选证据索引，不改生产库
  report.html
  summary.json
  evaluation.json          # 执行离线抽查后生成
```

实现边界：

- 采用人工指定的 1-based PDF 页码和 PDF 点坐标裁剪；未实现自动版面检测、跨页表格拼接。旋转页坐标以 PyMuPDF 页面坐标为准。
- 表格保存单元格、跨行跨列、脚注；公式保存 LaTeX 和带原文引句的变量定义；图片保存节点、关系和可见观察。`ocr` 类型支持指定页面/区域的视觉转录，但本次 12 个样本不包含扫描页，尚未验证扫描件 OCR 质量。
- 最大 4 个并发 Worker、每区最多 2 次尝试，模型超时由 `RPA_DSH_TIMEOUT_SECONDS` 控制。每次使用独立工作区和 Session；当前是提示词约束加事后工具审计，不是 OS 级安全沙箱，不能用于不可信任意代码执行。
- 必须有与输入 SHA256 匹配的成功 `read_image` 附件；表格覆盖、引用节点、公式控制字符、变量原文引句等检查失败会拦截入库。检查仅验证结构和部分一致性，不保证视觉事实正确。
- 通过结构检查的结果仍为 `review_status=pending`。可在本次 FTS5 库检索作人工检查，但 `KnowledgeIntegrator` 不将其作为已核验证据纳入综合。尚无批准 UI/命令，不自动推进后续写作。
- `LiteratureProcessor.process(..., visual_elements=...)` 已接在 Chunk 之前，并保留图片、坐标和识别来源到证据卡片；完整 Workflow 默认仍是原来的正文解析，尚未自动调度视觉 Worker。
- 图片解释不混入转录字段，不做图片向量建库。视觉候选通过结构化文本检索；本次未启用 embedding 或 reranker。新建索引的 Chunk ID 带论文 hash 前缀，已有旧索引需重新构建以避免混用两代 ID。

2026-09-09 的第二轮真实样本运行在 `runs/visual-pilot-20260909-v2/`：3 篇论文、12 个区域、2 Worker，耗时约 352 秒。4 张表、4 张图、2 条公式通过结构和工具审计；另 2 条公式因变量引句不匹配及约束外工具调用失败。所有结果仍待人工审核，这不是 10/12 的“识别准确率”。第一轮产物保留在 `runs/visual-pilot-20260909-v1/`，不覆盖失败记录。

加入本地 PDF 时可以重复使用 `--paper`：

```powershell
python workflow.py init --task-id demo-002 --topic "科研 Agent 综述" `
  --paper "D:\papers\paper-a.pdf" `
  --paper "D:\papers\paper-b.pdf"
```

当 `--paper` 指向真实 PDF 时，02 文献处理会在每个隔离 Worker 中执行本地解析：

```text
PDF -> DocumentIR -> 类型感知 Chunk -> SQLite FTS5 -> literature_handoff
```

正文按约 450 词切块并保留约 80 词 overlap；表格、图片和公式标记为独立 Chunk，并保留页码、原文和元素编号。索引文件位于 `data/literature/literature.db`，不会由 Worker 直接共享写入之外的状态。安装 `pip install -e ".[retrieval]"` 后可使用 `ZvecIndex` 接入语义向量索引；Embedding endpoint 需要单独提供 `/v1/embeddings`，不会把生成模型 endpoint 当作向量模型。

可以直接测试 03 的本地关键词召回和 RRF 输出：

```powershell
python workflow.py retrieve --query "accuracy" --limit 5
python workflow.py retrieve --query "workflow" --content-type figure
python workflow.py retrieve --query "实验结果" --year 2026
```

输出中的 `retrieval_sources`、`retrieval_ranks` 和 `rrf_score` 用于复盘证据是由哪一路召回的。Reranker 默认关闭，接入可用的排序模型后再通过 `Reranker` 接口注入。

03 阶段的 `knowledge_pack.json` 还会包含：

```text
query_plan             每个研究问题的查询词、过滤条件和 Top-K
subquestion_results    每个子问题命中的 evidence_id
evidence_set           通过 paper_id、page、source_text 校验的证据
retrieval_trace        BM25/semantic/RRF/reranker 的数量和排名轨迹
coverage               子问题覆盖率、论文覆盖数和充分性判断
feedback_actions       expand_query / manual_review 等结构化反馈
```

当 `coverage.sufficient` 为 `false` 时，系统只产生反馈动作，不自动修改研究边界；上层 workflow 可以据此决定扩展查询、请求 02 补充解析，或返回 01 重新确认。

第一次 `run` 会在研究启动审核门暂停；批准后再次 `run` 会并发执行论文 Worker，并继续到最终审计审核门。

## 10 篇视觉测试候选集

`config/visual-cohort.json` 将原有 3 篇、12 个区域扩展为 10 篇、40 个区域。
本次仅完成选样、原图裁剪和待标注模板，不代表新增模型测试已完成。

| 分组 | 论文 | 区域数 |
| --- | --- | --- |
| 开发集 | DeepSurvey、STRUCTSURVEY、PaperQA2、AutoSurvey | 16 |
| 独立测试候选集 | AutoSynthesis、Beaver、ScientistOne、ReproAgent、APRES、Story2Proposal | 24 |

覆盖 14 个表格、18 个图片、8 个公式区域。按论文隔离两组，原试测的 12 个区域保持不变，全部留在开发集。
新增样本包括合并表头、密集对比表、多面板图片、流程图、实验曲线和公式及其定义。

```powershell
python scripts/prepare_visual_cohort.py --output runs/visual-cohort-10papers-v2
```

脚本不会调用模型，也不会覆盖已有输出；再次生成时请使用新的输出目录。
直接在浏览器打开 `runs/visual-cohort-10papers-v2/index.html`，按论文查看裁剪和完整页面。
v2只扩大syn-figure2的右边界以保留色标文字，v1预览和原试测结果均保留。
同目录的 `development.json`、`holdout_candidate.json` 是可追溯的分组清单，
`annotations.template.json` 保存原文哈希、页码、坐标以及待人工标注字段，`cohort_summary.json` 保存数量和局限说明。

测试候选集尚未冻结、未完成人工标注，不应据此报告准确率；预览裁剪检查也不等于识别结果获批。
本批不覆盖扫描页 OCR 或跨页表格拼接。`scripts/evaluate_visual_pilot.py` 的原始试测检查项
不能直接套用到扩展集并声称独立测试效果。原有 `runs/visual-pilot-*` 结果保持不变。

## 视觉参考答案人工审核

40个区域的参考答案草稿位于 `config/visual-reference-drafts.json`，包含132个预定关键评分点，
不是全表格/全图片的穷尽标注。规则见 [视觉评分规则](docs/visual-evaluation-rubric.md)。
参考答案复核和模型证据批准是两道不同的审核门，本轮不调用模型、不批准证据进入03。

```powershell
python scripts/prepare_visual_review.py prepare --output runs/visual-reference-review-v2
```

打开 `runs/visual-reference-review-v2/index.html`，左侧默认显示优先5项，可切换全部40项。
对照原图与评分点，选择“确认参考答案”“需要修订”或“暂缓”；需要修订时填写备注。
输入审核人后导出审核记录。页面只保存浏览器草稿，不直接写项目数据库，关闭前建议导出JSON。
用户也可直接在对话里按区域ID提出修改，无需编辑配置文件。

导出的记录经以下命令校验后存档，原参考答案和历史运行结果均不覆盖：

```powershell
python scripts/prepare_visual_review.py import `
  --packet runs/visual-reference-review-v2/reference_packet.json `
  --decisions "实际下载位置/visual-reference-decisions-时间戳.json" `
  --output runs/visual-reference-review-import-v1
```

导入校验参考包hash、原PDF/crop哈希、区域ID、审核人和决定时间，仅为明确确认的项设置
`gold.scope=selected_checkpoints_only`；其余项保持未确认，测试集不会自动冻结。
这是本地署名记录，不提供身份认证。参考包和评分规则不得作为待测模型的输入。

## 语义索引开关

### 本机启动 embedding 与 reranker

RTX 4070 Ti 12GB 默认使用能够稳定驻留显存的 `BAAI/bge-small-zh-v1.5` 和
`BAAI/bge-reranker-base`。首次启动会从 Hugging Face 下载模型：

```powershell
pip install -e ".[retrieval]"
powershell -ExecutionPolicy Bypass -File scripts/start_local_retrieval.ps1
```

服务监听 `127.0.0.1:8001`，分别提供 `/v1/embeddings` 和 `/rerank`。另开一个
PowerShell 窗口配置工作流：

```powershell
$env:RPA_ENABLE_SEMANTIC_INDEX = "true"
$env:RPA_EMBEDDING_BASE_URL = "http://127.0.0.1:8001/v1"
$env:RPA_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
$env:RPA_ZVEC_ROOT = "data/literature/zvec"
$env:RPA_RERANKER_BASE_URL = "http://127.0.0.1:8001"
$env:RPA_RERANKER_MODEL = "BAAI/bge-reranker-base"
```

可通过启动脚本参数替换模型。`Qwen3-Embedding-8B` 标准精度版本不适合当前
12GB 显存，因此默认配置不使用 8B 模型。

`ZvecIndex` 和 OpenAI-compatible Embedding 客户端是可选适配器。只有设置 `RPA_ENABLE_SEMANTIC_INDEX=true`、`RPA_EMBEDDING_BASE_URL` 和 `RPA_ZVEC_ROOT`，02 阶段才会调用 embedding 服务并建立 Zvec 索引；解析产物和 FTS5 不依赖该服务。03 阶段会从环境创建语义检索器，合并 BM25 和语义候选，用 RRF 融合，再按需调用远程 reranker。查询只计算一次 embedding，各论文 Zvec 分片复用同一向量。

推荐组合为 `Qwen3-Embedding-8B + bge-reranker-v2-m3`。两者都是独立模型服务，Zvec 是存储和搜索向量的数据库，RRF 是不需要模型的排名融合算法。配置示例：

```powershell
$env:RPA_ENABLE_SEMANTIC_INDEX = "true"
$env:RPA_EMBEDDING_BASE_URL = "http://embedding-service/v1"
$env:RPA_EMBEDDING_MODEL = "qwen3-embedding-8b"
$env:RPA_ZVEC_ROOT = "data/literature/zvec"
$env:RPA_RERANKER_BASE_URL = "http://reranker-service/v1"
$env:RPA_RERANKER_MODEL = "bge-reranker-v2-m3"
```

服务路径不符合 `/embeddings` 或 `/rerank` 约定时，可分别设置 `RPA_EMBEDDING_ENDPOINT` 和 `RPA_RERANKER_ENDPOINT` 为完整 URL。以后更换更大的远程 reranker 只需修改 URL、模型名和密钥，无需改变 Workflow。

同一语料和标注集上的检索对照：

```powershell
python scripts/evaluate_retrieval_benchmark.py `
  --queries config/retrieval-benchmark-v1.json `
  --output runs/retrieval-benchmark-v1/full.json
```

报告分别记录 `bm25`、`bm25_semantic_rrf`、`bm25_semantic_rrf_reranker` 的 Recall@K、MRR、nDCG、分类指标和延迟；缺少真实 endpoint 或 Zvec 索引时会标记 `blocked`，不会生成伪提升数据。

## 目录职责

```text
workflow.py                         CLI 入口
config/                             Workflow 和模型配置
src/research_paper_agent/core/      状态机、调度、隔离、Handoff、Trace
src/research_paper_agent/agents/    Agent 契约和系统提示词
src/research_paper_agent/tools/     工具白名单注册
src/research_paper_agent/schemas/   正式产物 JSON Schema
runs/                               隔离运行工作区（不提交）
artifacts/                          通过校验的正式产物（不提交）
data/app.db                         任务与审核状态（不提交）
```

## 当前边界

- Mock Harness 只用于验证编排，不调用真实大模型。
- DSH 适配器已接入，但必须显式使用 `--runner dsh`；未配置 SDK 或 API Key 时会把错误记录为该 Run 的失败，而不会静默生成成功结果。
- 当前 PyMuPDF Worker 已支持真实 PDF 解析、类型感知 Chunk 和 SQLite FTS5 关键词索引；复杂版面（OCR、复杂表格、公式识别）仍由后续 Docling/MinerU 适配器增强。
- `Qwen3-Embedding-8B`、Zvec 语义召回、RRF 和远程 reranker 的适配代码已接入；当前机器未配置真实 embedding/reranker endpoint，因而只有 BM25 pilot 基线，不宣称混合召回提升。实验闭环仍在后续里程碑。

## LangGraph 首阶段验收

LangGraph 版本只负责图级状态、节点、人工中断和恢复；论文业务产物、隔离工作区和 DSH Session 仍由现有 Orchestrator 管理。当前图覆盖：

```text
research_start -> review_scope (interrupt) -> literature_init
```

安装图运行依赖并执行本地验收：

```powershell
pip install -e ".[graph]"
python scripts/smoke_langgraph.py
```

smoke 脚本会打印审核中断 payload，然后用同一 `thread_id` 提交批准并打印恢复后的状态、Artifact、Handoff 和 DSH Session 引用。

启动 LangGraph Studio（可选）：

```powershell
pip install -e ".[studio]"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
langgraph dev --host 127.0.0.1 --port 2024 --no-browser
```

打开 `https://smith.langchain.com/studio/?baseUrl=http%3A%2F%2F127.0.0.1%3A2024`，选择 `research_graph`。本地 Studio 不需要 `LANGSMITH_API_KEY`；没有该变量时不会同步云端 Trace，但本地 Graph、Interrupt、Memory 和 Trace 仍可查看。图入口配置位于 [langgraph.json](langgraph.json)，实现位于 [graph_app.py](src/research_paper_agent/graph_app.py)。
