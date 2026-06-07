# 智能文档问答 Agent原型

## 项目简介

### 项目背景

智能文档问答 Agent原型是一个面向单文档 PDF 问答验收与课堂演示的后端系统，核心目标不是做通用知识库平台，而是把一份企业/财务类 PDF 文档稳定地走完“导入、解析、切片、检索、回答、展示依据、评估”的完整闭环。

从当前代码可以确认，项目重点围绕以下难点展开：

- 扫描件或复杂版式 PDF 的解析与降级处理，依据 `app/ingest/pdf_parser.py`、`app/ingest/mineru_parser.py`、`app/ingest/pypdf_fallback.py`
- 表格内容的结构化切分与问答，依据 `app/ingest/parser_utils.py`、`app/ingest/chunker.py`
- 检索结果与最终答案的一致性展示，依据 `app/services/query_service.py`、`app/answer/generator.py`、`web/index.html`
- 无依据时的拒答与人工复核提示，依据 `app/guardrail/checker.py`
- 面向演示的固定题集评估，依据 `scripts/run_eval.py`、`data/eval/sample_assignment_questions.json`

### 项目目标

项目当前代码体现出的目标如下：

- 支持上传 PDF 并生成唯一 `document_id`，依据 `app/api/import_router.py`、`app/services/import_service.py`
- 优先使用 MinerU 解析 PDF，失败时明确回退到 PyPDF，依据 `app/ingest/pdf_parser.py`
- 将正文与表格统一切分为可检索 chunk，并保留页码、块类型、表格层级等元数据，依据 `app/ingest/chunker.py`
- 使用 `BGE-M3 -> Milvus -> BGE-reranker -> LLM + citations` 完成问答主链，依据 `app/retrieve/embedder.py`、`app/retrieve/milvus_store.py`、`app/retrieve/reranker.py`、`app/answer/generator.py`
- 在前端展示导入进度、答案、主证据和补充证据，依据 `web/index.html`
- 通过固定题集验证正文理解、表格金额抽取、证据一致性和拒答能力，依据 `scripts/run_eval.py`

### 核心功能

- PDF 异步导入与进度轮询：上传后返回 `task_id`，前端轮询状态接口，依据 `app/api/import_router.py`、`app/services/import_task_store.py`
- MinerU 主解析 + PyPDF fallback：优先走结构化解析链路，依据 `app/ingest/pdf_parser.py`
- 三层表格 chunk：`table_summary`、`table_group`、`table_row`，并额外支持 `text_row`，依据 `app/ingest/chunker.py`、`app/ingest/mineru_parser.py`
- Milvus 主检索与 local fallback：默认优先 Milvus，必要时回退本地索引，依据 `app/retrieve/vector_store.py`
- BGE-M3 向量化与 BGE-reranker 精排：依据 `app/retrieve/embedder.py`、`app/retrieve/reranker.py`
- LLM + citations 唯一路径生成答案：不再走规则式答案 fallback，依据 `app/answer/generator.py`、`app/answer/llm_client.py`
- Guardrail 拒答与人工复核提示：依据 `app/guardrail/checker.py`
- 中文评估脚本与固定题集：依据 `scripts/run_eval.py`、`data/eval/sample_assignment_questions.json`

## 项目功能介绍

### 系统实现了哪些功能

1. 文档导入

- `POST /api/import/upload`：创建异步导入任务，返回 `task_id` 与 `document_id`，依据 `app/api/import_router.py`
- `POST /api/import/upload-sync`：同步完成导入，便于排障或脚本验证，依据 `app/api/import_router.py`
- 导入结果包含 `parsed.md`、`parsed.json`、`chunks.json` 路径，依据 `app/services/import_service.py`

2. 导入过程可视化

- 状态接口 `GET /api/import/status/{task_id}` 返回当前步骤、步骤消息、结果对象，依据 `app/api/import_router.py`、`app/schemas/import_schema.py`
- 已实现的步骤包括：`uploaded`、`parsing_pdf`、`chunking`、`embedding`、`vector_upserting`，依据 `app/services/import_task_store.py`
- 状态会同时落盘到 `data/tasks/<task_id>/status.json`，依据 `app/services/import_task_store.py`

3. 文档问答

- `POST /api/query/ask` 接收 `document_id`、`question`、可选 `top_k`，依据 `app/api/query_router.py`
- 返回内容包括：`answer`、`citations`、`primary_citation`、`confidence`、`needs_human_check`、`refusal_reason`、`retrieval_backend`、`reranker_name`，依据 `app/schemas/query_schema.py`

4. 表格增强问答

- 系统不仅保留原始表格块，还会生成自解释的行级与组级证据，适合直接展示给老师看，依据 `app/ingest/chunker.py`
- `QueryService` 会根据问题类型优先提升 `table_row`、`text_row`、`table_group` 等结构化证据，依据 `app/services/query_service.py`

