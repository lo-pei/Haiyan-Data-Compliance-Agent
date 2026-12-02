# CR-20261202-056 · 审查队列指标与失败自动退避

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-056 |
| 项目版本 | v0.30.0 → v0.31.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（审查 / 前端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-047（任务队列化）、CR-20261202-055（队列可观测与手动重试） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-055 把任务状态与手动重试做出来了，但队列仍只有「深度计数」：用户看不到排队等待多久、吞吐多少、队首压了多长时间；失败后必须人工点重试，模型抖动或瞬时故障会直接留一条 failed 记录。CR-055 的决策 D-4 也明确写了「自动重试等有队列指标后再评估」。本次补齐这两件事：一类是队列等待/吞吐指标，一类是失败任务的自动退避重排。

## 2. 变更内容

**2.1 数据模型与迁移**

- [src/idca/platform/models.py](../../../src/idca/platform/models.py) 的 `ReviewJob` 新增 `next_run_at`（`DateTime(timezone=True)`，可空）：退避重排后的最早可领取时刻，为空表示立即可领取。
- 新增 [alembic/versions/0013_review_job_backoff.py](../../../alembic/versions/0013_review_job_backoff.py)：`review_jobs` 加该列，`upgrade` / `downgrade` 对称。

**2.2 配置**

[src/idca/platform/config.py](../../../src/idca/platform/config.py) 新增三项，均有默认值、开箱可用：

| 配置 | 默认 | 含义 |
| --- | --- | --- |
| `IDCA_REVIEW_JOB_MAX_ATTEMPTS` | 3 | 含首次在内的最大尝试次数，达到后判 failed |
| `IDCA_REVIEW_JOB_BACKOFF_SECONDS` | 30 | 首次失败后的退避基数 |
| `IDCA_REVIEW_JOB_BACKOFF_MAX_SECONDS` | 300 | 单次退避上限 |

**2.3 worker：领取过滤与退避重排**

- [src/idca/domains/reviews/worker.py](../../../src/idca/domains/reviews/worker.py) 的 `claim_next()` 只领取 `status = queued` 且 `next_run_at` 为空或已到期的任务，领取时清空 `next_run_at`；未到期的退避任务留在队列里，不会被提前领取。
- 新增 `backoff_delay(attempts)`：`base × 2^(attempts-1)`，不超过上限（默认 30 → 60 → 120 …… 封顶 300 秒）。
- `finish_job()` 改写收尾语义：
  - 成功：任务 `done`、清空 `error` 与 `next_run_at`、写 `finished_at`；
  - 失败且 `attempts < max_attempts`：任务回到 `queued`，写 `next_run_at = now + 退避`，清空 `started_at` / `finished_at`，保留 `error` 作为「上次失败原因」；审查记录保持 `running` 并带上该原因，看板继续算作未完成；
  - 失败且已达上限：任务 `failed` + `finished_at`，审查记录置 `failed`，与 CR-055 行为一致。
- 退避重排时打一条 warning 日志（次数、等待秒数、job id），便于运维排查「一直失败」的任务。

**2.4 服务层：手动重试与统计**

- [src/idca/domains/reviews/service.py](../../../src/idca/domains/reviews/service.py) 的 `retry()` 清空 `next_run_at`：手动重试忽略自动退避，立即回到可领取状态。
- `stats()` 新增三项指标（同一接口，租户内）：
  - `avg_wait_seconds`：近 24 小时内被领取任务的平均等待（`started_at - enqueued_at`），最多取 200 条，避免全表扫描；
  - `throughput_1h`：近 1 小时 `done` 的任务数；
  - `oldest_wait_seconds`：队首（`queued`）最早入队时间距今秒数，无排队为 0。
- 新增 `_as_utc()`：SQLite 读回的时间不带时区，统一按 UTC 处理后再做差，避免 naive/aware 相减报错。

**2.5 接口与前端**

- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：`ReviewJobRead` 增加 `next_run_at`；`ReviewStatsRead` 增加 `avg_wait_seconds` / `throughput_1h` / `oldest_wait_seconds`，均有默认值，向后兼容。
- 工作台看板下方新增一行队列指标（等宽字体、弱化色）：`平均等待 / 队首等待 / 近 1 小时完成`，秒数小于 60 显示「N 秒」，否则「N.N 分钟」。
- 审查记录行与审查详情页在「排队中」基础上区分「等待重试」：`job.status = queued` 且 `attempts > 0` 时显示「等待重试 · 第 N 次」，详情页显示「等待自动重试（已尝试 N 次）」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`platform/config.py`、`domains/reviews/worker.py`、`domains/reviews/service.py`、`api/schemas.py`、工作台与审查详情页、前端 types |
| 接口 API | 是（增量） | `stats` 增加 3 个字段、`job` 增加 `next_run_at`，均为可选/有默认值，旧调用方无需改 |
| 数据模型/迁移 | 是 | 迁移 0013：`review_jobs.next_run_at`（可空，无回填） |
| 配置/环境变量 | 是 | 新增 `IDCA_REVIEW_JOB_MAX_ATTEMPTS` / `_BACKOFF_SECONDS` / `_BACKOFF_MAX_SECONDS` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | compose/镜像无需改；API 容器启动迁移会带上 0013 |
| 权限/安全 | 否 | 无新增路由与权限码，统计仍按令牌租户过滤 |

## 4. 兼容性与迁移

