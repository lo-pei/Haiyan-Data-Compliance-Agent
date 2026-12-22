# CR-20261222-373 · 对话助手服务端上下文压缩（较早轮次折叠为摘要并标记 compacted）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-373 |
| 项目版本 | v0.294.0 → v0.295.0 |
| 变更类型 | feat（后端助手会话压缩 + 迁移 0079 + 前端压缩按钮接入） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 前端 / 架构） |
| 关联里程碑 | M1 内测 · agent 架构补齐（第三轮） |
| 关联 CR | CR-20261222-369（会话持久化；当时「压缩上下文」只是页面折叠）、CR-20261222-372（真流式 / usage / 会话锁） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-369 引入服务端会话后，「压缩上下文」按钮被迫改成「只折叠当前页面显示」的本地行为：用户点压缩后页面看起来短了，但下一次 `POST /assistant/runs` 仍会由服务端把全部旧 `assistant_runs` 送进模型；模型上下文没有变短，也没有持久化压缩结果。CR-372 已经提供真实 usage 作为预算基础，本 CR 完成服务端压缩闭环。

## 2. 变更内容

### 2.1 数据模型与迁移 0079

- `platform/models.py`：
  - `AssistantSession.history_summary`（Text，默认空串）：较早轮次的摘要；
  - `AssistantRun.compacted`（Boolean，默认 false）：该运行已被压缩、不再单独进入模型历史，但**仍保留**在 `assistant_runs` 供审计/回溯。
- `alembic/versions/0079_assistant_context_compression.py`：batch 为 `assistant_sessions` 加 `history_summary`、为 `assistant_runs` 加 `compacted`（均有 server_default；SQLite/PostgreSQL 通用）。`alembic downgrade 0078_assistant_session_lock` 可回退。

### 2.2 服务端压缩（`domains/assistant/compaction.py`）

- `compress_session(session, tenant_id, user_id, session_id, keep_last=6, client=None) -> CompressionResult`：
  - 校验 `keep_last` 在 2–20；`require_session` 做租户+用户归属；会话有 `active_run_id`（运行中）时抛 `AssistantRunConflictError`（409/1011），不压缩运行中的会话；
  - 活跃（`compacted=false`）轮次 ≤ keep_last 时返回 `compressed=false`，不写摘要；
  - 较早轮次 `older = active[:-keep_last]` 保留 `user_text`、助手 `reply.body`、错误信息拼成 transcript（≤6000 字）；最近 `keep_last` 轮保持原样；
  - 有模型客户端时调用 `llm_summary()`：`complete_chat`（`tools=None`，不会触发工具）把「已有摘要 + transcript」合并成 ≤2000 字中文摘要，记录 provider usage 供审计；模型调用失败/无文本时 **回落确定性摘要**（规则提取：此前 N 轮 + 每轮用户/助手摘录、截断）；
  - 合并旧 `history_summary` 与新摘要，按 2000 字上限优先保留新摘要；把 `older` 全部标 `compacted=True`、`session.history_summary` 更新、`updated_at` 刷新并 commit；
  - 返回 `{compressed, summarized_runs, kept_runs, method (llm|deterministic), summary, usage, summary_chars}`。
- `sessions.py`：
  - `load_history_messages()`：先放入 `history_summary`（assistant 消息，前缀「此前对话的压缩摘要（仅作背景）：」），再只遍历 `compacted=false` 的 runs；原有 30 条 / 16000 字截断继续生效；摘要最多 4000 字（模型入参限制）；
  - `session_detail()`：只返回未 compacted 的 runs 对应的 Message；若 `history_summary` 非空，在最前插入一条 `id=0` 的「上下文已压缩」摘要消息（`reply.title`、`reply.body=summary`）；`AssistantSessionDetailRead` 增 `history_summary` 字段；
  - `fork_session()`：复制 `history_summary` 与每个 run 的 `compacted`；
  - `list_sessions()` 的 `message_count` 只计未 compacted 的 runs。
- API `POST /api/v1/assistant/sessions/{session_id}/compress`（登录用户，租户+用户归属）：
  - 请求体 `AssistantSessionCompressRequest {keep_last: 2–20，默认 6}`（可省略）；
  - 若 `IDCA_ASSISTANT_LLM_ENABLED` 且主 LLM 已配置则用模型摘要，否则/失败确定性摘要；
  - 响应 `{compressed, summarized_runs, kept_runs, method, summary, usage, summary_chars, session}`（`session` 为压缩后的会话详情，前端直接替换消息列表）；
  - 压缩成功写 `assistant_session_compressed` 审计：`session_id / summarized_runs / kept_runs / method / summary_chars / prompt_tokens / completion_tokens`，**不写摘要正文**；
  - 运行中冲突走既有 `AssistantRunConflictError`（409）。

### 2.3 前端（`apps/web/src/lib/api.ts`、`app/page.tsx`）

- 新增 `compressAssistantSession(id, keepLast=6)` 与 `AssistantSessionCompressResult` 类型；`AssistantSessionDetail` 增 `history_summary?`。
- `page.tsx` 的 `compressContext()` 从「本地拼摘要」改为调用服务端压缩接口：用返回的 `session.messages` 替换消息列表并重算 `seq`；`compressed=false` 显示「当前对话轮次不足，无需压缩」，失败用 `optimizeError` 提示；仍关闭快捷菜单。
- 其它 UI（服务端偏好/模型/MCP、usage 上下文环、停止生成、服务端会话恢复）不变。

### 2.4 测试

