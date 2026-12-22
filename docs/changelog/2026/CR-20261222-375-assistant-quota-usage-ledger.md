# CR-20261222-375 · 对话助手按用户限流、每日 token 配额与用量账本

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-375 |
| 项目版本 | v0.295.1 → v0.296.0 |
| 变更类型 | feat（助手治理：限流 / 配额 / 用量账本 + 迁移 0080） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 架构） |
| 关联里程碑 | M1 内测 · agent 架构补齐（第四轮） |
| 关联 CR | CR-20261222-372（provider usage 已回传）、CR-20261222-373（压缩也消耗 token）、CR-20261222-369（会话持久化） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-372 已能从 provider 拿到每次运行的 token usage，但 usage 只存在 `assistant_runs.usage` 里：没有按用户/日聚合的账本，没有每日 token 配额，也没有对 `POST /assistant/runs` 的每用户限流（审核报告 §5/§9 的 P1 遗留）。开启 `IDCA_ASSISTANT_LLM_ENABLED=true` 后，任何登录用户都可以无上限地触发模型调用与 MCP 调用，缺少成本与滥用边界。本 CR 补上最小可用的治理闭环。

## 2. 变更内容

### 2.1 用量账本（迁移 0080）

- `platform/models.py` 新增 `AssistantUsageDaily`，表 `assistant_usage_daily`：
  - `id / tenant_id / user_id / day`（UTC `YYYY-MM-DD`），`(user_id, day)` 唯一；
  - `runs`、`tool_calls`、`compressions`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`updated_at`。
- `alembic/versions/0080_assistant_usage_daily.py`：建表 + 索引 + 唯一约束；`alembic downgrade 0079_assistant_context_compression` 可回退。

### 2.2 `domains/assistant/usage.py`

- `normalize_usage(usage)`：从 provider usage 取 `(prompt, completion, total)`；总分缺失时用 prompt+completion 补；非法值按 0。
- `usage_snapshot(session, tenant_id, user_id, quota=0, day=None)`：返回当日 `{day, runs, tool_calls, compressions, prompt_tokens, completion_tokens, total_tokens, quota_tokens, remaining_tokens}`；无记录视为 0，配额 ≤0 时 `remaining_tokens=-1`。
- `enforce_daily_token_quota(...)`：启动运行/压缩前检查 `total_tokens >= quota`，超限抛 `RateLimitExceededError`（429，`Retry-After` 到 UTC 次日零点）；配额 ≤0 不限制。
- `record_usage(session, tenant_id, user_id, usage=None, runs=0, tool_calls=0, compressions=0)`：按 UTC 日 upsert；先 `UPDATE ... SET x = x + ?`，无行时 `INSERT`，并发首次写入撞唯一键则回滚后重试一次 `UPDATE`；`synchronize_session=False` 避免 SQLite naive/aware 比较问题。

### 2.3 按用户每分钟限流（`domains/assistant/ratelimit.py`）

- 与提示词优化限流同思路：进程内 60 秒滑动窗口，`limit <= 0` 关闭；超限抛 `RateLimitExceededError`（429 / `Retry-After: 60`，消息「助手请求过于频繁（每分钟上限 N 次），请稍后再试」）。被拒请求不记入窗口；`reset_windows()` 供测试隔离。
- 多副本部署时各进程独立计数（可接受的近似，与既有 prompt 限流口径一致）。

### 2.4 接口与运行时接线

- `POST /api/v1/assistant/runs` 与 `POST /api/v1/assistant/sessions/{id}/compress`：进入实际处理前调用
  - `check_user_rate_limit(user.id, settings.assistant_rate_limit_per_minute)`；
  - `enforce_daily_token_quota(session, tenant_id, user_id, settings.assistant_daily_token_quota)`。
  超限时返回 429；不会创建运行 / 修改会话。
- `run_service._persist_run()`：每次运行收尾（completed/failed/cancelled，含客户端断开）调用 `record_usage(..., usage=result.usage, runs=1, tool_calls=len(result.tool_calls))`；本地规划器无 token 也计 `runs/tool_calls`。写在 finalize/审计之后，失败只记日志（不拖垮流式收尾）。
- `compress_assistant_session`：压缩成功（`compressed=true`）调用 `record_usage(..., usage=result.usage, compressions=1)`，压缩的模型 token 也进入账本（消耗每日配额）。
- 新增 `GET /api/v1/assistant/usage`（登录用户）：返回本人今日 `AssistantUsageRead`（day / runs / tool_calls / compressions / prompt_tokens / completion_tokens / total_tokens / quota_tokens / remaining_tokens / rate_limit_per_minute）。不写读审计（与用量查询同项目惯例）。
- `platform/config.py` / `.env.example` 新增：
  - `IDCA_ASSISTANT_RATE_LIMIT_PER_MINUTE`（默认 60，0 关闭）；
  - `IDCA_ASSISTANT_DAILY_TOKEN_QUOTA`（默认 0 不限制；按 `total_tokens` 计，UTC 日界）。

### 2.5 测试

