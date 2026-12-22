# CR-20261222-369 · 对话助手 v2：服务端运行配置、会话持久化、真实 MCP 连接、hooks 与子 agent

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-369 |
| 项目版本 | v0.292.1 → v0.293.0 |
| 变更类型 | feat（后端助手运行时 v2 + 前端服务端化 + 迁移 0077） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 前端 / 架构） |
| 关联里程碑 | M1 内测 · agent 架构补齐 |
| 关联 CR | CR-368（v1 运行时与 [Agent 架构审核](../../Agent架构审核-20261222.md)）、CR-352（账号助手偏好）、CR-359/361/363/366/367/370（对话页权限、MCP、模型选择等 UI）；并行提交 CR-20261222-370 的 UI 反馈批次已在其之后合入同一工作区，本 CR 在其改动之上继续 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

[Agent 架构审核 §5](../../Agent架构审核-20261222.md) 的诚实清单指出：CR-368 只落地了 v1 运行时，
以下仍是「看起来生效、实际没有」的本机 UI 偏好或空白：

- 底部权限四档、模型选择器（含自定义模型 API Key）、8 个 MCP 连接器开关只存浏览器 localStorage，服务端完全不知道；
- 没有服务端会话 / 运行 / 事件持久化，`session_id` 只是回显，刷新或换设备即丢；
- 没有任何真实 MCP 连接（初始化、工具发现、工具调用）；
- 没有 PreToolUse / PostToolUse 等 hooks 注册表，也没有上下文隔离的 subagent。

本 CR 按审核报告的对标（Claude Agent SDK：Agent loop / Tools / Permissions / Hooks / Sessions /
Subagents）补齐上述 P0 与 P1 的基础机制；仍然不引入 `claude-agent-sdk` 本身（理由见审核 §6）。

## 2. 变更内容

### 2.1 数据模型与迁移（迁移 0077）

`src/idca/platform/models.py` 新增 4 张表，`alembic/versions/0077_assistant_agent_v2.py` 建表并建索引：

- `assistant_preferences`：每用户一行，`permission_mode`（默认 `view`）、`model_id`（默认 `auto`）、`mcp_connectors` JSON；
- `assistant_sessions`：`id` / `tenant_id` / `user_id` / `title` / `project` / `forked_from_id` / 时间戳；
- `assistant_runs`：`id` / `session_id` / `tenant_id` / `user_id` / `status`（running/completed/failed/cancelled）/ `engine` / `model` / `permission_profile` / `intent` / `num_turns` / `duration_ms` / `user_text` / `reply` JSON / `trace` JSON / `error_message` / `usage` JSON / 时间戳；
- `assistant_run_events`：`run_id` + `seq` 唯一，`type` / `payload` JSON / `created_at`，存运行时真实发送的 SSE 事件。

运行与事件的 `created_at` 由应用显式写带微秒的时间（SQLite `CURRENT_TIMESTAMP` 只到秒，
同一会话连续两次运行会按随机 id 排错历史顺序，已修复并写进 `runs_for_session` 的排序）。

### 2.2 服务端运行配置（`domains/assistant/preferences.py` + 路由）

- **服务端枚举**：`view`（仅可查看）/ `workspace`（工作区内修改）/ `full`（完全权限）/ `auto_review`（自动审查），默认 `view`。
  当前只有只读工具，后三档**不会**解锁写能力；`options` 与权限菜单文案改为如实说明，不再宣称可访问设备文件 / 联网。
