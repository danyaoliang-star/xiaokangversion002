# 小康助手医学知识库

## 项目盘点与架构

Vue 继续作为 Web 与 Android WebView 共用界面。Android 主机沿用现有文件、报告预览和 Health Connect 桥接。网页和安卓请求同一套 FastAPI 接口。业务和公共知识均由 SQLAlchemy 管理并存入 MySQL 8.0。DeepSeek 继续通过后端的兼容接口调用。知识检索采用别名、结构化条件和 MySQL ngram 全文索引。

现有小康对话默认在本地整理档案，用户选择 AI 解读后才向配置的模型发送数据。原有报告链路保留上传、原件归档、OCR 候选、人工确认和修订。同成员的已确认值优先于同日冲突的 OCR 候选。质量合格的未确认 OCR 值可用于解读，但保留候选身份，冲突或可疑记录不进入趋势计算。报告日期疑点会影响时间比较。

健康记忆沿用现有单条授权和服务地址绑定，已停用、已过期或仅本地存储的记忆不会发给模型。目标和复查沿用护理接口，同成员的用药计划和生活计划沿用监督权限。计划完成率按现有到期次数和打卡状态计算。切换成员重新读取会话，报告原件和历史消息仍按成员授权校验。

## 数据库与迁移

| 表 | 数据 |
| --- | --- |
| `knowledge_documents` | 来源标识、文献标题、发布机构、版本、发布日期、链接、使用许可说明、启用状态、人工审核人和记录 |
| `knowledge_chunks` | 主题条目、类别、指标编码、关键词、人群、适用条件、章节、印刷页码、摘要指纹和启用状态 |
| `knowledge_aliases` | 条目关联的指标标准名称和别名，包含英文缩写和常见口语 |
| `knowledge_retrieval_logs` | 可选的检索日期与命中数量，默认关闭 |
| `message_knowledge` | 沿用既有消息附件表。新记录保存回答实际引用的知识快照和报告编号，兼容旧消息格式 |

知识表没有个人数据外键。MySQL 在条目标题和摘要上创建 `FULLTEXT … WITH PARSER ngram` 索引。部署新代码后通过应用启动创建增量表，原有业务表和原件路径继续使用。旧版 `knowledge_entry` 作为迁移兼容表保留。

本机工作区已配置 MySQL 8.0.45。若还需迁移其他旧部署，停止旧后端写入后，指向一个空的 MySQL 库运行既有 [迁移脚本](backend/migrate_mysql.py)。它快照备份 SQLite，检查所有引用原件及 SHA-256，按外键顺序写入目标，逐行核对后提交。核验通过后再切换连接，保留 SQLite 和原件副本用于回滚。迁移期间不要运行应用的初始化数据填充。QA 复验使用库名以 `_qa` 结尾的空库。

## 首期资料