5. 主证据与补充证据展示

- 前端单独展示 `primary_citation`，再展示补充证据，避免“答案依据看不懂”，依据 `web/index.html`
- 长证据支持展开/收起，避免截断后无法核对，依据 `web/index.html`

6. 固定题集评估

- `scripts/run_eval.py` 会自动执行：复制样本 PDF、解析、切片、入库、逐题提问、汇总评估、写出结果 JSON，依据 `scripts/run_eval.py`
- 当前题集覆盖正文理解、表格金额抽取、证据一致性、拒答，依据 `data/eval/sample_assignment_questions.json`

### 用户使用流程

1. 启动 Milvus 与 Web 服务
2. 打开首页 `/`，上传 PDF，前端收到 `task_id`
3. 页面轮询 `/api/import/status/{task_id}`，实时显示“解析 PDF、生成 chunk、向量化、入库”等状态
4. 导入完成后拿到 `document_id`
5. 在问答区域输入问题，前端调用 `/api/query/ask`
6. 后端完成检索、重排、guardrail、自带引用的 LLM 生成
7. 前端展示答案、主证据、补充证据、页码、分数和是否需要人工复核

## 系统架构

### 整体架构图

```mermaid
flowchart TD
    U[用户浏览器] --> W[前端页面 web/index.html]
    W --> I1[导入接口 POST api import upload]
    W --> I2[状态接口 GET api import status by task_id]
    W --> Q1[问答接口 POST api query ask]

    I1 --> IR[app/api/import_router.py]
    I2 --> IR
    IR --> IS[app/services/import_service.py]
    IS --> ITS[app/services/import_task_store.py]
    IS --> PP[app/ingest/pdf_parser.py]
    PP --> MP[app/ingest/mineru_parser.py]
    PP --> PF[app/ingest/pypdf_fallback.py]
    IS --> CH[app/ingest/chunker.py]
    IS --> VS[app/retrieve/vector_store.py]
    VS --> MV[app/retrieve/milvus_store.py]
    VS --> LV[app/retrieve/local_store.py]

    Q1 --> QR[app/api/query_router.py]
    QR --> QS[app/services/query_service.py]
    QS --> VS
    QS --> RR[app/retrieve/reranker.py]
    QS --> GC[app/guardrail/checker.py]
    QS --> AG[app/answer/generator.py]
    AG --> LC[app/answer/llm_client.py]
    LC --> LLM[DashScope OpenAI Compatible API]

    EV[scripts/run_eval.py] --> PP
    EV --> CH
    EV --> QS
    EV --> OUT[评估结果 data eval result json]
```

### 核心流程说明

#### 1. 导入流程

- 入口：`app/api/import_router.py`
- 编排：`app/services/import_service.py`
- 解析：`app/ingest/pdf_parser.py`
- 产物：`data/parsed/<document_id>/parsed.md`、`parsed.json`、`chunks.json`
- 入库：`app/retrieve/milvus_store.py` 或 `app/retrieve/local_store.py`

#### 2. 查询流程

- 入口：`app/api/query_router.py`
- 检索编排：`app/services/query_service.py`
- 向量检索：`app/retrieve/milvus_store.py`
- 重排：`app/retrieve/reranker.py`
- 自检：`app/guardrail/checker.py`
- 最终答案生成：`app/answer/generator.py` + `app/answer/llm_client.py`

#### 3. 评估流程

- 脚本：`scripts/run_eval.py`
- 输入：`data/agent开发作业样本.pdf`、`data/eval/sample_assignment_questions.json`
- 输出：`data/eval/<document_id>_result.json`

### 各模块之间的调用关系

- `main.py` 通过 `app/core/app.py` 创建 FastAPI 应用
- `app/core/deps.py` 提供 `ImportService` 与 `QueryService` 的缓存单例
- `ImportService` 调用 `PdfParser -> Chunker -> VectorStore`
- `QueryService` 调用 `VectorStore -> Reranker -> GuardrailChecker -> AnswerGenerator`
- `AnswerGenerator` 调用 `LlmClient`
- `run_eval.py` 复用与线上相同的 `PdfParser`、`Chunker`、`QueryService`，因此评估路径与真实调用路径保持一致，依据 `scripts/run_eval.py`

## 项目启动方式

### 环境要求

从代码可以确认以下环境要求：

- Python 运行环境
  - Dockerfile 使用 `python:3.11-slim`，依据 `Dockerfile`
  - 本地手工运行时，建议使用兼容 Python 3.11 的环境；若使用其他版本，项目中未发现正式兼容性说明，待开发者补充
- Docker / Docker Compose
  - 用于启动 `Milvus + Etcd + MinIO + Attu + app`，依据 `docker-compose.yml`
