# RAG-B 项目开发 Skill

## Skill 目标

本 Skill 用于基于现有项目分析文档（例如 `RAG_B_REFACTOR_PLAN.md`）开发新的 RAG 项目。

本 Skill 不负责定义业务需求。

本 Skill 负责规范开发流程、架构设计流程、Agent协作流程、测试流程以及代码交付流程。

------

# 工作原则

任何开发任务开始前：

禁止直接写代码。

必须先完成：

1. 需求理解
2. 架构设计
3. 模块拆分
4. Agent规划

之后才能进入编码阶段。

------

# 文档加载规则

默认仅加载 Skill 内容。

不要自动读取大型文档。

当需要了解项目详细需求、架构约束或改造要求时，再主动读取：

RAG_B_REFACTOR_PLAN.md

读取后：

- 提炼目标架构
- 提炼模块边界
- 提炼技术约束
- 提炼功能范围

不要一次性把整个文档塞进上下文。

按需读取。

------

# 项目启动流程

收到开发任务后必须按照以下步骤执行。

## Step1：分析需求

阅读：

RAG_B_REFACTOR_PLAN.md

输出：

- 项目目标
- 功能范围
- 非功能要求
- 技术约束
- 风险点

禁止开始编码。

------

## Step2：输出架构设计

必须先生成架构设计文档。

内容至少包括：

- 系统架构图
- 模块划分
- 数据流
- 调用关系
- 技术选型

重点明确：

- ingest
- retrieve
- answer
- guardrail
- eval
- web

之间的关系。

未经架构确认不得编码。

------

## Step3：任务拆解

根据架构设计拆分模块。

每个模块应满足：

- 单一职责
- 明确输入输出
- 明确接口边界

输出任务列表。

示例：

Agent-1：
ingest模块

Agent-2：
retrieve模块

Agent-3：
answer模块

Agent-4：
guardrail模块

Agent-5：
web模块

Agent-6：
测试与评估模块

------

# Agent协作规范

采用并行开发模式。

一个Agent负责一个模块。

禁止多个Agent修改同一个核心模块。

Agent之间通过接口契约协作。

先定义接口。

后实现代码。

------

# Worktree规范

每个Agent必须使用独立Git Worktree。

示例：

worktree/agent-ingest

worktree/agent-retrieve

worktree/agent-answer

worktree/agent-guardrail

worktree/agent-web

worktree/agent-test

每个Worktree对应独立分支。

禁止共享开发分支。

------

# 编码规范

编码前先明确：

- 输入
- 输出
- 异常处理
- 日志

要求：

- 高内聚
- 低耦合
- 配置集中管理
- Prompt集中管理

禁止硬编码路径。

禁止硬编码配置。

------

# 测试规范

每个Agent完成开发后：

必须先执行测试。

至少包含：

## 单元测试

验证模块自身功能。

## 集成测试

验证模块之间协作。

## 主链路测试

验证：

PDF导入

→ OCR解析

→ Chunk切分

→ Embedding

→ Milvus入库

→ 检索

→ 回答

完整流程。

------

# 合并规范

只有满足以下条件才能合并：

1. 单元测试通过
2. 集成测试通过
3. 主链路测试通过
4. 无严重Lint错误
5. 满足RAG_B_REFACTOR_PLAN.md要求

否则禁止合并。

------

# 验收原则

最终系统必须满足：

- 支持扫描PDF导入
- 支持OCR解析
- 支持Chunk切分
- 支持Milvus检索
- 支持引用页码
- 支持证据展示
- 支持拒答
- 支持基础评估

所有实现均以：

RAG_B_REFACTOR_PLAN.md

作为最终需求依据。

当Skill与需求文档冲突时：

以需求文档为准。