| 来源 | 已整理条目 | 使用情况 |
| --- | --- | --- |
| 中国血脂管理指南修订联合专家委员会，《中国血脂管理指南（2023年）》 | 第三章，第 225 页，甘油三酯与 HDL-C。第六章（一），第 228–229 页，血脂异常的可能因素 | 学会公开全文，未核实原件再分发许可。[学会原文入口](https://csc.cma.org.cn/art/2023/3/28/art_619_50122.html) · [期刊发布日期](https://pubmed.ncbi.nlm.nih.gov/36925135/) |
| 中国血脂管理指南修订联合专家委员会，《中国血脂管理指南（基层版2024年）》 | 摘要，第 2429 页，LDL-C 含义和如何确定管理目标 | 期刊为 CC BY-NC-ND 4.0。仓库保留独立表述的医学事实和链接，无原文附件。[期刊全文入口](https://www.chinagp.net/CN/Y2024/V27/I20/2429) · [期刊许可](https://www.chinagp.net/CN/column/column41.shtml) |
| 国家基层高血压管理专家委员会等，《国家基层高血压防治管理指南2025版》 | 诊断与评估，收缩压、舒张压及测量场景 | 期刊原文公开，未核实全文再分发许可。[期刊原文](https://cs.medjournals.cn/article/doi/full/10.3760/cma.j.cn112148-20250401-00234) · [国家心血管病中心发布页](https://hbp-office.nccd.org.cn/news-19.html) |
| 国家卫生健康委员会，《基层医疗卫生机构高血压防治管理标准》WS/T 872—2025 | 第 4.1.1 条、第 5 节，第 1 页，家庭血压测量 | 公开推荐性行业标准，2026 年 3 月 1 日实施。[发布公告](https://wsbz.nhc.gov.cn/wsbzw/article/7/2025/10/40900281991864f40199c6eddf0a0038.html) · [官方 PDF](https://www.nhc.gov.cn/fzs/c100048/202509/2f3f7cce449145f8b361e70b3ed4ae9a/files/WS%20T%20872%E2%80%942025-20250930105429913.pdf) |

截至 2026 年 11 月 27 日，已查到 2026 版临床血脂**检测**指南和泛血管疾病等特定人群共识，未查到替代首批两份中国血脂**管理**指南的正式综合版。2024 年修订版高血压指南也涵盖家庭监测。首批操作要点定位到后发布的国家卫生健康委标准。[2026 版血脂检测指南](https://cs.medjournals.cn/article/en/doi/full/10.3760/cma.j.cn114452-20260213-00110) · [中国卒中学会共识发布页](https://www.csa-stroke.com/a1169.html) · [2024 年修订版高血压指南](https://pmc.ncbi.nlm.nih.gov/articles/PMC11937835/)

## 导入、审核与启动

1. 从官方来源保存 PDF 或 UTF-8 网页到本地。运行 `extract` 提取 PDF 物理页文字或 HTML 的标题、段落和表格行。扫描件需先获得可核对的文字层。提取文件可按需保存在忽略提交的 `.runtime`。
2. 按章节、指标和临床场景编写 JSON。参考 [首批待审稿](backend/knowledge_data/initial.json)。一条知识内保留风险分层、人群、条件、单位、目标及例外，并以原文核对。原文印刷页码与 PDF 物理页分开核对。无可靠定位时将 `page` 留空。
3. 从 `app` 运行以下命令。连接参数取自本机 `.env` 或当前环境。初次导入和草稿更新不会启用条目。重跑同一份 JSON 会跳过相同内容。

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) '.runtime')
$jiahePython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
if (-not (Test-Path $jiahePython)) { $jiahePython = (Get-Command python).Source }
if (-not $env:DATABASE_URL) {
    foreach ($line in Get-Content -LiteralPath '.env' -Encoding UTF8) {
        if ($line -match '^\s*DATABASE_URL\s*=(.+)$') { $env:DATABASE_URL = $Matches[1].Trim().Trim('"').Trim("'") }
    }
}
& $jiahePython -m backend.knowledge_import extract .runtime/source.pdf .runtime/source-text.json
& $jiahePython -m backend.knowledge_import import backend/knowledge_data/initial.json
& $jiahePython -m backend.knowledge_import list
& $jiahePython -m backend.knowledge_import list LDL
```

4. 人工逐条审核来源、内容、适用条件、章节页码和许可后，使用实际审核人和结论发布**已核对的文献版本**。一条不通过时先修正草稿，或以 `disable --entry` 撤回该草稿。发布新版本会停用同一来源的旧版本。已审核内容如需修改，在 JSON 中创建新版本，保留原文发布日，提交新版本审核。

```powershell
& $jiahePython -m backend.knowledge_import approve china-lipids-primary '基层版 2024 / 条目修订 1' --reviewer '填实际审核人' --note '填实际来源、适用条件和许可核对结论'
& $jiahePython -m backend.knowledge_import disable china-lipids-primary '基层版 2024 / 条目修订 1' --entry ldl-target-context
& $jiahePython -m backend.knowledge_import disable china-lipids-primary '基层版 2024 / 条目修订 1'
```

5. 关闭当前旧版后端窗口，再用 `powershell -ExecutionPolicy Bypass -File .\start-backend.ps1 -BuildWeb` 启动。Web 使用 `http://127.0.0.1:8000`，Android 模拟器使用 `http://10.0.2.2:8000`。登录后在小康输入「坏胆固醇是什么」「在家怎么量血压」，或比较已选报告。需要模型时点「询问 AI」并确认。报告解读的历史指标和相关健康背景分别选择。DeepSeek 配置沿用当前 `.env`。

## 小康回答与引用

1. 校验账号、成员、会话、所选报告与监督权限。先判定普通科普、个人档案、记忆、报告选择或计划任务。沿用现有档案源头、OCR 质量检查和健康计划统计。
2. 匹配指标编码、名称和别名，按类别、主题和可信适用条件筛选，再用 ngram 短语全文检索补充。排序、去重后默认取 4 条，`KNOWLEDGE_TOP_K` 可设为 1–5。仅文献和条目均已批准且启用时返回。查询或全文索引不可用时仍可回答。打开 `KNOWLEDGE_LOG=1` 只记录匹配数和时间。
3. 本地可以显示已审摘要或整理个人报告。用户授权 AI 后，后端发送相关的结构化结果、已算好的差值和百分比、获准的背景及知识证据。报告原件和原始 OCR 文本保留在本机。程序投影字段并清理已知身份信息，模型区分个人事实、指南依据、推测和缺失资料。
4. 使用 `[REPORT-…]` 和 `[KB-…]` 标记。服务器核对编号属于本次数据，并通过独立校对请求检查对应资料是否支持段落的数值、方向、适用条件及结论。伪造引用或不受支持的段落会修订后复审、被移除或回退到本地结果。没有知识命中时仍可使用通用科普。模型应明确一般信息的性质。
5. 返回 AI 结果前重新核对成员访问权、用到的报告和知识有效状态。消息读取时校验引用显示，原件下载接口另行核验当前授权。前端引用只用服务端提供的来源数据，点击标记可展开来源。

## 复验入口

```powershell
& $jiahePython backend/verify.py
# 在明确设置空的专用 JIAHE_TEST_MYSQL_URL 后，再运行同一命令复验 MySQL
& $jiahePython backend/verify_medical_analysis.py
& $jiahePython -m backend.verify_report_workflow
npm.cmd run build
# PLAYWRIGHT_MODULE 指向可用的 Playwright 或 playwright-core 模块
node scripts/verify-chat-ui.cjs
powershell -ExecutionPolicy Bypass -File .\build-android.ps1
```

首批条目在生产知识库导入后保持待审。测试中的发布发生在隔离数据库，不能作为正式临床审核记录。引用语义复核依赖模型判断，毕业答辩可安排人工抽查报告趋势、临床例外和风险分层。当前 CLI 由拥有数据库维护权限的操作者运行。

## 2026 年 11 月 27 日实测

| 项目 | 结果 |
| --- | --- |
| 旧业务数据迁移演练 | MySQL 8.0.45 核对 38 张表、623 行，报告原件同时按 SHA-256 校验 |
| 知识库与业务 | SQLite 和隔离 MySQL 工作流各通过 58 项，覆盖别名、全文检索、家庭授权、状态、版本、引用、重复导入和模型失败降级 |
| 报告分析、计划与设备 | 报告分析专项 43 项通过。另通过护理 4 项、计划新版 10 项、周计划 8 项、生活建议 7 项、Android 健康 7 项和 Apple 健康 6 项。原生接口校验通过 20 个合成响应 |
| 真实 DeepSeek | 仅使用公开知识和合成报告。两份 LDL-C 报告的比较返回了两条报告引用、一条知识引用，包含下降 0.7 mmol/L 和 20%。独立复核识别了引用编号有效但风险方向相反的测试结论 |
| 资料提取 | PDF、HTML 提取样本通过。《中国血脂管理指南（2023年）》官方 PDF 提取了 35 个物理页 |
| OCR 端到端 | 上传、确认和复诊导出通过。文字 PDF、PNG 和扫描 PDF 的数值分别识别正确 20/20、4/20 和 1/20 |
| Web 与 Android | Vue 类型检查和构建通过。浏览器通过聊天引用、报告选择与发送授权、OCR 校对、计划打卡与家庭切换回归。Android 调试 APK 构建通过，5 个 Gradle 单元测试通过。此次未运行真机测试 |

本机业务库已保存 4 份文献、7 条待审草稿。下一阶段优先完成人工审核，抽样核对更多实际问题和家庭切换，再扩展血糖及肝肾功能等类别。扫描件质量是体检报告演示的主要限制，可优先改善扫描件识别和人工校对流程。

## 工作区文件清单

| 范围 | 新增文件 | 修改文件 |
| --- | --- | --- |
| 后端与数据 | `backend/knowledge.py`、`backend/knowledge_import.py`、`backend/knowledge_data/initial.json`、`backend/assistant_evidence.py`、`backend/migrate_mysql.py` | `backend/main.py`、`backend/report_pipeline.py`、`backend/requirements.txt` |
| Vue 与 WebView | | `src/components/XiaokangChat.vue`、`src/components/MarkdownMessage.vue`、`src/markdown.ts`、`src/chat-layout.css` |
| 回归 | | `backend/verify.py`、`backend/verify_medical_analysis.py`、`scripts/verify-chat-ui.cjs`、`scripts/verify-report-task-ui.cjs` |
| 配置及说明 | `KNOWLEDGE_BASE.md` | `.env.example`、`start-backend.ps1`、`README.md` |

## 全文 RAG：导入完整指南或书籍

全文资料按 `KnowledgeDocument → KnowledgeChapter（标题树）→ KnowledgeChunk（原文片段）` 保存。PDF 片段记录物理页码、可提取的印刷页码和页面处理状态；HTML 片段记录章节路径、标题锚点和原页面链接。长段落按约 700 字拆分并保留约 100 字重叠。HTML 表格按表头逐行展开，保留表名、行名、单位和表后脚注；PDF 若发现扫描页、乱码或表格标题但行列关系不可靠，会将物理页码、印刷页码和原因记为待处理页，并从检索中排除。

每个文献版本记录来源标识、文献名、机构/作者、版本、发布日期、来源链接、使用权限和 SHA-256。相同文件哈希再次导入只返回已有记录；同一来源标识和版本换了文件会被拒绝，需使用新版本，旧消息里的引用快照不会被改写。原文件和模型缓存默认写入被 Git 忽略的 `.runtime/knowledge_sources` 与 `.runtime/embedding_models`。

检索使用 MySQL `ngram` 全文索引、中文双/三字词项和本地向量的倒数排名融合；SQLite 演示库使用相同中文词项算法。默认本地模型是 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`（384 维，FastEmbed/ONNX，不访问远程推理 API），可跨中文查询和英文原文。小型双语医学词表只扩展查询词，不从 7 条人工草稿读取别名或分类；向量参与有原文词项支持的候选排序，证据词不足时不单靠向量生成引用。模型或向量建库暂不可用时仍可全文检索，并在聊天结果标注当前模式。公共索引只收录医学文献原文。

### 批量导入

准备 PDF 或 UTF-8 HTML 文件。批量清单是 JSON 数组，`file` 路径相对清单所在目录；其余字段与单文件导入参数相同：

```json
[
  {
    "file": "sources/new-guide.pdf",
    "source_key": "my-guideline",
    "title": "指南完整书名",
    "publisher": "发布机构或作者",
    "version": "发布日期或版本号",
    "published_on": "2026-01-01",
    "url": "https://official.example.org/publication",
    "rights": "许可名称、允许用途和必要署名"
  }
]
```

在项目根目录运行以下单文件命令；如需批量，改用 `import-batch manifest.json`。`DATABASE_URL` 从 `.env` 读取，已设置环境变量时沿用当前目标数据库：

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) '.runtime')
$jiahePython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
if (-not (Test-Path $jiahePython)) { $jiahePython = (Get-Command python).Source }
if (-not $env:DATABASE_URL) {
    foreach ($line in Get-Content -LiteralPath '.env' -Encoding UTF8) {
        if ($line -match '^\s*DATABASE_URL\s*=(.+)$') { $env:DATABASE_URL = $Matches[1].Trim().Trim('"').Trim("'") }
    }
}
& $jiahePython -m backend.knowledge_import import-document 'D:\MedicalSources\new-guide.pdf' `
    --source-key my-guideline --title '指南完整书名' --publisher '发布机构或作者' `
    --version '2026版' --published-on 2026-01-01 `
    --url 'https://official.example.org/publication' `
    --rights '按原件许可填写允许用途与署名要求'
```

### 查看与审核

```powershell
& $jiahePython -m backend.knowledge_import list
& $jiahePython -m backend.knowledge_import status my-guideline '2026版'
& $jiahePython -m backend.knowledge_import rebuild-index my-guideline '2026版'
& $jiahePython -m backend.knowledge_import approve my-guideline '2026版' --reviewer '实际审核人' --note '核对了来源、许可、适用范围和页面问题'
& $jiahePython -m backend.knowledge_import enable my-guideline '2026版'
& $jiahePython -m backend.knowledge_import disable my-guideline '2026版'
& $jiahePython -m backend.knowledge_import rebuild-index my-guideline '2026版' --force
```

导入后的版本默认为待审且停用。必须逐文献版本确认原件和许可，再使用真实审核人记录 `approve`；审核通过后可 `enable`。停用整份版本用 `disable source_key version`，停用单条旧人工条目可加 `--entry entry-key`。重建索引不会自动审核或启用。PDF 扫描页需提供有权使用且可核验的 OCR 文字层，表格页需人工核对行列关系；`status` 会列出未能可靠处理的位置和原因。

### 完整文档样本与验收记录

OpenStax 当前网页所列 2e 许可另外限制生成式 AI 摄取，因此此处采用 The Open Book Project 明确标为 CC BY 4.0 的完整适配版本（基于 OpenStax 旧 CC BY 4.0 来源提交）。WHO 指南保留 CC BY-NC-SA 3.0 IGO 条件。原始文件保存在本机忽略目录。正式 MySQL 的全文版本目前均待审、停用。验收临时库使用独立审核状态。

| 来源与版本 | 权限与出处 | 页面 / 结构 | 原文片段 | 可检索 / 向量 | 待处理位置 |
| --- | --- | ---: | ---: | ---: | --- |
| WHO《Guideline for the pharmacological treatment of hypertension in adults》，2021 / ISBN 978-92-4-003398-6 | WHO；CC BY-NC-SA 3.0 IGO；[出版记录](https://www.who.int/publications/i/item/9789240033986) | 61 个物理页；102 个章节路径 | 313 | 308 / 304 | 物理页 2、12、61 文本层过少；物理页 17（印刷页 5）表格行列关系不可核验 |
| WHO《成人高血压药物治疗指南》，2022 中文译本 / ISBN 978-92-4-006114-9 | WHO；CC BY-NC-SA 3.0 IGO，译文附 WHO 免责声明；[中文出版记录](https://www.who.int/china/zh/publications-detail/9789240033986) | 54 个物理页；93 个章节路径 | 158 | 143 / 137 | 物理页 1、2、3、12、54 文本层过少；页 15（印刷页 3）、33–36（印刷页 21–24）疑似乱码；页 17（印刷页 5）表格行列关系不可核验 |
| Anatomy & Physiology 2e，Open Book Project 适配版，源提交 b0058a743b | CC BY 4.0；[完整教材页面](https://open-book-project.github.io/textbooks/science-textbooks/anatomy_physiology_2e/index.html)、[许可说明](https://open-book-project.github.io/about.html) | 30 个 HTML 正文页（28 章及前言、术语表）；2,038 个章节路径 | 8,386 | 8,386 / 8,341 | 0 |
| 2023 Chinese guideline for lipid management，2023-08-29，DOI 10.3389/fphar.2023.1190934 | CC BY 4.0，根据 Europe PMC JATS 的文本挖掘许可。从出版 XML 生成本地 HTML。[出版原文及许可](https://pmc.ncbi.nlm.nih.gov/articles/PMC10498001/) | 86 个正文节、13 张表，从标题树生成 89 个章节路径。HTML 通过节锚点定位 | 428 | 428 / 428 | 0 |

使用 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` 在本机完成 9,210 个片段的 384 维向量建库，索引版本 `fulltext-rag-v5`。全文资料共有 9,285 个片段，其中 9,265 个可检索。20 个片段因页面问题排除，另有 55 个短片段保留词项检索。MySQL 原生 `ngram`、本地向量召回和 SQLite 开发环境均已实际验证。

验收提问、预期出处和实际引用：

| 场景 | 问题 | 预期出处 | 实际命中与引用 |
| --- | --- | --- | --- |
| 指南正文（原草稿未覆盖） | WHO 成人高血压确诊后，建议最迟多久启动药物治疗？ | WHO 中文版第 1 章，印刷页 6 | 命中第 1 章，物理页 18 / 印刷页 6；原文写明确诊后 4 周内启动，引用 `[KB-26730]` |
| 口语改写 | 确诊了高血压以后，通常要等多久才吃上降压药？ | 同一 WHO 中文版第 1 章 | 仍命中物理页 18 / 印刷页 6，引用 `[KB-26730]` |
| 相似术语 A | 心动周期里的舒张期，血液如何从心房流入心室？ | Open Book 第 19 章 19.3 Cardiac Cycle | 命中 `Phases of the Cardiac Cycle`，引用 `[KB-23037]` |
| 相似术语 B | 动脉血压表示的收缩压和舒张压分别指什么？ | Open Book 第 20 章 20.2 Components of Arterial Blood Pressure | 命中 `Systolic and Diastolic Pressures`，引用 `[KB-23284]`；章节路径区分第 19、20 章 |
| 表格单位 / 人群 | 健康年轻人静息时骨骼肌的血流量是多少，单位是什么？ | Open Book 第 20 章 20.4 血管系统稳态调节中的血流表 | 命中表格；保留适用人群 “healthy young individual”、`Resting (mL/min)` 表头及骨骼肌行 `1200`，引用 `[KB-23368]` |
| 文献未覆盖 | 我感冒发热后应该自己吃哪种抗生素？ | 无 | 返回本地未找到依据，不生成 `[KB-…]` |
| 仅停用版本能回答 | WHO 成人高血压确诊后，建议最迟多久启动药物治疗？ | WHO 中文版本可回答，但该版本已停用 | 临时停用 WHO 版本后返回无来源，不生成 `[KB-…]` |

上述 MySQL 检索验收在事务内临时启用候选，随后回滚。隔离 SQLite 演示库启用了 WHO 中文版和 CC BY 4.0 教材。用其临时副本验证了聊天接口、PDF 文件和物理页图、停用后新旧消息的区别，以及合成报告解读同时引用 `[REPORT-990]` 和 `[KB-26730]`。跨成员提交该报告被拒绝。查阅 MySQL 中的 10 条历史消息引用快照，现有权限允许访问的旧消息仍定位到 `[REPORT-010]`。

### 本机演示

后端运行时可直接访问 `http://127.0.0.1:8001/`，登录后进入「小康」。演示账号中已保存「全文知识库演示」对话，两条回答均由本地问答实际生成。可以发送上表的口语改写题、表格题，或粘贴带参考范围的体检报告文字。演示库已对照导入开放许可血脂指南，粘贴报告的本地整理在「相关医学文献」展示命中出处。点答案中的 `[KB-…]` 打开来源。PDF 引用可打开对应物理页，也可在聊天内展开原文页图。

如需重新启动已建好的本机 SQLite 演示库，在 `app` 目录运行：

```powershell
$env:DATABASE_URL = 'sqlite:///' + (Resolve-Path '.runtime/rag-demo-20261130.sqlite').Path.Replace('\', '/')
$env:DATA_DIR = Join-Path (Get-Location).Path '.runtime/rag-demo-data'
$env:PYTHONPATH = (Resolve-Path '.runtime').Path
$env:OCR_WORKER = '0'
$env:HF_HUB_OFFLINE = '1'
$jiahePython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
& $jiahePython -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

### 体检报告检索与回归

报告入口优先使用人工确认值及可信 OCR 的异常项目，将标准名、缩写、临床术语、提问重点及年龄、性别形成多个本地检索式。报告值只进入医学解读的证据上下文。召回使用 MySQL 全文索引、词项和向量余弦相似度。第二阶段按指标在片段及章节中的直接覆盖、临床内容、文献主题、适用人群重排。当前规则版本 `clinical-evidence-v1`，实测阈值 `0.70`，为拒收分数。

| 合成或去标识验收输入 | 验收结果 |
| --- | --- |
| 46 岁男性，LDL-C、Lp(a)、ApoE 超范围，简短提问或显式列指标 | 前四条均来自血脂指南的 LDL-C 靶点、Lp(a)、总体风险及参考标准章节。ApoE 浓度缺少直接证据，基因检测段及小而密 LDL 片段不当作对应项目 |
| 成人血压报告 | 命中成人高血压指南。灾难、妊娠及教材复习题等特殊场景被排除 |
| 儿童血压报告、ALT 报告 | 当前语料没有相应用途的文献，返回证据不足。成人治疗参考值及他汀不良反应段落不用于此处 |
| 空腹血糖报告 | 可用通用生理资料，同时提示未找到针对空腹血糖指标的直接依据 |
| 通过现有报告聊天接口调用 DeepSeek | 用独立临时库的合成档案复现报告数值和同成员历史。验证生成答案引用 `[REPORT-091]`、`[REPORT-090]` 和 `[KB-26894]`，标注 OCR、比较限制及 ApoE 证据缺口 |

设置 `KNOWLEDGE_DEBUG=1` 后，诊断日志写入本机 `.runtime/rag-debug.jsonl`，按大小轮转。用同一 `trace_id` 查看脱敏后的原始问题、检索词、候选和评分、实际发给模型的结构化上下文及最终引用。调试日志包含报告数值，默认关闭。报告只有在现有 AI 授权流程允许时才发送给模型。

上传方式、文件格式和病历夹位置属于应用操作问题，由本地直接答复。带有项目、结果、参考范围等报告表头的粘贴文字会尝试恢复指标行，符合质量要求的读数进入报告检索。粘贴文字经用户选择 AI 回答后，仅发送结构化读数和允许的文献上下文。没有关联归档原件的粘贴报告不生成 `[REPORT-…]` 引用。

## 2026 年 11 月 30 日生产库复查

生产 MySQL 中已有血脂管理指南全文、WHO 高血压指南及开放教材索引，文献与条目全部处于草稿或停用状态。检索过滤后可用片段为零。较早验收使用了临时启用的事务或独立 SQLite 库，因此验收命中时，实际服务仍可能找不到文献。

本地毕业设计环境已启用来源和许可核验通过的版本。此类文献标为 source_verified，并在记录中注明原始来源、许可与核验者。人工逐条审核仍可用 approve 另行记录。首批人工草稿保持待审。

| 文献 | 可检索范围与定位 |
| --- | --- |
| [2023 中国血脂管理指南](https://pmc.ncbi.nlm.nih.gov/articles/PMC10498001/) | 428 个片段，含 LDL-C、Lp(a)、ASCVD 风险分层及治疗目标。包含 13 张原文表，可按章节锚点跳转。原刊使用文章号。 |
| [WHO 成人高血压药物治疗指南中文版](https://iris.who.int/bitstream/handle/10665/364488/9789240061149-chi.pdf) | 按物理页码定位 PDF。与启动治疗有关的数值按治疗条件处理。 |
| [Anatomy and Physiology 2e 开放适配版](https://open-book-project.github.io/textbooks/science-textbooks/anatomy_physiology_2e/index.html) | 完整章节索引，用于基础生理和术语解释。 |
| [英国胃肠病学会成人疑似肝病评估指南 2026](https://www.bsg.org.uk/BSG/media/BSG-Media/PDFs/gutjnl-2026-339875.pdf) | 25 页全文，172 个可检索片段。6 个文字层未能可靠保留表格行列的页面保留原件和物理页定位，相关片段暂停召回。文末参考书目不作为指南正文召回。 |

重排序仍使用 0.70 的门槛。对异常指标分别召回，再做组合风险和异常关联检索。选中的证据带有适用范围和证据类型，实验室参考范围始终来自该次报告。旧报告向模型提供检测日期和距解读的天数。

进入「我的 → 设置 → RAG 检索调试」。档案管理者可以测试文字或关联报告、查看每路查询、文献片段、相似度、评分、过滤原因及完整证据上下文。默认在本机预览。勾选调用模型时可对照实际回答及最终引用。该页面不读取或分享其他账号的 JSONL 日志。

首次部署时，在全文原件完成导入后，由操作者按对应许可核验并明确启用。

~~~powershell
& $jiahePython -m backend.knowledge_import enable-verified-originals backend/knowledge_data/verified_sources.json --verifier '记录实际来源核验者'
& $jiahePython -m backend.verify_rag_relevance
& $jiahePython backend/verify_medical_analysis.py
~~~

回归集在 backend/knowledge_data/rag_report_cases.json。它覆盖血脂、成人血压、空腹血糖、肝酶、肾功能和儿童血压，检查期望文献集合、误召回、证据类型、虚假引用、年龄与报告日期、正常数值利用和危险用药指令。合成语料中 6 条期望片段全部召回，无额外结果，12 个预期检测值均进入模型上下文。这些结果用于软件回归。

生产语料抽测识别了 LDL-C 与 Lp(a) 的危险分层证据，命中成人血压和肝酶对应指南。一次真实 DeepSeek 合成血脂报告验收引用了 1 条合成报告及 4 条真实检索片段，通过报告数据一致性与引用来源检查。现有生产语料未能提供载脂蛋白 E 浓度、空腹血糖和肌酐的直接证据。实际知识库覆盖按这些指标分别报告。

## 引用显示与报告核对

聊天正文用「文献 1」等链接替代内部编号。点开可核对文献名称、年份、章节、可用页码和原文片段。网页按章节定位，扫描 PDF 可打开对应页。检索覆盖信息放在可展开的证据说明中。一般医学知识可以作为补充，具体临床界值、个人风险分层、诊断和用药判断按更严格的证据要求处理。

数值校验逐句绑定引用。具体阈值会检查证据类别、指标、数值和单位，语义复核进一步检查人群、适用条件、因果与结论强度。报告参考区间以该次实验室提供的范围为准。等价单位按指标换算，百分比变化和百分点差值分别核对。脂蛋白(a) 的质量浓度可在 mg/L 和 mg/dL 之间换算，质量浓度与 nmol/L 分开处理。[血脂管理指南](https://pmc.ncbi.nlm.nih.gov/articles/PMC10568545/)

合成回归新增血常规、甲状腺功能、血常规历史比较和范围边界案例。运行 `python -m backend.verify_rag_relevance` 可验证；样例见 `backend/knowledge_data/rag_report_cases.json`。生产语料另行抽测，当前血常规样例命中血红蛋白资料，血小板及甲状腺样例缺少直接适用的文献。

## 图片、PDF 与文字报告的一致性

图片和 PDF 原先在云端转录后进入自动任务。该任务会改写上传附言，加入「主要发现」或短段优先的指令，并在初段通过单独复核后仅复核剩余部分。粘贴报告另组上下文，未使用同样的成员历史和授权档案选项。两条分析路径使用的 DeepSeek 模型、`max_tokens=8192`、思考开关及 reasoning 设置相同。图片与 PDF 的转录属于独立请求，使用 `max_tokens=7500` 和表格 JSON。

当前三个入口均先形成结构化报告，再使用统一准备和医学分析流程。请求包括全部已确认指标、质量合格的未确认读数及其来源、获准使用的成员历史或档案背景、以及按照相同门槛选出的医学文献。RAG 分别查询超范围项目、参考范围内的临界项目及相关组合。相近参考边界用于辅助检索。医学风险应结合适用文献和个人情况判断。流式输出仍可提前展示已核对的初段，最终会复核整个草稿。

管理员可在「我的 → 设置 → RAG 检索调试」展开「完整模型请求与参数」，对比系统提示、数据、文献和生成设置。默认只做本机预览。诊断请求不包含接口密钥，不发送粘贴报告原文。上传、粘贴和选择档案时，相关历史和健康背景沿用各自独立的可选授权。

输入一致性回归位于 `backend/verify_medical_analysis.py`。它验证合成报告经 PNG、PDF 与粘贴进入正式接口后的全部读数、临界提示、异常类别、授权历史与档案目标、RAG 文献、完整生成请求和答案。回归模拟模型端，另用真实 DeepSeek 识别同一组合成 PNG 和 PDF，两个入口均正确提取了 6 项测量和报告日期。

真实文献库与 DeepSeek 的合成报告抽测同时召回血脂关联和肝酶临界项的证据。最终回答引用 4 条实际召回的文献，包含临界项、生活管理和复查方向，通过数值和引用核对。

## 真实报告的个性化解读与耗时

用户授权使用测量记录时，旧报告之前的指标和报告后的已确认测量分别进入上下文，并保留各自日期和检测条件。后续同日记录互相矛盾时标注冲突，该日数值不参与趋势计算。计划和自述按原权限提供，并保留来源与状态。医学原文保留支持结论所需的片段，符合门槛的总体风险评估章节可作为补充证据。

同一文献或报告编号的数字前导零会在核验前归一。报告草稿仍使用 DeepSeek 的推理模式，全文复核使用轻量结构化请求。可提前展示的首段独立并行核验，未通过的草稿仍不直接展示。复核仅对具体不实或不安全的结论提出修改意见，必要时修订并再次核对。
