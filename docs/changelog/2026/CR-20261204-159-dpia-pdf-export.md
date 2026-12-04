# CR-20261204-159 · DPIA 报告 PDF 导出

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-159 |
| 项目版本 | v0.118.0 → v0.119.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端与前端） |
| 关联里程碑 | M2 产品化 · 报告交付 |
| 关联 CR | CR-20261204-098（DPIA 报告 Word 导出）、CR-20261204-107（DPIA Word 租户抬头） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

DPIA 报告此前支持 Markdown 与 Word：Word 依赖 Office 打开，法务归档、对外发送与打印场景更需要一份「打开即是最终版式」的 PDF。PDF 生成的关键阻塞点是中文字体——不内嵌字体时，中文会渲染成方块或直接报错，这也是 STATE §4 / §8 一直挂着「DPIA PDF（需确定中文字体渲染方案）」的原因。

本 CR 确定字体方案并落地：fpdf2（纯 Python）+ 可配置字体路径 + 常见系统字体探测，容器镜像内置开源中文字体，找不到字体时明确返回 503 而不是产出乱码文件。

## 2. 变更内容

### 2.1 依赖与字体方案

- 新增运行时依赖 `fpdf2>=2.8`（实测 2.9.0，纯 Python，直接支持 `.ttf` 与 `.ttc`，无 cairo/pango 等系统依赖）；间接引入 `fonttools`、`pillow`。
- 字体解析顺序（`dpia.resolve_pdf_font`）：
  1. 环境变量 `IDCA_PDF_FONT_PATH` 显式指定的文件（设置但文件不存在 → 503，并指出路径）；
  2. 候选表探测：Windows 黑体 / 雅黑 / 宋体（`simhei.ttf`、`msyh.ttc`、`simsun.ttc`），Linux 文泉驿（`wqy-microhei.ttc`、`wqy-zenhei.ttc`）与 Noto CJK（两种常见路径）；
  3. 全部缺失 → `PdfRenderUnavailableError`（`code=1009`，HTTP 503）。
- 新增错误码 `1009`（`src/idca/platform/errors.py`），由既有全局 `AppError` 处理器统一转成 503。
- `deploy/api.Dockerfile` 安装 `fonts-wqy-microhei`，容器内开箱可用。

### 2.2 PDF 渲染实现

`dpia.report_pdf(item, branding)`（约 `src/idca/domains/compliance/dpia.py` 末尾）：

- `FPDF` 子类覆写 `footer()`：每页页脚写「机构名 · 保密声明 · 第 N 页」，与 Word 版租户抬头（CR-107）的信息一致；
- A4、16pt 居中标题、自动分页；
- 「概览」表格 7 行：评估编号、评估场景、风险等级、得分、状态、评估人、生成时间；
- 「答案明细」表格：问题 + 答案（未作答显示「（未填写答案）」）；
- 存在待补充必答项时输出列表；
- 「结论」段落。
- 表格均设 `first_row_as_headings=False`（只注册了常规字型，避免表头强制加粗要求 "B" 字型而报错）。

### 2.3 接口与审计

- `GET /api/v1/dpia/{id}/report` 的 `format` 枚举扩为 `md | docx | pdf`（`Query(pattern=...)`，其他值仍 422）。
- `format=pdf` 时 `media_type="application/pdf"`，文件名后缀 `.pdf`；审计 `dpia_report_exported` 的 `detail["format"]` 记为 `pdf`（沿用既有审计字段）。

### 2.4 前端

- `apps/web/src/lib/api.ts`：`downloadDpiaReport` 的 `format` 类型扩为 `"md" | "docx" | "pdf"`。
- `/dpia` 详情卡片在「导出 Word」后新增「导出 PDF」按钮，复用同一 `reporting` 状态与错误展示。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移 |
| 依赖 | 新增 `fpdf2`（及间接依赖 fonttools、pillow）；镜像新增系统字体包 |
| 接口 | 报告导出的 `format` 新增 `pdf`；缺字体时 503（`code=1009`） |
| 前端 | `/dpia` 页面新增一个导出按钮 |
| 测试 | `tests/test_dpia.py` 新增 `test_dpia_report_pdf_export`；原 `bad_format` 用例从 `format=pdf` 改为 `format=txt` |

