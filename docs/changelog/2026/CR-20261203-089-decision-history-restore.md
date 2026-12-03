# CR-20261203-089 · 复核历史服务端分页与「恢复到某条结论」

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-089 |
| 项目版本 | v0.56.0 → v0.57.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-085（复核决策历史表与时间线，留下「页面只展示最近 20 条、无分页、无恢复」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-085 落地了按次追加的 `finding_decisions`，但页面只拉最近 20 条、无分页，历史一多就无法回看；
同时「历史」只是只读流水，复核人发现自己误驳回时只能手工再点一次采纳并重写意见，
既容易抄错，也无法证明「这次结论是从哪条历史恢复来的」。

本条补两件事：

1. **服务端分页**：审查页「复核记录」按 10 条一页翻页，总数与页码可见；
2. **恢复到某条历史结论**：按历史行重写当前风险项状态与意见，并追加一条带 `restored_from` 的恢复记录，
   既有历史一行不删。

## 2. 变更内容

**2.1 数据模型与迁移**

- [models.py](../../../src/idca/platform/models.py)：`FindingDecision` 新增 `restored_from`（`String(36)`，默认空串），
  记录本次恢复来源的历史行 ID；普通复核为空串；
- 迁移 [0025_decision_restore.py](../../../alembic/versions/0025_decision_restore.py)：给 `finding_decisions` 加列，
  `down_revision = "0024_classification_rules"`，`downgrade` 删列。

**2.2 恢复服务**

[service.py](../../../src/idca/domains/reviews/service.py) 新增 `restore_decision(tenant_id, review_id, decision_id, user_id, user_email)`：

- 历史行必须属于该审查与当前租户，否则 `NotFoundError`（404）；
- 目标风险项必须仍存在：重跑审查会重建风险项，旧历史指向的 `finding_id` 已不存在时抛
  `AppError("该风险项已因重跑被重建，无法恢复历史结论")`（400）；
- 按历史行重写 `Finding.status / decision_note / decided_by / decided_at`，并追加一条同结论、同意见、
  `restored_from=原历史行 ID`、操作者为当前用户的新历史；
- 不修改、不删除任何既有历史行，提交后返回最新审查详情。

**2.3 接口**

[reviews.py](../../../src/idca/api/routers/reviews.py) 新增：

```
POST /api/v1/reviews/{review_id}/decisions/{decision_id}/restore    权限 review:decide
```

- 返回刷新后的 `ReviewRead`，前端可直接整体替换；
- 写审计 `finding_decision_restored`（`review_id`、`decision_id`）；
- [schemas.py](../../../src/idca/api/schemas.py) 的 `FindingDecisionRead` 增加 `restored_from`。

**2.4 归档快照**

[archive.py](../../../src/idca/domains/reviews/archive.py) 的 `decisions` 条目补 `restored_from`，
归档能回答「这条结论是不是从历史恢复来的」。

**2.5 前端**

[page.tsx](../../../apps/web/src/app/reviews/[id]/page.tsx)：

- 「复核记录」改服务端分页：`HISTORY_PAGE_SIZE = 10`，显示「共 N 条 · 每页 10 条 · 最近在前」，
  超过一页出现「上一页 / 下一页」与「第 x / y 页」；
- 宽屏表格新增「操作」列：风险项仍在时显示「恢复」，`restored_from` 非空的历史在操作者后标「· 恢复记录」，
  风险项已被重跑重建时显示「已重建」；窄屏卡片对应「恢复此结论」按钮；
- 恢复成功后刷新当前页、同步选中风险项与复核意见输入框，并把恢复结果写回审查详情；
- 恢复失败（如风险项已重建）在区块内以红色文案提示，不打断页面其它操作；
- 采纳/驳回（含批量）成功后回到第 1 页重新拉取。

