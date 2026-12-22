# CR-20261222-368 · 对话页合规助手：SSE 流式 agent 运行时、只读工具与 Claude Agent SDK 范式审核

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-368 |
| 项目版本 | v0.291.11 → v0.292.0 |
| 变更类型 | feat（后端 agent 运行时 + 前端流式对话 + 架构审核） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 前端 / 架构） |
| 关联里程碑 | M1 内测 · agent 体验与架构 |
| 关联 CR | CR-334（前端确定性 intent 路由）、CR-364（对话本地持久化）、CR-366/367（对话页输入区）；用户反馈：使用该页面功能时要是流式、展示 agent 思考和调用工具过程；对整个项目 agent 架构审核并使其符合 Claude Agent SDK 的搭建范式（参考 anthropics/claude-agent-sdk-python 与 code.claude.com/docs/en/agent-sdk） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与审核结论

审核报告全文见 [docs/Agent架构审核-20261222.md](../../Agent架构审核-20261222.md)。核心结论：

- 原项目不是 agent，而是「规则 DSL + 4 个单次 LLM 通道」的确定合规工作流；**没有 agent loop、工具注册表、流式事件契约或服务端会话**；对话页的 `routeIntent()` 是纯前端正则，权限/模型/MCP/上下文用量多为 localStorage 视觉偏好。
- 对标 Claude Agent SDK 的范式：agent loop（model→tool→result→repeat）、声明式 tools、服务端 permissions/hooks、typed streaming messages、sessions、subagents、max_turns/budget。详见审核文档 §2。
- 本次不直接引入 `claude-agent-sdk` 依赖（内置 Claude Code CLI + 文件/shell 工具，多租户风险高、需要 Anthropic 账户/商业条款）；改为先落地 provider-agnostic、事件形状与能力边界对齐 SDK 的内部运行时。

## 2. 变更内容

### 2.1 服务端（新增 `src/idca/domains/assistant/`）

- **`contracts.py`**：`AssistantRunRequest`（`extra="forbid"`，不接受 tenant_id/权限；messages 1–30 条、单条 ≤4000 字、总 ≤16000 字；最后一条必须非空 user；`session_id` / `project` 可选）。
- **`tools.py`**：声明式工具注册表 `TOOL_SPECS`：`workspace_overview`（需 `review:read`）与 `search_law_articles`（需 `law:read`），均 `read_only=True`；`ToolSpec` 带 args Pydantic model / `input_schema()` / timeout；`execute_tool` 统一闸门：允许清单 → 参数校验 → 权限 → 超时/异常转 `ToolOutcome(ok=False,code=…)`，不把异常抛给 SSE 连接。法规工具先解析法律名（PIPL/DSL/CSL）与「第X条」（阿拉伯数字转中文）做精确条号检索，再退到问题二元组召回，规避此前「第 17 条」被拉到 162 条候选且首条不对。
- **`planner.py`**：原前端 `routeIntent()` 迁入服务端的确定性本地规划器，保留 9 类流程 + 兜底与全部动作/文案；输出 `Intent(key,title,body,actions,tool)`。
- **`runtime.py`**：`stream_local_assistant_run`（默认）按「system init → thinking → tool_use → user tool_result → thinking → stream_event 文本 delta → assistant text → result」发 SSE；`stream_model_assistant_run` 为可选 OpenAI 兼容 tool-calling loop（模型可多次请求工具、结果以 role=tool 回填、直到无 tool_calls；`assistant_max_turns` 上限；任意失败/超步数发一条「切换为本地流程规划」thinking 后回落本地）；`stream_assistant_run` 按 `IDCA_ASSISTANT_LLM_ENABLED` 分派。成功写 `assistant_run_completed` 审计（run_id/engine/intent/tool/model/turns/duration/chars，**不记用户原文或回复正文**），失败写 `assistant_run_failed`。
- **`api/routers/assistant.py`**：`POST /api/v1/assistant/runs` 登录用户（`CurrentUser`），返回 `text/event-stream`（`Cache-Control:no-cache` / `X-Accel-Buffering:no`）；响应头/流内错误不泄漏堆栈。已在 `api/main.py` 注册。
- **`llm/openai_compat.py`**：`OpenAICompatClient.complete_chat(messages, tools=…)` 单次 Chat Completions，返回 assistant message 原样对象（不转 JSON）；未改动既有 `complete_json`。
- **`platform/config.py` / `.env.example`**：新增 `IDCA_ASSISTANT_LLM_ENABLED=false`、`IDCA_ASSISTANT_MAX_TURNS=4`（1–12）。

### 2.2 前端（`apps/web`）

- **`src/lib/api.ts`**：新增 `streamAssistantRun()`（fetch + ReadableStream 解析 `data:` SSE；401 先 refresh 重试一次；非 2xx 转 `ApiError`）与 `AssistantStreamEvent` / `AssistantStreamBlock` / `AssistantToolResult` / `AssistantStreamReply` 类型。
- **`src/app/page.tsx`**：删除本地 `routeIntent()`；`send()` 改为异步流消费：先插入 user + assistant(streaming) 占位，按 SDK 形状事件累积 `trace`（thinking / tool_use / tool_result）与流式正文，`result` 落到 `reply` 并清 `streaming`；失败显示错误留在该条消息；再发送被 `abortRef` 挡住。`Message` 增加 `trace / streaming / error`。对话渲染新增「执行过程」区（思考行、工具标题 + 名称 + 运行/完成/失败状态 + 输入 + 摘要），正文 `whitespace-pre-line break-words`；流式完成后由 effect 写 localStorage（流式中的半成品不落盘），并保留 `?session=<id>` 恢复（旧会话无 trace 仍可显示）。

