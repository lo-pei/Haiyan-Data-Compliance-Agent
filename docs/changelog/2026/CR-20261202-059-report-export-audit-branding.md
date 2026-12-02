# CR-20261202-059 · 报告导出审计与分模板抬头

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-059 |
| 项目版本 | v0.33.0 → v0.34.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（报告 / 后端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-057（租户报告配置）、CR-20261202-058（上一改动） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-057 把报告抬头下沉到租户后，遗留两个口径问题：

1. **导出不留痕**：报告导出是客户实际取走结论的动作，但审计只覆盖上传/审查/复核/设置，无法回答「谁在什么时候导出了哪份报告、用的哪套模板」。
2. **抬头只能全局配置**：监管举证报告与管理层摘要对标题、保密声明的要求不同（前者常需写明报送口径），租户只能三套模板共用一份标题，导出前得手工改标题。

本次为报告导出补审计事件，并允许按模板覆盖标题与保密声明，未覆盖项仍回落租户通用配置与全局默认。

## 2. 变更内容

**2.1 数据模型与迁移**

- [src/idca/platform/models.py](../../../src/idca/platform/models.py)：`TenantSettings` 新增 `report_template_branding`（JSON，默认 `{}`），形如 `{"audit": {"title": "...", "confidential": "..."}}`；空值表示沿用通用配置。
- 新增 [alembic/versions/0016_report_template_branding.py](../../../alembic/versions/0016_report_template_branding.py)，服务端默认 `{}`，历史行无需回填。

**2.2 服务与接口**

- [src/idca/domains/settings/service.py](../../../src/idca/domains/settings/service.py)：
  - `update_report` 新增 `template_branding` 参数，校验模板名必须属于 `TEMPLATES`，逐项 trim 后只保留非空覆盖（全空不落库）；
  - `branding(tenant_id, template="")`：指定模板时先套用该模板的标题/保密声明覆盖，再回落到租户通用值、全局配置与内置默认；机构名称三套模板共用。
- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：新增 `TemplateBranding`（`title` / `confidential`，各限 120 字）；`ReportSettingsUpdate.template_branding` 用 `Literal` 限定三套模板键，非法键 422；`ReportSettingsRead` 返回**原始覆盖值**（未回落）。
- [src/idca/api/routers/settings.py](../../../src/idca/api/routers/settings.py)：读写带分模板配置；`settings_updated` 审计补 `template_overrides`（只记模板名，不记覆盖文本）。

**2.3 导出审计**

- [src/idca/api/routers/reviews.py](../../../src/idca/api/routers/reviews.py) 的 `download_report`：按最终模板取抬头；导出成功后写 `report_exported`（`review_id`、`format`、`template`、操作者、IP/UA/trace_id）。
- 审计事件清单与模型注释同步补 `report_exported`。

**2.4 前端**

- [apps/web/src/app/settings/page.tsx](../../../apps/web/src/app/settings/page.tsx)：新增「分模板抬头（可选）」区域，三套模板各两个输入（标题、保密声明），占位符展示通用生效值；保存与「恢复全局默认」同时作用于分模板配置。
- [apps/web/src/lib/types.ts](../../../apps/web/src/lib/types.ts)、[apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts)：补 `TemplateBranding` 与更新载荷类型。
- [apps/web/src/app/audit/page.tsx](../../../apps/web/src/app/audit/page.tsx)：事件筛选与配色补「报告导出」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`domains/settings/service.py`、`api/schemas.py`、`api/routers/settings.py`、`api/routers/reviews.py`、设置页、审计页、前端 types/api |
| 接口 API | 是（向后兼容） | `GET/PUT /settings/report` 增加可选 `template_branding`；`GET /reviews/{id}/report` 响应不变，新增审计副作用 |
| 数据模型/迁移 | 是 | 迁移 0016 给 `tenant_settings` 加 JSON 列 |
| 配置/环境变量 | 否 | 无新增；分模板配置存库 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移带上 0016 |
| 权限/安全 | 否 | 沿用 `settings:read/write` 与 `review:read`；审计只记标识，不记报告正文 |