- 本地模型文件
  - `MinerU` 模型目录，依据 `app/core/settings.py`
  - `BGE-M3` 模型目录，依据 `app/retrieve/embedder.py`
  - `BGE-reranker` 模型目录，依据 `app/retrieve/reranker.py`
- LLM API
  - 需要 OpenAI 兼容接口配置，依据 `app/answer/llm_client.py`

补充说明：

- `requirements.txt` 只覆盖了 Web 服务与基础依赖：`fastapi`、`uvicorn`、`python-multipart`、`pypdf`、`pymilvus`、`pytest`、`httpx`
- 代码中还直接依赖 `FlagEmbedding` 与 `mineru` CLI，但这两项没有写进 `requirements.txt`，对应安装方式项目中未发现完整说明，待开发者补充，依据 `app/retrieve/embedder.py`、`app/retrieve/reranker.py`、`app/ingest/mineru_parser.py`

### 安装依赖

最基础的 Python 依赖安装方式：

```bash
pip install -r requirements.txt
```

如果要跑完整主链，还需要确保以下能力已准备好：

- `mineru` 命令可执行，依据 `app/ingest/mineru_parser.py`
- `FlagEmbedding` 可导入，依据 `app/retrieve/embedder.py`、`app/retrieve/reranker.py`
- `pymilvus` 可导入且 Milvus 服务已启动，依据 `app/retrieve/milvus_store.py`
- `.env` 中的模型目录和 LLM 配置已填写，依据 `app/core/settings.py`

### 配置文件说明

项目配置集中在 `.env`，读取逻辑见 `app/core/settings.py`。

常用配置项如下：

| 配置项 | 作用 | 代码依据 |
| --- | --- | --- |
| `RAG_B_APP_NAME` | 应用名称 | `app/core/settings.py` |
| `RAG_B_HOST` / `RAG_B_PORT` | Web 服务监听地址 | `app/core/settings.py` |
| `RAG_B_DATA_DIR` | 数据根目录 | `app/core/settings.py`、`app/core/paths.py` |
| `RAG_B_MAX_CHUNK_SIZE` / `RAG_B_MIN_CHUNK_SIZE` | 普通文本 chunk 切分阈值 | `app/core/settings.py`、`app/ingest/chunker.py` |
| `RAG_B_TOP_K` | 默认证据条数 | `app/core/settings.py`、`app/services/query_service.py` |
| `RAG_B_USE_MINERU` | 是否优先使用 MinerU | `app/core/settings.py`、`app/ingest/pdf_parser.py` |
| `RAG_B_VECTOR_BACKEND` | 向量后端，`milvus` 或 `local` | `app/core/settings.py`、`app/retrieve/vector_store.py` |
| `RAG_B_ALLOW_LOCAL_FALLBACK` | Milvus 异常时是否自动回退本地索引 | `app/core/settings.py`、`app/retrieve/vector_store.py` |
| `RAG_B_MILVUS_URI` | Milvus 地址 | `app/core/settings.py`、`app/retrieve/milvus_store.py` |
| `RAG_B_MILVUS_COLLECTION` | Milvus 集合名 | `app/core/settings.py`、`app/retrieve/milvus_store.py` |
| `RAG_B_MINERU_EXECUTABLE` | MinerU 可执行文件路径 | `app/core/settings.py`、`app/ingest/mineru_parser.py` |
| `RAG_B_MINERU_PIPELINE_MODEL_DIR` | MinerU pipeline 模型目录 | `app/core/settings.py`、`app/ingest/mineru_parser.py` |
| `RAG_B_MINERU_VLM_MODEL_DIR` | MinerU VLM 模型目录 | `app/core/settings.py`、`app/ingest/mineru_parser.py` |
| `RAG_B_BGE_M3_PATH` | BGE-M3 模型目录 | `app/core/settings.py`、`app/retrieve/embedder.py` |
| `RAG_B_BGE_RERANKER_PATH` | BGE-reranker 模型目录 | `app/core/settings.py`、`app/retrieve/reranker.py` |
| `OPENAI_API_KEY` | LLM API Key | `app/core/settings.py`、`app/answer/llm_client.py` |
| `OPENAI_API_BASE` | OpenAI 兼容 API 基础地址 | `app/core/settings.py`、`app/answer/llm_client.py` |
| `LLM_DEFAULT_MODEL` | 默认大模型名 | `app/core/settings.py`、`app/answer/llm_client.py` |
| `LLM_TIMEOUT_SECONDS` | LLM 超时时间 | `app/core/settings.py`、`app/answer/llm_client.py` |

建议先复制模板：

```bash
cp .env.example .env
```

### 启动命令

#### 方案 A：本地启动后端 + 单独启动 Milvus 容器

1. 启动 Milvus 相关容器

