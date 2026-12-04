# CR-20261204-162 · 审查报告 PDF 导出（三模板 + 共享 PDF 基建）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-162 |
| 项目版本 | v0.121.0 → v0.122.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 产品化 · 报告交付 |
| 关联 CR | CR-20261204-159（DPIA PDF 导出）、CR-20261204-161（审查报告 Word 封面与页码）、CR-20261204-157（报告占位符清单） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-159 为 DPIA 报告引入了 PDF（fpdf2 内嵌中文字体、页脚含页码），但其字体定位与文档构造是 `dpia.py` 的私有实现；CR-161 的遗留项与之呼应：审查报告三模板只有 Markdown 与 DOCX，`format=pdf` 仍按未知格式返回 400，STATE §7 与报告占位符清单也都记录「审查报告仍无 PDF 导出」。

本 CR 把 PDF 基建从 DPIA 上收为 `platform/pdf.py`（字体定位、带页码页脚的文档、封面页三个共享能力），给审查报告三套模板补齐 PDF 构建器（字段与 Markdown 同构），DPIA 同步复用并补上封面，接口 `format=pdf` 与前端「导出 PDF」一并落地。

## 2. 变更内容

### 2.1 共享 PDF 基建 `platform/pdf.py`

新建 `src/idca/platform/pdf.py`，从 `dpia.py` 上收并扩充：

- `PDF_FONT_ENV`（`IDCA_PDF_FONT_PATH`）与 `PDF_FONT_CANDIDATES`（Windows 黑体/雅黑/宋体，Linux 文泉驿/Noto）；
- `resolve_pdf_font()`：显式路径优先（文件不存在即报错），其次探测候选表；均不可用抛 `PdfRenderUnavailableError`（HTTP 503，`code=1009`），不生成乱码文件；
- `make_pdf(footer_text, *, cover=False)`：注册中文字体族 `cjk`、16pt 下边距自动分页并加好第一页；页脚居中「`footer_text` · 第 N 页」（8pt、灰色）；`cover=True` 时首页（封面）不写页脚，与 Word 版 titlePg 版式对齐；
- `add_pdf_cover(pdf, ...)`：居中封面——机构名（16pt）、标题（26pt）、副标题（16pt）、元信息若干行（11pt）、日期（11pt）、保密声明（10pt），版式对齐 DOCX 封面助手。

### 2.2 DPIA 复用并补封面

`domains/compliance/dpia.py` 删除私有 `PDF_FONT_ENV` / `PDF_FONT_CANDIDATES` / `resolve_pdf_font()`，改从 `platform.pdf` 导入；`report_pdf` 开头改为 `make_pdf(brand.footer, cover=True)` + `add_pdf_cover(...)`（机构名 / 「个人信息保护影响评估报告」/ 评估标题 / 场景+风险等级+得分 / 保密声明）后 `add_page()`。正文各节与页脚行为不变，**新增一页封面（首页不写页脚）**。

### 2.3 审查报告三模板 PDF 构建器

`domains/reviews/report.py` 新增 `build_pdf(review, *, template, branding)` 与 `_pdf_standard` / `_pdf_executive` / `_pdf_audit` 三个构建器及共用排版助手（`_pdf_new` 封面、`_pdf_heading`、`_pdf_text`、`_pdf_kv_table`、`_pdf_quote`、`_pdf_gap_section`）：

- **standard**：封面 → 标题 → 一、基本信息（kv 表）→ 二、结论摘要（含片段审查附加句）→ 三、风险明细/证据类风险（逐条：严重度/分类/判定来源/复核状态、依据、冲突、语义判断、原文引用、整改建议、复核意见）→ 覆盖缺口节（两态标题 + 表格）→ 说明 + 抬头；
- **executive**：封面标题带「（管理层摘要）」→ 一、审查对象（kv 去掉租户与文档画像）→ 二、结论摘要 → 三、高风险清单表 → 四、优先整改建议 → 五、说明；
- **audit**：封面标题带「（监管举证）」→ 保密声明行 → 一、审查基本信息 → 二、结论摘要 → 三、逐条证据（含复核人、通道冲突）→ 四、覆盖缺口（如有）→ 五、追溯与声明。

字段覆盖以 Markdown 版为准（不受 DOCX 的「判定来源/复核人/通道冲突」缺口影响）；全部 `bytes(pdf.output())` 返回。

### 2.4 接口、前端与文档

- `api/routers/reviews.py`：`GET /reviews/{id}/report` 增加 `format=pdf` 分支（`application/pdf`、后缀 `pdf`），审计 `report_exported` 的 detail 记录 `format=pdf` 与模板；非法格式文案改为「可选 md、docx 或 pdf」。
- `apps/web/src/lib/api.ts` 的 `downloadReport` 格式联合类型加 `"pdf"`；审查详情页 Word 按钮后新增「导出 PDF」按钮（导出中禁用）。
- `docs/报告占位符与可配置项清单.md` 升 v0.122.0：两种格式改三种格式（Markdown / DOCX / PDF），§4.1 页脚、§4.4 字段同构说明、§4.7 接口/文件名/字体 503 与 §5 关联导出物、§6 核对表、§7 已知限制同步更新（同时补正 CR-161 遗留的 DOCX 页脚描述）。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移 |
| 接口 | `GET /api/v1/reviews/{id}/report` 新增合法取值 `format=pdf`；`md` / `docx` 输出与缺省行为不变；字体不可用时新增 503（`code=1009`） |
| 前端 | 审查详情页新增「导出 PDF」按钮；API 封装格式类型扩展 |
| 测试 | 新增 `tests/test_report_pdf.py` 2 用例（导出头与文本、封面/页码、审计、缺字体 503；三模板差异）；`test_report.py` 非法格式用例由 `pdf` 改为 `txt`；`test_dpia.py` 字体守卫与 monkeypatch 改指 `platform.pdf` 并断言封面标题 |
| 文档 | 报告占位符与可配置项清单升 v0.122.0；STATE / 索引 / 下一步清单 / 版本号三处同步 |

