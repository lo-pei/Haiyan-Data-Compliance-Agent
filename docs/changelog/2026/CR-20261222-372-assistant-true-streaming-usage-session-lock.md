# CR-20261222-372 · 对话助手真流式、provider usage 计量与会话级运行锁

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-372 |
| 项目版本 | v0.293.1 → v0.294.0 |
| 变更类型 | feat（后端助手运行时 + LLM 客户端 + 迁移 0078 + 前端用量展示） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 前端 / 架构） |
| 关联里程碑 | M1 内测 · agent 架构补齐（第二轮） |
| 关联 CR | CR-20261222-369（服务端配置/会话/MCP/hooks/subagents）、CR-20261222-368（v1 流式运行时）、CR-20261222-370（UI 批次） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-369 之后仍有两个「看起来完成、实际不完整」的点（见 [Agent 架构审核 §9](../../Agent架构审核-20261222.md)）：

1. **流式是前端模拟的**：模型路径调用非流式 `complete_chat` 等完整回复后才切成 `stream_event` 分片；`usage` 永远是 `null`，上下文环仍是字符估算。这既不是真流式，也无法做成本/上下文预算。
2. **会话没有并发保护**：两个标签页同时对同一 `session_id` 发送，会各自读取旧历史、交错写入 `assistant_runs`；进程崩溃或客户端断开可能留下 `running` 行和永久占用的会话。

本 CR 按「先补真实能力，再谈扩展」的顺序完成这两项；服务端上下文压缩留作下一 CR。

## 2. 变更内容

### 2.1 真实 provider 流式（`src/idca/llm/openai_compat.py`）

- 新增 `OpenAICompatClient.stream_chat(messages, tools=..., cancel_event=...)`（async generator）：
  - 请求 `stream=True` + `stream_options={"include_usage": True}`，逐行解析 `data:` SSE；
  - 累积 `delta.content` 即时产出 `{"type":"text","text":...}`；`reasoning_content` / `reasoning` 产出 `{"type":"reasoning",...}`（运行时暂不展示）；
  - 按 `index` 拼接 `delta.tool_calls[].function.arguments` 与 `id/name`，结束时组装成标准 assistant message；
  - 最终 chunk 的 `usage` 存入 `last_usage`，并以 `{"type":"done","message":...,"usage":...}` 结束；
  - 上游返回 `application/json`（不支持流式）时自动按普通响应解析、发一次 `done`；HTTP 错误转 `LLMError`；
  - 每次读取前检查 `cancel_event`，用户取消时抛 `asyncio.CancelledError`。
- `complete_chat` 同样记录 `last_usage`（usage 为 `data.get("usage")`）；构造函数新增可选 `transport`（httpx MockTransport 可用于测试）。
- `OpenAICompatClient.supports_streaming = True` 供 runtime 探测；旧 fake client 没有该属性时保持原 `complete_chat` 路径（向后兼容既有测试与第三方客户端）。

### 2.2 运行时（`src/idca/domains/assistant/runtime.py`）

- 新增 `_stream_delta()` 与 `_add_usage()`；模型每轮在 `IDCA_ASSISTANT_LLM_STREAM_ENABLED=true`（默认）且客户端支持时走 `stream_chat`，否则保持 `complete_chat` + `_await_cancellable`。
- 真流式时文本 delta 立即以 `stream_event` 发出；最终轮已经流式输出时**不再**二次发送 `_chunks()` 模拟分片，避免重复正文。
- 工具调用前的模型前言（`content` 与 `tool_calls` 同时出现）：仍发一条 `assistant thinking` 摘要；前端收到 `tool_use` 时清空已累积的临时正文（见 §2.4），防止把前言与最终答复拼在一起。
- 汇总每轮 `client.last_usage` 为运行级 `usage = {prompt_tokens,completion_tokens,total_tokens,calls}`，写入 `assistant_runs.usage`、SSE `result.usage` 与 `assistant_run_completed` 审计（只记数字）。
- 非流式回落路径、失败回落本地、`max_turns`、hooks 与工具调用逻辑保持不变；`stream_event` 仍是同一 SSE 事件形状。

### 2.3 会话级运行锁与可靠收尾（迁移 0078）

