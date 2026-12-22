# CR-20261222-382 · 对话助手 subagent 扩展：workspace_analyst、SubagentStart hook 与子 agent 工具预算

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-382 |
| 项目版本 | v0.299.0 → v0.300.0 |
| 变更类型 | feat（subagent 完备性：第二个受限子 agent + 生命周期 hook + 独立工具预算） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 架构） |
| 关联里程碑 | M1 内测 · agent 架构补齐（第七轮） |
| 关联 CR | CR-369（subagent 初版 law_researcher / SubagentStop）、CR-372（provider usage / 会话锁）、CR-376（hooks 超时 / matcher / 逐工具审计） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-369 引入的 subagent 只有 `law_researcher` 一个，且：
- 没有 `SubagentStart` 生命周期 hook（只有 `SubagentStop`）；
- 子 agent 与主 run 共用全局 `IDCA_ASSISTANT_MAX_TOOL_CALLS`，不能为子 agent 设独立更小的预算；
- 只有法规检索子 agent，无法把「工作区合规进展归纳」也隔离成独立上下文（主上下文会包含 overview 工具的大量明细）。

审核报告 §9 的「更多 subagent 与并行」与「hooks 完备性」是 CR-382 的对象；并行派遣仍留后续。

## 2. 变更内容

### 2.1 Hooks（`domains/assistant/hooks.py`）

- `HOOK_EVENTS` 新增 **`SubagentStart`**（在 `SubagentStop` 之前）；`describe_hooks()` 自动包含（`/assistant/options.features.hooks` 多一个空事件列表，形状不变）。
- 内置 `PreToolUse` 的 `builtin.tool_budget` 支持 **`hook_state["tool_budget"]` 覆盖**：有覆盖用覆盖值，否则回落 `IDCA_ASSISTANT_MAX_TOOL_CALLS`（默认 8）。主 run 不设置该 key，行为与原全局上限一致。

### 2.2 Subagents（`domains/assistant/subagents.py`）

- `SubagentSpec` 新增 `max_tool_calls: int = 6`；`describe_subagents()` 多返回 `max_tool_calls`。
- 新增第二个内置子 agent **`workspace_analyst`**：
  - 标题「工作区分析子 agent」；独立 system prompt：只能调用 `workspace_overview`，总结当前租户进展 / 待处理风险 / 下一步，不得编造数字；
  - `allowed_tools=("workspace_overview",)`、`max_turns=2`、`max_output_chars=2000`、`timeout_seconds=30`、`max_tool_calls=3`；
  - 对应工具 `delegate_workspace_analysis`（`DelegateWorkspaceAnalysisArgs.question` 2–500 字，permission `review:read`，只读，超时 35s）。
- `law_researcher` 增加 `max_tool_calls=6`；原 `delegate_law_research` 工具保持名称/参数/权限不变（旧测试与调用兼容）。
- `run_subagent()`：
  - 子 `ToolContext` 的 `hook_state` 从 `{"tool_calls": 0}` 改为 `{"tool_calls": 0, "tool_budget": spec.max_tool_calls}` → 子 agent 的工具调用预算独立于主 run；
  - 丢入模型前 dispatch **`SubagentStart`** hook，`detail={agent, allowed_tools, max_turns}`，`state=子 hook_state`；异常只记日志（与 Stop 一致）；
  - 原有 `SubagentStop`、工具白名单（不含 delegate 工具，防递归）、只读、子上下文隔离保持不变。
- `subagent_tool_specs(enabled)` 返回两个工具（`delegate_law_research` / `delegate_workspace_analysis`），关闭时仍为空；模型 loop 的注册表自动获得两者（runtime 无需改动）。
- `runtime._MODEL_SYSTEM_PROMPT` 增补一句：需要归纳当前工作区合规进展时可调用 `delegate_workspace_analysis`。

### 2.3 测试

- 新增 `tests/test_assistant_subagents.py`（5 项）：
  1. `subagent_tool_specs(True)` 含两个只读 delegate、权限分别为 `law:read` / `review:read`；`describe_subagents` 含两个 spec；`workspace_analyst.allowed_tools == ("workspace_overview",)`、`max_tool_calls == 3`；
  2. `workspace_analyst` 只拿到 `workspace_overview` 工具（独立 system prompt、子上下文），工具结果回填，摘要成功；
  3. `SubagentStart` / `SubagentStop` hooks 都触发，Start detail 含 agent / allowed_tools / max_turns，state.tool_budget=6（law_researcher）；
  4. 自定义 `SubagentSpec(max_tool_calls=1)` 在同一轮请求两个 `workspace_overview` 时：第一个成功、第二个 `code=budget_exceeded`（独立预算生效）；
  5. 子 agent 内层工具调用写 `assistant_tool_called` 审计且 run_id 与父 run 相同（沿用 CR-376 逐工具审计 / CR-369 的 audit_context 继承）。