## 4. 兼容性与迁移

- 无数据库迁移，无接口契约破坏：`format` 缺省仍 `md`，`docx` 字节输出不变，`pdf` 是新增取值。
- DPIA 的 PDF 输出新增一页封面（首页无页脚），既有正文与页脚文案不变；环境变量名 `IDCA_PDF_FONT_PATH` 与候选路径表原样迁移，部署无需改动。
- `platform.pdf` 不在导入期加载 fpdf2（函数内 import），未安装 fpdf2 的环境仍可完成其余启动路径——依赖本身已在 `pyproject.toml` 中。
- 导出文件名沿用 `{原文档名去扩展名}-{模板名称}.pdf`，与其他格式同规则。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_report.py tests/test_report_templates.py tests/test_report_settings.py tests/test_report_pdf.py tests/test_dpia.py -q` → **35 passed**。

- PDF 导出：`%PDF-` 文件头、`application/pdf`、`attachment`；pypdf 提取文本含报告标题、`CN-PIPL-17-001`、「整改建议」、机构名与「第 2 页」，且不含「第 1 页」（首页封面无页脚）；审计 `exports[0].detail["format"] == "pdf"`、模板 `standard`。
- 缺字体：清空候选表与 `IDCA_PDF_FONT_PATH` 后导出返回 503、`code=1009`。
- 三模板：executive 文本含「（管理层摘要）/ 高风险清单 / 优先整改建议」；audit 含「（监管举证）/ 逐条证据 / 追溯与声明」。
- DPIA：既有 PDF 用例（含封面标题断言与 503 用例）在基建迁移后通过。

**5.2 静态检查**：`ruff check src tests scripts alembic` 全部通过；`npx tsc --noEmit` 退出码 0。

**5.3 迁移**：`alembic check` → 「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **491 passed + 6 skipped**（SQLite 基线；新增 2 个 PDF 用例；本机有 simhei 字体，PDF 用例不跳过）。

## 6. 回滚方案

1. 删除 `src/idca/platform/pdf.py` 与 `tests/test_report_pdf.py`。
2. `report.py` 删除 `build_pdf` 与 `_pdf_*` 全部函数；`reviews.py` 去掉 `format=pdf` 分支并恢复非法格式文案；前端移除「导出 PDF」按钮与类型扩展。
3. `dpia.py` 恢复私有字体解析（CR-159 末版 `report_pdf`，无封面）。
4. 回退测试改动与文档版本；无数据库回滚项。

## 7. 遗留与下一步

- 审查报告 DOCX 的字段覆盖差异（判定来源/复核人/通道冲突在部分模板缺失）本 CR 未处理；PDF 已与 Markdown 同构，若要求 DOCX 补齐需另立 CR。
- Markdown 仍无封面与页码（纯文本格式限制）；PDF 无目录、无 PDF/A 归档格式、无签章；封面文案与版式固定，不可按租户配置，也无可视化模板选择。
- PDF 导出依赖系统或 `IDCA_PDF_FONT_PATH` 指定的中文字体（API 镜像已装文泉驿微米黑）；字体缺失时 503，不降级。
- Word（DOCX）模板切换与封面文案配置仍未做，见 CR-161 §7。

## 8. 决策记录

- **基建放 `platform/pdf.py` 而非 `reviews/report.py`**：DPIA（compliance 域）与审查报告（reviews 域）都要用，放任一侧都会造成域间依赖倒挂；`platform` 是两者共同的底层。DOCX 助手留在 `reviews/report.py` 是 CR-161 的既有选择，本 CR 不迁移，避免无行为变化的搬动。
- **PDF 字段以 Markdown 为同构基准，而非 DOCX**：DOCX 受 python-docx 段落/表格渲染能力限制存在字段缺口（报告占位符清单 §4.4 注）；PDF 为自绘版式，按 Markdown 全字段输出，也让「PDF 与 Markdown 字段同构」在核对表中成立。
- **封面首页不写页脚**：与 DOCX 的 titlePg 版式一致，封面保持干净；页码从正文第 2 页开始显示（「第 2 页」），与 Word 版「第 N 页」口径相同。
- **字体缺失 503 而非方块降级**：沿用 CR-159 的 `code=1009`；合规报告宁可拒绝导出，也不产出不可读文件。
- **fpdf2 表格一律 `first_row_as_headings=False`**：`cjk` 字体只注册了常规体，fpdf2 默认把首行当表头并要求加粗样式会报错；表头改由首行数据行绘制，视觉等价。