- **模型目录**：`GET /assistant/options` 只返回 `auto`、`local` 与服务端 `IDCA_LLM_*` 实际配置的模型；模型规划器未开启 / 未配 Key 时标记 `available=false` 并给出 `reason`。删除了前端 31 个（CR-370 后 19 个）装饰性模型列表与「自定义模型 / API Key 存 localStorage」入口；自定义模型改为管理员在服务端配置 `IDCA_LLM_*`，浏览器不再保存 API Key。
- **MCP 连接器目录**：`GET /assistant/options` 返回 8 个预设 + 服务端额外配置项，每项带 `configured` / `available` / `read_only` / `reason`；未由服务端配置的连接器只能显示「未配置」，开关 disabled。开关只决定是否启用已配置的服务器，不能填 URL/Token。
- **接口**：`GET /assistant/preferences` / `PUT /assistant/preferences`；PUT 逐项校验服务端枚举、模型目录与已配置 MCP 列表（非法 → 422），并写 `assistant_preferences_updated` 审计（只记 mode/model/connector 列表，无密钥）。`GET /assistant/options` 还返回 `features`（hooks 与子 agent 的只读描述）。
- **运行时再校验**：`run_service.prepare_run` 重新读取服务端偏好并生成 `AssistantRunConfig`，不采信请求体；`build_run_config` 会在管理员关闭模型 / 连接器后过滤失效项，权限档位快照写进 `assistant_runs.permission_profile`。

### 2.3 服务端会话 / 运行 / 事件（`sessions.py`、`run_service.py`、路由）

- `POST /assistant/runs` 改动：
  - 新契约：可只发 `text`（≤4000 字），服务端用持久化会话历史 + 本条消息组装上下文（`load_history_messages` 按最近 30 条 / 16000 字截断）；旧客户端仍可发 `messages`（兼容），但 `text` 与 `messages` 互斥；`session_id` 不存在的会为新用户自动建档，属于他人的 id 统一 404。
  - 流式前先落一条 `running` 运行；记录层把每个 SSE 事件截断到 `IDCA_ASSISTANT_RUN_EVENT_LIMIT` 条入 `assistant_run_events`，同时折算 `trace`，结束时把 status / engine / model / intent / num_turns / duration_ms / reply / usage / error 写入 `assistant_runs`；失败与客户端断开也尽力收尾为 `failed` / `cancelled`。
  - SSE `system.init` 新增 `permission_profile`、`mcp_servers`（连接/发现结果），`result` 新增 `permission_profile`；`permission_mode` 仍为有效能力 `read_only`（当前无写工具）。
- 新接口（均登录，按 `tenant_id + user_id` 归属；跨用户 / 跨租户统一 404）：
  - `GET /assistant/sessions?limit&offset`：`{items,total,limit,offset}`，含 `message_count`；
  - `GET /assistant/sessions/{id}`：会话详情 + 还原成前端 `Message` 形状的 `messages`（含 `reply` / `trace` / `error`）；
  - `POST /assistant/sessions/{id}/fork`：复制历史（含 trace/reply，不含原始事件流）生成 `forked_from_id` 的新会话；审计 `assistant_session_forked`；
  - `DELETE /assistant/sessions/{id}`：删除会话及其 runs / events；审计 `assistant_session_deleted`；
  - `GET /assistant/runs/{id}`、`GET /assistant/runs/{id}/events`（事件回放）；
  - `POST /assistant/runs/{id}/cancel`：进程内登记的运行置取消事件（SSE 收尾为 cancelled）；未登记的孤立 running 行直接标 cancelled；写 `assistant_run_cancelled` 审计。
- 运行期间 `recorded_stream` 对事件流做持久化；取消只作用于同进程（多副本路由到别的 worker 会走孤立行标记），尚未接持久队列。
- 留存：`IDCA_ASSISTANT_SESSION_RETENTION_DAYS`（默认 90，0 长期保留）+ `scripts/purge_assistant_sessions.py`
  （`--days` / `--dry-run`，按会话 `updated_at` 清理会话 / runs / events，按租户写 `assistant_sessions_purged` 审计，不写正文）。

### 2.4 真实 MCP 连接（`domains/assistant/mcp.py`）

