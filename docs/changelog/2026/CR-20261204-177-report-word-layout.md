# CR-20261204-177 · Word 报告版式按租户配置

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-177 |
| 项目版本 | v0.136.0 → v0.137.0 |
| 变更类型 | feat（Word 导出报告版式三选一按租户配置，审查三模板与 DPIA 的 DOCX 统一生效；迁移 0057） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 报告能力 |
| 关联 CR | CR-20261204-139（报告占位符与可配置项清单 D4）、CR-20261204-161（审查报告 Word 封面与页码）、CR-20261204-160（DPIA Word 封面与页脚）、CR-20261204-176（封面文案按租户配置；本条为 STATE §8 第 6 条最后剩余项「Word 模板切换」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审查报告与 DPIA 的 DOCX 导出此前一直沿用 python-docx 默认模板的内置样式：正文与标题字体、字号、行距、页面尺寸与页边距全部是 Word 缺省值，只有封面、页眉页脚为定制（CR-161 / CR-160）。试点交付中，两类客户对版面提出明确要求：

- **政企 / 公文场景**：仿宋正文、黑体标题、1.5 倍行距、A4 公文页边距（上 3.7 / 下 3.5 / 左 2.8 / 右 2.6 cm）；
- **商务交付场景**：现代无衬线（微软雅黑）、深蓝标题、1.25 倍行距、A4 常规页边距。

这类版式偏好与审查内容无关、只与租户的报送口径有关，适合做成租户级配置。STATE §8 第 6 条「报告补充」的最后剩余项即「Word 模板切换」（封面与页脚已在 CR-161 / CR-160 完成，封面文案已在 CR-176 完成）。

本 CR 内置三套版式（`classic` 经典 / `formal` 公文 / `business` 商务），新增租户级 `report_word_layout` 配置（迁移 0057），审查报告三套模板与 DPIA 的 DOCX 导出统一生效；默认经典版式对样式与页面零覆盖，历史导出外观完全不变。PDF 与 Markdown 不受影响。

## 2. 变更内容

### 2.1 数据（迁移 0057）

- `platform/models.py`：`TenantSettings` 新增 `report_word_layout: Mapped[str]`（`String(20)`，默认空串）——空串表示未配置（经典版式）；
- `alembic/versions/0057_report_word_layout.py`：`upgrade` 给 `tenant_settings` 加非空列 `report_word_layout`（`server_default=""`），`downgrade` 删除；`down_revision = "0056_report_cover"`。

### 2.2 版式定义与套用（`domains/reviews/report.py`）

- 新增 frozen dataclass `WordLayout`：`key` / `label` / `description` 加全部可选覆盖项——`body_font`、`body_size_pt`、`heading_font`、`heading_color`、`line_spacing`、`page_width_cm`、`page_height_cm`、`margin_top_cm`、`margin_bottom_cm`、`margin_left_cm`、`margin_right_cm`（`None` = 该项不覆盖）；
- `WORD_LAYOUTS` 内置三套：
  - `classic`（经典（默认））：全部为空，完全不动样式与页面设置；
  - `formal`（公文版）：仿宋 16pt 正文、黑体 `000000` 标题、1.5 倍行距、A4、公文页边距（3.7 / 3.5 / 2.8 / 2.6 cm）；
  - `business`（商务版）：微软雅黑 11pt 正文、`1F3864` 标题、1.25 倍行距、A4、常规页边距（2.54 / 2.54 / 3.17 / 3.17 cm）；
- `word_layout(key)`：未知 key 与空值回落 `classic`（告警在服务层）；
- `apply_docx_layout(document, layout)`：`classic` 直接返回；否则依次设置 Normal 的字体 / 字号 / 行距、`Title` 与 `Heading 1/2/3` 的字体与颜色，最后按 section 设置页面尺寸与四向页边距；
- **主题属性清理**：设置字体时同时清除 `w:asciiTheme / w:hAnsiTheme / w:eastAsiaTheme / w:cstheme`，设置颜色时清除 `w:themeColor / w:themeShade / w:themeTint`——不清理时 Word 优先按主题字体 / 主题色渲染，显式设置不生效；
- `build_docx(review, *, template, branding, layout="classic")`：`_docx_document` / `_docx_standard` / `_docx_executive` / `_docx_audit` 全链路透传 `WordLayout`，在 `Document()` 创建后统一套用。

### 2.3 DPIA 共用

- `domains/compliance/dpia.py`：`report_docx(item, *, branding=None, layout="classic")`，创建文档后 `apply_docx_layout(document, word_layout(layout))`；与审查报告共用同一版式注册表与套用助手。

### 2.4 设置服务（`domains/settings/service.py`）