## 4. 兼容性与迁移

- 新列有服务端默认 `{}`，历史租户读取即空覆盖，导出行为与 CR-057 完全一致。
- `PUT /settings/report` 是整表保存：不传 `template_branding` 等同于清空分模板覆盖（此前无该字段，故不影响既有调用方数据）。
- `GET /settings/report` 的四个原有字段语义不变（仍为生效值）；新增字段是原始覆盖值，未配置时为空对象。
- 报告导出响应头与内容不变，只多一条 `report_exported` 审计；审计写入失败只记日志，不影响下载。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **171 passed, 4 skipped**（基线 168 + 本次新增 3） |
| 迁移 | 0016 升级、降级到 0015 再升级通过，`alembic check` 无漂移 |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 浏览器验收 | 设置页出现「分模板抬头」三组输入并保存成功；1440/390 两档无横向溢出、无控制台错误；审计页事件筛选含「报告导出」 |
| 接口实测 | 导出 audit 模板得到标题「个人信息保护合规审查报告（监管举证）」；`audit-logs?event=report_exported` 命中该次导出（format/template/review_id 正确，操作者为 admin） |

新增/调整用例（[tests/test_report_settings.py](../../../tests/test_report_settings.py)）：

1. 分模板覆盖只作用于指定模板，其他模板回落通用配置；清空后回到通用值；
2. 非法模板键 422；
3. 报告导出写 `report_exported` 审计（格式、模板、审查 ID、操作者）。

## 6. 回滚方案

1. `alembic downgrade 0015_review_job_lease` 删除 `report_template_branding`（分模板覆盖丢失）；
2. `git revert <本 CR 提交>`：移除分模板 UI/字段与 `report_exported` 审计；
3. 回滚后导出回到「三套模板共用租户抬头」，审计不再记录导出；已写入的 `report_exported` 历史流水保留。

## 7. 关键决策

**D-1 只覆盖标题与保密声明，机构名称共用**

同一租户的导出主体不会因模板而变，机构名共用可少一层配置；真正有差异的是报告标题与对外保密口径。

**D-2 用 JSON 列而不是六个固定列**

模板集合当前固定为三套，但未来可能增加模板或每模板字段；JSON + 服务层校验键能在不加迁移的情况下演进，读取时也有 `isinstance` 保护。

**D-3 GET 返回原始覆盖值，不返回逐模板生效值**

页面用占位符展示通用配置，输入框只承载覆盖值，语义单一；若返回三套生效值，页面无法区分「继承」与「显式填写同值」，保存时容易把继承固化成覆盖。

**D-4 沿用整表保存，未传即清空**

与现有设置页「一次提交全部字段」一致；分模板覆盖没有独立的新增/删除接口，减少并发覆盖问题。代价是外部调用方必须回传完整配置，已在兼容性一节写明。

**D-5 导出审计只记标识**

报告可能含客户敏感内容，审计只记录审查 ID、格式、模板与操作者，不记录文件名与正文摘要，避免审计成为二次泄露面。

## 8. 已知限制

- 分模板只能覆盖标题与保密声明，机构名称仍共用；仍无版本历史、预览与「恢复上一版」。
- `GET /settings/report` 不返回逐模板生效值，页面只能通过占位符推断继承结果。
- `PUT /settings/report` 为整表替换，未传 `template_branding` 会清空分模板覆盖；没有独立的局部更新接口。
- 审计只覆盖报告导出（`report_exported`），审计日志自身的 CSV 导出仍不留痕；也没有导出次数、模板分布等统计指标。
- 分模板配置不做长度之外的格式校验，客户可写入任意文案；空字符串与未配置在语义上等价。

## 9. 下一步

1. 语义通道真实模型评测（STATE §8 第 1 项，唯一未过门槛项）。
2. 报告导出次数/模板分布指标与历史趋势；审计 CSV 导出留痕。
3. 审查与风险项留存策略；分类分级（C3）起步。
