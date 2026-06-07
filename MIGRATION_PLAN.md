# RAG_B 迁移对照表

## 1. 迁移策略

旧项目目录：`D:\AI\workspace\PythonProject\shopkeeper_brain`

迁移原则：

- 优先迁移主链路思路，不直接照搬重依赖实现
- 对外部服务做适配层，避免早期开发被环境阻塞
- 先保留接口分层，再逐步替换内部实现

## 2. 本轮回正原则

本轮修改以三份路线文件为准，核心原则是：

- 不再把 fallback 逻辑伪装成主链路
- 不再让 `service` 层直接依赖本地轻量实现
- `MinerU` / `Milvus` 必须在代码结构上成为主路线
- 当前尚未完成的节点必须明确写成“未完成”，不能用文档暗示已交付

## 2. 保留并重写

### 2.1 接口层

- 旧：`knowledge/api/import_router.py`
- 新：`app/api/import_router.py`
- 说明：保留导入入口职责，改为统一配置、统一异常处理

- 旧：`knowledge/api/query_router.py`
- 新：`app/api/query_router.py`
- 说明：保留查询入口职责，去掉 SSE 依赖，先用同步接口

### 2.2 导入链路

- 旧：`knowledge/processor/import_process/nodes/pdf_to_md_node.py`
- 新：`app/ingest/pdf_parser.py`
- 说明：改为解析协调器，主调 `MinerUParser`，失败时只允许显式回退到 `PyPdfFallbackParser`

- 旧：`knowledge/processor/import_process/nodes/document_split_node.py`
- 新：`app/ingest/chunker.py`
- 说明：保留按标题切片与表格线性化思路，补充页码元数据，并优先消费结构化块输入

### 2.3 回答链路

- 旧：`knowledge/processor/query_process/nodes/answer_output_node.py`
- 新：`app/answer/generator.py`
- 说明：保留统一生成思路，输出升级为答案加引用加自检

## 3. 保留并简化

- 旧：`knowledge/utils/llm_client.py`
- 新：`app/answer/generator.py`
- 说明：保留统一 LLM 入口思想，先提供可回退的本地回答逻辑

- 旧：`knowledge/utils/milvus_util.py`
- 新：`app/retrieve/vector_store.py` / `app/retrieve/milvus_store.py`
- 说明：保留 Milvus 作为目标主后端，同时把本地简单后端明确降级为 fallback

- 旧：`eval/eval.py`
- 新：`app/services/eval_service.py` 与后续 `scripts/`
- 说明：先保留评估入口位置，后续再接 CSV 评测

## 4. 删除

- `knowledge/utils/minio_util.py`
- `knowledge/utils/mongo_history_util.py`
- `knowledge/utils/neo4j_util.py`
- `knowledge/processor/query_process/nodes/mcp_search_node.py`
- `knowledge/processor/query_process/nodes/kg_search_node.py`
- `knowledge/processor/query_process/nodes/item_name_confirm_node.py`
- `knowledge/processor/import_process/nodes/knowledge_graph_node.py`
- `knowledge/processor/import_process/nodes/item_name_recognition_node.py`

## 5. 当前已回正的文件落点

- `app/ingest/models.py`
- `app/ingest/parser_utils.py`
- `app/ingest/mineru_parser.py`
- `app/ingest/pypdf_fallback.py`
- `app/ingest/pdf_parser.py`
- `app/ingest/chunker.py`
- `app/retrieve/base.py`
- `app/retrieve/vector_store.py`
- `app/retrieve/milvus_store.py`
- `app/retrieve/local_store.py`
- `app/retrieve/reranker.py`
- `app/services/import_service.py`
- `app/services/query_service.py`
- `app/core/settings.py`
- `tests/test_pdf_parser.py`
- `tests/test_chunker.py`
- `tests/test_query_service.py`

## 6. 当前阶段交付范围

- 新目录骨架
- 统一配置
- 上传与查询接口
- 解析协调器
- 结构化切片器
- 检索后端工厂
- 显式 fallback 边界
- 规则式 rerank
- 回答生成与拒答逻辑
- 基础测试

## 7. 仍未完成

- embedding 接入
- 真实 Milvus 入库
- 真实 Milvus 查询
- Docker 内 Milvus 组件启动说明
- 主链路集成测试
