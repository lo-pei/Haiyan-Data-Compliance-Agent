# CR-20261204-130 · 法规问答用户反馈

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-130 |
| 项目版本 | v0.92.0 → v0.93.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规库 / 问答） |
| 关联里程碑 | M2 试点准备（问答质量可回收） |
| 关联 CR | CR-20261204-100（问答记录与报告导出）；CR-20261204-126（记录筛选）；CR-20261204-127（记录留存清理） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

问答记录的结论是否正确，目前只能靠人工翻记录判断。试点评审最关心的两个问题——
「哪些答案用户觉得没用」「没用在哪」——没有任何回收渠道。本条在记录上增加一次性的
有用 / 没用评价（可附原因），供后续抽检与 Prompt 迭代取材。

## 2. 变更内容

- 迁移 `0040_law_qa_feedback`：`law_qa_records` 增加 `feedback`（`helpful` / `unhelpful` / 空）、
  `feedback_note`、`feedback_by`、`feedback_at` 四列，均带默认值，存量记录为未反馈。
- `platform/models.py`：`LawQaRecord` 同步四个字段。
- `domains/law/qa_history.record_feedback`：按租户取记录，写入评价（同一记录以最后一次为准，
  可反复修改），记录不存在返回 `None`。
- `api/schemas.py`：`LawQaRecordRead` 暴露反馈四字段；新增 `LawQaFeedbackRequest`
  （`useful: bool`、`note` 最长 500）。
- `api/routers/law.py`：新增 `POST /law/qa-records/{id}/feedback`（`law:read`）：
  返回更新后的记录详情；跨租户或不存在 404；写审计 `law_qa_feedback_recorded`
  （记录编号、评价、原因字数，**不记原因原文**）。
- 前端：`LawQaRecord` 类型补反馈字段，新增 `submitLawQaFeedback`；
  `/law` 记录列表每条加「有用」「没用」，点「没用」弹框可填原因（取消则不提交），
  当前评价高亮，评价与原因显示在记录下方。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`domains/law/qa_history.py`、`api/schemas.py`、`api/routers/law.py`、`apps/web/src/{lib/types.ts,lib/api.ts,app/law/page.tsx}` |
| 前端页面 | 是 | `/law` 问答记录区新增评价入口与评价展示 |
| 数据模型/迁移 | 是 | 迁移 0040 新增 4 列，迁移头 0039 → 0040 |
| 配置/环境变量 | 否 | — |
| 规则 DSL / Prompt | 否 | 不改变问答生成 |
| 部署清单 | 否 | 部署需执行 `alembic upgrade head` |
| 权限/安全 | 是 | 反馈需 `law:read` + 租户内记录；审计只留原因长度 |

## 4. 兼容性与迁移

- 存量记录四列为默认值，读接口多出字段，旧前端忽略即可；
- 迁移只加列，不改索引与约束，可在线执行；
- 回滚：`alembic downgrade 0039_law_qa_records` 或 revert 本次提交，反馈数据随之丢失。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**412 passed + 6 skipped**；
- `tests/test_law_qa.py`：14 passed（新增 1 条反馈用例）；
- `ruff check src tests scripts`：通过；
- `cd apps/web && npx tsc --noEmit`：通过；
- `alembic upgrade head` 已在开发库执行，`alembic check` 无漂移，迁移头 `0040_law_qa_feedback`。

**5.2 用例覆盖（`tests/test_law_qa.py::test_qa_feedback_overwrites_and_audits`）**

| 步骤 | 断言 |
| --- | --- |
| 提问一次后提交「没用 + 原因」 | 200，`feedback=unhelpful`、原因与操作者落库、`feedback_at` 非空 |
| 再提交「有用」且不填原因 | 200，覆盖为 `helpful`，原因清空 |
| 记录详情与列表 | 均返回 `helpful` |
| 审计 | `law_qa_feedback_recorded` ≥ 2 条，最新一条记录编号与评价正确、`note_chars=0` |
| 不存在的记录编号 | 404 |
| 其他租户提交 | 404（不泄露存在性） |

## 6. 回滚方案

1. `alembic downgrade 0039_law_qa_records`（或先 revert 代码再降级）；
2. `git revert <本 CR 提交>`，重启 API 与前端；
3. 评价数据随列删除而丢失，问答记录本体不受影响。

## 7. 遗留与下一步

- 只有二值评价，无 1~5 星与原因分类（如「没引用条文」「结论过宽」）；
- 未做反馈统计（按法规、按 Prompt 版本的好评率）与页面汇总；
- 不限评价人：同租户任一 `law:read` 用户可改，未按创建人限制；
- 反馈原因不进导出报告。

## 8. 决策记录

- **加列而非新建表**：一条记录只有一个评价，加列避免多一层关联与迁移复杂度；
- **最后一次为准**：评价可改，不保留历史，避免页面上出现多份矛盾结论；
- **审计只留原因字数**：原因可能含业务信息，与问答原文同一处理口径；
- **用 `law:read` 而非新增权限**：评价是读侧辅助动作，单开权限只会让角色配置更碎。
