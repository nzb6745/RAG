# Cleanup Audit Report

更新日期: 2026-06-07

## 1. 审计范围

本次对整个 `RAG_B` 项目做了只读扫描，覆盖了：

- 根目录代码、文档、配置
- `app/`、`scripts/`、`tests/`、`web/`
- `data/` 下的样本、评估结果、解析中间产物、上传副本、任务状态、测试临时目录
- 根目录及各子目录下的缓存目录

本次没有修改任何现有文件，只新增本报告。

## 2. 审计方法

使用了以下只读方式判断候选清理项：

- `rg --files` 扫描项目文件总表
- `rg -n` 搜索代码/文档引用关系
- `git ls-files` 区分已跟踪文件与运行产物
- 目录递归扫描空目录
- 对 `data/` 运行产物做体量统计
- 对两个 PDF 样本做 SHA256 对比，确认是否重复

## 3. 总体结论

### 3.1 主链代码

当前主链代码整体比较收敛，没有发现一批明显“废弃但仍躺着”的核心 Python 文件。

高概率可以清理的内容主要集中在：

- 运行缓存
- 测试临时目录
- 评估/解析/上传产物
- 重复 PDF 样本
- 历史遗留规划文档
- 一个基本空置的 `app/utils/` 包

### 3.2 体量最大的可清理区域

目录级统计如下：

- `data/parsed/`: 480 个文件，约 `198088586` bytes，约 188.9 MB
- `data/uploads/`: 25 个文件，约 `25138587` bytes，约 24.0 MB
- `data/mineru_smoke_test/`: 9 个文件，约 `1843729` bytes，约 1.76 MB
- `data/eval/` 结果文件: 21 个文件，约 `244592` bytes，约 239 KB

如果只以“尽快瘦身”为目标，优先级最高的是：

1. `data/parsed/`
2. `data/uploads/`
3. 各类缓存目录

## 4. 候选清理项

下面按“候选对象”列出原因、引用关系和删除风险。

| 候选对象 | 类别 | 为什么认为它无用或可清理 | 引用关系 | 删除风险 |
| --- | --- | --- | --- | --- |
| `app/utils/__init__.py` | 未被引用的代码文件 | `app/utils/` 下只有这一个 22 字节的包标记文件，没有任何实际工具模块；全文搜索未发现 `app.utils` 被导入 | 未发现代码或文档引用 | 低 |
| `ARCHITECTURE.md` | 历史遗留 Markdown / 重复文档 | 内容与 `README.md`、`RAG_B_REFACTOR_PLAN.md`、`PROGRESS.md` 有明显重叠，且更偏历史阶段架构说明 | 全仓库未发现对该文件名的引用 | 中 |
| `MIGRATION_PLAN.md` | 历史遗留 Markdown | 主要记录从旧项目迁移到当前项目的对照思路，现阶段更像过程文档；与 `RAG_B_REFACTOR_PLAN.md`、`PROGRESS.md` 有重叠 | 全仓库未发现对该文件名的引用 | 中 |
| `data/sample_assignment.pdf` 与 `data/agent开发作业样本.pdf` 中其一 | 冗余资源文件 | 两个 PDF 的 SHA256 完全一致，属于重复样本；项目默认脚本用前者，老师样本命名是后者 | `scripts/run_eval.py` 和 `DEMO_GUIDE.md` 直接引用 `data/sample_assignment.pdf`；老师沟通和演示语境更常用 `agent开发作业样本.pdf` | 中 |
| `data/eval/eval-*_result.json` | 评估运行产物 | 都是 `scripts/run_eval.py` 执行后的输出结果，不是源代码；代码只负责生成，不会回读这些文件作为依赖 | 无代码反向依赖；文档只引用通配路径 `data/eval/<document_id>_result.json` | 低 |
| `data/eval/eval-ad00de65_result.json` | 已跟踪的评估产物 | 它本质上和其他评估结果一样是生成物，只是被 `.gitignore` 特意放行跟踪；如果不是准备用作“固定示例”，可移除 | 未发现 README/DEMO/代码对这个具体文件名的引用 | 中 |
| `data/parsed/` 整棵目录中的历史子目录 | 解析中间产物 | 包含 `parsed.md`、`parsed.json`、`chunks.json`、MinerU 图片和中间 JSON，大量属于重复解析结果和 smoke/eval 产物 | 代码只按 `document_id` 写入，不依赖历史目录继续运行 | 低 |
| `data/parsed/real-chain-smoke*`、`sample-assignment-*`、GUID 目录 | 临时调试/验证产物 | 目录命名明显是 smoke、check、qa、临时 UUID 执行结果，说明更像调试和试跑残留 | 未发现任何硬编码引用 | 低 |
| `data/uploads/` 整棵目录中的历史副本 | 上传副本 | 这里是每次导入/评估时复制进去的原始 PDF 副本，和顶层样本、解析结果高度重复 | `ImportService`/`run_eval.py` 只写入，不依赖旧副本存在 | 低 |
| `data/tasks/*/status.json` | 运行状态产物 | 是异步导入任务落盘状态，用于当时轮询；历史任务完成后通常没有长期保留价值 | `ImportTaskStore` 会按 task_id 读取，但不会要求这些旧任务必须保留 | 低 |
| `data/index/local_index.json` | 运行索引产物 | 是本地 fallback 检索后端的索引落盘文件，可由重新导入文档重建 | `LocalVectorStore` 会读取它，但删除后可重建 | 中 |
| `data/mineru_smoke_test/` | 临时调试产物 | 目录名已经表明这是 MinerU smoke test 输出；不是交付主链的一部分 | 未发现代码或文档硬编码使用此目录 | 低 |
| `data/test_tmp/` | 测试临时目录 | `tests/conftest.py` 明确把它作为测试临时目录使用；目录内现有内容是测试执行残留，不是源文件 | 测试代码会在需要时重建 | 低 |
| 根目录 `__pycache__/`、`app/**/__pycache__/`、`tests/__pycache__/`、`scripts/__pycache__/` | 冗余资源文件 | 全部是 Python 字节码缓存，不属于源码 | 无引用，Python 会自动重建 | 低 |
| `pytest-cache-files-2ednx0cy/`、`pytest-cache-files-vio8k0_5/` | 测试缓存目录 | 与 `.gitignore`、`pytest.ini` 的 `norecursedirs` 相互印证，属于 pytest 运行缓存 | 无引用 | 低 |
| `.tmp/` | 临时目录 | `.gitignore` 已明确标记为本地临时目录，不是项目资产 | 无引用 | 低 |
| `.tmp/tmpck13_63q/` | 空目录 | 目录为空，且位于 `.tmp/` 临时目录下 | 无引用 | 低 |
| `data/test_tmp/case_chunker/task_status_data/eval/` | 空目录 | 测试残留空目录 | 无引用 | 低 |
| `data/test_tmp/case_chunker/task_status_data/index/` | 空目录 | 测试残留空目录 | 无引用 | 低 |

