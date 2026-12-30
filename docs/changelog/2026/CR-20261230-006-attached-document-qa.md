# CR-20261230-006 · P0-2b：首页已解析文件进入本地原文摘录问答

## 元信息

| CR 编号 | CR-20261230-006 |
| --- | --- |
| 项目版本 | v0.383.0 → v0.384.0 |
| 变更类型 | feat（首页已解析文件问答、助手运行契约、只读文件检索工具；本地摘录，不调用生成模型） |
| 日期 | 2026-12-30 |
| 责任人 | A（后端/集成；协作者 attachments-backend、attachments-ui） |
| 关联 CR | CR-20261230-005（首页真实上传/解析/发起审查最小闭环）、CR-20261230-004（审查引用快照）、产品建议书二.2、产品与功能完善计划 Phase 2 P0-2b |
| Git commit | 见包含此文件的提交 |

## 用户要求与目标

首页已经能真实上传解析文件并“发起完整审查”，但对话助手仍不读取正文（CR-20261230-005 明确保留的缺口）。本 CR 把已解析文件接入问答：用户选择“发送问题”即基于已解析文件做**本地原文摘录检索**（不调用生成模型），也可继续对单个文件点击“发起完整审查”。回答必须标明文件名、版本指纹、段落位置与原文摘录；同名异文、空文件、失败文件和移除后的文件不得被误用或误称已读。

## 1. 实现

### 后端（`src/idca/domains/assistant/`，无数据库迁移）

- **请求契约**（`contracts.py`）：`AssistantRunRequest` 新增可选 `document_ids`，默认空、最多 **10 个**；校验时去除首尾空白并拒绝空串、重复与超长标识；不传时与旧客户端完全兼容。
- **运行前校验与传递**（`run_service.py`）：`prepare_run` 在创建运行前校验每个文档属于当前租户、`status == "parsed"` 且 `char_count > 0`；任一不满足即抛出可读错误并释放会话锁，不创建成功的运行。`PreparedRun` / `recorded_stream` 将文档 ID 传入运行上下文；旧 `messages` 入口同样保留 `document_ids`。
- **新只读工具 `search_attached_documents`**（`tools.py` + 新模块 `attachments.py`）：
  - 参数仅有 `query`（≤500 字）与 `limit`（1–5，默认 3），**不接受文档 ID 参数**；只能检索本次运行附带的文档，读取时同时校验租户，未附带文档与跨租户文档不可检索。
  - 复用 `idca.domains.knowledge.markdown` 的中文 bigram/ASCII 词法检索与原文摘录函数 `query_terms` / `retrieve_chunks` / `extract_excerpt`；按文档聚合最佳命中分，仅保留最佳分达到全局最高分 **50%** 的文件（防止同名但不相关的版本仅凭通用词进入引用）；`limit` 始终为总展示上限。
  - 命中返回 `document_id`、`filename`、`sha256`/`sha256_short`、`char_count`、`segment_index`（0 起始）、`heading`、`quote`（所属 segment 原文连续子串）、`char_start`/`char_end`（相对该 segment）、`segment_char_start`/`segment_char_end` 与 `score`；回答显示文件名、版本指纹（sha256 前 8 位）、**第 N 段（显示为 1 起始）**、标题（如与正文重复则保留原文，不额外改写）与原文摘录。
  - 无命中明确返回“未在已附带的 N 份已解析文件中找到相关原文段落……不编造内容”；未附带文档或运行中文件失效时返回可读错误（不 500）。
- **运行时与回答**（`runtime.py`、`planner.py`）：
  - 只要 `document_ids` 非空，强制走本地摘录通道，**不调用生成模型**（即使 `assistant_llm_enabled` 或用户选择了模型）；额外的 `attached_documents` intent 输出与既有本地运行相同形状的 SSE 事件（init / thinking / tool_use / tool_result / text / result）。
  - 最终 `reply.title = "基于已解析文件回答"`、`reply.actions = []`；回答正文以“本地摘录式检索（不调用生成模型）”开头，逐条给出引用并附“以上为本地原文摘录……未生成法律结论”。
  - 普通无附件运行保持原逻辑、原工具清单（不暴露附件检索工具）与原模型通道；审计 detail 增加 `attachment_count`（只记数量，不记正文）。
