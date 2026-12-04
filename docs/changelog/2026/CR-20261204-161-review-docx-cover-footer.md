# CR-20261204-161 · 审查报告 Word 封面与页码（共享 DOCX 助手）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-161 |
| 项目版本 | v0.120.0 → v0.121.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 产品化 · 报告交付 |
| 关联 CR | CR-20261204-160（DPIA Word 封面与页脚）、CR-20261204-107（Word 租户抬头）、CR-20261204-157（报告占位符清单） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-160 给 DPIA 的 Word 报告补上了封面与页脚页码，但审查报告（`domains/reviews/report.py`，三套模板 standard / executive / audit）的 DOCX 仍只有文末一段 `_docx_footer` 文字：无封面、无页眉、无页码。这是 CR-160 §7 明确留下的遗留项，STATE §7「报告正文结构固定……无页码」也一直挂着。

本 CR 把 CR-160 已验证的 python-docx 方案沉淀为共享助手，接入审查报告三模板，并让 DPIA 复用同一助手去重——从此产品内所有 DOCX 报告（审查报告三模板 + DPIA）封面、页眉、页脚页码行为一致。

## 2. 变更内容

### 2.1 共享 DOCX 助手

`domains/reviews/report.py` 新增三个公开助手（把 CR-160 在 `dpia.py` 里的私有实现上收为共享）：

- `add_docx_page_footer(paragraph, brand)`：页脚居中「机构名 · 保密声明 · 第 N 页」（8pt），页码为 `PAGE` 域（`w:fldChar` begin/instrText/end 三件套），由 Word 打开、打印或更新域时计算。
- `add_docx_cover(document, brand, *, title, subtitle, meta_lines)`：居中封面——5 行留白、机构名（16pt 粗）、标题（26pt 粗）、副标题（16pt）、一行或多行元信息（11pt）、生成日期（11pt）、保密声明（10pt）；调用方随后自行插分页符。
- `_docx_document(brand)`：新建文档并配好抬头——`section.different_first_page_header_footer = True`（首页封面不继承页眉页脚），其余页页眉为 `brand.footer`，页脚走 `add_docx_page_footer`。

### 2.2 审查报告三模板接入

`_docx_standard` / `_docx_executive` / `_docx_audit` 原先各自 `DocxDocument()` 裸建文档，现统一改为：

- `_docx_document(brand)` 建文档（titlePg + 页眉 + 页码页脚）；
- `add_docx_cover(...)`：标题取 `brand.title`（executive / audit 加「（管理层摘要）/（监管举证）」后缀，与正文标题一致）、副标题取受审文档名 `review.document_filename`、元信息两行「审查编号：{review.id}」「规则集版本：{review.rule_set_version}」；
- 封面后 `document.add_page_break()`，正文从新页开始。

文末既有的 `_docx_footer(document, brand)`（正文结束处的一段机构名 + 保密声明）保持不变，与封面/页眉/页脚页码互不冲突。

### 2.3 DPIA 去重复用

`dpia.py` 删除私有 `_docx_page_footer` / `_docx_cover`，改从 `reviews.report` 导入 `add_docx_page_footer` / `add_docx_cover`；封面标题「个人信息保护影响评估报告」、副标题评估标题、元信息「评估场景 / 风险等级 / 得分」一行。视觉输出与 CR-160 一致（唯一差异：封面日期由 UTC 改为服务器本地日期，与审查报告 cover 及「生成时间」口径一致）。

### 2.4 前端与接口

无改动：仍走既有 `GET /reviews/{id}/report?format=docx&template=...`，导出内容变化对调用方透明。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移 |
| 接口 | 无契约变化，DOCX 导出内容增加封面、页眉与页码页脚 |
| 前端 | 无改动 |
| 测试 | 扩展 `tests/test_report.py::test_docx_report`（titlePg、首页页眉为空、页脚 PAGE 域、封面内容含机构名/标题/受审文档名/审查编号、分页符）与 `tests/test_report_templates.py::test_executive_docx`（封面标题含「管理层摘要」、副标题文档名、分页符）；`tests/test_dpia.py` 既有断言不改仍通过 |

## 4. 兼容性与迁移

- 无数据库迁移，无接口契约变化。
- 已导出的历史 DOCX 不受影响；新导出的文件多一页封面与页脚。
- 报告占位符与可配置项清单（CR-157）描述的字段级覆盖不变：本 CR 只在封面新增复用既有品牌字段（机构名/标题/保密声明）与审查编号、规则集版本、文档名，均为既有数据。
- 依赖 `python-docx` 既有能力，无新依赖。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_report.py tests/test_report_templates.py tests/test_report_settings.py tests/test_dpia.py -q` → **33 passed**。扩展断言验证：

- `different_first_page_header_footer is True` 且首页页眉为空（封面干净）；
- 其余页页眉含机构名与保密声明（默认 `IDCA 智能数据合规 · 内部资料 · 请勿外传`）；
- 页脚段落含机构名与「页」字样，页脚 XML 含 `PAGE` 域；
- 封面段落含机构名、报告标题、受审文档名与审查编号，正文前存在分页符（`w:type="page"`）；
- executive 模板封面标题含「管理层摘要」；DPIA 既有封面/页脚断言在助手迁移后仍通过。

**5.2 静态检查**：`ruff check src tests scripts alembic` 全部通过（导入顺序由 ruff `--fix` 整理）；`npx tsc --noEmit` 无错误（前端无改动）。

**5.3 迁移**：`alembic check` → 「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **489 passed + 6 skipped**（SQLite 基线；断言在原用例内扩展，用例总数不变）。

## 6. 回滚方案

1. 删除 `report.py` 的三个共享助手，三个 `_docx_*` 恢复 `DocxDocument()` 直建（去掉封面/页眉/页码调用）。
2. `dpia.py` 恢复私有 `_docx_page_footer` / `_docx_cover` 或整体回退到 CR-160 末版。
3. 回退测试断言扩展；无数据库与接口回滚项。

## 7. 遗留与下一步

- 审查报告 Markdown 仍无页码/封面（纯文本格式，无分页概念）；审查报告仍无 PDF 导出（`format=pdf` 按未知格式 400），PDF 只有 DPIA 支持。
- Word 模板切换（三套模板共用一套 DOCX 版式）仍未做；封面字段固定，不可按租户配置封面文案或 logo。
- DOCX 无目录、无页眉横线样式定制；DPIA 与审查报告共用同一封面版式，若未来两侧需要不同封面布局，助手需拆参数。

## 8. 决策记录

- **助手放在 `reviews/report.py` 而非新建模块**：审查报告是报告导出的主场，DPIA 早已从该模块导入 `ReportBranding`，上收为共享不引入新模块与循环依赖（`reviews.report` 只依赖 `knowledge.profile` 与 `platform.models`）。
- **DPIA 同步去重而非各留一份**：CR-160 的两个私有助手与本 CR 助手逻辑相同，保留两份必然漂移；迁移后 DPIA 视觉输出不变（日期口径改为本地，属修正）。
- **封面标题对 executive / audit 加模板后缀**：与正文一级标题一致，归档后仅看封面即可区分模板；副标题用受审文档名，元信息用审查编号 + 规则集版本，均取自审查记录既有字段。
- **文末 `_docx_footer` 不删**：正文结尾的机构名 + 保密声明是既有行为，删除会改变 Markdown 与 DOCX 的对照基准与历史文档形态；与页脚页码并存无害。
- **PAGE 域而非写死页码**：与 CR-160 同一理由——DOCX 是活文档，域由 Word 计算，增删页后自动正确。