- 新增 `tests/test_assistant_usage.py`（5 项）：
  1. 限流滑动窗口：2 次后第 3 次 429/`Retry-After=60`，窗口滚出后放行，`limit=0` 关闭；
  2. 设置 `assistant_rate_limit_per_minute=1` 后 `POST /assistant/runs` 第二次返回 429 + `Retry-After: 60`；
  3. 预置当日 100 tokens 并把每日配额设为 100 → 运行 429（「token 配额」+ Retry-After 到日界）；`GET /assistant/usage` 返回 `quota_tokens=100 / remaining_tokens=0`；
  4. 模型运行（fake `complete_chat` 返回 usage 16）后 `/assistant/usage` 累加 prompt/completion/total/runs，会话详情消息带 `usage`；
  5. `record_usage` 累积 + 缺失 total 时用 prompt+completion 归一化 + tool_calls/compressions 计数。
- 助手相关测试合计 **34 passed**。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/assistant/usage.py`、`ratelimit.py`；改 `run_service.py`（记录用量）、`api/routers/assistant.py`（限流/配额/usage 端点）、`platform/models.py`、`platform/config.py` |
| 接口 API | 是 | 新增 `GET /assistant/usage`；`POST /assistant/runs` 与 `/sessions/{id}/compress` 在限流/配额下返回 **429**（`Retry-After`）；默认每分钟 60 次、每日 token 配额 0 不限制 |
| 数据模型/迁移 | 是 | 迁移 0080 新建 `assistant_usage_daily` |
| 配置/环境变量 | 是 | 新增 2 个 `IDCA_ASSISTANT_*`（默认值限流 60、配额 0） |
| 规则 DSL | 否 | 未动 |
| Prompt | 否 | 未改 |
| 部署清单 | 否 | 无 Docker/compose 变化 |
| 权限/安全 | 是 | 按用户限流 + token 配额；usage 只按登录用户本人返回；账本只存数字，不存对话正文 |

## 4. 兼容性与迁移

- 迁移 0080 只新建表，可在现有库直接 `alembic upgrade head`；`alembic downgrade 0079_assistant_context_compression` 可回退（会清空用量账本）。
- 默认 `assistant_rate_limit_per_minute=60`：正常使用不受影响；既有一批助手测试（34 项）跑完未触发（每用户调用次数上限远低于 60）。若部署需要完全关闭可设 0。
- 默认 `assistant_daily_token_quota=0` 不限制：升级后不会突然 429；管理员按成本预算设置。
- 本地规划器（无 token）运行的 `total_tokens=0`，但 `runs/tool_calls` 被计数；以前的历史运行不会回填账本。
- 多副本的每分钟限流是各进程独立窗口（不是全局精确值）；每日 token 配额和账本是数据库共享的（跨副本一致）。

## 5. 验证方式与结果

- `python -m pytest -q tests/test_assistant_usage.py tests/test_assistant_compression.py tests/test_assistant_streaming.py tests/test_assistant_v2.py tests/test_assistant_runtime.py`：**34 passed**。
- `ruff check .`：通过；`npx tsc --noEmit`：通过（本 CR 未改前端）；临时 SQLite 库 `alembic upgrade head` + `alembic check`：无漂移；本地 dev 库已升级到 0080。
- 全量回归：`python -m pytest -q` → **873 passed, 6 skipped**（318.76s；含 CR-375 新增 5 项）。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. `alembic downgrade 0079_assistant_context_compression` 删除 `assistant_usage_daily`；
2. 删除 `domains/assistant/usage.py`、`ratelimit.py`、`tests/test_assistant_usage.py`；
3. 移除 `run_service._persist_run` 的 `record_usage` 调用、`compress_assistant_session` 的 `record_usage` 与限额调用、`create_assistant_run` 的 `check_user_rate_limit`/`enforce_daily_token_quota`；
4. 删除路由 `GET /assistant/usage`、`AssistantUsageRead`；删除 `AssistantUsageDaily` 模型与 `config.py`/`.env.example` 两个变量。

## 7. 遗留与下一步

- 没有「成本（人民币/USD）账本」——只记 token，没有模型单价表/汇率；若需要可按模型加 `assistant_model_pricing` 与按 run 的成本列。
- 每分钟限流是进程内近似，多副本不共享；每日 token 配额是硬上限但仅在运行开始时检查（一次超大的多轮 tool-loop 可能超出配额后才停止；可后续在每轮模型调用前再检查）。
- `GET /assistant/usage` 暂未接入前端 UI（概览/设置页/上下文浮层未显示今日用量与配额）；后续可加一行「今日助手用量」。
- 配额按 `total_tokens` 计（prompt+completion 合计），不区分输入/输出单价；未按模型/租户分账。
- 压缩的 token 计入总用量，但 `compressions` 只作次数统计，未单独计成本。
- 用量账本没有留存清理脚本（`assistant_usage_daily` 会长期保留按日行）；可在后续纳入 `scripts/purge_assistant_sessions.py` 或新脚本。

## 8. 决策记录

- **账本按用户 + UTC 日聚合**：便于每日配额与后续看板；全局/租户汇总可由按日行聚合得到。
- **准入先检查、完成后再记账**：token 只有在模型返回后才知；在运行开始前读当日已用做软硬边界，超限 429 带 `Retry-After`；不预扣。
- **限流复用滑动窗口模式但独立模块**：不复用 prompts 私有 `_windows`，避免互相影响；`limit=0` 关闭方便测试与部署。
- **用量记录失败不影响主流程**：与审计写入一样的旁路思路；失败只记日志。