## 5. 分类说明

### 5.1 未被引用的代码文件

本次只发现一个高置信候选：

- `app/utils/__init__.py`

说明：

- `app/utils/` 下没有其他实际工具模块
- 没有任何 `from app.utils ...` 或 `import app.utils ...` 的引用
- 删除它基本不会影响主链运行

但要注意：

- 如果你计划后面继续往 `app/utils/` 塞公共工具，这个目录也可以保留
- 所以它更像“可以删”，不是“必须删”

### 5.2 废弃的测试文件

本次没有发现高置信“废弃测试文件”。

判断原因：

- `tests/test_answer_generator.py` 已经切到当前 `LLM + citations` 路线
- `tests/test_query_service.py`、`tests/test_import_service.py`、`tests/test_pdf_parser.py` 等仍对应当前实现文件
- 没有发现明显指向已删除模块、旧目录结构或旧规则式 answer 的遗留测试

结论：

- 目前测试文件更多是“覆盖度还不够”，而不是“已经废弃”

### 5.3 重复文档

高概率存在内容重叠但用途不同的几组文档：

- `README.md`
- `DEMO_GUIDE.md`
- `PROGRESS.md`
- `ARCHITECTURE.md`
- `MIGRATION_PLAN.md`
- `RAG_B_REFACTOR_PLAN.md`

其中建议优先关注的重复/过时候选是：

- `ARCHITECTURE.md`
- `MIGRATION_PLAN.md`

保留价值更高的文档：

- `README.md`: 对外使用说明
- `DEMO_GUIDE.md`: 演示口径
- `PROGRESS.md`: 当前恢复状态入口，且你自己明确会回读
- `RAG_B_REFACTOR_PLAN.md`: 核心路线文档
- `skill.md` / `SKILL-company-project-standards.md`: 约束文档，不建议动

### 5.4 历史遗留 Markdown

最像历史过程文档的是：

- `ARCHITECTURE.md`
- `MIGRATION_PLAN.md`

它们的问题不是“内容错误”，而是：

- 对当前运行没有直接作用
- 与现在的 README/PROGRESS/REFACTOR_PLAN 有叠加
- 后续容易让读者分不清哪一份才是当前权威说明