- 助手 + 评测相关测试合计 **51 passed**（`test_assistant_subagents.py` 5 + 既有 46）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/assistant/subagents.py`（新 spec / 工具 / hook / 预算）、`hooks.py`（SubagentStart / tool_budget 覆盖）、`runtime.py`（system prompt 一句）；未改其它运行逻辑 |
| 接口 API | 否 | 无新增端点；`/assistant/options.features.hooks` 新增 `SubagentStart`、`features.subagents` 新增 workspace_analyst（形状不变，仅多一项） |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 无新增；子 agent 预算用代码字段（不暴露全局 env） |
| 规则 DSL | 否 | 未动 |
| Prompt | 是 | 模型 system prompt 增补 workpace 子 agent 提示；子 agent 各自 system prompt 新增（workspace_analyst） |
| 部署清单 | 否 | 无变化 |
| 权限/安全 | 是 | 新工具 `delegate_workspace_analysis` 需 `review:read`；子 agent 白名单不含 delegate / MCP / 写工具；独立 tool budget 限制工具循环；子工具审计沿用逐工具事件 |

## 4. 兼容性与迁移

- 无迁移 / 无接口破坏；`delegate_law_research` 的工具名、入参、权限、超时不变；原有 `subagent_tool_specs(True)["delegate_law_research"]` 依然成立。
- `/assistant/options.features.hooks` 新事件、`features.subagents` 新条目是纯增量；前端若按名称展示可自动显示。
- 子 agent `max_tool_calls` 为 SubagentSpec 默认（law 6 / workspace 3），不读环境变量；调预算需改代码或后续下发配置。
- `SubagentStart` 没有内置 hook（只有事件注册能力），不改变默认行为；自定义 hook 抛错/超时按 CR-376 规则记录并跳过。

## 5. 验证方式与结果

- `python -m pytest -q tests/test_assistant_subagents.py`：**5 passed**。
- 助手 + 评测相关 9 个测试文件：**51 passed**。
- `ruff check`（本 CR 改动文件）：通过（注：全工作区 ruff / tsc 当时仍受并行进行中的 knowledge / skills 改动影响，见 CR-380 §5）。
- 全量回归：`python -m pytest -q` → **894 passed, 6 skipped**（449.55s；含 CR-382 新增 5 项与并行合入的其它用例）。
- 未在真实模型路径已验证子 agent 的调用选择（本地无 LLM Key）；新子 agent 的工具协议与 fake 模型 loop 已由测试覆盖。

## 6. 回滚方案

`git revert <本次提交>`；手改：删除 `workspace_analyst` spec、`DelegateWorkspaceAnalysisArgs` / `_delegate_workspace_analysis` / `DELEGATE_WORKSPACE_TOOL_SPEC`，`subagent_tool_specs` 改回只返回 `DELEGATE_TOOL_SPEC`；`SubagentSpec.max_tool_calls` 与 `hook_state.tool_budget` 去掉（恢复全局上限）；`HOOK_EVENTS` 去掉 `SubagentStart`，删除 run_subagent 的 start dispatch；恢复 runtime system prompt；删除 `tests/test_assistant_subagents.py`。

## 7. 遗留与下一步

- 子 agent 仍串行（模型每次调用一个 delegate 工具）；没有并行派遣 / 并行工具调用聚合（模型可一轮返回多个 tool_calls，会顺序执行；真正并行可后续 `asyncio.gather` 限制并发）。
- 子 agent 只能使用 `TOOL_SPECS` 内置工具（不含 MCP）；不能各自指定不同模型 / max_budget_usd；子 `complete_chat` 未走 provider streaming（结果只回摘要，无 UI 增量）。
- 没有 `SubagentStart` 默认审计 / 前端子 agent 过程的嵌套展示；`SubagentStart/Stop` hook 也未做租户级注册。
- `max_tool_calls` 不能通过 env 全局配置（仅 SubagentSpec 默认）；每个子 agent 独立预算没有 `max_turns` 以外的 token/成本预算。
- 仍无更多领域子 agent（如报告起草、审查复核）与并行；agent 质量评测集（CR-380）未覆盖子 agent 轨迹。

## 8. 决策记录

- **再加一个只读 workspace 子 agent**：把 overview 的聚合明细从主上下文移到子上下文，只回摘要；仍不开放写 / MCP / 递归工具，保持最小权限。
- **子 agent 预算用 hook_state 覆盖**：复用既有 `builtin.tool_budget` 而非新造机制；主 run 不设覆盖，保持全局上限。
- **SubagentStart 与 Stop 对称**：事件注册表 + 无内置默认行为；把扩展示例（审计、指标）留给后续 hook 使用者。
- **不改 runtime 工具注册结构**：`subagent_tool_specs(True)` 多返回一个 ToolSpec 即可让模型 loop 自动发现，避免动 CR-376 之后的运行时热点。