- 未新增 Alembic 迁移；附件只在单次运行上下文中按 ID 使用，不写入新列。

### 前端（`apps/web/src/lib/api.ts`、`apps/web/src/app/page.tsx`）

- `streamAssistantRun` 新增 `documentIds?: string[]`，仅当有值时才在请求 body 中带 `document_ids`（普通文本问答不改变旧请求形状）。
- `send(raw)` 在发送当时快照可用附件并上送其文档 ID：只取 `status === "parsed"`、`document` 存在且 `char_count > 0` 的附件；发送后附件保留，后续提问继续使用；新对话清空附件。失败、上传中、空文本附件绝不上送。
- **发送门槛**：有任一 `uploading` 附件时禁用发送；有附件但没有任何“已解析且非空”文件时禁用发送；可用已解析附件超过 10 份时禁用发送并提示移除；`send()` 内部同样校验（防 Enter/表单绕过）。禁用原因同时显示在附件区提示条、按钮 `title` 与 `aria-describedby` 关联文本中。存在已解析 + 失败文件时允许发送，仅使用已解析文件。
- **空文件/扫描件无可读文本**：后端返回 `status === "parsed"` 但 `char_count <= 0` 时，前端按失败/无可用文本展示（“未解析到可用文本（可能为空文件或扫描件），请重试或移除”），不提供“发起完整审查”或问答资格；重试/移除保留。
- **版本指纹**：已解析附件卡片显示 `sha256` 前 8 位（“版本 xxxxxxxx”），完整 SHA-256 放在 `title`；同名异文可区分。
- **界面文案**：删除“对话暂不读取文件正文”“不会收到或读取文件内容”等已不成立的提示；改为说明发送问题将基于已解析的 N 份文件做“本地原文摘录问答（不调用生成模型）”，回答会标出文件名、版本、段落序号与原文摘录；也说明这是本地摘录、不是生成式法律结论，并保留逐文件“发起完整审查”“转到文档审查”（仅携带 draft，不自动提交）等行为。
- 稳定数据钩子：区域 `data-usable-count` / `data-send-blocked`、卡片 `data-attachment-usable` / `data-document-id` / `data-sha256-prefix`，便于后续前端自动化。

## 2. 验证

### 自动检查

- 新增 `tests/test_assistant_attachments.py` **10 项**：schema 数量/空/重复/空白规范化/旧入口兼容；`prepare_run` 拒绝跨租户、未解析与空文本并保持顺序；工具同名异文精确摘录与版本区分、未附带同租户文件不可检索、跨租户不可见、越权参数拒绝、无附件/无命中/运行中失效可读错误；带文件运行即使 LLM 可用也强制本地、模型调用次数为 0、事件/回答/审计包含附件数量；普通运行不暴露附件工具。
- Lead 最终运行：
  - `pytest tests/test_assistant_attachments.py -q` → **10 passed**；
  - assistant 相关 16 个测试文件 → **97 passed**（`test_assistant_attachments/compression/conversation_titles/hooks/knowledge_tools/mcp_registry/prefs/project_folders/runtime/skills/streaming/subagents/usage/v2`、`test_user_ui_preferences`、`test_agent_eval_harness`）；
  - `npx tsc --noEmit` → **exit 0**；`py_compile` 新增/修改模块通过。
  - 协作者另做隔离逻辑断言（临时脚本，不入库）：前端发送/禁用/版本/上限/空文本/数量边界等 45 项通过。

### 真实 Headless Chrome 登录态联调（真实 `var/idca.db`，测试前备份）

测试前备份：`var/backups/idca-before-p02b-qa-uitest-20261230T011840.db`。使用三份文件：两份**同名** `同名隐私政策.txt`（A：89 字，sha256 前 8 位 `760e13ce`，含“星海计划-ALPHA-2026”；B：76 字，`1086f1be`，含“青岚计划-BETA-2026”），以及一份 0 字节 `空白文件.txt`。

