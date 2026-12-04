# CR-20261204-160 · DPIA Word 报告封面与页脚

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-160 |
| 项目版本 | v0.119.0 → v0.120.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 产品化 · 报告交付 |
| 关联 CR | CR-20261204-098（DPIA Word 导出）、CR-20261204-107（Word 租户抬头）、CR-20261204-159（PDF 页脚与页码） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

DPIA Word 报告此前只有页眉（机构名 + 保密声明，CR-107），没有封面与页码：多页报告打印后无法按页引用，归档时也缺一份「正式文件」的首页。PDF 版已在 CR-159 具备页脚页码，Word 版应对齐——STATE §7 / §8 一直挂着「Word 页脚/封面与模板化」。

本 CR 为 Word 版补上封面页与页脚（含 PAGE 页码域），模板切换仍留在待办。

## 2. 变更内容

### 2.1 封面页

`_docx_cover`：报告正文前新增一页居中封面——机构名（16pt 粗体）、「个人信息保护影响评估报告」（26pt 粗体）、评估标题（16pt）、场景 / 风险等级 / 得分一行（11pt）、生成日期、保密声明（10pt）；封面之后插入分页符，正文从新页开始。

### 2.2 页眉与页脚

- `section.different_first_page_header_footer = True`：首页（封面）不继承页眉页脚，保持干净；其余页正常带抬头。
- 页眉沿用既有行为：机构名 + 保密声明（`brand.footer`）。
- 页脚新增：居中「机构名 · 保密声明 · 第 N 页」（8pt），页码为 `PAGE` 域（`w:fldChar`/`w:instrText`），由 Word 打开、打印或更新域时计算——文档后续编辑增删页时页码自动正确，不需要服务端算页码。

### 2.3 默认抬头

`branding=None` 时回落到 `ReportBranding()` 默认值（与 PDF 版一致）：DOCX 从此恒定带页眉页脚；此前 `branding=None` 时页眉为空。

### 2.4 前端与接口

无改动：仍走既有 `GET /dpia/{id}/report?format=docx`，导出内容变化对调用方透明。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移 |
| 接口 | 无契约变化，DOCX 导出内容增加封面与页脚 |
| 前端 | 无改动 |
| 测试 | 扩展 `tests/test_dpia.py` 的 DOCX 断言（封面、首页页眉为空、页脚 PAGE 域、分页符） |

## 4. 兼容性与迁移

- 无数据库迁移，无接口契约变化。
- 已导出的历史 DOCX 文件不受影响；新导出的文件多一页封面与页脚。
- 依赖 `python-docx` 既有能力（`w:fldChar` 域 XML、`different_first_page_header_footer`），无新依赖。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_dpia.py -q` → **12 passed**。扩展的 DOCX 断言验证：
- `different_first_page_header_footer is True` 且首页页眉为空（封面干净）；
- 其余页页眉含机构名与保密声明；
- 页脚段落含机构名与「页」字样，且页脚 XML 含 `PAGE` 域；
- 封面段落含机构名与「个人信息保护影响评估报告」，正文前存在分页符（`w:type="page"`）。

**5.2 静态检查**：`ruff check src tests scripts alembic` 全部通过；`npx tsc --noEmit` 无错误（前端无改动）。

**5.3 迁移**：`alembic check` → 「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **489 passed + 6 skipped**（SQLite 基线；DOCX 断言在原用例内扩展，用例总数不变，仍为 CR-159 后的 489）。

## 6. 回滚方案

1. 回退 `report_docx` 中的封面、页脚调用与两个辅助函数，恢复「仅页眉」行为。
2. 回退测试中的 DOCX 断言扩展。
3. 无数据库与接口回滚项。

## 7. 遗留与下一步

- Word 模板切换（标准 / 管理层摘要 / 监管举证式的多套 DOCX 模板）仍未做，DPIA Word 仍单一样式。
- DOCX 无目录、无页眉横线样式定制；封面字段固定，不可按租户配置封面文案。
- 审查报告（reviews）的 DOCX 仍无页码与封面（`report.py` 的 `_docx_footer` 只是文末一段文字），本 CR 未改动，可后续统一。

## 8. 决策记录

- **封面单独成页 + `different_first_page_header_footer`**：比「封面页也带页眉」更接近正式文件惯例；Word 原生 titlePg 机制实现，不依赖删除首页元素。
- **PAGE 域而非写死页码**：DOCX 是活文档，读者可能继续编辑；域由 Word 计算，增删页后页码自动正确。测试只断言域存在与文字结构，不模拟 Word 计算。
- **页脚样式对齐 PDF（居中 8pt）**：两 formats 观感一致，减少「同一报告两种长相」的 confusion。
- **`branding=None` 回落默认 ReportBranding**：与 PDF 版行为统一；此前 None 时页眉留空是历史偶然（调用方从不传 None），统一默认值更可预期。