- 新增 `report_word_layout(tenant_id)`：返回 `(存储值 | None, 生效值)`；空串 → `(None, "classic")`；不在 `WORD_LAYOUTS` 的脏数据记 `logger.warning` 后回落 `(None, "classic")`，**不阻断读取与导出**；
- 新增 `update_report_word_layout(tenant_id, actor_email, *, layout)`：去首尾空白；非空且不在注册表 → 中文 `ValueError`（「Word 版式需为 classic / formal / business 之一」）；空串 / `None` 即清除；写 `updated_by` 并提交。

### 2.5 接口（schemas + router）

- `api/schemas.py` 新增 `ReportWordLayoutOption`（`key` / `label` / `description`）、`ReportWordLayoutRead`（`layout`、`effective_layout`、`options`、`updated_by`、`updated_at`）、`ReportWordLayoutUpdate`（`layout: str | None`）；
- `api/routers/settings.py` 新增：
  - `GET /api/v1/settings/report-word-layout`（`settings:read`）：返回覆盖值、生效值与三套选项；
  - `PUT /api/v1/settings/report-word-layout`（`settings:write`）：`{"layout": null}` / 空串即清除，非法枚举中文 422（`InvalidPayloadError`）；
  - 写审计 `settings_updated`，`detail = {"section": "report_word_layout", "overridden", "layout": 生效值}`——只记枚举 key，不记其它内容。

### 2.6 导出集成

- `api/routers/reviews.py`：`download_report` 的 docx 分支读取租户版式并传给 `build_docx`；审计 detail 在配置了版式时追加 `word_layout`；
- `api/routers/dpia.py`：docx 分支同样读取租户版式并传给 `report_docx`；
- PDF 与 Markdown 不经过 DOCX 样式体系，不受本配置影响。

### 2.7 前端（`apps/web`）

- `lib/types.ts`：新增 `ReportWordLayoutOption` 与 `ReportWordLayoutSettings`；
- `lib/api.ts`：新增 `getReportWordLayout()` 与 `updateReportWordLayout({layout})`，均走 `/api/v1/settings/report-word-layout`；
- `app/settings/page.tsx`：新增「Word 报告版式」区块——三选一 `radiogroup`（经典 / 公文 / 商务，带说明文案）、生效标签、「未配置 / 租户配置」角标、保存按钮与成功提示（「已保存，之后导出的 Word 报告按新版式生成；PDF 与 Markdown 不受影响」）、最近操作人；设置页加载时并行拉取该配置。

### 2.8 测试

新增 `tests/test_report_word_layout.py` 6 用例：

- `test_word_layout_registry`：三套注册表键序为 classic / formal / business，未知 key 与 `None` 回落 classic；
- `test_classic_layout_keeps_defaults`：经典版式不改页面尺寸与 Normal 字体（零覆盖）；
- `test_word_layout_settings_roundtrip`：GET 默认值与选项、PUT formal、只读角色可读不可写（403）、非法枚举 422（中文报错含枚举列表）、`null` 与空串均清除；
- `test_word_layout_service_fallback`：service 保存 business 并读回、脏值 `"junk"` 告警回落 `(None, "classic")`；
- `test_review_docx_uses_tenant_word_layout`：formal 全链路（上传 → 审查 → DOCX 导出）——Normal 16pt、eastAsia 仿宋、主题字体属性已清、Heading 1 黑体 / `000000`、1.5 倍行距、A4 页面与页边距（twips 取整容差断言）；
- `test_dpia_docx_uses_tenant_word_layout`：business——11pt、微软雅黑、1.25 倍行距、Title `1F3864`、A4 与页边距。

### 2.9 顺带修复：法规更新单会签行排序不稳定

全量回归暴露 `test_approval_groups.py::test_law_update_with_approver_group` 偶发失败：正向会签行 `created_at` 依赖 `func.now()`（SQLite 秒级精度），同一秒创建的多行时间相同，排序兜底用随机 UUID（`id`），返回顺序不稳定。回滚会签路径（CR-173）已用「基准时间 + 递增微秒」修复，正向路径漏做。

修复（`domains/law/updates.py`）：建单时为每个会签行显式写入 `base + timedelta(microseconds=index)` 的 `created_at`，保证会签行按配置顺序稳定返回。这是全量回归通过的前置修复，随本 CR 一并交付（先例：CR-171 顺带修复告警邮件收件人缺陷）。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET/PUT /api/v1/settings/report-word-layout`；配置版式后 DOCX 导出内容版式变化（PDF / Markdown 不变）；顺带修复：法规更新单会签行按配置顺序稳定返回 |
| 数据 | 迁移 0057：`tenant_settings` 加非空列 `report_word_layout`（默认空串）；历史租户空串 = 经典版式 |
| 配置 | 无新增环境变量；版式仅租户级，无全局变量与分模板覆盖 |
| 前端 | 设置页新增「Word 报告版式」区块；导出页面无需改动 |
| 权限 | 沿用 `settings:read` / `settings:write` |
| 依赖 | 无新增第三方依赖（python-docx 已在用） |

## 4. 兼容性与迁移

- 迁移只加带默认值的非空列，历史租户默认空串 → 经典版式；`classic` 零覆盖，导出物与历史外观一致（除生成时间）；
- `PUT /settings/report` 的整表替换语义不受影响——版式是独立端点，旧客户端不会因升级被清空；
- 库中该列若被手工写入非法值，读取与导出均按未配置处理并记告警，不报错；
- 历史已导出文件不受后续配置修改影响，重新导出使用当时的配置；
- 版式覆盖的是 Normal / Title / Heading 1–3 与页面设置：文档内显式设置过字号的行（封面元数据等）字号不随 Normal 变化，但字体族继承 Normal → 封面字体与颜色随版式变化属预期行为。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_report_word_layout.py`：6 passed；连同设置与报告导出相关回归用例共 36 passed。