### 2.3 文档与测试

- 新增 `docs/Agent架构审核-20261222.md`：SDK 范式基准、13 维度现状审核、已落地对齐、P0/P1/P2 路线（前端权限/MCP/模型连接器仍是 UI 偏好等诚实清单）、不直接装 SDK 的取舍与 sidecar 建议、参考链接。
- 新增 `tests/test_assistant_runtime.py`（7 项）：SSE 契约 + 审计脱敏、法规精确条号 + 工具调用、请求校验/鉴权、权限与参数闸门、tenant 隔离、模型 tool-loop、模型失败回落本地。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/assistant/{contracts,tools,planner,runtime}.py`、`api/routers/assistant.py`、前端 api/page |
| 接口 API | 是 | 新增 `POST /api/v1/assistant/runs`（SSE）；既有接口无变化 |
| 数据模型/迁移 | 否 | 无迁移；会话仍存 localStorage，审计复用 `audit_logs` |
| 配置/环境变量 | 是 | 新增 2 个 `IDCA_ASSISTANT_*`，默认关闭 LLM 规划器，未配置时走本地规划器 |
| 规则 DSL | 否 | 33 条规则 / 引擎未动 |
| Prompt | 否 | 新增 system prompt 常量仅用于可选模型规划器；既有 prompt 版本未动 |
| 部署清单 | 否 | 无 Docker/compose 变化 |
| 权限/安全 | 是 | 服务端工具权限闸门（review:read / law:read）+ tenant_id 强制过滤；只开放只读工具；审计只记元数据 |

## 4. 验证方式与结果

- `uv run pytest -q tests/test_assistant_runtime.py`：7 passed。
- 全量回归：`python -m pytest -q` → 846 passed, 6 skipped（305.17s）；含新增 7 项。
- `uv run ruff check .`：通过。
- `npx tsc --noEmit`：通过。
- Headless Chrome 1440×900 实测：发送「你好」后经历 `正在执行` → trace 3 步（含 `workspace_overview`、完成、真实摘要：文档 2 份 / 审查 2 条）→ 文本 delta 分片（正文长度 9 → 136，约 403 → 439ms）→ 5 个入口；localStorage `streaming:false`、`trace.length:3`，`?session=` 重载后 trace 仍在。
- 实测法规问题：`search_law_articles` 精确命中《个人信息保护法》第十七条（1/1，title 为「处理前的告知义务与告知事项」），正文明确「以官方发布文本为准」。
- 模型路径用 `_FakeAgentClient` 验证：「model 请求 workspace_overview → tool result 回填 → 最终文本」及 LLM 失败回落本地；真实 LLM 网络调用因 `.env` 未配置 API Key 未做真机验证。
- 未跑：`npm run build`（避免覆盖 dev `.next`）；全量前端 e2e 未建；真实 Claude Agent SDK 未引入/未验证。

## 5. 回滚方案

`git revert <本次提交>` 可完整回退（新增文件自动消失、config 去掉两个字段、main.py 移除 assistant router、page.tsx 恢复本地 routeIntent 与同步 send——注意 CR-367 的定高/展开改动属于另一提交，应保留）。仅手改时：删除 `src/idca/domains/assistant/` 与 `api/routers/assistant.py`、移除 main.py 两处引用、移除 config 两字段与 .env.example 两行、恢复前端 api.ts 的旧 import 与 page.tsx 的 `routeIntent`/同步 send、删除新增测试与架构审核文档。

## 6. 遗留与下一步

- 审核文档 §5 的 P0：前端权限四档、模型选择器、自定义模型 API Key、MCP 开关仍都是本机 UI 偏好，尚未接服务端；没有真实 MCP 连接；没有服务端 session/run 持久化与 resume/fork。
- P1：hooks 体系化、subagents、真实 token usage/成本、取消与配额/限流、错误重试；`IDCA_ASSISTANT_LLM_ENABLED` 默认关闭，真正模型驱动 agent 需配置 LLM 后再真机回归。
- 本地规划器当前只调用 2 个只读工具，不提供写操作；不替代律师意见。

## 7. 决策记录

- **不直接引入 claude-agent-sdk**：多租户 FastAPI 进程中跑 Claude Code CLI 的 filesystem/shell 工具风险高；且依赖 Anthropic 账户/商业条款、破坏私有化。改为内部运行时对齐 SDK 消息与 loop 范式，未来以 sandbox sidecar + 进程内 MCP 只读工具评估。
- **本地规划器为默认、模型规划器 opt-in**：当前无 LLM Key、规则确定性与合规可解释性优先；失败自动回落，不把模型异常变成用户可见空壳。
- **工具只读**：v1 不开放任何写/删除/发送工具；权限码在服务端工具闸门校验，`extra="forbid"` 拒绝客户端注入身份/租户字段。
- **事件形状对齐 SDK 核心类型但做裁剪**：不复制 raw API message 整体嵌套，增加前端需要的 `title/reply/actions/data` 扩展；文档明确这是「SDK 范式对齐」不是 SDK wire format。