- `assistant_sessions` 新增 `active_run_id`（String(40), nullable）与 `active_run_expires_at`（DateTime(timezone=True), nullable）；迁移 `0078_assistant_session_lock`。
- `sessions.py`：
  - `acquire_session_lock()`：条件 `UPDATE ... WHERE active_run_id IS NULL OR active_run_expires_at IS NULL OR active_run_expires_at < now`，以 `rowcount == 1` 判定拿到锁（跨进程/多副本安全的数据库 CAS；SQLite 下加 `synchronize_session=False` 规避 naive/aware 比较）；
  - `renew_session_lock()` / `release_session_lock()`：只续/只释放自己持有的锁；
  - `create_run(..., run_id=None)` 接受预生成 run id；
  - `finalize_run()` 在同一事务中把 `active_run_id/expires` 清空（只在持锁者是自己时）；
  - `recover_stale_assistant_runs()`：启动时回收租约已过期的会话锁及其 running 运行，以及租约时长之前遗留、且未被有效锁保护的 running 运行，统一标 `failed` 并写用户可读原因「运行已中断（服务重启或超时），请重新发送。」；有效租约不动（避免多副本误杀）。
  - `get_or_create_session()` 处理并用同一新 session id 并发建档的 `IntegrityError`（回滚后回读归属）。
- `run_service.prepare_run()`：先 `new_run_id()` → `acquire_session_lock` → 读历史 → `create_run`；抢锁失败抛 `AssistantRunConflictError`（HTTP 409，错误码 1011，消息「当前会话已有运行中的请求，请等待完成或先停止」）；`create_run` 失败时释放锁（`try/except`）。已用局部变量保存 committed 前字段，避免 commit 使 ORM 对象过期后的 lazy-load。
- `run_service.recorded_stream()`：运行时每 30 秒（按事件驱动）续租一次，长任务不会被误判过期。
- `api/main.py` lifespan：启动时调用 `recover_stale_assistant_runs(session)`。
- `platform/errors.py` 新增 `AssistantRunConflictError`（409/1011）。

### 2.4 前端（`apps/web/src/lib/api.ts`、`app/page.tsx`）

- `AssistantStreamEvent` / `AssistantSessionMessage` 新增 `usage`；`Message` 增加 `usage`，`result` 到达时保存到对应助手消息。
- 上下文浮层：
  - 优先取最近一条带 `usage` 的助手消息（`AssistantUsage`），显示「来自最近一次模型调用的服务端 usage」与「输入 / 输出」拆分；百分比分母用服务端 `options.context_window_tokens`（`IDCA_ASSISTANT_CONTEXT_WINDOW_TOKENS`，默认 128000）；
  - 无 usage（本地规划器 / 旧会话）时保留原字符估算，并明确标注「估算值（未获得服务端 usage）」；
  - 圆环、弹层数字都不再写死 `1M`。
- 处理真流式工具前言：`tool_use` 事件到达时清空 `accumulated` 与 `message.text`（前言已在上一条 thinking trace）；其余流式累积逻辑不变。
- `AssistantOptions` 类型及 `options_payload` 返回 `context_window_tokens`。
- 其余前端行为（服务端偏好、模型目录、MCP、会话恢复、停止按钮）不变。

### 2.5 配置与测试

- `platform/config.py` / `.env.example` 新增：`assistant_llm_stream_enabled`（true）、`assistant_context_window_tokens`（128000）、`assistant_run_lease_seconds`（1800，5–86400）。
- 新增 `tests/test_assistant_streaming.py`（5 项）：
  - `OpenAICompatClient.stream_chat` 解析 text / 分片 tool_calls / usage，请求体断言 stream 选项；
  - 上游返回 `application/json` 时的流式回退；
  - runtime 真流式（两轮：前言 + 工具 → 最终文本）文本 delta 拼接一次、tool_use 正常、`result.usage` 汇总 `calls=2`、不调用 `complete_chat`；
  - 会话锁：有效锁时 `POST /assistant/runs` → 409，租约过期后可接管，运行结束锁自动清空；options 含 `context_window_tokens`；
  - `recover_stale_assistant_runs` 只回收过期锁/运行，不动有效租约。
- 既有 21 项助手测试继续通过（共 26 项）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `llm/openai_compat.py`、`domains/assistant/runtime.py`、`sessions.py`、`run_service.py`、`preferences.py`、`platform/config.py`、`platform/errors.py`、`api/main.py`；前端 `api.ts` / `page.tsx` |
| 接口 API | 是 | `POST /assistant/runs` 可能返回 **409/1011**（同会话已有运行）；SSE `result.usage` 有真实值；`GET /assistant/options` 增 `context_window_tokens`；`GET /assistant/sessions/{id}` 的 messages 带 `usage` |
| 数据模型/迁移 | 是 | 0078 为 `assistant_sessions` 增 `active_run_id` / `active_run_expires_at`（nullable，不重写旧数据） |
| 配置/环境变量 | 是 | 新增 3 个 `IDCA_ASSISTANT_*`（流式开关、上下文窗口、运行租约） |
| 规则 DSL | 否 | 未动 |
| Prompt | 否 | 未改系统提示词 / 4 个 LLM 通道 prompt |
| 部署清单 | 否 | 无 Docker/compose 变化 |
| 权限/安全 | 是 | 会话级并发互斥（409）；启动回收过期运行；usage 只记 token 数字；其余权限/闸门不变 |

