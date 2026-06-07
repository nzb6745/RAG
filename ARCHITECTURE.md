# RAG_B 架构设计

## 1. 项目目标

RAG_B 是一个面向扫描版 PDF 的轻量作业型 RAG 项目，目标是：

- 支持上传单个 PDF 文档并完成解析
- 保留 OCR / Markdown / 切片的中间产物
- 支持基于文档内容问答
- 返回答案、证据片段、页码和自检结果
- 支持无答案场景拒答
- 易部署、易复现、适合作业演示

## 2. 设计原则

- 保留旧项目中与作业主链路强相关的能力
- 删除 MinIO、MongoDB、Neo4j、外部搜索等无关重依赖
- 保留 `import_router.py` 与 `query_router.py` 的双入口划分
- 解析主链路以 `MinerU` 为核心
- 检索主链路以 `Milvus` 为目标主后端
- 所有 fallback 都必须显式记录，不允许隐式替代主路线

## 3. 系统模块

### 3.1 ingest

职责：

- 接收上传的 PDF
- 判断 PDF 类型
- 调用解析器生成 Markdown / JSON 中间产物
- 生成带页码信息的切片
- 将切片写入向量检索后端

输入：

- PDF 文件

输出：

- `parsed.md`
- `parsed.json`
- `chunks.json`
- 文档索引记录

当前代码落点：

- `app/ingest/pdf_parser.py`
- `app/ingest/mineru_parser.py`
- `app/ingest/pypdf_fallback.py`
- `app/ingest/chunker.py`
- `app/ingest/parser_utils.py`

### 3.2 retrieve

职责：

- 根据问题检索候选切片
- 优先走 Milvus 主后端
- 在主后端不可用时显式回退
- 对候选结果进行 rerank
- 输出带分数的候选证据

输入：

- 用户问题
- 文档标识

输出：

- 候选证据列表

当前代码落点：

- `app/retrieve/vector_store.py`
- `app/retrieve/milvus_store.py`
- `app/retrieve/local_store.py`
- `app/retrieve/reranker.py`

### 3.3 answer

职责：

- 基于候选证据生成答案
- 组装引用片段与页码

输入：

- 用户问题
- 检索结果

输出：

- `answer`
- `citations`

### 3.4 guardrail

职责：

- 判断是否证据不足
- 判断是否应拒答
- 输出置信度与人工复核标记

输入：

- 用户问题
- 检索结果
- 候选答案

输出：

- `confidence`
- `needs_human_check`
- `refusal_reason`

### 3.5 eval

职责：

- 基于固定问答集评估效果
- 记录答案、引用、拒答结果

### 3.6 web

职责：

- 提供单页演示入口
- 支持上传、提问和结果展示

## 4. 数据流

1. 用户上传 PDF
2. `ingest` 保存原始文件到 `data/uploads/`
3. 解析器输出中间文件到 `data/parsed/<document_id>/`
4. 切片器输出 `chunks.json`
5. 检索后端写入索引
6. 用户发起查询
7. `retrieve` 返回候选证据
8. `answer` 生成答案
9. `guardrail` 决定是否拒答，并补充风险信息
10. API 返回统一结果

## 5. 技术选型

- Web 框架：FastAPI
- 配置：`.env + settings.py`
- PDF 解析：`MinerU` 主解析器 + `PyPDF fallback`
- 向量库：`Milvus` 主适配层
- 本地开发兜底：`local json store`
- 重排：规则式 `rerank` 适配层
- LLM：统一回答生成器适配层
- 测试：pytest
- 部署：Docker / docker-compose

## 6. 目录结构

```text
RAG_B/
  app/
    api/
    answer/
    core/
    guardrail/
    ingest/
    retrieve/
    schemas/
    services/
    utils/
  data/
    uploads/
    parsed/
    index/
    tasks/
    eval/
  tests/
  web/
  README.md
  requirements.txt
  .env.example
  Dockerfile
  docker-compose.yml
  main.py
```

## 7. 当前阶段边界

当前阶段已经完成的回正工作：

- `MinerU` 主解析协调器落位
- `PyPDF` 被降级为显式 fallback
- `ParsedBlock` / `ParsedPage.blocks` 进入 chunk 主输入
- `vector_store` 工厂替代 service 对 `LocalVectorStore` 的直接依赖
- `rerank` 模块独立落位
- API 返回值补充了解析/检索链路字段

后续阶段增强：

- embedding 接入
- Milvus 真正入库与查询
- Docker 内 Milvus 组件编排
- 更完整的集成测试和主链路测试
