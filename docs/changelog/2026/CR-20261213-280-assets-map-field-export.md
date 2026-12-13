# CR-20261213-280 · 数据地图支持字段级导出

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-280 |
| 项目版本 | v0.239.0 → v0.240.0 |
| 变更类型 | feat（数据地图：字段明细导出） |
| 日期 | 2026-12-13 |
| 责任人 | A（数据资产） |
| 关联里程碑 | M1 内测 · 数据地图可用性 |
| 关联 CR | CR-190 ~ 194（字段热力与台账）；CR-249 / CR-268（台账分页与跳转）；CR-277（地图字段名筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

数据地图（`/assets`）此前只能按资产导出 CSV / Excel，STATE §7 明确记录「地图可导出 CSV / Excel，但只到资产粒度」。使用方需要把地图里的字段清单（数据源、资产、字段、类型、级别、依据等）直接交给下游做核对，而不是先跳到台账再导出，因此本条在导出接口上增加字段粒度。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/assets/service.py`：`AssetService.export_fields` 新增 `keyword` 参数，按 `DataField.name` 不区分大小写匹配。
- `src/idca/api/routers/assets.py`：
  - `GET /assets/map/export` 新增 `granularity`（`asset` 默认 / `field`）与 `keyword`（≤100 字符）；
  - `field` 粒度复用 `export_fields` + `_export_values`，一行一字段、列为台账 16 列（数据源、资产、字段、类型、备注、样例、级别、类别、规则、分级矩阵、矩阵版本、置信度、来源、状态、复核人、复核时间），上限 `EXPORT_LIMIT`（1 万条）；
  - Excel 工作表名为「数据地图字段明细」，冻结表头并自动筛选；CSV 带 BOM；
  - 审计 `data_map_exported` 增 `granularity`、`fields` 与 `keyword`，资产汇总仍保留 `sources` / `assets`；
  - 文件名为「数据地图字段明细.csv / .xlsx」。
- `tests/test_assets.py`：`test_export_data_map` 增加字段粒度 CSV / Excel 与关键字筛选断言，并校验审计字段。

**2.2 前端**

- `apps/web/src/lib/api.ts`：`exportAssetMap` 增加 `options.granularity` 与 `options.keyword`，按粒度设置下载文件名。
- `apps/web/src/app/assets/page.tsx`：
  - 数据地图工具栏新增「导出粒度」下拉（资产汇总 / 字段明细），默认资产汇总；
  - 字段明细导出自动带上当前「按字段名筛选热力」输入值，并在提示文案注明 1 万条上限；
  - 导出成功提示区分「数据地图已导出」与「字段明细已导出」。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/assets/service.py`、`api/routers/assets.py`、前端 `/assets` |
| 接口 API | 是 | `GET /assets/map/export` 增加可选 `granularity` / `keyword`，默认行为不变 |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 后端随版本部署即可 |
| 权限/安全 | 否 | 仍为 `asset:read`；字段样例沿用台账掩码结果 |
| 审计 | 是 | `data_map_exported` 增粒度、字段数与关键字 |

## 4. 兼容性与迁移

- 不传 `granularity` 时仍为资产汇总，列、文件名与审计 `sources` / `assets` 保持原样；
- `keyword` 只作用于字段粒度，资产汇总忽略；
- 字段明细复用台账导出列与掩码样例，不额外暴露原值；
- 回滚：revert 本 CR 提交并重新部署，地图恢复为仅资产汇总导出；无数据变更。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_assets.py -q`：19 passed；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：780 passed, 6 skipped（606.71s）；
- `.venv\Scripts\python.exe -m ruff check src/idca/api/routers/assets.py src/idca/domains/assets/service.py tests/test_assets.py`：All checks passed；
- `npm run typecheck`：通过；`npm run build`：通过（`/assets` 9.92 kB / First Load 122 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 默认导出（不带 granularity） | 仍按资产一行，表头与旧版一致 |
| `granularity=field` CSV | 表头为台账 16 列，一行一字段 |
| `granularity=field&keyword=phone` | CSV 与 Excel 均只导出字段名含 phone 的行 |
| `granularity=field` Excel | 工作表「数据地图字段明细」，表头冻结、可筛选 |
| 审计 | 最新 `data_map_exported` 含 `granularity=field`、`keyword=phone` 与 `fields` 计数 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；前端以下载 URL 构造与类型检查、生产构建验证；
- 字段明细上限 1 万条，超出静默截断（与台账导出一致），页面仅在字段粒度提示上限。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无需回滚数据库（无迁移）；
3. 旧版前端不传 `granularity`，即使后端先回滚代码也不影响资产汇总导出。

## 7. 遗留与下一步

- 字段明细为租户全量或按字段名筛选，暂不支持按数据源 / 资产 / 级别从地图侧过滤后再导出；
- 导出上限 1 万条且静默截断，未返回截断标记；
- 下一步按交接顺序：审查详情「重跑后历史不可恢复」的重映射。

## 8. 决策记录

1. **复用台账字段列而非新建地图字段列**：字段明细与台账保持一致，便于两处导出对账；
2. **在既有 `/assets/map/export` 上扩展粒度而不是新接口**：导出入口与审计事件保持单一，默认值保证兼容；
3. **字段明细尊重地图字段名筛选**：与 CR-277 的筛选语义一致，避免「看到的是筛选结果、导出却是全量」。
