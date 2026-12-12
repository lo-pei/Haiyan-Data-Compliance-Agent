# CR-20261212-236 · 整改任务导出支持 Excel

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261212-236 |
| 项目版本 | v0.195.0 → v0.196.0 |
| 变更类型 | feat（整改闭环：任务导出补 Excel） |
| 日期 | 2026-12-12 |
| 责任人 | A（整改闭环） |
| 关联里程碑 | M1 内测 · 整改闭环交付 |
| 关联 CR | CR-231（整改任务导出 CSV）；CR-20261202-065 / CR-20261204-129（台账与数据地图的 Excel 导出写法） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改任务已可导出 CSV（CR-231），但真实交付里对方多要 Excel：CSV 交给不熟编码的同事打开容易出现乱码或前导零丢失，列宽也要手工拉。数据分级台账早已支持 CSV / Excel 双格式，整改任务导出却只有 CSV。本条补一个 `format=xlsx`，列与排序完全沿用既有导出，不引入第二套口径。

## 2. 变更内容

- `src/idca/api/routers/remediation.py`：
  - 抽出 `_task_row()`：CSV 与 Excel 共用同一行构造，避免两种格式的列序/字段漂移；
  - 新增 `_to_xlsx()`：openpyxl 生成工作簿（工作表「整改任务」、首行加粗并冻结、列宽按内容估算且封顶 48），返回 `bytes`；`openpyxl` 延迟导入，与台账导出写法一致；
  - `GET /remediation/tasks/export` 新增 `format`（`csv` | `xlsx`，其它值 422，默认 `csv`）：按格式返回对应 media type 与文件名；
  - 审计 `remediation_tasks_exported` 的 `detail` 增加 `format`。
- `apps/web/src/lib/api.ts`：`exportRemediationTasks` 支持 `format`，下载文件名按格式取 `整改任务.xlsx` / `整改任务.csv`。
- `apps/web/src/app/remediation/page.tsx`：导出按钮拆为「导出 CSV」「导出 Excel」，`exporting` 改为记录正在导出的格式，避免两个按钮同时点击。
- `tests/test_remediation.py`：新增 `test_export_tasks_as_excel`。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | `GET /remediation/tasks/export` 新增可选 `format`（默认 csv，行为不变） |
| 前端 | 整改页导出按钮拆为两个 |
| 数据库 | 无迁移 |
| 配置与运维 | 无新增（openpyxl 已在依赖内，台账导出在用） |
| 权限/安全 | 不变（仍为 `workflow:read`），导出范围仍限本租户、上限 5000 条 |
| 审计 | `remediation_tasks_exported` 的 detail 多一个 `format` 键 |

## 4. 兼容性与迁移

- 不传 `format` 时与旧版完全一致（CSV + BOM + 原文件名）；
- 审计 detail 为 JSON，新增键对既有读取方是向后兼容的增量；
- Excel 与 CSV 列相同（12 列），时间列仍是「YYYY-MM-DD HH:MM:SS」文本，不转为 Excel 日期类型，避免时区歧义；
- 无数据库变更，`alembic check` 无漂移；回滚只需 revert 提交。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `tests/test_remediation.py`：**13 passed**（新增 1 条）；
- 全量 `uv run pytest -q`：**774 passed + 6 skipped**；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `npm run build`：通过（`/remediation` 8.02 kB / First Load 120 kB）；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_export_tasks_as_excel` | 200 与 xlsx media type、文件名含 `.xlsx`；openpyxl 可解析、工作表名「整改任务」、首列表头「任务编号」、含刚建任务；`status=closed` 时只剩表头；审计最新行 `format=xlsx`；`format=pdf` 返回 422 |
| `test_export_tasks_csv_with_filters`（回归） | CSV 仍带 BOM、筛选生效、审计计数不变 |

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新构建前端镜像；
2. 接口忽略 `format`，页面回到单个「导出 CSV」按钮；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- Excel 无样式模板、多 sheet 与自动筛选器，附件明细、事件轨迹仍不在导出范围；
- 导出上限仍为 5000 条且超出静默截断，页面不提示被截断；
- 导出内容不受列表分页影响（全量按筛选），但仍不写「导出人」到文件内；
- 日期列为文本，若对方需要按时间排序，需在 Excel 内转换或后续补 `datetime` 单元格。

## 8. 决策记录

1. **同一行构造复用**：两种格式各自拼字段迟早漂移，抽 `_task_row` 让列序由一处决定。
2. **`format` 用 alias 而不是直接叫 `format`**：函数参数名 `format` 会遮蔽内置函数，改用 `export_format` + `Query(alias="format")` 保持外部契约简洁。
3. **非法格式 422**：与失败原因筛选同一取舍，固定枚举的非法值应显式报错而非静默回落 CSV。
4. **时间保持文本**：Excel 日期单元格带序列号与时区假设，跨时区打开会偏 8 小时；文本与 CSV、页面展示完全一致。
