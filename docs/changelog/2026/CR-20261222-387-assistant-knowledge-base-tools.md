# CR-20261222-387 · 对话助手接入云端个人知识库只读工具（search_knowledge_base / read_knowledge_note）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-387 |
| 项目版本 | v0.302.2 → v0.303.0 |
| 变更类型 | feat（对话助手工具扩展：接入 CR-383 云端知识库只读检索 / 读取） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 架构） |
| 关联里程碑 | M1 内测 · Agent 架构与个人知识库联动 |
| 关联 CR | CR-383（个人知识库：云端 / 本机双模式、检索与 RAG）、CR-369（助手只读工具 / TOOL_SPECS）、CR-377（MCP / 租户工具）、CR-384（个人设置中心） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-383 已完成个人知识库（`/knowledge`）：账号级云端知识库（`KnowledgeBase` / `KnowledgeNote` / `KnowledgeChunk`）与浏览器本地文件夹知识库（File System Access API，内容不上服务器）。

此前对话助手只能查工作区概览与内置法规，无法使用用户自己沉淀的合规笔记。STATE 下一步第 10 项也明确列出「知识库接入对话助手工具」。本 CR 把**当前账号的云端知识库**接入助手只读工具：

- 本地文件夹知识库只存在浏览器 IndexedDB 与用户磁盘，服务端无法访问——工具描述、system prompt 与返回文案都明确写出这一边界，**不假装能检索本地库**。
- 知识本身是用户内容（可能含笔记里的间接提示），沿用只读工具白名单、租户/用户隔离与工具内容注入防护（CR-384）。

## 2. 变更内容

### 2.1 新工具（`src/idca/domains/assistant/tools.py`）

- **`search_knowledge_base`**
  - 参数：`query`（1–200 字）、`kb_id`（可选，≤36）、`limit`（1–5，默认 3）。
  - 权限：`document:read`；只读。
  - 行为：通过 `knowledge_service.list_bases(session, user=当前用户)` 只列出**当前租户 + 当前用户**的云端知识库；指定 `kb_id` 时仅在该库中检索，未指定时聚合全部云端知识库；每个库调用 `search_kb_notes`（沿用 CR-383 的中文 bigram / 英文词 IDF 检索与 snippet），合并后按 score 降序取前 `limit`。
  - 返回：`ok=True` + 摘要（命中标题 / 知识库名 / snippet，明确注明「仅当前账号；本地文件夹知识库不在服务端」）；`data={hits, total, searched_bases}`；每条 hit 含 `kb_id / kb_name / note_id / title / folder / tags / snippet / score`。
  - 无云端知识库 / 无命中：仍 `ok=True`，给出明确空态说明；指定了别人的或不存在的 `kb_id`：`ok=False, code="not_found", summary="知识库不存在或无权访问"`（不泄露存在性）。
- **`read_knowledge_note`**
  - 参数：`kb_id`（≤36）、`note_id`（≤36）。
  - 权限：`document:read`；只读。
  - 行为：调用 `knowledge_service.get_note_detail(session, user=当前用户, kb_id, note_id)`；返回标题、目录、标签与最多 4000 字正文（超长截断并提示）。
  - 返回：`data={kb_id, note_id, title, folder, tags, content_chars, truncated}`；跨账号 / 未知 ID 统一 `not_found`。
- 两工具加入 `TOOL_SPECS`；模型 tool-calling loop 通过既有 `openai_tool_definitions()` 自动发现；本地确定性规划器不调用它们（无对应 intent，行为不变）。
- `ToolContext` 的 `tenant_id / user_id` 通过轻量 `SimpleNamespace(tenant_id=..., id=...)` 传入知识服务（该服务只依赖这两个字段）；**不信任客户端传入的用户 / 租户**。

### 2.2 模型提示（`domains/assistant/runtime.py`）

`_MODEL_SYSTEM_PROMPT` 增补：需要查阅当前账号的云端个人知识库时调用 `search_knowledge_base`，必要时用 `read_knowledge_note`；本地文件夹知识库只在浏览器本地，服务端无法检索。

### 2.3 测试（`tests/test_assistant_knowledge_tools.py`，4 项）

