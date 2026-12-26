# 基于 GraphRAG 的招聘信息智能问答系统

本科毕业设计配套的可运行系统。以招聘领域知识图谱为核心，提供**知识图谱构建、GraphRAG 可溯源问答、图谱维护、运营反馈与推荐**四大模块，前后端一体，开箱即可运行。

- 前端：Vue 3（本地 vendor，免构建）+ Canvas 力导向图
- 后端：FastAPI + Pydantic v2
- 图数据库：Neo4j（可选镜像，未启动时自动降级为内存图）
- 大数据处理：MapReduce 两阶段并行（Hadoop Streaming 脚本 + multiprocessing 本地实现）
- 大模型：通义千问 Qwen（DashScope OpenAI 兼容接口，未配置 Key 时降级为离线证据拼装）

## 在线体验与文档

- [成果展示主页](https://18063726648-lang.github.io/)
- [在线演示（静态只读快照）](https://18063726648-lang.github.io/demo/)
- [在线接口文档（只读，含 OpenAPI JSON 下载）](https://18063726648-lang.github.io/api-docs/)

在线页面无需启动后端；实时问答、图谱重建、增删改等完整功能需按第 1 节在本地运行。

## 1. 快速开始

环境要求：Python 3.10+（推荐 3.12）。默认零外部依赖即可跑通（无需 Neo4j、无需 API Key）。

```powershell
cd graphrag-recruit\backend
pip install -r requirements.txt
python run.py
```

启动后在本机浏览器打开 `http://127.0.0.1:8000`。首次启动若图谱为空，会自动完成一次知识图谱构建（约数秒）。

也可用命令行单独构建：

```powershell
python build_kg.py                # 默认并行构建 + 实体对齐（示例语料）
python build_kg.py --serial       # 串行构建（对照实验用）
python build_kg.py --no-align     # 关闭实体对齐
python build_kg.py --use-llm      # 启用 Qwen 少样本抽取（需 API Key）
python build_kg.py --source real  # 使用真实招聘数据建图（见 3.5 节）
```

## 2. 可选外部组件配置

均为环境变量，不配置时自动降级，不影响系统运行。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `NEO4J_ENABLED` | `auto` | `auto` 尝试连接、失败降级；`on` 强制启用；`off` 关闭 |
| `NEO4J_URI` | `bolt://127.0.0.1:7687` | Neo4j Bolt 地址 |
| `NEO4J_USER` / `NEO4J_PASSWORD` | `neo4j` / `neo4j` | 账号密码 |
| `DASHSCOPE_API_KEY` | 空 | 配置后启用 Qwen 生成答案与少样本抽取 |
| `QWEN_MODEL` | `qwen-plus` | 模型名 |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `200` / `40` | 文本分块参数 |
| `ALIGN_SIM_THRESHOLD` | `0.72` | 实体对齐相似度阈值 |
| `EVIDENCE_BUDGET` / `PATH_MAX_HOPS` | `10` / `3` | 证据条数上限 / 路径最大跳数 |
| `ANSWER_MIN_CONFIDENCE` | `0.28` | 低于该置信度拒答 |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | 服务监听地址 |

```powershell
# 示例：接入 Neo4j 与 Qwen
$env:NEO4J_ENABLED="on"
$env:DASHSCOPE_API_KEY="sk-xxxx"
python run.py
```

## 3. 功能模块

### 3.1 知识图谱构建
- 文档入库 → 句子感知分块（带重叠）→ MapReduce 两阶段（文档词频/IDF 统计、文本块 TF-IDF 评分）→ 协同知识抽取（字段模板 + 句式模板 + 规则约束 + 少样本提示）→ 三元组校验去重 → K-Means 实体对齐 → PageRank/Apriori 补充关系 → 落盘与 Neo4j 同步。
- 本体：10 类实体（Job/Company/Skill/Salary/Candidate/Process/Rule/Industry/City/Education），14 类关系（含 domain/range 约束校验）。

### 3.2 GraphRAG 智能问答
- 三路证据检索：**实体详情**（实体链接后取属性与相邻关系）、**关系路径**（最多 3 跳路径）、**社区摘要**（标签传播社区 + 统计摘要）。
- 实体链接走**倒排索引**（规范名/别名 + jieba token + 字符 bigram 到实体 id），候选从全量 1.3 万收窄到数百后再算相似度，问答时延从秒级降到百毫秒级。
- 意图识别为关键词规则 + **语义兜底**（无关键词命中时按高分链接实体类型反推意图）；支持**对比问答**（"A 和 B 哪个薪资更高"自动生成并排对比证据）与**轻量多轮**（"那它的薪资呢？"按 user_id 复用上一轮实体做指代消解）。
- 证据融合排序：相关性 0.50 + PageRank 0.30 + 通道先验 0.20，重编号为 `E1..En`。
- 溯源校验：答案中的 `[En]` 引证与证据集合比对，非法引证剔除；数值型答案与证据数字交叉校验。
- 低置信拒答：实体链接分低于 0.50 或综合置信度低于阈值时明确拒答并给出原因。

### 3.3 图谱维护
- 实体/关系增删改查；属性冲突检测；子图查询与一跳/多跳扩展；只读 Cypher 查询（`MATCH ... RETURN` 形式）；本体结构查看。

### 3.4 运营反馈与推荐
- 问答日志（JSONL）、准确率反馈、错例回流；运营指标看板（提问量、拒答率、平均时延、平均置信度）。
- 推荐：Item-CF 协同过滤 + 技能匹配 + Apriori 技能关联规则三路融合，支持冷启动降级。

### 3.5 真实数据接入（人工智能招聘大数据.xlsx）

系统支持将真实招聘数据接入同一套构建流水线。原始数据为约 0.59GB 的 xlsx（21 列，含职位描述长文本），受 Excel 单表 1,048,575 行上限约束，共 **1,048,575 条真实招聘记录**。

**第一步：流式转换 xlsx → JSONL**（一次性，本机实测 217 秒）

```powershell
cd graphrag-recruit\backend\tools
python import_excel.py "C:\Users\郭家豪\Desktop\人工智能招聘大数据.xlsx" ..\data\real
```

采用两遍流式解析避免大文件内存溢出：第一遍将 sharedStrings.xml 逐条写入 SQLite 暂存（约 190 万条共享字符串）；第二遍对 sheet 数据逐行 `iterparse`，边解析边规范化（Excel 序列号日期转换、"招聘类别"列错位修复），输出 `data/real/jobs.jsonl`（约 1.76GB）与数据画像 `profile.json`。

**第二步：真实数据建图**

```powershell
cd ..\..
python build_kg.py --source real              # 默认抽样 8000 职位、抽取前 2500 篇文档
python build_kg.py --source real --real-jobs 12000 --extract-docs 4000   # 可调规模
```

构建策略（原始 105 万行全量建图在单机内存不可行，采用"**结构化全量映射 + 文本抽样抽取**"）：
- 全量结构化字段直接映射三元组：企业-发布-职位、职位-位于-城市、职位-提供-薪资、职位-学历要求-Education、企业-属于-行业（行业经脏值清洗），这一步不经过文本抽取，保证覆盖率；
- 从真实语料抽样 N 个职位（默认 8000，**按工作城市分层的水塘抽样**、seed=42 可复现，样本城市分布与全量语料一致）作为图谱职位实体；
- 薪资口径统一归一为"元/月"：最低值 ≥10 万的记录判定为年包混入并折算（÷12），避免聚合时年薪/月薪量纲混杂；
- 抽取文档子集（默认 2500 篇，取描述最长的职位）走完整 MapReduce → 知识抽取流水线，产出职位-要求-技能等文本推断关系；
- 技能识别使用词表扫描（270+ 技能词典，覆盖编程语言/前后端/大数据/AI 大模型/云原生/测试安全/设计产品/运营职能），Apriori 在 5500+ 事务上挖掘技能关联规则；
- 保留招聘流程、求职者演示数据作为种子语料，保证流程问答与个性化推荐可演示。

实测构建结果（8 核笔记本，约 139 秒）：**14,047 实体 / 69,637 关系**，实体分布：企业 5,648、职位 6,623、城市 638、薪资 510、行业 343、技能 254；Apriori 挖掘 5,775 事务产出 12 条规则（如 MySQL→SQL 置信度 0.998、机器学习→Python 置信度 0.64）。

**第三步：验证**

```powershell
python tools\test_real_qa.py    # 7 类真实数据问答（技能/薪资/学历/推荐/流程/统计/拒答）
python tools\eval_qa.py         # 54 题量化评测（34 基础 + 20 标注集，含答案命中率，输出 JSON 报告）
python smoke_test.py            # 32 项端到端冒烟测试
```

前端"文档与构建"页签的"语料来源"下拉可切换 sample / real 并触发重建；`/api/qa`、`/api/benchmark/mapreduce?source=real` 等接口同步支持真实语料。

## 4. 目录结构

```
graphrag-recruit/
├── README.md
├── backend/
│   ├── run.py                  # 服务启动入口
│   ├── build_kg.py             # 命令行构建入口（--source sample/real）
│   ├── smoke_test.py           # 端到端冒烟测试（32 项检查）
│   ├── requirements.txt
│   ├── tools/
│   │   ├── import_excel.py     # 超大 xlsx 两遍流式转换 → JSONL（真实数据入库）
│   │   ├── test_real_qa.py     # 真实数据 7 类问答验证
│   │   └── eval_qa.py          # 问答链路量化评测（34 题标注集）
│   ├── app/
│   │   ├── main.py             # FastAPI 应用、静态前端挂载、首启自动构建
│   │   ├── api.py              # 全部 REST 接口
│   │   ├── config.py           # 路径、连接、算法阈值
│   │   ├── ontology.py         # 招聘本体（实体/关系/词表）
│   │   ├── textproc.py         # 分块、分词、字段解析、TF-IDF
│   │   ├── mapreduce.py        # MapReduce 两阶段并行与加速比实验
│   │   ├── extractor.py        # 协同知识抽取与三元组校验
│   │   ├── align.py            # K-Means 实体对齐 + 名称包含规则
│   │   ├── store.py            # 内存图谱存储（索引化，状态持久化）
│   │   ├── neo4j_store.py      # Neo4j 镜像（失败自动降级）
│   │   ├── rank.py             # PageRank 与证据融合排序
│   │   ├── qa.py               # 三路证据检索、置信度、拒答
│   │   ├── llm.py              # Qwen 调用、引证校验、离线答案拼装
│   │   ├── realdata.py         # 真实招聘数据适配器（抽样/清洗/文档与三元组生成）
│   │   ├── recommend.py        # Item-CF、Apriori、推荐融合
│   │   ├── ops.py              # 日志、反馈、错例、运营统计
│   │   └── build.py            # 构建流程编排
│   ├── hadoop/
│   │   ├── mapper.py           # Hadoop Streaming Mapper
│   │   └── reducer.py          # Hadoop Streaming Reducer
│   └── data/
│       ├── sample_docs/        # 19 篇种子语料（职位/企业/流程/规范/求职者/行业）
│       ├── real/               # 真实数据：jobs.jsonl（105 万行）、profile.json
│       ├── state/              # 图谱状态、构建报告、推荐交互
│       └── logs/               # 问答日志
└── frontend/
    ├── index.html              # 单页应用（四页签）
    └── vendor/vue.global.prod.js
```

## 5. 主要接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查（图后端、LLM 模式、节点/边数） |
| POST | `/api/build` | 触发构建（并行/串行、是否对齐、是否用 LLM、语料来源 sample/real） |
| GET | `/api/build/report` | 最近一次构建报告 |
| GET | `/api/benchmark/mapreduce` | MapReduce 串行/并行加速比实验 |
| POST | `/api/qa` | 智能问答（返回答案、证据、引证、置信度、时延） |
| GET | `/api/logs` | 问答日志 |
| POST | `/api/feedback` | 提交准确性反馈 |
| GET | `/api/feedback/wrong-cases` | 错例回流列表 |
| GET | `/api/stats` | 运营统计指标 |
| GET | `/api/ontology` | 本体结构 |
| GET | `/api/graph` | 图谱可视化数据 |
| GET | `/api/graph/subgraph` | 子图查询（多跳扩展） |
| GET | `/api/graph/entity/{id}` | 实体详情 |
| GET/POST/PUT/DELETE | `/api/entities` | 实体维护 |
| POST/PUT/DELETE | `/api/relations` | 关系维护 |
| GET | `/api/conflicts` | 属性冲突检测 |
| POST | `/api/graph/cypher` | 只读 Cypher 查询 |
| GET/POST/DELETE | `/api/docs` | 文档管理 |
| GET | `/api/recommend` | 职位推荐 |
| POST | `/api/interactions` | 记录交互 |
| GET | `/api/candidates` | 候选人列表 |
| GET | `/api/skill-rules` | 技能关联规则（Apriori） |

在线只读接口文档（含 OpenAPI JSON 下载）：<https://18063726648-lang.github.io/api-docs/>。

完整交互式文档需先按第 1 节启动本地后端，再在**本机**浏览器访问 `http://127.0.0.1:8000/docs`。`127.0.0.1` 指向当前电脑，不能作为公网链接从 GitHub 直接访问。

## 6. 验证与实验

```powershell
cd graphrag-recruit\backend
$env:PYTHONIOENCODING="utf-8"
python smoke_test.py
```

冒烟测试覆盖：图谱构建、分块、实体对齐、Apriori、7 类问题问答与溯源、数值校验、低置信拒答、候选人、推荐、图谱 CRUD、冲突检测、MapReduce 加速比，共 32 项检查。冒烟测试使用独立状态目录 `data/state_smoke`（`GRAPH_STATE_DIR` 环境变量），不会污染 `data/state` 下的正式图谱。

量化评测（真实图谱，54 题 = 34 基础 + 20 标注集，报告写入 `data/logs/eval_report.json`）：

```powershell
python tools\eval_qa.py
```

基础评测集覆盖意图识别、可答应答、超纲拒答、引用合法性、数值溯源；标注集覆盖**答案命中率**（按标准答案词匹配）。当前实测指标：**意图识别准确率 1.0、可答应答率 1.0、超纲拒答正确率 1.0、引用合法率 1.0、数值溯源通过率 1.0、答案命中率 1.0、平均置信度 0.833、平均时延 149ms**（14,047 实体规模，含预热后的稳态测量，较优化前 1282ms 提速约 8.6 倍）。

加速比实验（页面"文档与构建"页签或接口）：4 进程、语料复制 10 份（约 380 文档 / 1840 块）时，串行计算约 1.11s，并行计算约 0.75s，计算阶段加速比 ≈ 1.49，含进程启动的总加速比 ≈ 1.12。小语料下进程启动开销占比高，加速比随语料规模增长而提升。

## 7. 降级策略

| 组件 | 正常模式 | 降级行为 |
| --- | --- | --- |
| Neo4j | 图谱同步写入并支持 Cypher 查询 | 未连接时使用内存图，接口与页面功能不受影响，健康检查显示 `memory` |
| Qwen | 生成自然语言答案、少样本抽取 | 未配置 Key 时使用离线证据拼装器，答案仍带 `[En]` 引证与溯源信息 |

## 8. 已知限制

- 离线模式答案为证据结构化拼装，表达自然度弱于 Qwen 在线生成。
- 本地 MapReduce 为多进程模拟，不等价于真实 Hadoop 集群；`hadoop/` 下提供 Streaming 脚本用于集群环境。
- 实体对齐以字符 n-gram TF-IDF + K-Means 为主，同名异地企业通过城市一致性校验避免误合并；技能缩写通过同义词表（ml/nlp/cv 等）扩展链接，跨语言/语义级同义（如 "MySQL" 与 "关系型数据库"）仍依赖规则补充。
- Cypher 查询仅接受只读 `MATCH ... RETURN` 语句。
- 候选人（Candidate）维度为 3 个演示种子：招聘方语料天然不含求职者数据，推荐与"求职者具备技能"问答仅作链路演示。
- 真实数据源为 xlsx，受 Excel 单表 1,048,575 行上限约束（原文件本身已被截断，非本系统限制）；单机内存无法对 105 万行全量建图，采用"结构化全量映射 + 文本抽样抽取"策略，图谱规模可通过 `--real-jobs` / `--extract-docs` 调节。
- 后端所有 REST 接口无认证/鉴权中间件，`/api/build`（重建图谱）、`/api/interactions`（毒化推荐矩阵）、`/api/entities`（增删改）等敏感端点在 localhost 演示可接受，公网部署必须补充 Token 校验与权限控制。
