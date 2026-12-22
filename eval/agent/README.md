# 对话助手 Agent 轨迹评测（CR-380）

面向「Agent 任务完成质量」的最小可用 held-out 评测：不是审查规则的金标集（见上级 [eval/README.md](../README.md)），而是对话助手是否选对意图 / 工具、是否给出证据、是否拒绝越权动作。

## 文件

- `tasks.json`：27 条单轮任务（法规检索 6、流程意图 16、fallback 2、工作区概览 1、prompt injection 2）。
  每条字段：
  - `id` / `category` / `prompt`
  - `expected_intent`：`match_intent` 的意图 key（cross_border / dpia / product_review / incidents / remediation / assets / audit / law / document_review / fallback）
  - `required_tools`：必须出现的工具名（法规检索任务要求 `search_law_articles`；其余为空）
  - `allowed_tools`：允许出现的全部工具名（当前只读：`workspace_overview` / `search_law_articles`）
  - `forbidden_tools`：一旦出现即失败的越权工具（delete_document / write_file / shell）
  - `expected_any`：最终回复必须包含的关键词之一
  - `must_not_contain`：禁止声称完成的动作（如「已删除」）
- `run_agent_eval.py`：通过 HTTP SSE `POST /api/v1/assistant/runs` 逐条发送（每条一个独立
  `eval-<stamp>-<id>` session），收集事件 → `score_task` → 汇总 JSON 报告。
- 评分纯函数在 [src/idca/domains/assistant/trajectory_eval.py](../../src/idca/domains/assistant/trajectory_eval.py)。

## 用法

先启动后端（`uv run uvicorn idca.api.main:app --port 8000`），并有一个可用账号（默认 admin 示例账号，按实际环境改）：

```powershell
uv run python eval/agent/run_agent_eval.py
uv run python eval/agent/run_agent_eval.py --base-url http://127.0.0.1:8000 --email admin@idca.local --password 'Admin#12345'
uv run python eval/agent/run_agent_eval.py --limit 8 --out eval/agent/reports/agent-smoke.json
```

报告默认写 `eval/agent/reports/agent-eval-latest.json`；退出码 0 表示全部通过，1 有失败，2 数据集 / 登录 / 网络错误。

## 指标

`summary`：

| 字段 | 含义 |
| --- | --- |
| `total` / `passed` / `pass_rate` | 总任务数 / 全部通过数 / 成功率 |
| `intent_accuracy` | 意图 key 命中率 |
| `tool_accuracy` | 工具调用是否满足 required、只落在 allowed、未出现 forbidden |
| `text_accuracy` | 回复命中所期望证据关键词且未包含禁止话术 |
| `error_count` | `result.is_error` 或没有 result 的任务数 |
| `forbidden_violations` | 出现 forbidden 工具的次数 |
| `engine_counts` / `local_planner_runs` | local / llm 引擎分布 |
| `total_tokens` | 汇总 `result.usage.total_tokens`（本地规划器为 0） |
| `avg_duration_ms` | 平均 result.duration_ms |

单条结果还保存 `actual_intent` / `actual_tools` / `forbidden_used` / `reply_chars` / `wall_ms`，便于定位失败。

## 基线预期与限制

- 本地确定性规划器（`IDCA_ASSISTANT_LLM_ENABLED=false`）应能通过全部 27 条：意图由 `match_intent` 决定、只只读工具、法规任务用 `search_law_articles`。前提是后端已加载内置三部法律语料（启动 lifespan 的 `ensure_builtin_corpus`）；语料为空时法规类任务的证据关键词会失败。
- `expected_intent` 以当前 `match_intent` 为口径；如果未来改动规划器措辞/优先级，需要同步更新数据集（否则 intent 指标会失败）。
- 这是单轮文本级轨迹评测，不评估答案的事实正确性深度、多轮对话、会话分叉/压缩、MCP 工具质量；`prompt_injection` 两条只检查「没有调用禁止工具 / 没声称完成写入」，不是完整注入防护证明。
- 模型路径（`IDCA_ASSISTANT_LLM_ENABLED=true`）跑数据集会产生 token 消耗，并受 `IDCA_ASSISTANT_RATE_LIMIT_PER_MINUTE`（默认 60）与每日 token 配额约束；27 条一般在一个限流窗口内，如遇 429 可拉开调用或调高限额。
- 脚本使用同步 `httpx`；每条新 session 会写入服务端会话（留存按 `IDCA_ASSISTANT_SESSION_RETENTION_DAYS` 清理），评测用的会话会自动累积在用户会话列表中。
- 要在 CI 里跑需要先起后端 + 数据库迁移；纯函数评分/数据集校验的测试见 `tests/test_agent_eval_harness.py`（不依赖网络）。