```bash
docker compose up -d rag_b-etcd rag_b-minio rag_b-milvus rag_b-attu
```

2. 启动 FastAPI

```bash
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

3. 访问地址

- Web 首页：`http://127.0.0.1:8000/`
- 健康检查：`http://127.0.0.1:8000/health`
- Attu：`http://127.0.0.1:7000`

#### 方案 B：使用 compose 启动全部容器

```bash
docker compose up -d rag_b-etcd rag_b-minio rag_b-milvus rag_b-attu rag_b-app
```

### 常见问题

#### 1. 启动后导入时报 “未找到 mineru 命令”

原因：`MinerUParser` 会优先查找 `RAG_B_MINERU_EXECUTABLE`、当前 Python 旁边的 `mineru(.exe)`，以及系统 PATH，依据 `app/ingest/mineru_parser.py`。

处理方式：

- 在 `.env` 中正确填写 `RAG_B_MINERU_EXECUTABLE`
- 确保对应环境真的安装了 `mineru` CLI

#### 2. 向量化时报错，提示缺少 `FlagEmbedding`

原因：`BgeM3Embedder` 和 `BgeReranker` 都直接导入 `FlagEmbedding`，依据 `app/retrieve/embedder.py`、`app/retrieve/reranker.py`。

处理方式：

- 在实际运行环境安装 `FlagEmbedding`
- 并确认 `.env` 中模型目录存在

#### 3. 问答时直接回退到 local，而不是 Milvus

原因：`build_vector_store()` 默认优先 Milvus；Milvus 初始化失败且 `RAG_B_ALLOW_LOCAL_FALLBACK=true` 时，会自动回退到 `LocalVectorStore`，依据 `app/retrieve/vector_store.py`。

处理方式：

- 检查 `docker compose ps`
- 检查 `RAG_B_MILVUS_URI`
- 如果希望评估时强制走 Milvus，可使用 `scripts/run_eval.py --require-milvus`

#### 4. 回答时报 LLM 配置缺失

原因：`LlmClient` 会校验 `OPENAI_API_KEY`、`OPENAI_API_BASE`、`LLM_DEFAULT_MODEL`，依据 `app/answer/llm_client.py`。

处理方式：

- 在 `.env` 中补齐 LLM 配置
- 保证外网和 API 权限可用

#### 5. `requirements.txt` 安装完成后仍无法跑完整链路

原因：项目完整主链还依赖 `mineru` CLI 与 `FlagEmbedding`，而这两项没有被写入 `requirements.txt`，依据 `app/ingest/mineru_parser.py`、`app/retrieve/embedder.py`、`app/retrieve/reranker.py`。

处理方式：

- 复用已有环境，或由开发者补充正式安装文档

## 项目结构说明

### 目录总览

```text
智能文档问答 Agent原型/
├─ app/
│  ├─ answer/
│  ├─ api/
│  ├─ core/
│  ├─ guardrail/
│  ├─ ingest/
│  ├─ retrieve/
│  ├─ schemas/
│  └─ services/
├─ data/
│  ├─ eval/
│  ├─ index/
│  ├─ parsed/
│  ├─ tasks/
│  └─ uploads/
├─ scripts/
├─ tests/
├─ web/
├─ docker-compose.yml
├─ Dockerfile
├─ main.py
├─ requirements.txt
└─ README.md
```

### 每个一级目录的作用

| 目录 | 作用 | 代码依据 |
| --- | --- | --- |
| `app/` | 后端核心代码目录 | `app/core/app.py` |
| `data/` | 上传文件、解析产物、索引、任务状态、评估结果 | `app/core/paths.py` |
| `scripts/` | 评估与脚本入口 | `scripts/run_eval.py` |
| `tests/` | 单元测试与回归测试 | `pytest.ini`、`tests/*.py` |
| `web/` | 演示前端页面 | `web/index.html` |

### `app/` 关键模块职责

| 模块目录 | 职责 | 关键文件 |
| --- | --- | --- |
| `app/api/` | HTTP 路由入口 | `import_router.py`、`query_router.py` |
| `app/core/` | 应用创建、配置、路径、依赖注入、日志 | `app.py`、`settings.py`、`paths.py`、`deps.py` |
| `app/services/` | 导入与查询业务编排 | `import_service.py`、`query_service.py`、`import_task_store.py` |
| `app/ingest/` | PDF 解析、结构化块提取、chunk 切分 | `pdf_parser.py`、`mineru_parser.py`、`parser_utils.py`、`chunker.py` |
| `app/retrieve/` | 向量存储、向量化、重排 | `vector_store.py`、`milvus_store.py`、`local_store.py`、`embedder.py`、`reranker.py` |
| `app/answer/` | LLM 客户端与答案生成 | `llm_client.py`、`generator.py` |
| `app/guardrail/` | 拒答、低置信度与人工复核判断 | `checker.py` |
| `app/schemas/` | 接口请求响应模型 | `import_schema.py`、`query_schema.py` |

