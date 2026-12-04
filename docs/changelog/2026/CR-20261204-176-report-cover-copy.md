# CR-20261204-176 · 封面文案按租户配置

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-176 |
| 项目版本 | v0.135.0 → v0.136.0 |
| 变更类型 | feat（报告封面附加文案「报送对象 + 附加说明」按租户配置，审查三模板与 DPIA 的 DOCX / PDF 封面统一生效；迁移 0056） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 报告能力 |
| 关联 CR | CR-20261204-139（报告占位符与可配置项清单 D4）、CR-20261204-163（清单与字段同构）、CR-20261204-174（审批组成员管理，本条为 STATE §8 第 6 条剩余项之一） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

报告的抬头三项（机构名称、标题、保密声明）与默认模板已可按租户配置（CR-139 起的历次 CR），但**封面文案是写死的**：DOCX / PDF 封面只有机构名、标题、副标题、受审文档名、审查编号、规则集版本、日期与保密声明。

试点交付场景里，客户普遍要求在封面上写两类信息：

- **报送对象**：如「报送：董事会审计委员会」「呈报：集团合规部」——出现在封面日期之上，是公文习惯；
- **附加说明**：如文件编号、适用范围声明、多行备注——出现在封面底部、保密声明之前。

这类信息与具体审查内容无关、只与租户的报送口径有关，正适合做成租户级配置。STATE §8 第 6 条「报告补充」的剩余项即为「封面文案按租户配置」（另一项 Word 模板切换仍未做）。

本 CR 新增租户级 `report_cover` 配置（`{"recipient", "note"}`），经 `SettingsService.branding()` 注入 `ReportBranding`，在审查报告三套模板与 DPIA 报告的 DOCX / PDF 封面统一渲染；两项都为空即未配置，封面与既有版式完全一致。

## 2. 变更内容

### 2.1 数据（迁移 0056）

- `platform/models.py`：`TenantSettings` 新增 `report_cover: Mapped[dict | None]`（JSON，nullable）——`NULL` 表示未配置；非 `NULL` 为 `{"recipient": str, "note": str}`；
- `alembic/versions/0056_report_cover.py`：`upgrade` 给 `tenant_settings` 加可空 JSON 列 `report_cover`，`downgrade` 删除；`down_revision = "0055_approval_groups"`。

### 2.2 设置服务（`domains/settings/service.py`）

- 新增常量 `MAX_COVER_RECIPIENT = 80`、`MAX_COVER_NOTE = 300`；
- 新增 `normalize_report_cover(cover)`：
  - `None` → `None`；
  - 非字典 → `ValueError("封面文案需为对象")`；
  - `recipient` 去首尾空白；`note` 逐行 `strip` 并丢弃空行后以 `\n` 重新连接（多行保留）；
  - 超长分别抛中文 `ValueError`（「报送对象最多 80 个字符」/「附加说明最多 300 个字符」）；
  - 两项都为空 → `None`（视为未配置）；
- `branding()` 在返回 `ReportBranding` 前读取 `row.report_cover` 并归一，`ValueError`（库中脏数据）记 `logger.warning` 后按未配置处理，**不阻断导出**；注入 `recipient` / `note` 两个新字段；
- 新增 `report_cover(tenant_id)`：返回 `(归一后的覆盖值 | None, 生效值)`，脏数据同样告警回落；
- 新增 `update_report_cover(tenant_id, actor_email, *, cover)`：归一后写入 `row.report_cover`、记 `updated_by` 并提交；`None` 即清除。

### 2.3 接口（schemas + router）

- `api/schemas.py` 新增 `ReportCoverItem`（`recipient` / `note`，均默认空串）、`ReportCoverRead`（`cover`、`effective_cover`、`max_recipient`、`max_note`、`updated_by`、`updated_at`）、`ReportCoverUpdate`（`cover: ReportCoverItem | None`）；
- `api/routers/settings.py` 新增：
  - `GET /api/v1/settings/report-cover`（`settings:read`）：返回覆盖值、生效值与两个长度上限；
  - `PUT /api/v1/settings/report-cover`（`settings:write`）：`{"cover": null}` 或两项都为空即清除，校验失败中文 `ValueError` 转 422（`InvalidPayloadError`）；
  - 写审计 `settings_updated`，`detail = {"section": "report_cover", "overridden", "has_recipient", "note_lines", "note_chars"}`——**只记结构化摘要，不记自由文本**。

### 2.4 封面渲染（审查报告 + DPIA）

- `domains/reviews/report.py`：`ReportBranding` 新增 `recipient: str = ""`、`note: str = ""`；
  - `add_docx_cover`：`meta_lines` 之后、日期之前输出报送对象（11pt）；有附加说明时日期后留 12 磅（否则维持原 60 磅空白），附加说明（10pt，多行按行输出）在保密声明之前；
  - `_pdf_new` 把 `brand.recipient / brand.note` 透传给 `add_pdf_cover`；
- `platform/pdf.py`：`add_pdf_cover` 增加 `recipient` / `note` 参数，版式与 DOCX 对齐（报送对象在日期上方，附加说明在日期之后、保密声明之前；未配置时保持原间距）；
- `domains/compliance/dpia.py`：`report_pdf` 透传两个字段；DPIA 的 `report_docx` 经共享 `add_docx_cover` 自动生效；
- 生效范围：审查报告三套模板（标准 / 管理层摘要 / 监管举证）与 DPIA 报告的 DOCX / PDF；Markdown 无封面，不受影响。