### 5.5 临时调试脚本

本次没有发现明确的临时 `.py` 调试脚本。

说明：

- `scripts/run_eval.py` 是正式评估脚本，不应算调试脚本
- 项目中没有看到 `debug_*.py`、`tmp_*.py` 这类明显临时脚本

但有很多“临时调试数据产物”：

- `data/mineru_smoke_test/`
- `data/parsed/real-chain-smoke*`
- `data/parsed/sample-assignment-*`

### 5.6 无人使用的配置文件

本次没有发现高置信“无人使用的配置文件”。

已确认仍在使用的配置文件：

- `.env.example`: 当前说明文档和环境配置模板需要它
- `.env`: 当前本地运行会加载它
- `docker-compose.yml`: Docker 路线会用到
- `Dockerfile`: `docker-compose.yml` 中 `rag_b-app` 会用到
- `pytest.ini`: pytest 会读取
- `requirements.txt`: Dockerfile 安装依赖时会读取

结论：

- 配置文件层面目前不是主要清理点

### 5.7 空目录

本次确认的空目录：

- `.tmp/tmpck13_63q/`
- `pytest-cache-files-2ednx0cy/`
- `pytest-cache-files-vio8k0_5/`
- `data/test_tmp/case_chunker/task_status_data/eval/`
- `data/test_tmp/case_chunker/task_status_data/index/`

这些目录均无保留必要。

### 5.8 冗余资源文件

最典型的是两类：

#### A. 重复 PDF 样本

- `data/sample_assignment.pdf`
- `data/agent开发作业样本.pdf`

两者 SHA256 相同，说明内容完全一致。

风险点：

- 代码和文档默认用的是 `sample_assignment.pdf`
- 老师/人工沟通时更容易使用 `agent开发作业样本.pdf`

所以这里不是简单“直接删”，而是建议先定一个规范名，再删另一个。

#### B. 解析/评估/上传产物

包括：

- `data/parsed/`
- `data/uploads/`
- `data/eval/eval-*_result.json`
- `data/tasks/`
- `data/index/local_index.json`

这些都属于可再生文件，不是源码。

## 6. 不建议误删的内容

下面这些虽然看起来也像“辅助文件”，但本次不建议当成垃圾清掉：

- `PROGRESS.md`
  - 原因：你已经明确把它当作下次恢复状态的入口
- `DEMO_GUIDE.md`
  - 原因：README 明确指向它，属于演示说明
- `skill.md`
  - 原因：是当前项目开发路线约束之一
- `SKILL-company-project-standards.md`
  - 原因：是当前项目开发约束之一
- `RAG_B_REFACTOR_PLAN.md`
  - 原因：是主路线文件，不应删除
- `scripts/run_eval.py`
  - 原因：这是正式评估脚本，不是调试脚本
- `app/retrieve/local_store.py`
  - 原因：虽然是 fallback，但代码和测试都仍引用它
- `app/ingest/pypdf_fallback.py`
  - 原因：是显式 fallback 主链的一部分，不是遗留代码

## 7. 建议的清理优先级

### 第一批：可直接清理，风险低

- 所有 `__pycache__/`
- `pytest-cache-files-*`
- `.tmp/`
- `data/test_tmp/`
- `data/tasks/` 历史任务状态
- `data/uploads/` 历史上传副本
- `data/parsed/` 历史解析产物
- `data/eval/eval-*_result.json`
- `data/mineru_smoke_test/`

### 第二批：建议先确认再清理

- `app/utils/__init__.py`
- `ARCHITECTURE.md`
- `MIGRATION_PLAN.md`
- `data/index/local_index.json`
- `data/eval/eval-ad00de65_result.json`

### 第三批：需要先定规范名，再动手

- `data/sample_assignment.pdf`
- `data/agent开发作业样本.pdf`

建议动作：

- 先确定今后代码、README、演示、老师样本统一使用哪个文件名
- 再删除另一份，避免后续路径再次分叉

## 8. 最终判断

如果目标是“让仓库更干净、可解释、可交付”，本项目当前最值得清理的不是主链实现，而是：

1. `data/` 下反复累积的运行产物
2. 所有缓存目录
3. 一份重复 PDF 样本
4. 两份历史过程文档
5. 一个空置的 `app/utils/` 包

如果你后面要我继续做下一步，最稳的顺序会是：

1. 先清缓存和 `data/` 运行产物
2. 再决定保留哪一个 PDF 样本名
3. 最后再处理 `ARCHITECTURE.md` / `MIGRATION_PLAN.md` / `app/utils/`
