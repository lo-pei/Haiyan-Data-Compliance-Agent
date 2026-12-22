# CR-20261222-376 · 对话助手 hooks 超时 / matcher、逐工具审计与前端今日用量展示

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-376 |
| 项目版本 | v0.296.0 → v0.297.0 |
| 变更类型 | feat（hooks 完备性 + 逐工具审计 + 前端用量展示） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 前端 / 架构） |
| 关联里程碑 | M1 内测 · agent 架构补齐（第五轮） |
| 关联 CR | CR-20261222-369（hooks 初版）、CR-20261222-375（用量账本 / usage 接口）、CR-20261222-374（顶栏 / 插件页） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

- hooks 初版（CR-369）只有 `register_hook(event, name, fn)`：没有 matcher（所有工具调用都会触发每个 hook）也没有超时（一个慢 async hook 会阻塞整条运行）；`HOOKS` 结构也把名称和回调绑成 tuple，扩展困难。
- 工具调用只有 run 级汇总审计（`assistant_run_completed` 的 tool 列表）与 MCP 发现信息；没有「每次工具调用（含 MCP / 被权限或 hook 拒绝 / 未知工具）」的独立审计记录，无法追查某个工具何时由谁以什么权限调用、耗时多少。
- CR-375 的 `GET /assistant/usage` 已提供每日用量，但前端看不到；上下文浮层只显示估算 / 本次 usage，没有「今日助手用量与配额」。

本 CR 补齐以上三点，均为审核报告 §9 的 hooks / 治理 / 前端体验遗留。

## 2. 变更内容

### 2.1 Hooks：matcher / 超时（`domains/assistant/hooks.py`）

- 新增 `HookSpec(name, fn, matcher, timeout_seconds)`，`HOOKS: dict[str, list[HookSpec]]`；`register_hook(event, name, fn, *, matcher=None, timeout_seconds=None)` 同名覆盖；`unregister_hook` 按 spec.name 删除；`describe_hooks()` 仍返回 `{event: [name...]}`（`/assistant/options` 形状不变）。
- `matcher: Callable[[HookContext], bool]`：`dispatch_hooks` 先调用 matcher，不匹配则跳过；matcher 抛异常只记日志并跳过该 hook。
- async hook 超时：
  - 默认 `IDCA_ASSISTANT_HOOK_TIMEOUT_SECONDS`（`assistant_hook_timeout_seconds`，默认 2.0，0.1–30s），也可在 `register_hook(..., timeout_seconds=...)` 按 hook 覆盖；
  - 用 `inspect.isawaitable` 判断后用 `asyncio.wait_for` 限时；超时/异常只记 warning 并跳过该 hook，不拖垮主流程；`asyncio.CancelledError` 继续向上传播；
  - 同步 hook 无法被抢占（需自身保持快速）；安全边界仍由 `builtin.mode_gate` / `builtin.tool_budget`（同步）与权限码闸门保证，不依赖自定义 hook。
- 内置 hooks（`builtin.mode_gate` / `tool_budget` / `result_limit`）不改行为，按新 `HookSpec` 注册。

### 2.2 逐工具审计（`tools.py` / `runtime.py`）

- `ToolContext` 新增 `audit_context: Any = None`；`AgentPrincipal.tool_context(..., audit_context=...)` 传递；runtime 的本地规划器与模型 loop 都把请求 `audit_ctx`（IP / UA / trace_id）放进 `ToolContext`。subagent 通过 `dataclasses.replace` 继承它。
- `execute_tool` 开头记 `started = time.perf_counter()`，每条返回路径经 `finish()` → `_audit_tool_call()`：
  - 仅当 `ctx.run_id` 非空才写（避免直接工具单测 / 无运行上下文调用制造噪声）；
  - `record_audit(event="assistant_tool_called", context=ctx.audit_context, tenant_id, actor_id=ctx.user_id, actor_email=ctx.user_email, detail=...)`；
  - detail 字段：`run_id / tool / ok / code / duration_ms / permission_profile / read_only`，MCP 工具追加 `server_id`；**不记参数值、不记结果正文**；不含 `summary/data/input`；
  - 覆盖未知工具、参数校验失败、hook 拒绝、权限码不足、超时、执行异常与成功结果；`record_audit` 自身 best-effort（失败只写应用日志）。
- 运行时 local/model 两路径的工具上下文都带 `audit_context`；模型 loop 的 MCP 工具、`delegate_law_research` 与子 agent 内层工具调用都落 `assistant_tool_called`（子 agent 与主 run 共享 run_id）。

### 2.3 前端今日用量（`apps/web/src/lib/api.ts`、`app/page.tsx`）

- `api.ts` 新增 `AssistantUsageSummary` 类型与 `getAssistantUsage()`（`GET /api/v1/assistant/usage`）。
- `page.tsx`：
  - 新增 `assistantUsage` state；挂载读取 options/preferences 后异步拉取 usage（失败静默）；每次 `send()` 的 `finally` 再刷新一次（包括停止 / 失败后的收尾）；
  - 上下文浮层底部新增一行：「今日助手：N 次运行 · X tokens · 配额剩余 Y」/「今日 token 不限额」（`quota_tokens > 0` 时显示剩余，`fmtTokens` 复用）。
- 其它 UI（服务端偏好 / 模型目录 + CR-371 的七家未配置目录 / 上下文 usage 环 / 压缩 / 停止生成）不变。

### 2.4 配置 / 测试

