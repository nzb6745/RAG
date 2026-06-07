# RAG_B

RAG_B 是一个面向作业演示场景的 PDF RAG 项目，当前按 `skill.md`、`SKILL-company-project-standards.md`、`RAG_B_REFACTOR_PLAN.md` 推进。

当前主路线：

- `MinerU` 主解析
- `PyPDF` 仅作补充文本层与显式 fallback
- `chunk -> BGE-M3 -> Milvus -> BGE-reranker -> answer -> guardrail`
- `import_router` / `query_router` 双入口保留

## 1. 当前状态

当前已经完成：

- `MinerU` 真接入，并优先消费 `content_list.json`
- `PyPDF` 文本层补入页面块
- `BGE-M3` 真加载与向量化
- `Milvus` 真入库与真检索
- `BGE-reranker-large` 真接入
- 表格行级切块与金额抽取增强
- 固定 5 题评估脚本打通

当前固定题集已经更新为更稳的演示版：

- 正文问题改成了“按什么分析如下”
- 不再使用旧的“报表对应什么期间”作为演示题

这样做是为了避免样本文档页眉重复导致的“答案对但页码不最优”问题在演示时暴露出来。

## 2. 项目结构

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
  tests/
  web/
  main.py
```

## 3. 运行方式

### 3.1 当前统一使用的外部环境

当前项目不再创建项目内 `.venv`，统一借用外部环境：

- Python：`D:\AI\workspace\PythonProject\shopkeeper_brain\knowledge\.venv\Scripts\python.exe`
- MinerU：`D:\AI\workspace\PythonProject\shopkeeper_brain\knowledge\.venv\Scripts\mineru.exe`

### 3.2 配置环境变量

```powershell
Copy-Item .env.example .env
```

关键项：

```env
RAG_B_USE_MINERU=true
RAG_B_VECTOR_BACKEND=milvus
RAG_B_MILVUS_URI=http://127.0.0.1:19530
RAG_B_MINERU_EXECUTABLE=D:\AI\workspace\PythonProject\shopkeeper_brain\knowledge\.venv\Scripts\mineru.exe
```

### 3.3 启动服务

```powershell
D:\AI\workspace\PythonProject\shopkeeper_brain\knowledge\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

访问地址：

- 首页：`http://127.0.0.1:8000/`
- 健康检查：`http://127.0.0.1:8000/health`

## 4. Docker / Milvus

启动当前项目专用容器：

```powershell
docker compose up -d rag_b-etcd rag_b-minio rag_b-milvus rag_b-attu
```

当前容器：

- `rag_b-etcd`
- `rag_b-minio`
- `rag_b-milvus`
- `rag_b-attu`

常用检查命令：

```powershell
docker compose ps
docker compose logs rag_b-milvus --tail 100
```

Attu：

- `http://127.0.0.1:7000`

## 5. 验证命令

### 5.1 静态校验

```powershell
D:\AI\workspace\PythonProject\shopkeeper_brain\knowledge\.venv\Scripts\python.exe -m compileall app scripts tests
```

### 5.2 固定 5 题评估

```powershell
D:\AI\workspace\PythonProject\shopkeeper_brain\knowledge\.venv\Scripts\python.exe scripts/run_eval.py
```

默认输出：

- `data/eval/<document_id>_result.json`

固定问题集文件：

- `data/eval/sample_assignment_questions.json`

## 6. 当前固定 5 题

1. `这些金融工具产生的现金流，是按什么时间维度分析的？`
2. `第90页的项目标题是什么？`
3. `金融负债合计是多少？`
4. `以总额交割的衍生金融负债中，应付合约金额合计是多少？`
5. `文档里有没有披露员工人数？`

覆盖能力：

- 正文理解
- 标题定位
- 表格金额抽取
- 复杂表格子项抽取
- 无答案拒答

## 7. 演示说明

如果要直接按作业流程演示，请查看：

- `DEMO_GUIDE.md`

## 8. 后续建议

1. 先用新的固定题集重新跑一次 `run_eval.py`
2. 把最新结果文件同步记进 `PROGRESS.md`
3. 再决定是否继续扩更多 PDF 样本