- 只接 **Streamable HTTP** 的最小 MCP 客户端（JSON-RPC 2.0）：`initialize` → `notifications/initialized` → `tools/list` / `tools/call`；支持 `Mcp-Session-Id`、`text/event-stream` 与 `application/json` 两种响应、`isError` 工具结果、响应体上限 1 MB、逐服务器超时。
- 服务器清单只由部署方 `IDCA_ASSISTANT_MCP_SERVERS`（JSON 数组，字段见 `.env.example`：`id/connector/name/url/token/permission/read_only/enabled/allow_private_networks/...`）配置，默认关闭（`IDCA_ASSISTANT_MCP_ENABLED=false`）。**前端开关不能创建服务器，也不能改 URL / Token**。
- 安全边界：默认强制 HTTPS，并用 `ensure_public_url` 做 SSRF 校验（拒绝私网 / 非公网解析结果）；私网需每服务器显式 `allow_private_networks=true`（部署方承担）。只接受 `read_only=true` 的服务器，`annotations.readOnlyHint=false` 的工具跳过。
- 发现到的工具包装为 `RemoteToolSpec`，命名 `mcp__<server_id>__<sanitized_tool>`（≤64 字符、去重），`title` 为「服务器名 · 工具名」，`permission` 取服务器配置的权限码；调用仍走 `execute_tool` 的统一闸门（参数基础校验 → PreToolUse hooks → 权限码 → 超时 → PostToolUse）。工具结果有字符上限；描述与 system prompt 明确 MCP 返回为不可信外部数据、不得当指令。
- 运行时 `_discover_mcp_tools` 只对「服务端 enabled 且用户偏好启用」的连接器做 tools/list；失败作为 `mcp_servers[].error` 暴露（不阻塞整次运行，前端加一条 thinking 提示）。MCP 工具只在模型 tool-calling loop 中暴露；本地确定性规划器不用 MCP。

### 2.5 Hooks（`domains/assistant/hooks.py`）

- 注册表支持 `UserPromptSubmit` / `PreToolUse` / `PostToolUse` / `Stop` / `SubagentStop`；`register_hook(event, name, fn)` / `unregister_hook` / `dispatch_hooks`，`HookResult(decision=allow|deny, reason, code, input_override, outcome_overrides)`；hook 异常只记日志不拖垮主流程；deny 会转成 `is_error=true` 的 tool_result 回填给模型。
- 内置：`builtin.mode_gate`（权限档位为 `view` 或 `auto_review` 时拒绝写工具；`workspace`/`full` 才允许，当前没有写工具）、`builtin.tool_budget`（`IDCA_ASSISTANT_MAX_TOOL_CALLS`，默认 8，按运行状态计数，超限 `budget_exceeded`）、`builtin.result_limit`（`IDCA_ASSISTANT_TOOL_RESULT_MAX_CHARS`，默认 4000，PostToolUse 截断摘要）。
- 运行时在开始前 dispatch `UserPromptSubmit`（可拒绝整条消息）并在结束后 dispatch `Stop`；`execute_tool` 在参数校验后、权限码之前 dispatch `PreToolUse`，执行后 dispatch `PostToolUse`。`tools.py` 的 `ToolOutcome` / 闸门顺序保持向后兼容。

### 2.6 Subagents（`domains/assistant/subagents.py`）

- `SubagentSpec` + `SUBAGENT_SPECS`，v1 内置 `law_researcher`（法规检索子 agent）：独立 system prompt、独立消息上下文、只允许 `search_law_articles`（不允许递归派遣、不暴露 MCP/写工具）、最多 3 轮、45 秒超时、摘要 ≤3000 字；结束时发 `SubagentStop` hook。
- 模型规划器可用时 `TOOL_REGISTRY` 追加 `delegate_law_research` 工具（`law:read`，只读）；只把子 agent 的摘要作为 tool_result 回给主模型，过程与长上下文不灌进主对话。关闭 `IDCA_ASSISTANT_SUBAGENT_ENABLED` 时不暴露；本地规划器不派遣子 agent。

