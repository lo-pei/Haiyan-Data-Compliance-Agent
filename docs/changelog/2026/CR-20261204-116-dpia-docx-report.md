# CR-20261204-116 · DPIA 评估报告 Word 导出

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-116 |
| 项目版本 | v0.78.0 → v0.79.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（C4 合规运营） |
| 关联里程碑 | C4 合规运营（计划书 §4.2 DPIA） |
| 关联 CR | CR-20261203-099（DPIA 评估基线）；CR-20261203-103（C4 页面） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

DPIA 评估此前只能导出 Markdown。业务与监管留档普遍要求 Word：需要直接插入评审材料、
加盖审批与归档，Markdown 还要额外转换。本条补 Word 导出，保留原有 Markdown 作为默认格式。

## 2. 变更内容

**2.1 报告生成（`domains/compliance/dpia.py`）**

- 新增 `report_docx(item) -> bytes`：用 `python-docx` 生成
  标题、概览表（编号/场景/风险等级/得分/状态/评估人/生成时间）、答案明细表、
  待补充必答项列表与结论；
- 选项文案仍从问卷模板解析，未知选项回落原始键，与 Markdown 报告口径一致。

**2.2 接口（`api/routers/dpia.py`）**

- `GET /dpia/{id}/report` 新增 `format`（`md` / `docx`，默认 `md`，其他值 422）；
- Word 响应类型为
  `application/vnd.openxmlformats-officedocument.wordprocessingml.document`，
  文件名 `DPIA-<标题>.docx`；
- 审计 `dpia_report_exported` 补 `format` 字段，便于区分导出格式。

**2.3 前端（`/dpia`）**

- 详情卡片保留「导出评估报告（Markdown）」，新增「导出 Word」按钮，共用导出中状态；
- 下载统一走 `downloadFile`（401 先刷新会话）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/compliance/dpia.py`、`api/routers/dpia.py`、`apps/web` |
| 前端页面 | 是 | `/dpia` 详情新增「导出 Word」 |
| 数据模型/迁移 | 否 | 无表结构变化 |
| 配置/环境变量 | 否 | 复用已有 `python-docx` 依赖 |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 否 | 无新增依赖与迁移 |
| 权限/安全 | 是 | 仍为 `workflow:read`；审计记格式，不记报告正文 |

## 4. 兼容性与迁移

- 默认 `format=md`，旧调用方行为不变；
- 非法格式返回 422（参数校验），不影响既有导出；
- 回滚：`git revert <本 CR 提交>`，无需数据迁移。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**386 passed + 6 skipped**；
- `tests/test_dpia.py`：11 passed；
- `ruff check src tests scripts`：通过；
- `cd apps/web && npx tsc --noEmit`：通过；
- 本次无模型改动，`alembic check` 保持无漂移（迁移头 0038）。

**5.2 用例覆盖（`tests/test_dpia.py` 扩展）**

| 场景 | 断言 |
| --- | --- |
| Word 导出 | 200，响应体为 ZIP（`PK` 开头），媒体类型含 `wordprocessingml` |
| 审计格式 | `dpia_report_exported` 最新一条 `format=docx`，且累计 ≥ 2 次导出 |
| 非法格式 | `format=pdf` 返回 422 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重启 API 与前端；报告接口回到只支持 Markdown，前端按钮同步消失；
3. 无需数据库回滚，已写审计保留。

## 7. 遗留与下一步

- 未提供 PDF：当前仓库无稳定的中文字体渲染链路，PDF 需另行选型（WeasyPrint/Playwright 等）；
- Word 报告无租户抬头、保密声明、页眉页脚与模板切换，样式为默认表格；
- 法规问答仍不持久化问答记录，因此无法做问答报告导出；后续需先落问答历史表；
- 报告无导出历史与下载留痕（仅审计一条事件），文件名直接取评估标题。

## 8. 决策记录

- **先做 Word 不做 PDF**：Word 是评审与归档的主流交付物，`python-docx` 已在审查报告链路验证，
  不引入新的渲染依赖；PDF 留待确定中文字体方案后单独评估；
- **格式用查询参数而非新路径**：与审查报告导出保持同一套 `format` 约定，前端与脚本调用一致；
- **Word 与 Markdown 共用问卷解析**：选项文案只维护一份，避免两种格式结论不一致。