### 核心代码所在位置

- 应用入口：`main.py`、`app/core/app.py`
- 导入主链：`app/services/import_service.py`
- 查询主链：`app/services/query_service.py`
- PDF 解析：`app/ingest/pdf_parser.py`、`app/ingest/mineru_parser.py`
- 表格切分：`app/ingest/parser_utils.py`、`app/ingest/chunker.py`
- Milvus 后端：`app/retrieve/milvus_store.py`
- 本地 fallback：`app/retrieve/local_store.py`
- 向量化与精排：`app/retrieve/embedder.py`、`app/retrieve/reranker.py`
- LLM 答案生成：`app/answer/generator.py`、`app/answer/llm_client.py`
- 前端演示页面：`web/index.html`
- 评估脚本：`scripts/run_eval.py`

## 核心实现逻辑

### 核心节点总表

| 节点/模块 | 输入 | 输出 | 实现逻辑 | 关键代码位置 |
| --- | --- | --- | --- | --- |
| 应用入口 | 环境变量、路由 | FastAPI 应用 | 初始化日志、数据目录、静态文件与路由 | `app/core/app.py` |
| 导入 API | PDF 文件 | `task_id` / 导入结果 | 支持异步和同步两种导入模式 | `app/api/import_router.py` |
| 导入服务 | `UploadFile` | `ImportResponse` | 保存上传、解析、切片、入库、落盘中间结果 | `app/services/import_service.py` |
| 任务状态存储 | `task_id`、步骤状态 | `status.json`、状态接口返回 | 把导入阶段状态保存在内存与磁盘 | `app/services/import_task_store.py` |
| PDF 解析协调器 | `document_id`、PDF 路径 | `ParsedDocument` | 优先走 MinerU，失败明确回退到 PyPDF | `app/ingest/pdf_parser.py` |
| MinerU 解析器 | PDF 路径、输出目录 | `ParsedDocument` | 调用 MinerU CLI，消费 Markdown / `content_list.json`，并结合 PyPDF 文本层补稳 | `app/ingest/mineru_parser.py` |
| PyPDF fallback | PDF 路径 | `ParsedDocument` | 在主解析失败时提取纯文本页内容并标记 fallback | `app/ingest/pypdf_fallback.py` |
| 结构化块提取 | 页文本 | `ParsedBlock[]` | 识别 HTML 表格、Markdown 表格、空格对齐表格，并结构化表头和行 | `app/ingest/parser_utils.py` |
| Chunker | `ParsedDocument` | `chunks.json`、chunk 列表 | 普通文本按长度切片，表格生成 summary/group/row 三层 chunk | `app/ingest/chunker.py` |
| 向量存储构建器 | 设置项 | `MilvusVectorStore` 或 `LocalVectorStore` | 优先 Milvus，必要时本地回退 | `app/retrieve/vector_store.py` |
| 向量化 | chunk 内容 / query | dense embedding | 使用 BGE-M3 编码文档与查询 | `app/retrieve/embedder.py` |
| 检索 | 文档 ID、问题 | hits | Milvus 走“向量检索 + 关键词补稳”，local 走词项重合度检索 | `app/retrieve/milvus_store.py`、`app/retrieve/local_store.py` |
| 重排 | 问题、hits | reranked hits | 优先 BGE-reranker，失败回退规则重排 | `app/retrieve/reranker.py` |
| QueryService | `QueryRequest` | `QueryResponse` | 检索、重排、选最终证据集、guardrail、自带证据生成答案 | `app/services/query_service.py` |
| Guardrail | 问题、证据 | `confidence`、`needs_human_check`、`refusal_reason` | 判断是否缺证据、是否应拒答、是否低置信度 | `app/guardrail/checker.py` |
| AnswerGenerator | 问题、最终证据集、guardrail | 答案文本 | 构造严格依赖 citations 的提示词，调用 LLM 生成中文答案 | `app/answer/generator.py` |
| LLM Client | prompt | LLM 文本响应 | 调用 OpenAI 兼容接口 | `app/answer/llm_client.py` |
| 前端展示 | API 返回 JSON | 页面状态与证据卡片 | 轮询任务状态、展示答案和主证据/补充证据 | `web/index.html` |
| 评估脚本 | PDF、题集 | 评估结果 JSON | 复用主链完成导入、提问、逐题评估和汇总 | `scripts/run_eval.py` |

### 关键实现细节说明

#### 1. PDF 解析策略

- `PdfParser.parse()` 先检查 `RAG_B_USE_MINERU`
- 如果启用，则优先调用 `MinerUParser.parse()`
- 如果 MinerU 失败，明确携带 `fallback_reason` 回退到 `PyPdfFallbackParser.parse()`
- `ParsedDocument.parse_metadata` 中会记录 `requested_primary_parser`、`effective_parser`、`parse_strategy`、`fallback_used` 等信息

