# CR-20261202-058 · 审查队列租约与任务清理

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-058 |
| 项目版本 | v0.32.0 → v0.33.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 队列） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-056（失败自动退避）、CR-20261202-047（任务队列化） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-056 把失败重试与退避补上后，队列还剩三个洞：

1. **多副本重复领取**：`claim_next()` 先 `SELECT` 再整行赋值提交，两个副本同时读到同一条 `queued` 就能都执行；退避的 `next_run_at` 对多个副本同时到期也挡不住重复。
2. **重启回收一刀切**：`recover_orphans()` 启动时把所有 `running` 直接判 failed，浪费了 CR-056 的自动重试能力；而多副本下又可能误伤仍在执行的任务，所以不能简单改成「重启即回收」。
3. **任务表无清理**：`review_jobs` 只增不减，长期运行后完成/失败行会无限堆积。

本次给 `review_jobs` 加租约：领取用条件更新实现互斥，执行期心跳续租，只有租约过期才允许别处回收；回收复用退避重排；另提供按保留期的清理脚本。

## 2. 变更内容

**2.1 数据模型与迁移**

- [src/idca/platform/models.py](../../../src/idca/platform/models.py) 的 `ReviewJob` 新增：
  - `lease_owner`（String(120)，非空，默认空串）：当前持有任务的实例标识；
  - `lease_expires_at`（DateTime tz，可空）：租约到期时刻，为空按已过期处理。
- 新增 [alembic/versions/0015_review_job_lease.py](../../../alembic/versions/0015_review_job_lease.py)，两列均可直接加在既有表上，无需回填。

**2.2 领取与续租**

- [src/idca/domains/reviews/worker.py](../../../src/idca/domains/reviews/worker.py)：
  - `worker_identity()`：优先取 `IDCA_REVIEW_JOB_WORKER_ID`，否则 `hostname:pid`；
  - `claim_next(owner)` 改为 CAS：先取一批候选 ID，再逐条 `UPDATE ... WHERE id=:id AND status='queued'`，只有影响 1 行的更新算领取成功，同时写入 `started_at`、`attempts+1`、`lease_owner`、`lease_expires_at`，并发落败则换下一条；
  - `renew_lease(job_id, owner)`：条件更新 `lease_expires_at`，要求 `status='running'` 且租约仍归自己；
  - `_heartbeat()`：执行期每 `lease/3` 秒续租一次，租约被回收则停止续租并告警；
  - `run_once(owner)` 在 `wait_for` 外层挂心跳任务，`finally` 中取消，超时/异常/正常结束三条路径都先停心跳再收尾。
- [src/idca/platform/config.py](../../../src/idca/platform/config.py) 新增 `review_job_lease_seconds`（默认 600，需大于单任务超时 300）、`review_job_worker_id`（默认空）、`review_job_retention_days`（默认 30，0 关闭清理）。

**2.3 收尾与回收**

- `finish_job()` 增加 `owner` 参数：租约已易主或任务已不在 `running`（被接管、手动重试、服务层已收尾）时跳过，不覆盖新持有者的结果；成功与失败分支都清空 `lease_owner` / `lease_expires_at`。
- 抽出 `_apply_failure()`：按 `attempts` 与最大次数决定退回 `queued`（带 `next_run_at` 退避）还是判 `failed`，并同步审查状态；`finish_job` 与 `recover_orphans` 共用，口径唯一。
- `recover_orphans()` 只回收 `status='running'` 且 `lease_expires_at` 为空或已过期的任务：未过期说明执行实例仍存活，不能动；回收后未达上限回队列，达上限才判 failed（错误信息仍为 `ORPHAN_ERROR`）。
- `ReviewWorker._loop()` 每 60 秒（`RECOVER_INTERVAL_SECONDS`）巡检一次过期租约，不再只在启动时回收；启动时同样走这套逻辑。

**2.4 服务层配合**

- [src/idca/domains/reviews/service.py](../../../src/idca/domains/reviews/service.py)：`_execute` 完成时清空租约（任务结束即释放）；`retry` 重新入队时也清空，避免手工重试后仍显示旧持有者。

**2.5 清理脚本**

