# CR-20261202-060 · 报告导出指标与审查留存清理

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-060 |
| 项目版本 | v0.34.0 → v0.35.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 运维） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-059（导出审计）、CR-20261202-058（任务清理）、CR-20261202-050（审计留存） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-059 让报告导出可审计，但审计流水只解决「查得到」，看板仍无法回答「最近导出了多少次、客户更常用哪套模板」；同时审查记录只增不减，SaaS 场景下需要与审计、任务行一致的按保留期清理入口。计划书 §6.3 把「审查结论与报告」定为长期归档、私有化由客户自定，因此默认关闭清理，只在显式配置后执行。

## 2. 变更内容

**2.1 报告导出指标**

- [src/idca/domains/reviews/service.py](../../../src/idca/domains/reviews/service.py) 的 `stats`：从审计流水读取近 24 小时 `report_exported`，返回 `report_exports_24h` 与 `report_exports_by_template`（standard/executive/audit 三键，未知模板不计入分模板但仍计入总数）。
- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：`ReviewStatsRead` 补两个字段，旧客户端忽略即可。
- [apps/web/src/app/page.tsx](../../../apps/web/src/app/page.tsx)：工作台指标条新增「近 24 小时导出」；[types.ts](../../../apps/web/src/lib/types.ts) 同步类型。

**2.2 审查留存清理**

- 新增 [src/idca/domains/reviews/retention.py](../../../src/idca/domains/reviews/retention.py)：`purge_reviews` 只删 `completed/failed` 且 `created_at` 早于截止时间的审查，并显式按序删除其证据、风险项、任务行（兼容未开外键级联的 SQLite）；原始文档不删。
- 新增 [scripts/purge_reviews.py](../../../scripts/purge_reviews.py)：`--days`（默认取 `IDCA_REVIEW_RETENTION_DAYS`）、`--dry-run`，不自动调度。
- [src/idca/platform/config.py](../../../src/idca/platform/config.py) 新增 `review_retention_days`，默认 `0`（长期保留），避免升级后误删。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/service.py`、新增 `retention.py`、`platform/config.py`、`api/schemas.py`、工作台、前端 types |
| 接口 API | 是（向后兼容） | `GET /reviews/stats` 增加两个字段，原有字段不变 |
| 数据模型/迁移 | 否 | 复用现有表，无迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_REVIEW_RETENTION_DAYS`（默认 0） |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 清理需部署侧 cron 调用脚本 |
| 权限/安全 | 否 | 指标沿用 `review:read`；清理为 CLI 运维动作，不开放接口 |

## 4. 兼容性与迁移

- `stats` 只增字段，前端与脚本不升级也能工作；导出指标依赖 CR-059 的审计事件，历史导出（CR-059 之前）没有流水，指标从升级后开始累计。
- 清理默认关闭；显式设置保留天数并运行脚本后才删除。删审查会同时删其风险项、证据与任务行，审计流水与原始文档保留。
- 进行中（running/queued/pending）审查永不被清理。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **175 passed, 4 skipped**（基线 171 + 本次新增 4） |
| 迁移 | 无迁移，`alembic check` 不涉及 |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 接口 | 导出报告后 `stats` 返回 `report_exports_24h >= 1` 且对应模板计数正确 |

新增用例：

- [tests/test_review_retention.py](../../../tests/test_review_retention.py)：过期终态审查连同风险项/证据/任务行删除，近期与进行中保留；dry-run 不删；保留天数为 0 关闭。
- [tests/test_report_settings.py](../../../tests/test_report_settings.py)：导出后 `stats` 的导出次数与模板分布。

## 6. 回滚方案

1. `git revert <本 CR 提交>`：移除指标字段、清理模块与脚本、`review_retention_days` 配置；
2. 已删除的审查无法恢复（脚本直接删除、无归档），回滚前应先停用 cron；未运行脚本则无数据影响。

## 7. 关键决策

**D-1 导出指标从审计流水派生，不新增计数表**

`report_exported` 已含租户、模板与时间，近 24 小时行数有限，直接聚合避免双写与口径漂移；代价是查询依赖审计留存，若将来清理审计流水，指标历史同步消失。

**D-2 审查留存默认关闭**

计划书把审查结论定为长期归档，清理属于客户主动策略；默认 0 可避免升级即删除历史，脚本与配置都显式才生效。

**D-3 显式按序删除子表**

SQLite 默认不启用外键级联，ORM 的 bulk delete 不会触发 `cascade`；按证据 → 风险项 → 任务 → 审查的顺序显式删除，SQLite 与 PostgreSQL 行为一致。

**D-4 不删原始文档**

同一文档可能被多次审查引用，文档留存应由单独策略决定；本次只清理审查侧数据。

## 8. 已知限制

- 导出指标只有近 24 小时总量与模板分布，无历史趋势、无按操作者/租户细分、无告警阈值；依赖审计流水存在。
- 清理脚本不自动调度、直接删除无归档；只清理审查侧数据，文档仍需单独策略；不支持按租户分别设置保留期。
- 删除后审查编号在审计流水中仍可见，但详情链接会 404。

## 9. 下一步

1. 分类分级（C3）起步：数据源与字段元数据、敏感识别、分级矩阵。
2. 语义通道真实模型评测（STATE §8 第 1 项）。
3. 导出趋势与告警；审查归档导出（删除前先导出归档包）。