- `platform/config.py` / `.env.example` 新增 `IDCA_ASSISTANT_HOOK_TIMEOUT_SECONDS`（默认 2.0，0.1–30）。
- 新增 `tests/test_assistant_hooks.py`（3 项）：
  1. matcher：匹配的 `PreToolUse` 拒绝生效，不匹配的 hook 不生效；
  2. async hook 超时 0.05s：被跳过、`workspace_overview` 仍成功、总耗时 <2s；
  3. 逐工具审计：`workspace_overview` 成功 + `no_such_tool` 未知工具各写一条 `assistant_tool_called`，校验 run_id/tool/ok/code/read_only/permission_profile/duration_ms/trace_id/actor_email/ip，且 detail 不含 `summary/data/input`。
- 助手相关测试合计 **37 passed**（3 hooks + 5 usage + 3 compression + 5 streaming + 14 v2 + 7 runtime）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/assistant/hooks.py`（HookSpec/matcher/timeout）、`tools.py`（审计）、`runtime.py`（传 audit_context）、前端 `api.ts` / `page.tsx`（今日用量） |
| 接口 API | 是 | 无新增端点；`/assistant/options` 的 hooks 名称形状不变；成功/被拒的工具调用新增审计事件 `assistant_tool_called`（审计查询/导出可见） |
| 数据模型/迁移 | 否 | 无迁移；审计复用 `audit_logs` |
| 配置/环境变量 | 是 | 新增 `IDCA_ASSISTANT_HOOK_TIMEOUT_SECONDS` |
| 规则 DSL | 否 | 未动 |
| Prompt | 否 | 未改 |
| 部署清单 | 否 | 无变化 |
| 权限/安全 | 是 | 逐工具审计（含被拒/未知工具，不含参数与正文）；hooks 超时/异常 fail-open 但权限码闸门仍独立执行；matcher 不匹配不调用 hook |

## 4. 兼容性与迁移

- `register_hook` 旧的三参调用仍可用（matcher/timeout 为关键字可选）；`HOOKS` 内部结构改为 `HookSpec`，外部若无直接解包 tuple 的代码不受影响（本仓库只有 hooks 自身 / 测试使用）。
- `execute_tool` 签名不变（新增 audit 行为）；只有带 `run_id` 的调用写审计；直接工具单测不受影响。
- 无数据库迁移；审计事件为新增类型，旧审计查询不筛该事件时不受影响。
- 无前端 API 破坏；`getAssistantUsage` 失败时页面静默不显示今日用量，不影响其它功能。

## 5. 验证方式与结果

- `python -m pytest -q tests/test_assistant_hooks.py tests/test_assistant_usage.py tests/test_assistant_compression.py tests/test_assistant_streaming.py tests/test_assistant_v2.py tests/test_assistant_runtime.py`：**37 passed**。
- `ruff check .`：通过；`npx tsc --noEmit`：通过。
- 全量回归：`python -m pytest -q` → **876 passed, 6 skipped**（345.54s；含 CR-376 新增 3 项）。

## 6. 回滚方案

`git revert <本次提交>`；手改则：

1. `hooks.py` 恢复 `HOOKS` 为 `[(name, fn)]`、`register_hook(event, name, fn)` 三参、`dispatch_hooks` 去掉 matcher/timeout 逻辑与 `describe_hooks` 适配；
2. `tools.py` 去掉 `_audit_tool_call` / `finish()` 包装与 `ToolContext.audit_context`；`runtime.py` 去掉传 `audit_context`；
3. 删除 `tests/test_assistant_hooks.py`；删除 config / `.env.example` 的 `assistant_hook_timeout_seconds` 行；
4. 前端移除 `AssistantUsageSummary`/`getAssistantUsage`、`assistantUsage` state 与上下文浮层「今日助手」行及刷新调用。

## 7. 遗留与下一步

- hooks 仍没有「按 SDK 约定的事件 matcher 语法」（当前是 Python callable）；没有 hook 注册的持久化 / 租户级自定义 / UI；超时按 fail-open 处理（安全 enforcement 由权限码闸门兜底，但若将来把业务拒绝逻辑放到自定义 hook，超时可能放行——需要写文档并考虑按 hook 配置 fail-closed）；
- 逐工具审计每条工具调用都写 `audit_logs` 并提交；高频工具调用会增加审计量，暂无采样/保留策略（沿用既有审计留存脚本）；
- `assistant_tool_called` 尚未在前端审计页的事件筛选标签中补充中文展示（通用事件名可读）；`assistant_session_compressed` 等新事件同理；
- 今日用量只显示在上下文浮层；没有独立的用量/配额页面或管理员租户级视图；
- hooks matcher 未使用 tool_input 做复杂条件（callable 可自行判断）；子 agent 内部工具审计与主 run 共用 run_id，但 UI 的执行过程只展示子 agent 摘要；
- 成本金额（模型单价）账本仍未做；配额仍只在运行开始前检查一次。

## 8. 决策记录

- **HookSpec 数据类而非 tuple**：可承载 matcher/timeout 且便于未来扩展 priority；保持 `describe_hooks()` 输出形状兼容前端。
- **超时/异常 fail-open**：hooks 是宿主内可插拔回调，安全权限校验在 hooks 之后独立执行；超时若误杀会让运行失败，因此选择记录并跳过（与既有异常处理一致）。
- **审计放在 `execute_tool` 闸门内**：覆盖所有路径（未知工具 / 被拒 / 超时 / 成功）且子 agent / MCP 一视同仁；仅 run_id 非空才写，避免无上下文调用产生噪声。
- **今日用量放上下文浮层**：不新增页面；与上下文窗口信息同域，用户点上下文环即可看到当日消耗与配额。
