# CR-20261202-047 · 审查任务队列化与超时回收

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-047 |
| 项目版本 | v0.22.0 → v0.23.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（审查 / 平台） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-036（审查异步化，本 CR 取代其进程内 BackgroundTasks）、CR-20261202-046（审计日志） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-036 把审查改成 `BackgroundTasks` 异步执行，解决了大文档阻塞请求的问题，但留下三个硬伤：

- 后台任务跑在 API 进程内，**进程重启即丢任务**，审查永远停在 `running`；
- 没有任务记录，无法回答「这条审查是否在跑、跑了多久、失败几次」；
- 没有执行上限，任务卡死时无人回收。

本次把审查改成「任务表 + 进程内单并发 worker」：入队与审查同一事务落库，worker 轮询领取，启动时回收上次进程遗留的 `running` 任务，单个任务超时判定失败。

## 2. 变更内容

**2.1 数据模型与迁移**

- [src/idca/platform/models.py](../../../src/idca/platform/models.py) 新增 `ReviewJob`（表 `review_jobs`）：`id`、`tenant_id`、`review_id`（FK reviews，级联删除）、`status`（queued/running/done/failed）、`attempts`、`error`、`enqueued_at`、`started_at`、`finished_at`；`tenant_id` / `review_id` / `status` 建索引。
- 新增迁移 [alembic/versions/0012_review_jobs.py](../../../alembic/versions/0012_review_jobs.py)，含完整 downgrade。

**2.2 队列与 worker**

- 新增 [src/idca/domains/reviews/worker.py](../../../src/idca/domains/reviews/worker.py)：
  - `run_review_job()`：执行单次审查，失败把原因写回 `reviews.error`（从路由层移入 worker 模块）。
  - `claim_next()` / `finish_job()`：领取最早入队任务（`queued→running`，`attempts+1`）与写终态；失败时同步把审查置 `failed`，已完成的不覆盖。
  - `recover_orphans()`：启动时把上次进程遗留的 `running` 任务与审查置失败，原因写「审查进程中断…」。
  - `run_once()`：单次领取 + 执行，`asyncio.wait_for` 限定单任务时长，超时与异常都落成任务失败。
  - `ReviewWorker`：`start()/stop()` 管理进程内轮询任务；停机先置停止事件、等当前任务跑完（5 秒宽限）再退出，避免事务中途硬取消留下写锁。
- `ReviewService.create()` 在同一事务内写入 `Review` 与 `ReviewJob(queued)`，杜绝「有审查、无任务」的孤儿记录。
- `api/routers/reviews.py` 删除 `BackgroundTasks` 与 `run_review_job`，创建接口只落库入队。
- `api/main.py` 的 lifespan 启动并停止 worker。
- 新增配置：`IDCA_REVIEW_JOB_POLL_SECONDS`（默认 1.0）、`IDCA_REVIEW_JOB_TIMEOUT_SECONDS`（默认 300）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/reviews/worker.py`；改动 `reviews/service.py`、`api/routers/reviews.py`、`api/main.py`、`platform/models.py`、`platform/config.py` |
| 接口 API | 否 | 路径、请求/响应结构、状态取值（running/completed/failed）均不变 |
| 数据模型/迁移 | 是 | 新表 `review_jobs`，迁移 `0012_review_jobs` |
| 配置/环境变量 | 是 | 新增轮询间隔与任务超时两项，均有默认值 |
| 规则 DSL | 否 | — |
| 部署清单 | 是（潜在） | 审查依赖应用进程内的 worker；多副本部署会各自跑 worker，当前按单实例设计 |
| 权限/安全 | 否 | — |

## 4. 兼容性与迁移

- 只新增表；历史审查记录没有 `review_jobs` 行，不影响读取、复核与报告。
- 迁移链 `0011_audit_log → 0012_review_jobs`，`alembic check` 无漂移。
- 审查创建不再依赖请求生命周期：响应返回后由 worker 继续执行，前端轮询逻辑无需改动。
- 若只跑 API 进程而不启动 worker（例如自建启动脚本绕过 lifespan），审查会停在 `running`；标准启动方式（`uvicorn idca.api.main:app`）不受影响。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests eval alembic` 通过 |
| 单元测试 | **108 passed**（新增 2 项：任务落库并由 worker 标记 done、启动时回收遗留 running 任务） |
| 迁移 | `alembic upgrade head` 到 `0012_review_jobs`；`alembic check` 无漂移 |
| 回归 | 既有 106 项全部通过；报告、复核、列表、跨租户、语义降级等用例行为不变 |
| 测试改造 | `test_report._review_id`、`test_list_reviews_filtered_by_document` 增加等待任务完成，避免读到空结论；`test_review_job_failure_records_error` 的导入路径改为 worker 模块 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`：恢复 `BackgroundTasks` 写法与路由层 `run_review_job`；
2. 如需回收表：`alembic downgrade 0011_audit_log`（删除 `review_jobs` 及三个索引）；
3. 回滚后重启后端；已完成的审查记录不受影响，`running` 记录需重新发起。

## 7. 关键决策

**D-1 任务表与审查同一事务写入**

先建审查、再异步入队会留下「审查存在但无任务」的空档（进程在两次提交之间退出）。同事务写入后，`review_jobs` 就是审查的执行凭据。

**D-2 单进程单并发，不引入外部 broker**

当前是私有化单实例部署，引入 Redis/Celery 会新增强依赖。一个轮询 worker + 一张表即可覆盖「重启不丢、失败可见、可回收」。多副本需求出现时再换 broker，届时任务表可直接作为待办来源。

**D-3 启动即回收，而不是等超时**

单 worker 模型下，启动时看到 `running` 只可能是上一个进程遗留的，直接判失败并给出可读原因，比等 300 秒超时更早暴露问题。

**D-4 停机先停循环再退出**

测试与生产都遇到过硬取消 worker 导致 SQLite 写锁未释放、后续写入报 `database is locked`。改为置停止事件、等当前任务跑完（5 秒宽限）再退出。

**D-5 保留 `reviews.status` 语义不变**

对外仍是 running/completed/failed，队列的 queued/done 只存在于内部表，避免前端与既有调用方跟着改。

## 8. 已知限制

- worker 在 API 进程内，多副本部署会各自轮询同一张表，可能重复领取同一任务（当前无行级锁与租约）。
- 单并发：任务排队时后提交的审查要等前一个跑完；无优先级、无并发上限配置。
- 无自动重试：失败即终态，需用户重新发起；`attempts` 只记录实际领取次数。
- 无进度百分比，前端仍是轮询整条记录。
- 任务超时按 `asyncio.wait_for` 判定，已进入线程池的规则计算不会被真正中断，只是结果被丢弃。
- `review_jobs` 无清理策略，历史任务行会持续增长（可按 review 级联删除）。

## 9. 下一步

1. 语义通道真实模型评测仍未做（需 API Key 或本地 vLLM）。
2. 审计日志查询接口与页面、留存策略。
3. 若出现多副本部署需求，把 worker 拆成独立进程并给 `review_jobs` 加租约/行锁。
4. 前端容器化并入 compose。
