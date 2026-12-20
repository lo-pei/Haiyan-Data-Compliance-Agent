# CR-20261220-327 · 整改巡检原子领取与状态复核

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261220-327 |
| 项目版本 | v0.282.4 → v0.282.5 |
| 变更类型 | fix（并发一致性：整改提醒/升级置位原子领取） |
| 日期 | 2026-12-20 |
| 责任人 | A（整改/合规域） |
| 关联里程碑 | M1 内测 · 质量加固 |
| 关联 CR | 来源 [代码审核报告-20261216](../../代码审核报告-20261216.md) P1（#2 巡检 check-then-act、#10 逐任务未复核状态），兼修 medium #46（只取 id）与 low #80（死分支） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

整改巡检 `run_remediation_watch` 对每个到期任务「先读 `escalated_at is None` / `reminder_sent_at is None`，再置位提交」：两次并发巡检（多副本错峰后仍可能重叠）可同时通过检查，重复写审计并重复推送提醒/升级通知（审核 #2）。同时逐任务重读后未再复核 `status`——扫描与处理间隙被关闭的任务仍会收到通知（审核 #10）。本轮从审核报告 P1 并发一致性项开始，先收口这一处。

## 2. 变更内容

**2.1 `src/idca/domains/compliance/remediation_watch.py`**

- 新增 `claim_escalation(session, task_id, now)` / `claim_reminder(session, task_id, now)`：改为**条件更新原子领取**——
  `UPDATE remediation_tasks SET escalated_at=:now WHERE id=:id AND status IN (开放状态) AND escalated_at IS NULL`（提醒版另加 `reminder_sent_at IS NULL`）；只有 `rowcount == 1` 的巡检继续写审计与通知，其余跳过。状态复核（关闭/完成的任务）由同一条 `WHERE status IN OPEN_STATUSES` 原子兜底。
- `run_remediation_watch`：首轮扫描改为只取 `id`（不再把全部任务实体载入内存，审核 #46）；逐任务重读后按 due 分流调用领取函数，领取成功后 `refresh` 读回置位再审计/通知；新增 `_aware_due` 去掉原先不可达的 `due is None` 死分支（审核 #80）。
- 语义不变：置位先于通知提交，通知失败不回滚置位（模块 docstring 既有约定）；同一任务第二轮巡检仍为 no-op。

**2.2 测试（`tests/test_remediation_alerts.py`）**

- 新增 `test_claim_escalation_is_atomic`：同一任务首次领取 True、再次 False，置位落库；
- 新增 `test_claim_reminder_skips_closed_and_escalated`：已关闭任务两种领取均 False；已升级任务再领提醒 False；
- 两个用例结束清理自带数据，保证任意文件顺序运行都不污染共享测试库（closed 任务会破坏既有「closed 筛选为空」断言）。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 整改巡检（提醒/升级） |
| 接口 API | 否 | 无接口变化 |
| 数据模型/迁移 | 否 | 复用既有 `escalated_at` / `reminder_sent_at` 列，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随版本部署 |
| 权限/安全 | 否 | 无 |
| 审计 | 是（更严） | 并发下重复的 `remediation_task_escalated/reminded/notified` 流水被消除 |

## 4. 兼容性与迁移

- 无接口/表结构变化；行为变化仅限并发与状态变化间隙：重复巡检不再重复发通知（预期行为）。
- 回滚：revert 本 CR（无数据迁移）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- 聚焦：`uv run pytest tests/test_remediation_alerts.py tests/test_remediation.py -q` → 23 passed（含新增 2 项；顺带在非默认文件顺序下验证了用例数据隔离）；
- `uv run ruff check src tests`：通过；
- `alembic check`：无漂移（无迁移）；
- 全量：`uv run pytest -q` → **807 passed, 6 skipped**（v0.282.4 基线 805 + 本 CR 新增 2 项）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 同一任务重复领取升级 | 首次 True，再次 False，仅一次置位 |
| 已关闭任务领取升级/提醒 | 均 False（不写审计、不发通知） |
| 已升级任务再领提醒 | False |

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署；2. 无迁移与数据变更。

## 7. 遗留与下一步

- 审核报告 P1 其余项未处理：DPIA 再评估版本唯一约束（#34）、重开申请 pending 唯一（#9）、会签阈值并发（#40）、附件配额（#41）；
- 同模块 medium 未处理：逐通道异常隔离（#44）、`asyncio.wait_for` 取消窗口（#45）；
- 单副本内 `run_remediation_watch` 仍按任务串行执行，本轮未动调度结构。

## 8. 决策记录

1. **条件更新而非 `SELECT … FOR UPDATE`**：SQLite 不支持行锁语法，条件 UPDATE 在 SQLite 与 PostgreSQL 上都由写锁/行锁保证同一时刻只有一个领取命中，且不引入长事务；比应用层锁更简单可测。
2. **状态复核并入领取条件**：不另写「重读后再判 status」的二次检查，`status IN OPEN_STATUSES` 直接进入 UPDATE 的 WHERE，检查与置位成为同一条原子语句，消除检查后再变化的窗口。
3. **先领取后通知的自愈性**：领取成功后通知失败只留失败审计、不回滚置位——与既有约定一致；若选择回滚置位，通知失败的补偿路径会引入重复通知风险。