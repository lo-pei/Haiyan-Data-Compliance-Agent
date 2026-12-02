# CR-20261203-082 · 报告导出趋势与导出量告警

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-082 |
| 项目版本 | v0.49.6 → v0.50.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261202-060（导出指标与审查留存，留下「导出指标只有近 24 小时、无趋势与告警」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-060 的 `GET /reviews/stats` 只给「近 24 小时导出次数」与「按模板分布」两个数字，无法回答两个运维问题：

1. **是否在变多**：单点数字看不出导出量在爬升还是回落，批量外发的早期信号会被日常波动掩掉；
2. **是否异常**：没有任何阈值判定，页面不会提示，值班同学只能靠人肉盯数字。

报告导出是数据出域的唯一入口，本条按 STATE §8「导出趋势与告警」补齐这两点，并保持全部数据取自既有 `report_exported` 审计流水，不新增表。

## 2. 变更内容

**2.1 接口：`GET /api/v1/reviews/stats` 增两个字段**

[service.py](../../../src/idca/domains/reviews/service.py) `ReviewService.stats`：

- `report_exports_trend`：近 7 个自然日的导出次数，升序，最后一条为今天，不存在的日期补 0；
  - 分桶按**服务器本地时区**的自然日（`now.astimezone()`），与页面 `toLocaleString` 展示的本地时间一致；跨零点调用时最后一条不会「少一天」；
  - 只查 `created_at` 时间戳，在应用层用 `Counter` 计数，避免 SQLite / PostgreSQL 的 `date()` 时区语义差异；
- `report_export_alert`：`{threshold, count, triggered}`，`count` 为近 24 小时导出次数，`threshold > 0` 且 `count >= threshold` 时 `triggered=true`；阈值取配置 `report_export_alert_threshold`，默认 `0`（关闭，行为与改前一致）。

[schemas.py](../../../src/idca/api/schemas.py) 新增 `ReportExportTrendPoint`、`ReportExportAlert` 两个模型，`ReviewStatsRead` 增加对应字段（带默认值，向后兼容）。

**2.2 配置：`IDCA_REPORT_EXPORT_ALERT_THRESHOLD`**

[config.py](../../../src/idca/platform/config.py) 新增 `report_export_alert_threshold: int = 0`，注释说明 0 表示关闭。

**2.3 前端：工作台指标行加趋势条与告警条**

[page.tsx](../../../apps/web/src/app/page.tsx)：

- 指标行末尾追加「近 7 天导出 + 7 根竖条 + 合计次数」：柱高按窗口内最大值归一（最高 16px），零值保留 1px 基线；每根柱 `title` 为「日期 · N 次」；
- 告警触发时在指标行下方显示红色左边框提示「近 24 小时导出 N 次，已达告警阈值 M 次，请确认是否存在批量外发。」；
- 读取 `stats.report_export_alert?.triggered`、`?.count`、`?.threshold` 走可选链 + `?? 0`：前端先于后端发版（拿到不含新字段的旧响应）时不崩溃。

[types.ts](../../../apps/web/src/lib/types.ts) 补 `ReportExportTrendPoint`、`ReportExportAlert` 与 `ReviewStats` 两个新字段。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/service.py`、`api/schemas.py`、`platform/config.py`、`apps/web` 工作台与类型 |
| 接口 API | 是 | `GET /reviews/stats` 响应增 `report_exports_trend`、`report_export_alert`（只增不改，旧调用方不受影响） |
| 数据模型/迁移 | 否 | 全部取自既有 `audit_logs`，无新表、无迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_REPORT_EXPORT_ALERT_THRESHOLD`（默认 0，不配置即不告警） |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 无新增依赖与端口 |
| 权限/安全 | 是 | 只按 `review:read` 租户内聚合审计流水，不跨租户；告警为展示型提示，不写审计、不外发 |

## 4. 兼容性与迁移

- 无数据库变更，`alembic check` 无漂移；
- 响应为新增字段，老前端不受影响；新前端对缺失字段做了可选链兜底，可先发前端；
- 默认阈值 0，未配置时 `triggered` 恒为 `false`，工作台外观与改前一致（多一段趋势条）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**223 passed + 6 skipped**（基线 222 + 1 项新增）；
- `ruff check src tests alembic scripts eval`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic check`：无漂移（本次无迁移）。

**5.2 新增用例（`tests/test_report_settings.py`）**

- `test_stats_reports_export_metrics` 扩写：趋势固定 7 条、日期升序、最后一条为本地今天且至少计到本次导出；阈值默认 0 时 `triggered=false`；
- `test_export_alert_triggers_at_threshold`（新增）：把阈值 monkeypatch 为 1，导出一次后 `count>=1`、`triggered=true`。

**5.3 真实环境联调（临时实例，端口 8011 + 前端 3100，独立 SQLite）**

- `report_exports_trend`：`[{"2026-11-27",0} … {"2026-12-03",1}]`，最后一天为本地今天；
- `report_export_alert`：`{"threshold":1,"count":1,"triggered":true}`；
- 工作台截图（1440 / 390）：指标行出现「近 7 天导出」7 根竖条（今天 16px 深色、其余 1px 基线）与红色告警条；1440 / 1280 / 1024 / 768 / 390 五档 `scrollWidth` 均未超 `clientWidth`，控制台无非预期 error（仅登录前 `/auth/me` 401，属既有行为）。

## 6. 回滚方案

1. 配置层：把 `IDCA_REPORT_EXPORT_ALERT_THRESHOLD` 置 0，告警条立即不再出现（趋势条仍在）；
2. 代码层：`git revert <本 CR 提交>`，回滚后 `GET /reviews/stats` 恢复 12 个字段，前端同步去掉趋势条与告警条；
3. 无数据回滚动作——本次不写库、不改表，回滚不影响既有审查结论与审计流水。

## 7. 遗留与下一步

- 趋势只有 7 天窗口且不可配；如需 30 天视图，把 `EXPORT_TREND_DAYS` 提为配置并加前端切换；
- 告警只做页面提示，不写审计、不推 Webhook；如需与数据源同步告警对齐，可复用 `domains/assets/alerts.py` 的推送与确认/静默机制（新增 `report_export_alerts` 表或复用 `datasources` 式字段）；
- 阈值是租户无关的全局配置；按租户设阈值需要先扩 `tenant_settings`；
- 审查留存清理仍为直接删除、无归档（STATE §8 第 4 项剩余部分）。

## 8. 决策记录

- **在应用层按时间戳分桶，而非 SQL `date()` 聚合**：SQLite 的 `date()` 作用于字符串、PostgreSQL 的 `date(timestamptz)` 受会话时区影响，跨库结果不一致；导出审计行量级小（人工动作），全量读时间戳更稳。
- **按服务器本地自然日而非 UTC 分桶**：页面时间统一按浏览器本地展示，若用 UTC，中国时区 00:00–08:00 访问时最后一根柱会落在「昨天」，与「近 7 天含今天」的语义冲突；多时区用户场景留给后续按租户时区配置。
- **阈值默认 0 关闭**：告警属于必须由客户定义的业务规则，默认开启会在无基线时产生噪声；默认关闭同时保证升级零行为变化。
- **前端加可选链兜底**：联调时前端先于后端发版的场景直接触发了 `TypeError`（`stats.report_export_alert` 缺失），说明发布顺序不受控，故读取处一律 `?.` + `?? 0`。
