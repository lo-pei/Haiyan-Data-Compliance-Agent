# CR-20261212-231 · 整改任务导出 CSV

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261212-231 |
| 项目版本 | v0.190.0 → v0.191.0 |
| 变更类型 | feat（整改闭环：任务列表可导出） |
| 日期 | 2026-12-12 |
| 责任人 | A（整改闭环） |
| 关联里程碑 | M1 内测 · 整改台账 |
| 关联 CR | CR-102 / CR-149（投递列表导出先例）；CR-219 等列表筛选 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改任务只能在线翻页查看，月度复盘、监管报送与跨部门同步都要手工摘抄。审计日志、分级台账、开放接口流水都已支持 CSV 导出，整改任务缺同一出口。本条补按当前筛选导出，并保留审计留痕。

## 2. 变更内容

- `api/routers/remediation.py`：
  - 新增 `GET /remediation/tasks/export`（声明在 `/tasks/{task_id}` 之前），接受与列表相同的 `status` / `owner_email` / `overdue` / `reopen_pending` 筛选，按列表同一排序取前 5000 条；
  - 输出带 BOM 的 UTF-8 CSV（任务编号、标题、来源、来源单号、严重程度、状态、责任人、会签人数、会签阈值、重开次数、截止时间、创建时间）；
  - 写审计 `remediation_tasks_exported`（筛选条件 + 实际条数）。
- `apps/web/src/lib/api.ts`：新增 `exportRemediationTasks`（fetch → blob → 下载「整改任务.csv」，401 自动续期一次）。
- `apps/web/src/app/remediation/page.tsx`：任务列表筛选条新增「导出 CSV」按钮，按当前状态/仅看逾期/仅看待审重导带筛选，导出中禁用防重复点击。
- `apps/web/src/app/audit/page.tsx`：事件下拉与配色补 `remediation_tasks_exported`。
- `tests/test_remediation.py`：新增 `test_export_tasks_csv_with_filters`（BOM 与表头、包含新建任务、`status=closed` 不含、审计 `count` 正确）。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | 新增 `GET /remediation/tasks/export`（`workflow:read`） |
| 前端 | 整改任务列表新增「导出 CSV」按钮；审计页事件筛选补一项 |
| 数据库 | 无迁移（只读） |
| 配置与运维 | 无新增 |
| 权限/安全 | 沿用 `workflow:read`；导出含责任人邮箱与任务标题，审计记录导出人与筛选 |

## 4. 兼容性与迁移

- 纯增量：新端点与按钮不影响既有列表与流转；
- 单次最多 5000 条，超出按当前排序静默截断（与审计导出一致）；
- CSV 为 UTF-8 + BOM，Excel 直接打开不乱码；
- 无数据库变更，`alembic check` 无漂移；
- 回滚：revert 提交并重新构建前端。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `tests/test_remediation.py`：**12 passed**（新增 1 条）；
- 全量 `uv run pytest -q`：**772 passed + 6 skipped**；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `npm run build`：通过，`/remediation` 7.98 kB / First Load 119 kB，17 个路由静态生成正常；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_export_tasks_csv_with_filters` | 响应为 `text/csv`、以 BOM 开头、含表头与两条新建任务；`status=closed` 不含这两条；审计 `remediation_tasks_exported` 至少两条且存在 `count ≥ 2` 的记录 |
| `test_create_task_starts_open`（回归） | 任务创建与审计不受导出影响 |

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新构建前端镜像；
2. 导出端点与按钮消失，列表与流转不受影响；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- 只导出 CSV，无 Excel（xlsx）与列选择；
- 5000 条上限静默截断，无「仅导出当前页」与分页导出；
- 只导出任务主表，不含流转事件、会签明细与附件清单；
- 页面没有「按责任人筛选」控件，导出虽支持 `owner_email`，按钮暂不传该条件。

## 8. 决策记录

1. **复用列表服务与排序**：导出与页面看到的顺序一致（未到期在前、按截止时间），避免两套口径。
2. **BOM + UTF-8**：与审计、台账导出一致，保证 Excel 中文不乱码。
3. **导出写审计**：任务标题与责任人邮箱属内部信息，谁导出、按什么条件导出需要可追溯。
4. **上限 5000**：与审计导出一致；整改任务量远小于该值，先不做分片导出。
