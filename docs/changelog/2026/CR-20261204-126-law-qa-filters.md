# CR-20261204-126 · 法规问答记录筛选

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-126 |
| 项目版本 | v0.88.0 → v0.89.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规库 / 问答） |
| 关联里程碑 | M2 试点准备（问答留档可检索） |
| 关联 CR | CR-20261204-100（问答记录与报告导出）；CR-20261204-123（投递记录时间筛选，交互参照） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

问答记录页只按时间倒序拉最近 5 条，记录一多就无法回答「哪些问题被拒答」「某部法规被问了多少次」
「上次关于可携带权的问题结论是什么」。本条给记录列表加上状态、法规代号与问题关键词三个筛选，
接口与页面同时支持。

## 2. 变更内容

- `domains/law/qa_history.list_records`：新增 `status` / `law_code` / `keyword` 三个可选过滤；
  `status` 精确匹配（`answered` / `refused`），`law_code` 去空格转大写后精确匹配，
  `keyword` 对问题原文做 `contains` 匹配；计数与查询共用同一组条件，分页 `total` 为过滤后总数。
- `api/routers/law.py` 的 `GET /law/qa-records`：新增同名查询参数透传；`status` 用
  `Query(pattern="^(answered|refused)$")` 约束，非法值由框架返回 422，避免脏条件落到 SQL。
- 前端 `lib/api.ts` 的 `listLawQaRecords`：由位置参数 `(limit, offset)` 改为对象参数
  `{ limit?, offset?, status?, lawCode?, keyword? }`，用 `URLSearchParams` 拼装查询串；
  空值不下发，关键词在客户端先 trim。
- 前端 `/law` 问答记录区：标题下新增筛选行（状态下拉、法规代号、问题关键词、「查询」「重置」），
  `loadQaRecords` 依赖已应用的筛选条件重新请求；筛选无结果时提示可调整条件，不再是「暂无问答记录」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/qa_history.py`、`api/routers/law.py`、`apps/web/src/lib/api.ts`、`apps/web/src/app/law/page.tsx` |
| 前端页面 | 是 | `/law` 问答记录区新增筛选行与空态文案 |
| 数据模型/迁移 | 否 | 复用 `law_qa_records` 现有列，无迁移 |
| 配置/环境变量 | 否 | — |
| 规则 DSL / Prompt | 否 | 问答逻辑与 Prompt 未改 |
| 部署清单 | 否 | 无新增依赖 |
| 权限/安全 | 否 | 仍为 `law:read` + 租户内过滤，条件拼接在服务层 |

## 4. 兼容性与迁移

- 不传新参数时行为与旧版一致（时间倒序前 N 条）；
- 旧前端调用方式已被替换，`listLawQaRecords` 唯一调用点在 `/law` 页，无其它调用方；
- 无数据库变更，回滚只需 revert 本次提交。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**408 passed + 6 skipped**；
- `tests/test_law_qa.py`：12 passed（新增 1 条筛选用例）；
- `ruff check src tests scripts`：通过；
- `cd apps/web && npx tsc --noEmit`：通过；
- 无模型改动，迁移头仍为 0039。

**5.2 用例覆盖（`tests/test_law_qa.py::test_qa_history_filters`）**

| 场景 | 断言 |
| --- | --- |
| 先造 answered + refused 两条记录 | 两条都返回 `record_id` |
| `?status=refused` / `?status=answered` | 各自只含对应状态的记录，另一条不出现 |
| `?keyword=火星` | 命中拒答记录，不命中 answered 记录 |
| `?law_code=TESTQA` | 两条都在；`?law_code=OTHERLAW` 返回空列表 |
| `?status=refused&keyword=火星` | 组合条件下拒答记录在、answered 不在 |
| `?status=bogus` | 422（参数约束生效） |
| 每次分页 | `total` 等于当前页条数（limit=100，验证计数与查询同条件） |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重启 API 与前端；记录列表回到只按时间倒序分页；
3. 无需数据库回滚。

## 7. 遗留与下一步

- 仍无记录删除与留存清理（下一步仿 `purge_alert_deliveries` 加 `scripts/purge_law_qa_records.py`）；
- 关键词只匹配问题原文，不搜结论与拒答理由；
- 筛选未写入 URL，刷新页面后回到默认；
- 记录列表固定取最近 5 条，没有分页控件。

## 8. 决策记录

- **关键词只搜问题**：结论与拒答理由为模型生成文本，误命中率高，先只匹配用户原始提问；
- **`status` 用 Query 正则约束**：非法状态直接在边界拦掉，服务层不必再判；
- **前端参数改对象**：三个可选筛选用位置参数会立刻失控，对象参数便于后续扩展且调用点只一处；
- **不改 `total` 语义**：`total` 始终是过滤后总数，页面「最近 N / 共 M 条」直接反映筛选结果。