全量回归首跑曾暴露 `tests/test_approval_groups.py::test_law_update_with_approver_group` 偶发失败（会签行同秒排序不稳定，见 §2.9）；修复后与版式用例合跑 12 passed。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head`（0001–0057）成功；`alembic check`：无漂移（No new upgrade operations detected）。

### 5.4 全量回归

全量 `pytest -q`：606 passed + 6 skipped（含本 CR 新增 6 用例；RLS / PG / MySQL 相关用例按环境跳过），无失败，较上一基线 600 + 6 正好增加 6 个通过用例。

## 6. 回滚方案

- 代码回滚：还原 `models.py`、`reviews/report.py`、`compliance/dpia.py`、`settings/service.py`、`api/schemas.py`、`api/routers/settings.py`、`api/routers/reviews.py`、`api/routers/dpia.py`、`law/updates.py` 与前端三处文件即可；`build_docx` / `report_docx` 的 `layout` 参数有默认值，旧调用方不受影响；会签行排序修复回滚后只是恢复「同秒创建时顺序可能不稳定」的旧行为，不影响数据；
- 数据回滚：`alembic downgrade 0056_report_cover` 删除该列即可——只是丢弃已配置的版式，不影响其它数据；已导出的文件不回改；
- 审计不可删：`settings_updated` 事件保留（`section=report_word_layout`），只含枚举 key，无敏感披露面。

## 7. 遗留与下一步

- 不做首行缩进 / 段前段后 / 标题编号：修改 Normal 的首行缩进会连带影响封面居中段落，需逐段覆盖，留作后续；
- 版式只有三套内置，不支持租户自定义字体 / 字号 / 颜色组合，也不支持分模板覆盖（三套模板共用同一版式）；
- 页眉页脚样式不随版式调整（已由 CR-161 / CR-160 定制，保持原样）；封面版式不变；
- 设置页无双语与在线预览，导出前无法看到版式效果；字体是否可用取决于打开文档的机器（仿宋 / 微软雅黑在中文 Windows 与 Office 默认可用）；
- 至此 STATE §8 第 6 条「报告补充」全部完成，报告侧无剩余开发项。

## 8. 决策记录

1. **三套内置版式 + 枚举校验**：版式是设计决策而非自由表单，固定组合保证导出质量可控；PUT 用枚举白名单校验，非法值在入口 422，不让「半套样式」流入库中。
2. **classic 全部为空（零覆盖）保兼容**：历史客户升级后导出外观逐字节等价（除生成时间戳），未配置即无感知。
3. **独立端点而非并入 `PUT /settings/report`**：后者是整表替换，并入新字段会让旧客户端「先 GET 再 PUT」时隐性清空已有覆盖（与 CR-176 同一理由）。
4. **单列字符串而非 JSON**：版式选择就是一个枚举 key，单列最简；脏数据回落 classic 并告警，行为等价于未配置。
5. **主题属性清理**：不清理 `w:asciiTheme` 等主题属性时 Word 优先按主题渲染、显式字体失效；这是 DOCX 生成的坑，测试专门断言主题属性已清。
6. **不做首行缩进**：python-docx 修改 Normal 的 `first_line_indent` 会影响所有段落（含封面居中段落），按段排除成本高，留作后续。
7. **DPIA 共用版式**：版式与封面文案同理是机构对外口径而非审查专属；共享 `apply_docx_layout` 后接入成本只有透传一个参数。
8. **页面尺寸用容差断言**：DOCX 以 twips 存储页面尺寸，`Cm(21.0)` 写入回读有取整误差（7560310 vs 7560000 EMU），测试按 1/100 毫米级容差比较，不追求位等。
9. **会签行排序修复随本 CR 交付**：修复本身与会签功能相关（与版式无关），但它阻塞全量回归通过——沿用 CR-171「顺带修复」先例并入本 CR，不另开 CR；做法与回滚会签（CR-173）完全一致，避免两处口径分叉。