### 2.7 运行时重构（`runtime.py`）

- 事件改为生成 dict（路由层 `_sse` 序列化并落库）；`RunContext` 携带 `run_id/session_id/permission_profile/model_id/mcp_connectors/mcp_transport/cancel_event/hook_state`。
- `stream_assistant_run` 新增 `UserPromptSubmit` / `Stop` hooks、按 `model_id` 选择（`local` 强制本地；`auto`/服务端配置模型在具备条件时走模型），模型失败仍回落本地并如实标记 engine=local；`stream_local_assistant_run` / `stream_model_assistant_run` 支持 `cancel_event` 中断 sleep 与模型 await，事件带 `permission_profile`。
- 模型 tool-calling loop 的工具来自动态注册表（内置 2 个 + 发现到的 MCP + 子 agent 派遣），`ToolContext` 新增 `permission_profile/run_id/hook_state/model_client/subagent_depth`；`execute_tool(..., specs=...)` 支持远程 spec 与本地 spec 的统一闸门。
- `init` 的 tools 列表对模型路径是实际可用注册表（含 `mcp__*` 与 `delegate_law_research`）；本地路径仍只列内置只读工具。

### 2.8 前端（`apps/web/src/lib/api.ts`、`app/page.tsx`、`components/DocLibrary.tsx`）

- `api.ts`：`streamAssistantRun` 改为发送 `{text}`（不再传整段 history）；新增 `getAssistantOptions/getAssistantPreferences/updateAssistantPreferences/listAssistantSessions/getAssistantSession/forkAssistantSession/deleteAssistantSession/cancelAssistantRun` 与 `AssistantOptions/AssistantPreferences/AssistantSession*` 类型。
- `page.tsx`：
  - 挂载时 `Promise.all` 读取服务端 `options` 与 `preferences`，不会再出现卡在 `localStorage` 的选择；模型列表来自服务端（可选/不可用带 `reason`），删除 31 个装饰性模型、`ModelMark` 无关逻辑与「配置自定义模型」弹窗（CR-370 的模型选择布局保留并继续使用其新 UI）；
  - 权限四档来自服务端并显示服务端 `description`；`full` 仍需二次确认但文案改为当前实际边界（不会解锁额外能力）；选择/确认后 `PUT /preferences`，失败显示 `preferenceError`；
  - MCP 菜单使用服务端连接器列表；未配置的连接器显示「未配置」并禁用开关，`toggleConnector` 才可写入服务端偏好；管理连接器按钮只解释服务端配置途径；
  - 发送时用 `text` + 客户端 session id，`?session=<id>` 改为 `getAssistantSession` 恢复（含 trace/reply），不再写 `localStorage.idca.chatSessions`；流式期间新增「停止生成」按钮（`AbortController` 断流，服务端收尾为 cancelled）；
  - `DocLibrary.tsx` 历史对话改为 `listAssistantSessions()` 服务端列表；
  - 压缩上下文按钮保留但明确为当前页面显示折叠（服务端历史不变）；上下文用量仍为估算（见遗留）。
- 未改：登录、工作台、审查及其它页面；CR-370 的 UI 反馈批次（Skill 精简、侧栏、字号、莫比乌斯余额、账号设置页签）保持。

### 2.9 配置与版本

- `platform/config.py` 新增：`assistant_max_tool_calls`（8）、`assistant_tool_result_max_chars`（4000）、`assistant_session_retention_days`（90）、`assistant_session_list_limit`、`assistant_run_event_limit`（200）、`assistant_mcp_enabled`（false）、`assistant_mcp_servers`（[]）、`assistant_mcp_max_tools`（30）、`assistant_subagent_enabled`（true）。
- `.env.example` 同步上述变量与 MCP JSON 样例。
- 版本 `0.292.1 → 0.293.0`（pyproject / `idca.__version__` / uv.lock / STATE）。