对应代码：`app/ingest/pdf_parser.py`、`app/ingest/pypdf_fallback.py`

#### 2. 表格结构化策略

当前项目的表格处理不是简单把二维表当普通段落，而是先做结构化识别，再生成多层证据：

- `table_summary`：概括表格标题、字段、代表性对象
- `table_group`：把连续多行打包成一个小组，便于召回上下文
- `table_row`：把单行转成自解释自然语言，适合直接作为回答证据
- `text_row`：从 PyPDF 文本层额外抽出结构化文本行，用于补稳复杂财务表格召回

对应代码：`app/ingest/parser_utils.py`、`app/ingest/chunker.py`、`app/ingest/mineru_parser.py`

#### 3. 最终证据集一致性

`QueryService.ask()` 不是把所有命中结果直接扔给前端和 LLM，而是先通过 `_prepare_final_hits()` 重新排序，得到最终证据集；随后：

- 这批证据同时生成 `citations`
- 同一批证据再传给 `AnswerGenerator`

这样做的目标是避免“前端展示的证据”和“LLM 实际参考的证据”不一致。对应代码：`app/services/query_service.py`

#### 4. LLM + citations 唯一路径

当前答案生成器不再走规则式答案 fallback，而是：

- 对每条证据生成 `重点摘录` 与 `精确匹配行`
- 把 `question`、`citations`、`guardrail` 一起拼成提示词
- 要求模型只能基于证据回答，证据不足时必须拒答

对应代码：`app/answer/generator.py`、`app/answer/llm_client.py`

#### 5. 导入进度显示

导入任务支持任务级状态追踪：

- 创建任务时先把 `uploaded` 标记完成
- 解析时更新 `parsing_pdf`
- 切片时更新 `chunking`
- 向量化时更新 `embedding`
- 入库时更新 `vector_upserting`
- 前端通过轮询状态接口显示进度卡片

对应代码：`app/services/import_task_store.py`、`app/services/import_service.py`、`web/index.html`

## 测试与验证

### 测试组织方式

- 测试框架：`pytest`，依据 `pytest.ini`
- 测试目录：`tests/`
- 默认测试路径：`tests`
- `tests/conftest.py` 会把默认向量后端设置为 `local`，并为测试创建项目内临时目录，避免系统临时目录权限问题

### 测试脚本与验证代码扫描结果

#### 1. `tests/test_pdf_parser.py`

- 测试目的：验证 PDF 类型识别，以及 `PdfParser` 的主解析 / fallback 逻辑
- 测试内容：
  - 文本型 PDF 应识别为 `text`
  - 扫描件风格内容应识别为 `scan_like`
  - 主解析可用时优先返回 MinerU 结果
  - 主解析失败时应明确回退到 PyPDF
- 测试数据：测试内构造的 `ParsedPage`、`ParsedDocument` 与 monkeypatch 的 fake parser
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 2. `tests/test_mineru_parser.py`

- 测试目的：验证 MinerU 解析后与 PyPDF 文本层的补充关系
- 测试内容：
  - MinerU 已给出结构化块时，不应再追加整页 PyPDF 重复块
  - 如果 MinerU 没有块，则应保留 PyPDF 页面文本作为 fallback
- 测试数据：测试内构造的 `content_list.json` 和模拟页文本
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 3. `tests/test_parser_utils.py`

- 测试目的：验证页块切分、表格识别、结构化表格文本生成
- 测试内容：
  - HTML 表格可被识别并提取表头与行
  - Markdown 表格可转成结构化 payload
  - `table_row`、`table_group`、`table_summary` 文本具备自解释能力
  - 空格对齐的财务表格可被结构化
  - 页文本归一化可过滤图片和 HTML 噪声
- 测试数据：测试内联构造的小型表格与页面文本
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 4. `tests/test_chunker.py`

- 测试目的：验证 chunker 的元数据保留和表格三层 chunk 生成
- 测试内容：
  - 保留 `page_no`、`source_file`、`parser_name`
  - 表格能够生成 `table_summary`、`table_group`、`table_row`
  - 行级 chunk 自解释，组级 chunk 包含多行，同一张表共享 `table_id`
  - 非表格文本仍按普通文本逻辑切分
- 测试数据：测试内构造的 `ParsedDocument`
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 5. `tests/test_vector_store.py`

- 测试目的：验证向量存储后端选择与 fallback 逻辑
- 测试内容：
  - Milvus 初始化失败时，允许 fallback 时应回退到 `LocalVectorStore`
  - 禁止 fallback 时，应直接抛出异常