[api.ts](../../../apps/web/src/lib/api.ts) 新增 `restoreFindingDecision`，`listFindingDecisions` 支持 `limit/offset`；
[types.ts](../../../apps/web/src/lib/types.ts) 的 `FindingDecision` 补 `restored_from`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/service.py`、`api/routers/reviews.py`、`api/schemas.py`、`platform/models.py`、`domains/reviews/archive.py`、前端审查页与 API 封装 |
| 接口 API | 是 | 新增恢复接口；`/decisions` 返回体新增 `restored_from` 字段（只增不改） |
| 数据模型/迁移 | 是 | 迁移 0025 给 `finding_decisions` 加 `restored_from`（默认空串，可空历史自动补齐） |
| 配置/环境变量 | 否 | 无新增配置 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 是 | 部署需执行 `alembic upgrade head` |
| 权限/安全 | 是 | 恢复沿用 `review:decide`；租户与审查归属双重校验；写审计 |

## 4. 兼容性与迁移

- 新列带服务端默认值空串：历史行无需回填，旧接口消费方可忽略新字段；
- `POST /reviews/{id}/decisions` 批量复核语义不变；
- 恢复是「追加 + 重写当前状态」，不改变历史的只增语义；重跑重建风险项后旧历史仍可查，只是不可恢复；
- 前端对旧后端（无分页参数）仍可用：`limit/offset` 为查询参数，旧后端会忽略并返回默认分页。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**253 passed + 6 skipped**（基线 249 + 4 项新增）；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移；
- `npx tsc --noEmit`（`apps/web`）：通过。

**5.2 新增用例（[test_finding_decisions.py](../../../tests/test_finding_decisions.py)）**

| 用例 | 断言 |
| --- | --- |
| `test_restore_decision_applies_and_appends_history` | 恢复驳回结论后风险项状态/意见被写回；历史 +1 且 `restored_from` 指向原行；审计 `finding_decision_restored` |
| `test_restore_rejects_unknown_or_foreign_decision` | 不存在的决策 ID、跨租户审查均 404 |
| `test_restore_refuses_rebuilt_finding` | 重跑重建风险项后恢复返回 400，历史行仍在 |
| `test_decision_history_pagination` | `limit/offset` 生效、总数正确、时间倒序稳定 |

**5.3 浏览器验收**

临时库种一份带 13 条历史的审查，puppeteer 跑真实页面：

- 首屏「共 13 条 · 第 1 / 2 页」；点「下一页」到第 2 / 2 页，再回第 1 页；
- 点第二条历史的「恢复」（驳回结论）后变为「共 14 条」，首行出现「· 恢复记录」，复核意见回填为历史意见；
- 接口复核：`GET /reviews/{id}` 对应风险项 `status=rejected`、`decision_note` 与历史一致，最新历史 `restored_from` 非空；
- 1440 / 1280 / 1024 / 768 / 390 五档均无横向溢出，控制台除未登录时的预期 401 外无报错。

## 6. 回滚方案

1. 代码层：`git revert <本 CR 提交>`；
2. 数据层：`alembic downgrade 0024_classification_rules`（删除 `restored_from` 列，历史行本身保留）；
3. 前端回退后恢复按钮消失，历史仍只读展示，不影响既有结论。

## 7. 遗留与下一步

- 恢复只能逐条操作，无批量恢复与「恢复预览（差异对比）」；
- 风险项被重跑重建后历史不可恢复（`finding_id` 不重映射），只能人工照抄意见；
- 历史仍无按结论/操作者/时间筛选，页大小固定 10 条，无页码跳转；
- 恢复不校验历史结论是否已过期（例如规则集升级后同一规则语义变化），完全依赖复核人判断；
- 历史与当前状态仍是两份数据，`Finding` 上只有最后一次状态，无「当前结论来自哪条历史」的反向指针；
- 批量恢复、撤销恢复（把恢复本身再回滚）未做。

## 8. 决策记录

- **恢复 = 追加一条恢复记录，而不是改历史**：历史是审计证据，任何「改历史」都会破坏可追溯性；
- **重跑重建后拒绝恢复**：`finding_id` 已换新，硬套旧结论会把结论写到错误的风险项上，宁可报错让人工处理；
- **恢复写审计**：恢复会改变对外可见的复核结论，必须能回答「谁在什么时候把结论退回到哪一条」；
- **分页放服务端**：历史会随复核次数线性增长，前端切片无法控制传输量；
- **页大小固定 10 条**：与项目其它列表一致，先满足可用，不引入页大小切换。
