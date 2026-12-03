# CR-20261204-131 · 法规问答反馈统计

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-131 |
| 项目版本 | v0.93.0 → v0.94.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规库 / 问答） |
| 关联里程碑 | M2 试点准备（问答质量可度量） |
| 关联 CR | CR-20261204-130（问答有用/没用反馈）；CR-20261204-126（记录筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

上一版 CR-130 已能收集「有用 / 没用」，但只能在记录列表逐条翻看，试点评审无法一眼回答
「整体好评率多少」「哪部法规的答案最差」。本条在服务端做只读汇总，并在 `/law` 问答记录
标题栏展示整体好评率、好评数、评价总数与未评价数，供 Prompt 迭代与抽检取材。

## 2. 变更内容

- `domains/law/qa_history.feedback_stats(session, tenant_id)`：按 `law_code + feedback` 分组
  `count()`，Python 汇总出 `total / helpful / unhelpful / unrated / helpful_ratio`
  （保留 3 位小数）与 `by_law`（每条含 `law_code / total / helpful / unhelpful / helpful_ratio`，
  按总数降序、同数按法规代号升序）。
- 口径：好评率只在**有反馈**的记录上计算（`helpful / (helpful + unhelpful)`），
  未评价记录只计入 `unrated`，不会拉低好评率；租户内统计，跨租户不可见。
- `api/schemas.py`：新增 `LawQaFeedbackLawStat` 与 `LawQaFeedbackStatsRead`。
- `api/routers/law.py`：新增 `GET /law/qa-records/feedback-stats`（`law:read`）；
  该静态路径**声明在** `GET /law/qa-records/{record_id}` 之前，避免被路径参数截获。
- 前端：`LawQaFeedbackStats` / `LawQaFeedbackLawStat` 类型与 `getLawQaFeedbackStats`；
  `/law` 问答记录标题右侧在原有「最近 / 共」旁增加「反馈：好评 X / Y（Z%）· 未评价 N」，
  在记录加载与提交反馈后刷新；无任何评价时不展示该行。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/qa_history.py`、`api/schemas.py`、`api/routers/law.py`、`apps/web/src/{lib/types.ts,lib/api.ts,app/law/page.tsx}` |
| 前端页面 | 是 | `/law` 问答记录标题栏新增反馈汇总文案 |
| 数据模型/迁移 | 否 | 复用 CR-130 已加的反馈四列，无新迁移 |
| 配置/环境变量 | 否 | — |
| 规则 DSL / Prompt | 否 | 只读统计，不影响问答生成 |
| 部署清单 | 否 | 无迁移，直接发布 |
| 权限/安全 | 是 | 仅 `law:read` 且限定本租户；返回聚合计数，不含问题原文与反馈理由 |

## 4. 兼容性与迁移

- 纯新增接口与前端展示，旧前端不受影响；无数据库变更，无需迁移；
- 回滚：`git revert <本 CR 提交>` 即可，统计数据不落库、无残留。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**413 passed + 6 skipped**；
- `tests/test_law_qa.py`：15 passed（新增 1 条反馈统计用例）；
- `ruff check src tests scripts`：通过；
- `cd apps/web && npx tsc --noEmit`：通过；
- 无迁移变更，迁移头仍为 `0040_law_qa_feedback`。

**5.2 用例覆盖（`tests/test_law_qa.py::test_qa_feedback_stats_groups_by_law`）**

| 步骤 | 断言 |
| --- | --- |
| 记录基线统计 | 取 `total / helpful / unhelpful / unrated` 与 TESTQA 分组作对照 |
| 提问 2 条 + 拒答 1 条，分别标记有用 / 没用 | 两次反馈均 200 |
| 再次读取统计 | 总数 +3、好评 +1、差评 +1、未评价 +1，好评率等于 `round(helpful/(helpful+unhelpful),3)` |
| `by_law` 的 TESTQA 分组 | 总数 +3、好评 +1、差评 +1，分组好评率自洽 |
| 其他租户读取 | `total=0`、`by_law=[]`（租户隔离） |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API 与前端；
2. 无迁移与数据写入，回滚后无需清理；记录上的反馈字段不受影响。

## 7. 遗留与下一步

- 未按 Prompt 版本分组统计（现只能按法规），旧记录快照里有 `prompt_version`，后续可解析 `result` 汇总；
- 未做时间范围筛选（近 7 / 30 天）与差评原因分类；
- 统计随记录删除（180 天留存清理）自然减少，无独立趋势留存；
- 页面只展示整体汇总，`by_law` 尚未在前端展示。

## 8. 决策记录

- **服务端聚合而非前端遍历**：记录分页只取最近 5 条，前端无法得到全量好评率；
- **好评率只算有反馈记录**：未评价不是负反馈，混入分母会低估答案质量；
- **单接口返回分组**：一次性给出整体与按法规数据，避免前端两次请求，后续 `by_law` 可直接上图表；
- **静态路径先声明**：`/qa-records/feedback-stats` 必须早于 `/qa-records/{record_id}` 注册，否则会被当作记录编号返回 404。