- 测试数据：通过 monkeypatch 注入失败版 `MilvusVectorStore`
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 6. `tests/test_query_service.py`

- 测试目的：验证问答主链的关键行为
- 测试内容：
  - 无命中时的拒答
  - 返回 citation
  - 优先选择表格答案
  - 占位文本降权
  - LLM 与前端共用同一批最终证据集
  - `text_row` 提升为主证据
  - 长证据返回时不截断
  - 总金额题、短期借款题优先命中结构化 `table_row`
- 测试数据：测试内构造的本地索引 chunk、`StubLlmClient`
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 7. `tests/test_answer_generator.py`

- 测试目的：验证 `LLM + citations` 路线下的答案生成器
- 测试内容：
  - 生成结果会保留 LLM 文本与 guardrail 字段
  - prompt 中会包含问题、证据内容、分数和拒答原因
- 测试数据：`StubLlmClient` 和内联 citations / guardrail
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 8. `tests/test_import_service.py`

- 测试目的：验证异步导入任务状态流
- 测试内容：
  - 创建任务后状态应为 `queued`
  - 执行任务后各步骤应依次完成
  - 完成后应返回导入结果对象
- 测试数据：fake parse、fake chunk、fake upsert，以及内存 PDF 文件
- 测试结果：代码中未发现测试结果记录，需要开发者补充

#### 9. `tests/test_eval_script.py`

- 测试目的：验证评估脚本与中文题集的基础契约
- 测试内容：
  - 题集文件存在且包含表格题、拒答题、证据一致性题
  - `_normalize_question_item()` 可兼容中文 schema
  - `_build_thresholds()` 产出中文阈值字段
  - `_copy_to_upload_dir()` 能复制样本 PDF
- 测试数据：`data/eval/sample_assignment_questions.json` 与测试内构造输入
- 测试结果：代码中未发现测试结果记录，需要开发者补充

### 已发现的验证产物

#### 1. 固定题集评估结果

仓库中存在评估结果文件：

- `data/eval/eval-7842aa3e_result.json`
- `data/eval/eval-9507cac5_result.json`

其中 `data/eval/eval-9507cac5_result.json` 可以直接视为一次已落盘的主链验证记录，内容显示：

- 使用 PDF：`data/agent开发作业样本.pdf`
- 解析器：`mineru`
- 检索后端：`milvus`
- 重排器：`bge_reranker_large`
- `Chunk总数 = 248`
- `表格Chunk数 = 166`
- `问题总数 = 7`
- `逐题通过数 = 7`
- `是否通过 = true`

对应依据：`data/eval/eval-9507cac5_result.json`

#### 2. 固定题集内容

当前固定题集覆盖：

- 正文理解：`q1_cashflow_basis`
- 表格总金额：`q2_table_total`
- 无答案拒答：`q3_refusal`
- 实体行金额抽取：`q4`、`q5`、`q6`
- 列值完整性：`q7_short_term_borrowing`

对应依据：`data/eval/sample_assignment_questions.json`

### 尚无法从代码确认的验证信息

以下内容在仓库中没有稳定记录：

- 最近一次 `pytest` 全量执行是否全部通过
- 最近一次 `compileall` 是否通过
- 教师验收时建议使用的硬件配置与耗时统计

以上信息待开发者补充。

## 开发过程中的问题与解决方案

### 说明

项目中未发现独立的 issue 系统、TODO 文件或缺陷跟踪平台。以下问题整理主要来自：

- `git log`
- `PROGRESS.md`
- `RAG_B_REFACTOR_PLAN.md`
- 相关修复后的代码与测试

### 已有记录能够确认的问题与解决方式

#### 1. 导入过程对前端不可见，演示体验差

- 问题来源：`git log` 提交 `50366d0 save current project state`、`PROGRESS.md`
- 原因分析：原系统缺少细粒度导入状态回传，用户上传后无法知道卡在“解析 PDF、生成 chunk、向量化还是入库”哪一步
- 解决方案：
  - 引入 `ImportTaskStore`
  - 上传后返回 `task_id`
  - 状态写入 `data/tasks/<task_id>/status.json`
  - 前端轮询 `/api/import/status/{task_id}` 实时展示步骤卡片
- 代码依据：`app/services/import_task_store.py`、`app/services/import_service.py`、`app/api/import_router.py`、`web/index.html`、`tests/test_import_service.py`

#### 2. MinerU 表格块与实体名称列表分离，导致表格行绑定错误

- 问题来源：`git log` 提交 `3e1e0f5 Refine evidence display and MinerU table binding`
- 原因分析：复杂财务表经常出现“左侧实体名称列表”和“右侧数值表”分离，直接按原始块检索会导致行和金额绑定不准确
- 解决方案：
  - 在 `MinerUParser` 中增加相邻表格/标签列表合并逻辑
  - 为相邻 label list 与 numeric table 重建结构化 payload
  - 重新生成 `table_row`、`table_group`、`text_row` 等更可解释的证据块