- 新增 [scripts/purge_review_jobs.py](../../../scripts/purge_review_jobs.py)：`--days`（默认取 `IDCA_REVIEW_JOB_RETENTION_DAYS`）、`--dry-run`；只删 `done/failed` 且 `finished_at` 早于截止时间的任务行，未完成与近期任务、审查记录与风险项都不动；`retention_days <= 0` 跳过。
- 清理函数 `purge_finished_jobs()` 放在 worker 模块，与队列语义同处，脚本只负责取参与打印。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/worker.py`、`domains/reviews/service.py`、`platform/models.py`、`platform/config.py`、新增清理脚本 |
| 接口 API | 否 | `ReviewJobRead` 不暴露租约字段，请求/响应结构不变 |
| 数据模型/迁移 | 是 | 迁移 0015 给 `review_jobs` 加两列 |
| 配置/环境变量 | 是 | 新增 `IDCA_REVIEW_JOB_LEASE_SECONDS`、`IDCA_REVIEW_JOB_WORKER_ID`、`IDCA_REVIEW_JOB_RETENTION_DAYS` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移带上 0015；多副本无需额外配置，默认标识即可区分 |
| 权限/安全 | 否 | 租约是内部执行状态，不对外暴露 |

## 4. 兼容性与迁移

- 新列 `lease_owner` 有服务端默认空串、`lease_expires_at` 可空，历史行直接兼容；加租约前的 `running` 行按「已过期」处理，升级后首次启动即可回收。
- **行为变化**：进程重启不再立即把所有 `running` 判失败。单副本场景下，崩溃任务要等租约到期（默认 600 秒）才会被下一次巡检回收，之后按剩余次数退避重排；这是为多副本安全付出的代价。
- 回收不再无条件判 failed：未达最大尝试次数时回 `queued`，超过后才 failed，与 CR-056 的失败重试语义一致。
- 手动重试（`POST /reviews/{id}/retry`）行为不变：仍清空 `next_run_at` 立即入队，现在同时清空租约。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **168 passed, 4 skipped**（基线 159 + 本次新增 9） |
| 迁移 | 0015 应用成功，降级到 0014 再升级通过，`alembic check` 无漂移 |
| 前端 | 本次无前端改动，未执行 `tsc` |
| 接口 | `GET /healthz` 返回版本 `0.33.0` |

新增 [tests/test_review_lease.py](../../../tests/test_review_lease.py) 共 9 项：

1. CAS 领取唯一成功，写入租约与尝试次数；
2. 续租必须持有租约；
3. 成功收尾清空租约；
4. 租约被接管后旧实例收尾被跳过；
5. 未过期租约不被回收；
6. 过期租约回收后按退避回到队列，审查保持 running 并带原因；
7. 过期且次数耗尽才判 failed；
8. 清理只删过期的终态任务，未完成与近期任务保留；
9. 保留天数为 0 时清理关闭。

原 [tests/test_reviews.py](../../../tests/test_reviews.py) 的孤儿回收用例同步调整：次数耗尽时判失败；新文件覆盖未耗尽的退避重排分支。

## 6. 回滚方案

1. `alembic downgrade 0014_tenant_settings` 删除两个租约列；
2. `git revert <本 CR 提交>`：`claim_next` 回到无条件赋值、回收回到「启动即判失败」，删除清理脚本与三项配置；
3. 回滚后旧代码看不到租约字段，但表结构降级会丢掉正在执行任务的租约信息，进行中的任务会在下次启动被回收，建议在队列空闲时回滚。

## 7. 关键决策

**D-1 用条件更新（CAS）而不是 `SELECT ... FOR UPDATE`**

SQLite 没有行锁，`FOR UPDATE` 在开发环境无效；条件更新在两个数据库上语义一致，且事务只包一条 UPDATE，不会因执行审查而长期持锁。

**D-2 租约时长必须大于任务超时**

租约为 600 秒、任务超时 300 秒，心跳间隔按 1/3 租约（200 秒）。只要进程活着就会在超时前完成或由 `finish_job` 收尾，租约不会先于执行失效；配置错误（租约 < 超时）会被心跳掩盖一部分，但仍是部署侧需要保证的约束。

**D-3 只回收过期租约，不在启动时按「非本进程」回收**

多副本下「不是我持有的 running」既可能是崩溃残留，也可能是别的副本正在跑，启动时无法区分。选择只认租约过期，代价是单副本崩溃后要等一个租约周期，换来多副本不会互相打断。

**D-4 回收复用退避逻辑**

回收本质是「执行失败」的一种，与异常失败共用 `_apply_failure`：未达上限回队列、达上限判 failed，避免两套判定口径漂移。

**D-5 清理只删任务行**

任务行只是执行记录，审查结论、风险项与证据都在 `reviews` / `findings` / `evidences`；删任务行不会影响已完成的审查展示。审查本身的留存策略单独立项，不在本次范围。

## 8. 已知限制

- 租约基于各副本时钟，时钟偏差过大时可能出现提前回收；没有 fencing token，进程长时间 GC/暂停后在租约过期后仍可能继续执行，`finish_job` 会因租约校验跳过，但 `ReviewService._execute` 直接写审查与任务终态，没有二次校验。
- 单副本崩溃后，任务要等租约到期（默认 600 秒）+ 下一次巡检（最多 60 秒）才会被重新领取，恢复时间比旧版「启动即判失败」慢。
- 巡检间隔 60 秒是模块常量，不随配置调整；租约与保留期是全局配置，不按租户区分。
- 清理脚本不自动调度、直接删除无归档；只删任务行，审查与风险项不清理，长期运行仍需分别制定审查留存策略。
- 队列仍是单进程单并发，租约只解决「多副本不重复领取」，不提升吞吐；任务超时后已进入线程池的规则计算仍不会被真正中断。

## 9. 下一步

1. 语义通道真实模型评测（STATE §8 第 1 项，唯一未过门槛项）。
2. 报告导出审计与按模板分别配置抬头（CR-057 遗留）。
3. 审查与风险项自身的留存/归档策略；队列指标历史趋势与告警阈值。