## 4. 兼容性与迁移

- 迁移 0078 只加可空列，可在现有库上直接 `alembic upgrade head`；`alembic downgrade 0077_assistant_agent_v2` 可回退。
- 旧 fake / 第三方 LLM 客户端没有 `supports_streaming`/`stream_chat` 时仍走 `complete_chat`，旧测试与旧接入不受影响；真实 `OpenAICompatClient` 默认走流式，可用 `IDCA_ASSISTANT_LLM_STREAM_ENABLED=false` 强制非流式。
- `usage` 字段为新增可选字段，老会话无 usage；未改变 `AssistantRunRequest` 契约。
- 同一会话并发发送的行为从「可能交错」变为显式 409（前端会显示错误）；不同会话不受影响。
- 上下文窗口默认从隐含 1M 改为可配置 128000（仅影响百分比展示；真实用量来自 provider usage）。

## 5. 验证方式与结果

- `python -m pytest -q tests/test_assistant_streaming.py tests/test_assistant_v2.py tests/test_assistant_runtime.py`：**26 passed**。
- `ruff check .`：通过；`npx tsc --noEmit`：通过。
- 临时 SQLite 库 `alembic upgrade head` + `alembic check`：无漂移；本地 dev 库已升级到 0078（随后 CR-373 升到 0079）。
- 全量回归：`python -m pytest -q` → **868 passed, 6 skipped**（318.42s；含 CR-372 的 5 项与 CR-373 的 3 项压缩测试）。

## 6. 回滚方案

`git revert <本次提交>`；手改则：

1. `alembic downgrade 0077_assistant_agent_v2` 删除 0078 两列；
2. 删除 `tests/test_assistant_streaming.py`，恢复 `openai_compat.py` 到 CR-368 版本（去 `stream_chat`/`last_usage`/`transport`）；
3. 恢复 `runtime.py` 的模型 loop 到 `complete_chat` + 模拟分片、去掉 usage 汇总；
4. 删 `acquire/renew/release_session_lock` / `recover_stale_assistant_runs` 的调用与 `AssistantRunConflictError`，移除 `platform/errors.py` 新类、config 三个字段与 `.env.example` 三行；
5. 前端恢复上下文估算 1M 写法、移除 `usage` 字段与 `tool_use` 清空 `accumulated` 的两行。

## 7. 遗留与下一步

- **下一 CR-372**：服务端上下文压缩（当前「压缩上下文」仍只折叠页面显示；`assistant_runs` 全量进模型历史）。本 CR 的 `usage` 已为 token 预算打底。
- 流式取消只在每个 SSE 行/分片到达时检查 `cancel_event`；上游长时间无数据时最长要等 `llm_timeout_seconds`（60s）才中断（可后续用独立读取任务 + `asyncio.wait` 实现）。
- 未实现 provider 重试/退避、每用户限流、token/费用预算与成本账本；`usage` 仅从 provider 返回，若端点忽略 `stream_options` 则为 `null`（会回落估算）。
- `reasoning_content` 已被客户端解析但 runtime 未展示（避免暴露完整思维链）。
- 仍无 PostgreSQL 级并发锁测试（条件 UPDATE 在 PG 上语义相同）；线上多副本的取消仍仅在进程内，`recover_stale_assistant_runs` 只在启动时跑一次（无周期巡检）。
- 本地 dev 库需执行 `alembic upgrade head` 并重启 uvicorn 才能使用 409/usage 新行为。

## 8. 决策记录

- **真流式做在 provider 客户端**：`stream_chat` 是 async generator，runtime 用 `supports_streaming` 探测，避免强迫 fake/第三方 client 实现新接口；非流式保持兼容。
- **usage 汇总按运行**：多轮 tool loop 的 usage 相加并记 `calls`，便于后续成本账本；provider 不返回时不伪造 usage。
- **会话互斥用数据库条件 UPDATE**：不依赖进程内锁，多副本也能生效；锁带租约，崩溃可由启动回收/新运行接管。
- **不放宽权限**：本 CR 不改权限档位/工具；`usage` 只写数字，不记回复原文。