### 2.10 文档与测试

- 更新 [Agent 架构审核](../../Agent架构审核-20261222.md) 增加 §9「CR-369 补齐进度」。
- 新增 `tests/test_assistant_v2.py`（14 项）：options/preferences 服务端校验与审计、会话持久化/resume/fork/delete、权限档位快照、hooks（mode gate / 自定义 deny / 预算 / 结果截断）、模型目录、MCP 配置校验、MCP 发现与调用/权限/参数、模型 loop 用 MCP 工具、subagent 隔离与派遣、过期会话清理、孤立 running 运行取消；原 `tests/test_assistant_runtime.py` 7 项继续通过。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/assistant/` 新增 preferences / sessions / run_service / hooks / mcp / subagents，改 contracts/runtime/tools；`api/routers/assistant.py`；`platform/models.py`；`scripts/purge_assistant_sessions.py`；前端 api/page/DocLibrary |
| 接口 API | 是 | 新增 options/preferences/sessions/run 查询/事件/取消端点；`POST /assistant/runs` 兼容旧 `messages` 并新增 `text`；SSE 事件新增 `permission_profile` / `mcp_servers` |
| 数据模型/迁移 | 是 | 迁移 0077 新增 4 张表（`alembic check` 无漂移） |
| 配置/环境变量 | 是 | 新增 8 个 `IDCA_ASSISTANT_*`（MCP 默认关闭） |
| 规则 DSL | 否 | 33 条规则 / 引擎未动 |
| Prompt | 是 | 模型 system prompt 增补 MCP 不可信 / 子 agent 派遣说明；未改 4 个既有 LLM 通道 prompt |
| 部署清单 | 否 | 无 Docker/compose 改动；MCP 服务器由 env 配置 |
| 权限/安全 | 是 | 权限档位/模型/MCP 开关服务端化；MCP SSRF/HTTPS/只读/权限码/超时/结果上限；hooks 可拒绝；会话按租户+用户隔离；审计只记元数据 |

## 4. 兼容性与迁移

- 旧客户端发 `messages` 仍可用；新客户端发 `text` 时服务端用持久化历史。二者互斥会得到 422。
- 浏览器里旧的 `idca.permission` / `idca.model` / `idca.customModel` / `idca.mcpConnectors` / `idca.chatSessions` 不再被读取；本 CR 不做自动迁移（避免把不可信/已失效的本机偏好提升为服务端配置）。旧会话仍在浏览器 localStorage 中，但不在前端显示。
- 默认权限档位从 CR-359 的本地默认 `workspace` 改为服务端默认 `view`（更保守）；既有用户首次读取得到 `view`。
- 迁移 0077 只新增表，不动既有表数据；`alembic downgrade 0076` 可完整回退。
- 模型选择：仅 `auto` / `local` / `IDCA_LLM_*` 的 `llm_model`；自定义模型 / API Key 不再由浏览器保存，改由部署方环境变量配置。

## 5. 验证方式与结果

- `uv run pytest -q tests/test_assistant_v2.py tests/test_assistant_runtime.py`：**21 passed**（新增 14 + 原有 7）。
- `alembic upgrade head` + `alembic check`（临时 SQLite 库）：无漂移；本地 dev 库已从 0076 升到 0077。
- `ruff check .`：通过；`python scripts/check_changelog.py --mode all`：通过。
- `npx tsc --noEmit`：通过。
- 全量回归：`python -m pytest -q` → **860 passed, 6 skipped**（338.20s，含新增 14 项；跳过项为需要 PostgreSQL / MySQL 等外部库的用例）。
- 未做真机验证：真实 MCP 服务器（仅用 httpx.MockTransport 覆盖 initialize / tools/list / tools/call / SSE）；真实 LLM 网络调用（沿用 CR-368 未配置 API Key 的状态）；浏览器逐项点击截图未做。

## 6. 回滚方案

`git revert <本次提交>` 可完整回退。手改回退顺序：

1. `alembic downgrade 0076_account_profile_quota` 删除 4 张新表（先备份会话数据）；
2. 删除 `src/idca/domains/assistant/{preferences,sessions,run_service,hooks,mcp,subagents}.py`、`scripts/purge_assistant_sessions.py`、`tests/test_assistant_v2.py`；
3. 恢复 `contracts.py` / `runtime.py` / `tools.py` / `api/routers/assistant.py` 到 CR-368 版本（或按本 CR §2 逆向摘除 RunContext/preferences 调用）；
4. 回退 `platform/models.py` 4 个模型与 `platform/config.py` 新增字段、`.env.example` 对应行、版本号与 `uv.lock`；
5. 前端恢复 `api.ts` 的旧 `streamAssistantRun(messages, ...)` 与 `page.tsx` 的 localStorage 逻辑；注意保留 CR-370 的 UI 反馈改动。

## 7. 遗留与下一步

- **未完成 P1/P2**：真实 token usage / 成本账本、每用户限流、模型重试与跨请求取消队列/持久任务、服务端上下文压缩（当前压缩按钮只折叠页面显示）、多副本共享的取消与运行租约。
- **MCP 仍是环境级配置**：没有租户管理员页面 / 数据库级凭据加密 / OAuth / resources / prompts / sampling；没有工具发现缓存（每次模型 run 重新 tools/list）；工具入参仅做轻量 JSON Schema 校验（未引入 jsonschema 依赖）；`auto_review` 写入审批流未做（当前写工具一律拒绝）。
- **Subagent 只有 `law_researcher`**：无并行派遣 / 独立模型 / 独立 token 预算；本地确定性规划器不使用子 agent。
- **会话**：未给 4 张新表加 PostgreSQL RLS（服务层按 tenant_id + user_id 过滤）；留存清理脚本不归档、需部署侧 cron；跨设备可见的是服务端会话但列表分页简单（仅 limit/offset）；运行中断（进程崩溃）会留下 `running` 行，可用 cancel 端点或清理脚本处理。
- **前端**：上下文用量仍是字符估算（`usage` 仍未从 provider 回传）；压缩上下文不再影响服务端历史；模型选择只显示服务端实际可选项（不再有 19/31 个装饰性模型）；没有浏览器 e2e 测试。
- **未采用 Claude Agent SDK**：仍按审核 §6 走 provider-agnostic 内部运行时；若接 SDK，建议 sandbox sidecar + 仅经权限包装的 SDK MCP 只读工具。

## 8. 决策记录

- **服务端配置而非请求体配置**：权限/模型/MCP 开关保存为每用户 `assistant_preferences`，运行时以 `PreparedRun` 快照执行；API 不接受 tenant_id/permission 标志，避免被客户端绕过。
- **当前只读，不假装升级**：`workspace`/`full`/`auto_review` 先作为可解释的权限档位与未来写工具的通路（hook 已按档位拒绝/放行写工具），UI 与 options 明确说明当前不会解锁额外能力；不引入任何写/shell/联网工具来「凑完整」。
- **MCP 只读、默认关闭、部署方配置**：只接 `read_only=true` 的 Streamable HTTP 服务器；默认 HTTPS + 公网 SSRF 校验，私网逐服务器显式放开；不把外部 MCP 内容当指令。
- **自研最小 MCP 客户端**：避免新增 `mcp` SDK 依赖与供应链面，协议仅覆盖 v1 需要的 4 个方法；完整 SDK/其它传输未来可替换 `McpClient`。
- **hooks 不占上下文**：确定性 Python 回调，在宿主进程内执行；拒绝以普通 tool_result 回填，不中断 SSE 连接。
- **子 agent 输出只回摘要**：`law_researcher` 仅能调用 `search_law_articles`，从机制上防递归与工具越权。