1. 注册表：两工具存在、`read_only=True`、权限为 `document:read`；`openai_tool_definitions()` 包含两者；描述明确不覆盖本地知识库。
2. 自有云端库：通过 `/api/v1/knowledge` 建库 + 建笔记 → `search_knowledge_base` 命中（kb/note id、名称、目录、标签、snippet）；指定 `kb_id` 单库检索；`read_knowledge_note` 返回正文（长度、未截断、含关键词）。
3. 账号隔离：另一个用户（admin）用同一查询无该 note 命中；用 reviewer 的 `kb_id` 检索 / 读 note 均 `not_found`；无 `document:read` 权限时 `permission_denied`。
4. 无云端知识库 / 无命中：返回 `ok=True` 的空结果与明确提示。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/assistant/tools.py`（新增 args / handlers / 两个 ToolSpec）、`domains/assistant/runtime.py`（system prompt 一句）；新增测试 |
| 接口 API | 否 | 无新增 / 修改端点；知识库既有 API 不变 |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 未动 |
| Prompt | 是 | 模型 system prompt 增补知识库工具说明；不改变本地规划器 |
| 部署清单 | 否 | 无变化 |
| 权限/安全 | 是 | 工具权限 `document:read`；严格按当前登录用户 `tenant_id + user_id` 范围；跨用户 / 未知 id 返回 not_found；结果仍经 `guard_tool_content`（CR-384）检查后回填模型 |

## 4. 兼容性与迁移

- 无迁移 / 无 API 破坏 / 无既有工具改名。
- 模型规划器可见工具多两个（需模型自身在合适问题下调用；不保证每次选择正确）；本地规划器与评测集 27 条本地基线不受影响。
- 工具仅覆盖**云端**知识库；本地文件夹知识库不在服务端，无法被助手读取（工具与 prompt 均已说明）。
- 依赖 `document:read`：当前四档权限（view / review / approve / auto 等）与内置角色均含 `document:read` 的账号可用，缺权限时返回 `permission_denied`。

## 5. 验证方式与结果

- `python -m pytest -q tests/test_assistant_knowledge_tools.py`：**4 passed**。
- 助手 + 评测 + 设置相关 11 个测试文件：**59 passed**。
- `ruff check .`：通过。
- 全量回归：`python -m pytest -q` → **927 passed, 6 skipped**（462.79s；含 CR-387 新增 4 项）。
- 未在真实模型路径验证模型是否主动选择这两个工具（本地无 LLM Key）；未做向量检索 / 重排 / RAG 引用核验（复用 CR-383 词法检索 snippet）。

## 6. 回滚方案

`git revert <本次提交>`；或手改：删除 `SearchKnowledgeArgs` / `ReadKnowledgeNoteArgs` / `_search_knowledge_base` / `_read_knowledge_note` 及 `TOOL_SPECS` 中两个 ToolSpec；删除 runtime system prompt 的知识库一句；删除 `tests/test_assistant_knowledge_tools.py`。无 DB / API 变更需回滚。

## 7. 遗留与下一步

- 仅云端口知识库；本地文件夹知识库无法被服务端助手读取。
- 检索依赖 CR-383 的 bigram / IDF 词法匹配，无向量 / 混合检索 / 重排；对同义改写、跨语言召回有限。
- 没有「列出全部云端知识库 / 笔记」工具；模型需要先搜索才能拿到 id；无分页 / 连续读取 / 按标题精确打开。
- 片段摘要上限（snippet）与正文 4000 字截断可能丢失长文后文；没有按 heading 范围读取。
- 没有专门的知识库工具评测题；未测真实模型工具选择率 / 引用正确性；无「回答引用知识库笔记的 citation 结构」（只走普通 tool trace）。
- 无知识库内容对助手的自动上下文注入（不做隐式检索；仅模型主动调用工具）。
- 写能力（新建 / 修改笔记）不在本 CR，继续遵守只读边界。

## 8. 决策记录

- **只接云端库，不伪造本地库**：本地知识库在浏览器/磁盘，服务端不可达；工具描述与文案显式说明，避免用户误以为助手能读本地文件。
- **不新写知识服务，直接复用 CR-383 `search_kb_notes` / `get_note_detail`**：共用检索、分块、审计与租户/用户隔离，避免两套实现漂移。
- **不让本地规划器自动新增意图**：知识库问答是模型 tool-calling 场景，本地确定性规划器保持原行为与 27 条评测基线；模型路径可自由调用两个新工具。
- **输出先经工具内容注入防护**：知识笔记是用户内容，仍可能包含间接注入；继续走 CR-384 `guard_tool_content` 与 system prompt 不可信数据约束。