- 新增 `tests/test_assistant_compression.py`（3 项）：
  - 4 轮运行 → `POST .../compress {keep_last:2}` → 2 轮进摘要、2 轮保留；`compacted` 标记 `[true,true,false,false]`；`load_history_messages` 首条为摘要、只有保留轮次 + 新问题；摘要消息在会话详情最前；审计只记元数据；再次压缩 `compressed=false`；压缩后继续对话正常；
  - 会话持有效 `active_run_id` 时压缩返回 409「运行中」；
  - 传入 fake 模型客户端时走 `method=llm`、摘要正文取模型输出、usage 落库、`history_summary` 等于模型摘要。
- 助手相关测试合计 **29 passed**（`test_assistant_compression.py` 3 + `test_assistant_streaming.py` 5 + `test_assistant_v2.py` 14 + `test_assistant_runtime.py` 7）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/assistant/compaction.py`；改 `sessions.py`、`contracts.py`、`api/routers/assistant.py`、`platform/models.py`；前端 `api.ts` / `page.tsx` |
| 接口 API | 是 | 新增 `POST /api/v1/assistant/sessions/{id}/compress`；`GET /assistant/sessions/{id}` 增 `history_summary`；压缩后 `messages` 只含摘要 + 未压缩轮次 |
| 数据模型/迁移 | 是 | 迁移 0079 加 `assistant_sessions.history_summary`、`assistant_runs.compacted`（可空/带默认，旧数据不重写） |
| 配置/环境变量 | 否 | 复用现有 `IDCA_ASSISTANT_LLM_ENABLED` / `IDCA_LLM_*`；未新增变量 |
| 规则 DSL | 否 | 未动 |
| Prompt | 是 | 新增压缩专用 system/user prompt（仅在压缩时调用，不在 4 个既有 LLM 通道 prompt 中） |
| 部署清单 | 否 | 无变化 |
| 权限/安全 | 是 | 压缩接口仅本人会话（租户+用户），运行中 409；摘要写库（会话数据本体），审计不记正文 |

## 4. 兼容性与迁移

- 迁移 0079 是加列（带 server_default），旧会话 `history_summary=""`、旧运行 `compacted=false`，行为与之前一致；`alembic downgrade 0078_assistant_session_lock` 可回退。
- `GET /assistant/sessions/{id}` 的 `messages` 在压缩后**减少**（被压缩轮次不再返回），同时 `history_summary` 提供摘要；旧客户端若不认识该字段仍能展示摘要消息（`reply.title/body` 是既有形状）。
- 压缩是不可逆的上下文操作（原 runs 仍在 DB 但不再进入模型/详情）；没有新增单独「取消压缩」接口，恢复旧上下文需要人工回滚 DB 或后续 CR。
- 模型摘要用 `complete_chat`，不要求 provider 流式；`usage` 若 provider 返回则用于审计，否则 deterministic/usage=None。

## 5. 验证方式与结果

- `python -m pytest -q tests/test_assistant_compression.py tests/test_assistant_streaming.py tests/test_assistant_v2.py tests/test_assistant_runtime.py`：**29 passed**。
- `ruff check .`：通过；`npx tsc --noEmit`：通过。
- 临时 SQLite 库 `alembic upgrade head` + `alembic check`：无漂移；本地 dev 库已升级到 0079。
- 全量回归：`python -m pytest -q` → **868 passed, 6 skipped**（318.42s；含 CR-372 的 5 项与 CR-373 的 3 项）。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. `alembic downgrade 0078_assistant_session_lock` 删除 0079 两列；
2. 删除 `src/idca/domains/assistant/compaction.py`、`tests/test_assistant_compression.py`；
3. 删除路由 `compress_assistant_session` 与 `AssistantSessionCompressRequest` / `AssistantSessionCompressRead` / `history_summary` 字段；
4. `sessions.py` 恢复 `load_history_messages`（不读 summary、不跳过 compacted）、`session_detail`（不插摘要消息、不过滤）、`fork_session`（不复制 summary/compacted）、`list_sessions` count 不过滤 compacted；
5. 前端移除 `compressAssistantSession` 与 `history_summary` 字段，恢复本地折叠版 `compressContext()`。

## 7. 遗留与下一步

- 压缩摘要由模型/规则生成，无「摘要质量金标」；模型失败时规则摘要较长（会占预算），`history_summary` 上限 2000 字但可能仍含旧内容。
- 没有压缩后的「撤销/恢复旧上下文」接口；原 runs 仅在 DB/审计侧保留，详情与模型不再看到。
- 没有按 token 预算自动触发压缩（达到阈值自动压缩），当前仅手动按钮；`keep_last` 固定由调用方传（页面默认 6）。
- 压缩摘要调用模型也会消耗 token（记入 `assistant_session_compressed` 审计的 prompt/completion 字段，但未计入某次 run 的 usage 账本）；成本账本仍未做。
- 多副本下压缩请求与运行并发由 `active_run_id` 锁保护；两个压缩请求并发没有额外互斥（后者会基于更新后的状态再压缩或 noop）。
- 仍无 PostgreSQL 级并发测试与 RLS 策略（沿用 CR-372 的限制）。

## 8. 决策记录

- **折叠而非删除**：被压缩的 runs 保留并标 `compacted`，审计/回溯不丢；模型历史与详情只展示摘要+保留轮次。
- **摘要角色沿用 assistant**：不引入 `system` 到 `AssistantMessageIn`（防客户端注入 system）；摘要以 assistant 前缀消息进入历史。
- **模型摘要失败自动退化**：确定性摘要保证压缩始终可用，且不需要额外配置。
- **压缩前必须无运行中请求**：与 CR-372 的会话锁一致，避免与正在读取历史的运行并发产生不可预期上下文。
