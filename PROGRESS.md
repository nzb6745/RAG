# RAG_B 当前项目进度

更新时间：2026-06-07

## 1. 当前状态

当前项目已经进入“主链路继续推进中”的阶段，不再只是固定 5 题演示版本。

目前主路线已经明确为：

- PDF 解析：`MinerU` 主解析，`PyPDF` 仅作解析 fallback
- 向量化：`BGE-M3`
- 向量库：`Milvus`
- 重排：`BGE-reranker-large`
- 问答主链：`retrieve -> rerank -> answer -> guardrail`
- answer 节点：已改为 `LLM + citations`，并且这是唯一实现方式，不再保留规则答案 fallback

严格对齐以下三份文件推进：

- `skill.md`
- `SKILL-company-project-standards.md`
- `RAG_B_REFACTOR_PLAN.md`

## 2. 本次已保存的关键改动

### 2.1 前端导入进度状态

已完成一版“上传后返回 task_id，后台异步处理，前端轮询状态”的导入进度展示。

当前导入流程：

1. 前端上传 PDF 到 `/api/import/upload`
2. 后端立即返回 `task_id`
3. 后台继续执行 PDF 导入
4. 前端轮询 `/api/import/status/{task_id}`
5. 页面实时显示节点状态

当前已展示的节点：

- 文件上传
- 解析 PDF
- 生成 Chunk
- 词嵌入转向量
- 向量库入库

相关文件：

- `app/api/import_router.py`
- `app/services/import_service.py`
- `app/services/import_task_store.py`
- `app/schemas/import_schema.py`
- `app/retrieve/base.py`
- `app/retrieve/local_store.py`
- `app/retrieve/milvus_store.py`
- `web/index.html`
- `tests/test_import_service.py`

说明：

- 任务状态会落盘到 `data/tasks/<task_id>/status.json`
- 保留了同步接口 `POST /api/import/upload-sync`，便于手工排查

### 2.2 answer 节点切换为 LLM

已按要求把 answer 节点切换成：

- `LLM + citations`

并明确保证：

- 不再保留规则答题 fallback
- 不再保留本地金额/标题/期间规则拼装答案

当前 answer 逻辑：

1. `QueryService` 做检索与 rerank
2. `GuardrailChecker` 先产出：
   - `confidence`
   - `needs_human_check`
   - `refusal_reason`
3. `AnswerGenerator` 把：
   - `question`
   - `citations`
   - `guardrail 信息`
   一起组织成 prompt
4. `LlmClient` 走 OpenAI 兼容接口调用 DashScope
5. LLM 输出最终答案文本

相关文件：

- `app/answer/generator.py`
- `app/answer/llm_client.py`
- `app/services/query_service.py`
- `app/core/settings.py`
- `.env`
- `.env.example`
- `tests/test_query_service.py`

当前接入的模型配置：

- `OPENAI_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1`
- `LLM_DEFAULT_MODEL=qwen-flash`

## 3. 当前环境与配置状态

### 3.1 本地模型路径

当前 `.env` 已记录：

- `RAG_B_MINERU_PIPELINE_MODEL_DIR=D:\AI\workspace\ai-models\models\OpenDataLab\PDF-Extract-Kit-1___0`
- `RAG_B_MINERU_VLM_MODEL_DIR=D:\AI\workspace\ai-models\models\OpenDataLab\MinerU2___5-2509-1___2B`
- `RAG_B_BGE_M3_PATH=D:\AI\workspace\ai-models\models\bge-m3`
- `RAG_B_BGE_RERANKER_PATH=D:\AI\workspace\ai-models\models\bge-reranker-large`

### 3.2 LLM 配置

当前 `.env` 已记录：

- `OPENAI_API_KEY=...`
- `OPENAI_API_BASE=https://dashscope.aliyuncs.com/compatible-mode/v1`
- `LLM_DEFAULT_MODEL=qwen-flash`
- `LLM_TIMEOUT_SECONDS=60`

### 3.3 Milvus / Docker

项目当前仍以 Docker 中的 `Milvus` 为主向量库路线。

已确认项目相关容器命名路线为：

- `rag_b-etcd`
- `rag_b-minio`
- `rag_b-milvus`
- `rag_b-attu`

## 4. 当前已完成模块

### 4.1 ingest

已完成：

- `MinerU` 主解析接入
- `PyPDF` fallback
- PDF 类型判断
- 中间产物落盘：
  - `parsed.md`
  - `parsed.json`
  - `chunks.json`

### 4.2 chunking

已完成：

- 页面块切分
- 表格块识别
- 表格行级 chunk 补充
- 页眉页脚与过短噪声过滤

### 4.3 retrieve

已完成：

- `BGE-M3` 向量化接入
- `MilvusVectorStore` 入库与检索
- 本地 fallback store
- `BGE-reranker-large` 精排

### 4.4 answer

当前状态：

- 已切为 `LLM + citations`
- 无规则 fallback

### 4.5 guardrail

已完成：

- 证据不足拒答
- 低分拒答
- 占位文本拒答
- 部分“披露类问题”弱证据拒答

### 4.6 web

已完成：

- 上传 PDF
- 显示异步导入进度
- 文档问答页面
- 展示答案、引用片段、页码、是否建议人工复核

## 5. 当前已知问题

### 5.1 answer 相关旧测试需要同步更新

当前新增了 `LLM + citations` 路线后，历史上的规则答题测试文件需要进一步清理或改造：

- `tests/test_answer_generator.py`

这部分现在不应再验证旧的规则式答案逻辑，而应改为：

- mock LLM
- 验证 prompt 组织
- 验证 QueryService 到 AnswerGenerator 的调用路径

### 5.2 还没有做“真实 LLM 实跑验证”

当前这次保存的是代码状态，不是最终实跑验收状态。

也就是说：

- 代码层面已经切换到 LLM answer
- 但还没有在你明确允许的运行环境中，完整验证：
  - Web 启动
  - 上传 PDF
  - 问答请求真实打到 DashScope

### 5.3 Git 当前存在 safe.directory 问题

当前项目目录存在 Git 安全目录提示，导致不能直接正常执行 `git status`：

- 仓库所有者 SID 与当前用户 SID 不一致

这会影响后续如果要用 Git 保存版本，需要先处理 safe.directory。

## 6. 当前最推荐的下一步

建议下一步严格按顺序做：

1. 在你明确指定并允许的运行环境中启动项目
2. 实测 Web 页面：
   - 上传 PDF
   - 看导入进度状态
   - 测 1 个普通题
   - 测 1 个表格题
   - 测 1 个拒答题
3. 如果 LLM 实跑通过，再更新：
   - `README.md`
   - `DEMO_GUIDE.md`
4. 最后再决定是否补：
   - `query rewrite`
   - `LLM self-check`

## 7. 恢复状态时先读哪些文件

下次恢复项目时，优先阅读：

1. `PROGRESS.md`
2. `skill.md`
3. `SKILL-company-project-standards.md`
4. `RAG_B_REFACTOR_PLAN.md`

然后重点看这些代码落点：

- `app/services/import_service.py`
- `app/services/import_task_store.py`
- `app/api/import_router.py`
- `web/index.html`
- `app/answer/generator.py`
- `app/answer/llm_client.py`
- `app/services/query_service.py`
- `app/core/settings.py`
- `tests/test_import_service.py`
- `tests/test_query_service.py`

## 8. 一句话状态

当前项目已保存到一个新的阶段点：

- 导入侧已经支持前端实时显示各节点状态
- 问答侧的 answer 已切换为 `LLM + citations` 唯一路径
- 下一步最重要的是在你指定的合法运行环境中做真实链路验证