### 2.5 前端（`apps/web`）

- `lib/types.ts`：新增 `ReportCover` 与 `ReportCoverSettings`；
- `lib/api.ts`：新增 `getReportCover()` 与 `updateReportCover({cover})`；
- `app/settings/page.tsx`：新增「封面附加文案」区块——报送对象输入框、附加说明多行文本域、生效摘要、保存 / 清空按钮、错误与成功提示、最近操作人；未配置时角标显示「未配置」，已配置显示「租户配置」；设置页加载时并行拉取该配置。

### 2.6 测试

新增 `tests/test_report_cover.py` 4 用例：

- `test_normalize_report_cover_rules`：`None` / 两字段为空 → `None`、trim 与多行整理、超长与非对象 `ValueError`；
- `test_report_cover_settings_roundtrip`：GET 默认值、PUT 保存与归一、只读角色可读不可写（403）、超长 422（中文报错）、空串与 `{"cover": null}` 均清除；
- `test_report_cover_flows_into_branding`：service 保存后 `branding()` 带出两字段、分模板 `executive` 不影响封面文案、库中脏数据回落空串；
- `test_review_docx_cover_uses_tenant_copy`：保存文案后走「上传 → 审查 → 复核 → DOCX 导出」全链路，封面段落含报送对象、编号与「仅限内部使用」。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET/PUT /api/v1/settings/report-cover`；审查报告与 DPIA 导出接口响应内容在配置后多出封面附加文案，其余接口不变 |
| 数据 | 迁移 0056：`tenant_settings` 加可空 JSON 列 `report_cover`；历史租户保持 `NULL`（未配置） |
| 配置 | 无新增环境变量；封面文案仅租户级，无全局变量与分模板覆盖 |
| 前端 | 设置页新增「封面附加文案」区块；导出页面无需改动 |
| 权限 | 沿用 `settings:read` / `settings:write` |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- 迁移只加可空列，历史租户未配置时封面与既有版式完全一致，导出物逐字节等价（除生成时间）；
- `GET/PUT /settings/report` 的整表替换语义不受影响——封面文案是独立端点，旧客户端不会因升级被清空；
- 库中该列若被手工写入非法值（非对象 / 超长），读取与导出均按未配置处理并记告警，不报错；
- 历史已导出文件不受后续配置修改影响，重新导出使用当时的配置。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_report_cover.py`：4 passed；连同设置与报告导出相关回归用例共 27 passed。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head`（0001–0056）成功；`alembic check`：无漂移（No new upgrade operations detected）。

### 5.4 全量回归

全量 `pytest -q`：600 passed + 6 skipped（200.78s，含本 CR 新增 4 用例；RLS / PG / MySQL 相关用例按环境跳过），无失败，较上一基线 596 + 6 正好增加 4 个通过用例。

## 6. 回滚方案

- 代码回滚：还原 `models.py`、`settings/service.py`、`api/schemas.py`、`api/routers/settings.py`、`reviews/report.py`、`platform/pdf.py`、`compliance/dpia.py` 与前端三处文件即可；`ReportBranding` 的新字段有默认值，旧调用方不受影响；
- 数据回滚：`alembic downgrade 0055_approval_groups` 删除该列即可——只是丢弃已配置的封面文案，不影响其它数据；已导出的文件不回改；
- 审计不可删：`settings_updated` 事件保留（`section=report_cover`），不含自由文本，无敏感披露面。

## 7. 遗留与下一步

- 封面无 Logo / 图片 / 富文本，附加说明只做逐行居中，不做自动换行之外的排版；
- 封面文案仅租户级，不支持分模板覆盖（与机构名称同一口径）；
- 长度上限（80 / 300 字符）为固定常量，不按租户配置；
- 设置页无双语文案与预览；导出前无法在线预览封面效果；
- Word 模板切换仍是报告侧最后剩余项（STATE §8 第 6 条）。

## 8. 决策记录

1. **单 JSON 列而非两列**：报送对象与附加说明成对使用、一起清除；JSON 列延续 `template_branding` / `approval_groups` 的「`NULL` = 未配置、非 `NULL` 整表替换」语义，迁移代价最小。
2. **独立端点而非并入 `PUT /settings/report`**：后者是整表替换——若把 `report_cover` 并进去，旧客户端「先 GET 再 PUT」时会带上未知字段或不带该字段，前者升级后 PUT 会清空已有覆盖，形成隐性破坏；独立端点让新旧客户端互不影响。
3. **两项都空 = 未配置（存 `NULL`）**：与「空字符串表示该层不覆盖」的既有约定一致，避免库里出现 `{"recipient": "", "note": ""}` 这种既非空又无内容的状态。
4. **版式位置**：报送对象放日期上方、附加说明放日期之后保密声明之前，对应公文「呈报对象在抬头、落款说明在页脚」的习惯；未配置时保持原间距，保证既有导出外观不变。
5. **审计不记自由文本**：与法规问答「只记原因字数」同一口径；审计 detail 只有 `overridden / has_recipient / note_lines / note_chars`，避免租户内部编号等进入审计流水。
6. **DPIA 同步生效**：封面文案是机构对外口径而非审查专属，DPIA 报告同属对外文档；共享 `add_docx_cover` / `add_pdf_cover` 后接入成本只有透传两个参数。
7. **脏数据按未配置处理**：导出是交付链路末端，不能因配置脏而 500；告警留给运维排查，行为上等价于未配置。