1. 上传后：A、B 显示“已解析”，分别显示“解析结果：89 字 / 76 字”和各自版本指纹；空文件显示“失败 / 未解析到可用文本（可能为空文件或扫描件）”，无可用文档 ID；附件区显示“已解析 2 份文件，另有 1 份失败”，明确仅使用 2 份已解析文件做本地原文摘录问答（不调用生成模型）。旧误导文案不存在。
2. 问 A 短语“星海计划-ALPHA-2026 出现在哪一段”：浏览器实际 POST `/api/v1/assistant/runs` → **200**，请求体 `document_ids` 恰为 A、B 两个已解析文档 ID，**不含空文件**；回答引用 `版本 760e13ce`、第 1 段、原句，并明确低相关的另一份同名文件未列入引用。数据库该运行 `status=completed`、`engine=local`、`model=""`、`intent=attached_documents`。
3. 问 B 短语“青岚计划-BETA-2026”：附件保留且仍只上送 A、B 两个 ID；回答引用 `版本 1086f1be`、第 1 段与原句，不再引用 A；会话 ID 保持同一会话。对应审计 `attachment_count=2`。
4. 移除 A 后第三问仍问“星海计划-ALPHA-2026”：请求体 `document_ids` 只含 B 的 ID，回答只基于剩余 B（未出现 A 的版本/原句引用）；审计 `attachment_count=1`。随后移除 B，仅剩失败空文件时，发送按钮禁用，提示“附件中没有可用的已解析文本（可能为空文件或扫描件），请重试或移除后再发送。”；移除空文件后发送按钮恢复可用。
5. 测试后已停止后端、恢复备份数据库、删除 3 个测试文档的 `var/storage/<tenant>/<doc_id>` 目录并重启。恢复后核对：文档 **12** / 审查 **12** / finding **190** / 助手运行 **13** / 会话 **2**；3 个测试文档、测试会话 `smy9mae78tkdg` 与对应运行均不存在；迁移 head 为 `0093_review_citation_snapshot`。

## 3. 未完成边界 / 已知限制

- **当前是本地词法摘录问答，不生成归纳性回答**；检索不含向量召回/重排/大模型推理，问题与原文无词面重叠时可能无命中（会如实说明）；不输出法律结论。附件问答强制本地，普通无附件对话仍可用所选模型。
- 空文件与无可读文本的扫描件通过 `char_count == 0` 统一拦截；**不做 OCR**。扫描件若解析出非空正文即按普通文本检索。
- 附件只在当前浏览器会话选中并随每次请求重发；**刷新页面不恢复附件**。助手回答与引用文本已随会话持久化，可在历史中回看。
- 单次最多 10 份已解析文件；超过时前端禁用发送并提示移除（不静默截断）。
- 移除上传中的附件只会阻止其界面回写，**不会中止已发出的服务端上传/解析请求**；服务端可能保留对应文档记录（尚未被问答使用）。服务端取消解析仍属后续。
- 未新增专门的前端浏览器自动化测试；本次以真实无头 Chrome 手动脚本 + 类型检查 + 隔离逻辑断言验证。未做 PostgreSQL/RLS 实连测试（现有 assistant 测试为临时 SQLite；查询均带 `tenant_id`）。

## 4. 文件与回滚

- 后端：`src/idca/domains/assistant/contracts.py`、`run_service.py`、`runtime.py`、`tools.py`、`planner.py`，新增 `attachments.py`；测试新增 `tests/test_assistant_attachments.py`。
- 前端：`apps/web/src/lib/api.ts`、`apps/web/src/app/page.tsx`。
- 文档/版本：本 CR、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`（版本徽章）、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 无迁移、无既有字段语义变化；回滚可还原上述代码与版本号。测试产生的文档、助手运行、会话与存储已清理，真实库已恢复至测试前备份。工作区有并行未提交改动，本次未单独 git 提交/推送。