- `next_run_at` 可空且无回填：历史任务读取为 `null`，语义就是「立即可领取」，行为与改前一致。
- `stats` 三个新字段都有默认值，旧前端/脚本不解析也不报错。
- 部署侧执行 `alembic upgrade head` 即可，无需数据修复；`alembic check` 无漂移。
- 行为变化（有意）：失败任务不再立刻判 failed，而是先按退避重排，直到达到最大次数；因此「失败」计数会比改前延后出现，页面在退避期间显示「等待重试」。重试仍会完整重跑并清空原复核结论（沿用 CR-055 决策 D-2）。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests eval alembic scripts` 通过 |
| 单元测试 | **152 passed, 4 skipped**（基线 147 + 本次新增 5） |
| 迁移 | 迁移 0013 应用成功，`alembic check` 无漂移 |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 运行时接口 | 重启 API 后 `GET /api/v1/reviews/stats` 返回 `avg_wait_seconds=0.8 / throughput_1h=1 / oldest_wait_seconds=0`；新建审查返回 `job.next_run_at=null` |
| 浏览器验收 | 1440 与 390 两档工作台与审查详情：指标条渲染为「平均等待 1 秒 / 队首等待 0 秒 / 近 1 小时完成 1 次」，无横向溢出、无控制台错误 |

新增用例 [tests/test_review_backoff.py](../../../tests/test_review_backoff.py)：

1. 失败一次后退避重排：任务回 `queued`、`next_run_at` 在未来且不超过退避上限、`finished_at` 清空、审查保持 `running` 并带上次失败原因；
2. 达到最大次数后判 failed：`next_run_at` 清空、`finished_at` 写入、审查置 failed；
3. 未到 `next_run_at` 的任务不被领取（多轮轮询后仍为 queued）；
4. 统计指标：完成即计入 `throughput_1h`，队首等待 ≥100 秒时 `oldest_wait_seconds` 正确；
5. 手动重试清空 `next_run_at` 并再次跑完。

本机迁移注意：`alembic` 走默认 `IDCA_DATABASE_URL`（`var/idca.db`），而本地运行中的开发库是 `var/demo.db`，验证时用 `$env:IDCA_DATABASE_URL='sqlite+aiosqlite:///./var/demo.db'` 指向再升级。默认路径下若库是 `create_all` 建的空壳（无 `alembic_version`），`upgrade head` 会从 0001 重放并报「表已存在」，属既有环境问题，未在本次改动范围内修复。

## 6. 回滚方案

1. `alembic downgrade 0012_review_jobs` 删除 `next_run_at` 列；
2. `git revert <本 CR 提交>`：恢复 `claim_next` 无过滤领取、`finish_job` 失败即 failed，前端移除指标条与「等待重试」文案；
3. 回滚前建议先把 `queued` 且 `next_run_at` 非空的任务手工置 `failed`（或等其跑完），避免回滚后立刻集中重跑；
4. 回滚后失败任务恢复为「只能人工重试」。

## 7. 关键决策

**D-1 退避用 `next_run_at` 列，而不是进程内定时器**

worker 是单进程轮询、无外部队列（Redis/Celery）。把「下次可执行时间」写进任务行，重启后依然有效，也不需要引入新的调度组件；领取时用一条 `WHERE` 过滤即可。

**D-2 退避期间审查保持 `running` + 上次失败原因**

若把审查置 `failed` 再回滚成 `running`，页面会出现「失败 → 重试中」的闪烁，且用户可能手动再点重试，造成与自动重试争抢同一任务。保持 `running` 并复用 `error` 字段承载「上次失败原因」，看板口径（未完成）也保持一致。

**D-3 手动重试忽略退避**

手动重试是用户明确意图，若还等 30~300 秒会像「点了没反应」。`retry()` 清空 `next_run_at`，立即回到可领取。

**D-4 指标只做近 24 小时 / 近 1 小时窗口**

全量平均会被历史数据稀释，也随数据量变慢。窗口化后口径可解释，查询也限定 `started_at >= now-24h` 且最多 200 行。

## 8. 已知限制

- 退避只在 API 进程内生效：进程重启时 `recover_orphans()` 仍把 `running` 任务直接判 failed，不参与自动重试（可人工重试）。
- 多副本部署仍无行级锁与租约，两个副本可能同时领取同一条 `queued` 任务，退避也挡不住（同一 `next_run_at` 对两者都到期）。
- 退避次数与间隔是全局配置，不按租户/文档区分；语义通道不可用导致的失败同样会重试，最坏情况把一次失败放大成 3 次模型调用。
- `avg_wait_seconds` 只统计「已被领取」的任务，长期排队未执行的等待不计入均值，只在 `oldest_wait_seconds` 里体现。
- 指标无历史序列，无法画趋势；`throughput_1h` 是滚动 1 小时计数，不是固定窗口统计。
- 退避期间 `review.error` 有值但 `status=running`，语义上「进行中且带上次错误」，外部调用方若把 `error != null` 当失败判定需调整。
- 前端指标条固定三项，未提供时间范围切换与告警阈值。

## 9. 下一步

1. 报告模板在线编辑与按租户配置（STATE §8 第 4 项剩余部分）。
2. 语义通道真实模型评测（STATE §8 第 1 项）。
3. 队列硬化：多副本身份/租约、`review_jobs` 清理策略、`recover_orphans` 接入自动重试。