- 代码依据：`app/ingest/mineru_parser.py`、`app/ingest/chunker.py`、`app/ingest/parser_utils.py`、`tests/test_mineru_parser.py`、`tests/test_chunker.py`

#### 3. 前端展示的证据与最终答案看起来会“打架”

- 问题来源：`git log` 提交 `0876253 Improve table-row retrieval and evidence display`、`PROGRESS.md`
- 原因分析：如果 LLM 使用的证据集与前端返回的 top citations 不一致，老师在演示时会看到“答案是对的，但展示出来的依据不像是这句话”
- 解决方案：
  - `QueryService` 先统一选出最终证据集
  - 同一批证据同时用于 `citations` 返回和 `AnswerGenerator` 生成
  - 前端单独突出 `primary_citation`，其余作为补充证据展示
- 代码依据：`app/services/query_service.py`、`app/answer/generator.py`、`web/index.html`、`tests/test_query_service.py`

#### 4. 规则答案路径与 LLM 路径并存，不利于验收说明

- 问题来源：`PROGRESS.md`
- 原因分析：如果同时存在规则式答案与大模型答案，系统行为边界会变得难讲，也不利于解释“答案到底由谁生成”
- 解决方案：
  - 当前 answer 节点统一为 `LLM + citations`
  - 规则式答案 fallback 已移除
  - Guardrail 只负责给出拒答和人工复核建议，不直接拼装最终答案
- 代码依据：`app/answer/generator.py`、`app/answer/llm_client.py`、`app/services/query_service.py`、`PROGRESS.md`

#### 5. 固定题集从 smoke test 演进为中文专项评估

- 问题来源：`PROGRESS.md`、`RAG_B_REFACTOR_PLAN.md`
- 原因分析：只做“能问能答”的 smoke test 不足以说明项目对表格、证据一致性和拒答的处理能力
- 解决方案：
  - 评估脚本改为中文输出
  - 题集加入正文理解、表格金额抽取、实体行金额抽取、证据一致性、拒答
  - 支持 `--require-milvus` 强制验证主链
- 代码依据：`scripts/run_eval.py`、`data/eval/sample_assignment_questions.json`、`tests/test_eval_script.py`、`PROGRESS.md`

### 目前没有足够证据确认的开发过程信息

以下内容在仓库中未发现明确记录，需要开发者补充：

- 每一次 bad case 的原始截图或复现实验记录
- 每个问题修复前后的定量对比表
- 教学场景下的真实用户反馈记录

## 项目亮点与总结

### 项目亮点

1. 双入口设计清晰

- 导入流程和查询流程完全分离，便于老师按“先导入、再提问”的方式验收
- 依据：`app/api/import_router.py`、`app/api/query_router.py`

2. 表格问答不是停留在“把表格当文本”

- 项目实现了表格的结构化识别和三层 chunk 策略
- 对财务表中的金额行、组级上下文、摘要信息都有独立表达
- 依据：`app/ingest/parser_utils.py`、`app/ingest/chunker.py`

3. 证据展示友好，便于口头答辩

- 前端会把主证据单独展示，补充证据分开列出
- 长证据支持展开，不会因为截断导致现场无法核对
- 依据：`web/index.html`

4. 答案生成路径可解释

- 最终答案强制由 `LLM + citations` 生成
- Guardrail 负责信心与拒答判断
- 证据集在 LLM 与前端之间保持一致
- 依据：`app/services/query_service.py`、`app/answer/generator.py`、`app/guardrail/checker.py`

5. 具备可落盘的评估产物

- 评估结果会写成 JSON 文件
- 当前仓库中已存在实际结果文件，可直接作为验收附件使用
- 依据：`scripts/run_eval.py`、`data/eval/eval-9507cac5_result.json`

### 项目总结

从当前代码状态看，智能文档问答 Agent原型已经不是一个只有接口雏形的原型，而是具备以下完整闭环的系统：

- 能导入 PDF
- 能解析正文和表格
- 能切片并入 Milvus
- 能基于结构化证据回答问题
- 能在前端展示答案依据
- 能在没有依据时拒答
- 能用固定题集做中文评估

同时也要客观说明当前仍有待补充项：

- `requirements.txt` 尚未完整覆盖 `FlagEmbedding` 与 `mineru` CLI 依赖，待开发者补充正式安装说明
- `pytest` 的最近一次全量执行结果未在仓库中沉淀，待开发者补充
- 硬件配置、运行耗时和演示录屏等验收辅助材料，待开发者补充

如果面向老师验收，这个项目最适合展示的价值不是“功能很多”，而是“围绕 PDF 文档问答主链做得清晰、稳定、可解释，并且能展示依据与边界”。



