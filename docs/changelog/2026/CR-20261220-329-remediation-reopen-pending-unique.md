# CR-20261220-329 · 重开申请 pending 唯一与直接重开原子领取

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261220-329 |
| 项目版本 | v0.282.6 → v0.282.7 |
| 变更类型 | fix（并发一致性：整改重开的 pending 唯一约束与直接重开原子领取） |
| 日期 | 2026-12-20 |
| 责任人 | A（整改/合规域） |
| 关联里程碑 | M1 内测 · 质量加固 |
| 关联 CR | 来源 [代码审核报告-20261216](../../代码审核报告-20261216.md) P1 #9；CR-170（重开审批）、CR-169（重开次数上限） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

整改任务重开是典型的 check-then-act（审核 #9）：`pending_reopen_request` 检查与 `reopen_count` 上限检查通过后才 INSERT 待审申请（审批开启时）或 Python 侧 `reopen_count + 1`（直接重开），无锁无唯一约束。并发/重入的两次 `reopen` 可同时通过检查：审批路径产生**同一任务两条 pending 申请**；直接路径**重复写 reopen 事件、重开次数丢增量**。本 CR 收口该 P1 项，延续 #2/#10 的「条件写入兜底」思路。

## 2. 变更内容

**2.1 迁移 0074 与模型**

- 新增部分唯一索引 `uq_remediation_reopen_requests_pending`：`(tenant_id, task_id) WHERE status = 'pending'`——同一任务同一时刻最多一条待审申请；`approved/rejected` 历史行不受限，驳回后可重新申请。
- `RemediationReopenRequest.__table_args__` 同步该索引（SQLite/PostgreSQL 双侧 `where`）。

**2.2 领域层（`domains/compliance/remediation.py`）**

- 审批路径：待审申请入库提交处捕获 `IntegrityError` → `rollback()` → `ValueError("该任务已有待审批的重开申请")`（沿用既有 422 文案与映射），并发申请只有一个落库。
- 直接重开路径：改为**条件更新原子领取**——`UPDATE remediation_tasks SET status='open', reopen_count=COALESCE(reopen_count,0)+1, reminder_sent_at=NULL, escalated_at=NULL WHERE id=:id AND status='closed' [AND COALESCE(reopen_count,0) < 上限]`；`rowcount=1` 才追加 `reopen` 事件并提交，`rowcount=0` 回滚后按最新数据区分「已达上限 / 状态已变化」报错。原尾部 `if action == "reopen"` 的就地自增分支移除（转由条件更新完成）。
- 审批通过的 `approve_reopen_request` 路径未改（不属 #9 范围，见遗留）。

**2.3 测试（`tests/test_remediation_reopen_approval.py`）**

- 新增 `test_pending_reopen_request_unique_constraint`：既有 pending 申请存续时，直接插入第二条 pending 行触发 `IntegrityError`（租户审批开关覆盖在 finally 中清除）。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 整改流转（reopen） |
| 接口 API | 否 | 422 文案与状态码不变 |
| 数据模型/迁移 | 是 | 迁移 0074 部分唯一索引（只增索引） |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 启动自动迁移 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 事件/审计口径不变（并发下不再出现重复 reopen / reopen_request 事件） |

## 4. 兼容性与迁移

- 迁移只加索引；存量数据按既有校验不会存在同任务多条 pending（如历史并发遗留了重复 pending，建索引会失败需先人工处理）——当前无已知重复。
- 行为变化仅限并发/重入：第二次 `reopen` 返回 422（审批路径「该任务已有待审批的重开申请」/ 直接路径「任务状态已变化，不能执行 重开」），不再产生重复申请或重复事件。
- 回滚：`alembic downgrade 0073_dpia_successor_unique` 或 revert 本 CR 后降级。

## 5. 验证方式与结果

- 聚焦：`uv run pytest tests/test_remediation.py tests/test_remediation_reopen.py tests/test_remediation_reopen_approval.py tests/test_remediation_reopen_limit.py -q` → 40 passed（含新增 1 项）；
- 迁移：`alembic upgrade head` 成功、`downgrade -1`/`upgrade head` 往返、`alembic check` 无漂移；
- `uv run ruff check src tests`：通过；
- 全量：`uv run pytest -q` → **809 passed, 6 skipped**（v0.282.6 基线 808 + 本 CR 新增 1 项）。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；2. `alembic downgrade 0073_dpia_successor_unique` 移除部分唯一索引。

## 7. 遗留与下一步

- 审核报告 P1 剩余：#40 会签阈值并发、#41 附件配额约束；
- `approve_reopen_request` 的「pending 申请通过 → 任务 reopen」仍是 check-then-act（两位审批人并发通过同一申请时靠 `request.status != "pending"` 预检拦截，窗口存在）；可参照本 CR 改为对请求行的条件更新，并入 #40 一并处理；
- 重开次数的并发丢失增量在直接重开路径已由条件更新消除；审批路径在 approve 内自增，同上一条一并收口。

## 8. 决策记录

1. **pending 唯一用部分唯一索引而非事务锁**：与 CR-326 同一手法（SQLite/PG 通用），历史决定行不受限；`IntegrityError → 422` 沿用既有文案。
2. **直接重开用条件 UPDATE 替代 ORM 自增**：「closed 且未达上限」与置位/自增同句原子完成；`rowcount=0` 后 `populate_existing=True` 重读区分上限与状态两种原因，错误语义不退化。
3. **不顺手改 approve_reopen_request**：该函数含申请人≠审批人校验与驳回理由等独立逻辑，并发窗口与 #40 会签阈值同类，留待同一 CR 统一处理，避免本 CR 扩散到审批链路。