## 4. 兼容性与迁移

- 无数据库变更，无迁移。
- `format=md`（默认）与 `format=docx` 行为完全不变；旧客户端不受影响。
- 部署侧新增要求：生成 PDF 的主机需有中文字体——容器镜像已内置文泉驿微米黑；裸机部署可设 `IDCA_PDF_FONT_PATH` 指向任意 `.ttf/.ttc`，或依赖候选表中的系统字体。
- 缺字体时 PDF 导出返回 503 并附提示，其他格式不受影响。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_dpia.py -q` → **12 passed**。新增 `test_dpia_report_pdf_export`：
- 响应以 `%PDF-` 开头、`content-type` 含 `application/pdf`；
- 用 `pypdf` 提取全文，确认含评估标题、「风险等级」「结论」（验证中文通过 ToUnicode CMap 正确还原，不是方块）；
- 审计最新一行 `dpia_report_exported` 的 `format == "pdf"`；
- 清空候选字体并以 `monkeypatch` 删除环境变量后，同一导出返回 503 且 `code == 1009`；
- 测试环境无任何中文字体时自动 `skip`，不误报。

**5.2 静态检查**：`ruff check src tests scripts alembic` 全部通过；`apps/web` 下 `npx tsc --noEmit` 无错误。

**5.3 迁移**：本 CR 无迁移，`alembic check` 无需执行。

**5.4 全量回归**：`pytest -q` → **489 passed + 6 skipped**（SQLite 基线；新增 1 例）。

## 6. 回滚方案

1. 前端回退「导出 PDF」按钮与 `format` 类型（后端向后兼容）。
2. 回退路由 `format` 枚举与 `report_pdf` / `resolve_pdf_font` / 错误码 1009；已生成的 PDF 文件在用户侧，无需处理。
3. 可选：从 `pyproject.toml` 移除 `fpdf2` 并重建镜像（闲置时无副作用，非必需）。
4. 无数据库回滚项。

## 7. 遗留与下一步

- PDF 无封面、目录与模板切换，版式与 Word 版保持同构；后续可与「Word 页脚/封面与模板化」（STATE §8 item 6）一并考虑。
- 字体依赖运行环境：裸机需装字体或设 `IDCA_PDF_FONT_PATH`；未做字体文件随包分发（许可证与体积原因）。
- 缺字体只报 503，未做「降级为 Markdown」或管理端字体上传。
- PDF 未做元数据（作者/标题内嵌）与数字签名，归档签名仍走既有归档通道。

## 8. 决策记录

- **选 fpdf2 而非 WeasyPrint / reportlab**：fpdf2 纯 Python、无 cairo/pango 系统依赖，Docker 镜像只需加一个字体包；reportlab 对中日韩字体的注册更繁琐。中文字体以 `.ttc` 直接注册，实测黑体/雅黑/宋体三款均正常。
- **字体探测 + 环境变量，不随包分发字体**：随包分发有许可证与体积问题；候选表覆盖 Windows 桌面开发与主流 Linux 发行版，容器镜像显式安装开源字体，环境变量兜底一切其它环境。
- **缺字体返回 503 而非生成乱码 PDF**：乱码报告在合规场景比失败更危险（可能被误当作正式文件）；显式失败并给出修复指引（设置 `IDCA_PDF_FONT_PATH`）。
- **页脚承载机构名与保密声明**：PDF 无 Word 那种页眉概念，页脚是打印与归档文件的通行做法，且与页码同行信息密度合适。
- **表格关闭 `first_row_as_headings`**：只为常规字型注册了字体，fpdf2 默认会把首行当表头并要求加粗字型，导致运行时报错；版式上 PDF 表格首行本就由前一段文字说明，不需要加粗表头语义。
- **测试环境无字体即 skip**：CI 或开发机可能没有中文字体，强制失败会制造与代码无关的红灯；503 分支用 monkeypatch 独立覆盖，不依赖真实字体缺失。