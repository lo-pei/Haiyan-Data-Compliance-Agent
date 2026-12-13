# CR-20261213-291 · 产品复核意见支持「忽略」标记

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-291 |
| 项目版本 | v0.250.0 → v0.251.0 |
| 变更类型 | feat（产品审查：复核意见忽略） |
| 日期 | 2026-12-13 |
| 责任人 | A（产品审查体验） |
| 关联里程碑 | M1 内测 · 产品审查可用性 |
| 关联 CR | CR-20261203-191（产品审查）；CR-20261210-200（单条已处理）；CR-20261213-288（按 run 批量已处理） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

复核意见此前只有「已处理」一种人工标记，对于确认无需处理的意见（例如已人工核实为误报）只能放着不标记，导致列表里长期处于「未处理」，也拉低报告里「已处理 / 总数」的比例。本条新增「忽略」标记，与「已处理」并列，让复核人员可以明确表达「已看过、无需动作」。

## 2. 变更内容

**2.1 数据模型与迁移**

- 迁移 `0068_product_reviewer_note_ignored`：给 `product_reviewer_notes` 增加 `ignored_at`（可空时间）与 `ignored_by`（默认空串，120 字符）。
- `src/idca/platform/models.py`：`ProductReviewerNote` 同步新增两列。

**2.2 后端**

- `src/idca/domains/compliance/product.py`：
  - 新增 `ignore_notes(tenant_id, product_id, note_ids, actor_email)`：ID 去重、空列表 `ValueError`、整批查询校验租户 + 产品（任一缺失 404）、未忽略的统一写 `ignored_at/by`（幂等，保留首次时间）、一次提交；
  - 报告复核意见区：统计拆为「已处理 / 已忽略 / 共 N 条」，单条状态优先级为「已忽略 → 已处理 → 未处理」；已忽略不再计入已处理。
- `src/idca/api/schemas.py`：`ProductReviewerNoteRead` 增加 `ignored_at` / `ignored_by`；新增 `ProductReviewerNoteIgnoreBatchRequest`（`note_ids` 1–100）。
- `src/idca/api/routers/product_reviews.py`：新增 `POST /product-reviews/{id}/reviewer-notes/ignore-batch`（`review:write`），返回更新后的意见列表，写审计 `product_reviewer_notes_ignored`（note_ids、run_ids、count）。
- `tests/test_product_reviews_api.py`：新增 `test_reviewer_notes_batch_ignore`（成功、幂等、空列表 422、未知 ID 整批 404、报告展示、审计）；同步更新报告计数断言为新口径。

**2.3 前端**

- `apps/web/src/lib/types.ts`：`ProductReviewerNote` 增加 `ignored_at` / `ignored_by`。
- `apps/web/src/lib/api.ts`：新增 `ignoreProductReviewerNotes(productId, noteIds)`。
- `apps/web/src/app/product-review/page.tsx`：
  - 每条未处理意见在「标记已处理」旁新增「忽略」；
  - 每个 run 的批量区新增「本 run 全部忽略（N）」，与批量已处理互斥禁用；
  - 已忽略的意见显示「已忽略 · 操作者 · 时间」，且不再计入批量按钮的待处理数。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | product 领域层、API schema / router、`/product-review` 页面 |
| 接口 API | 是 | 新增忽略批量端点；详情响应增加两个字段 |
| 数据模型/迁移 | 是 | 迁移 0068 给 `product_reviewer_notes` 加两列 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本迁移 |
| 权限/安全 | 否 | 仍为 `review:write`；跨租户/跨产品统一 404 |
| 审计 | 是 | 新增 `product_reviewer_notes_ignored`，只记 ID 与计数 |

## 4. 兼容性与迁移

- 迁移只加可空列与带默认值的非空列，存量数据无需回填；
- 详情接口新增字段为增量，旧调用方不受影响；
- 报告「意见处理」行由「已处理 X / N 条」改为「已处理 X / 已忽略 Y / 共 N 条」，属于展示口径变化；
- 忽略与已处理互相独立，页面优先展示「已忽略」，后端不做互斥校验（重复操作幂等）；
- 回滚：`alembic downgrade 0067_cross_border_versions` 回退两列，再 revert 本 CR 提交并重新部署。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_product_reviews_api.py -q`：19 passed（41.64s）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：786 passed, 6 skipped（693.77s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/product-review` 9.09 kB / First Load 121 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 单条意见忽略 | 200，`ignored_at/by` 写入 |
| 重复忽略同一批 | 时间保持首次值（幂等） |
| `note_ids` 为空 | 422 |
| 含未知 ID | 404，整批不修改 |
| 报告 | 显示「已处理 0 / 已忽略 1 / 共 1 条」与「已忽略 · 操作者 · 时间」 |
| 审计 | `product_reviewer_notes_ignored` 含 count |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据），前端以类型检查与生产构建验证；
- 无「撤销忽略」入口（与「已处理」一致，只追加不撤销）；
- 忽略与已处理可同时存在，页面只展示忽略状态。

## 6. 回滚方案

1. `alembic downgrade 0067_cross_border_versions` 删除两列；
2. `git revert <本 CR 提交>` 并重新部署后端与前端；
3. 已写入数据随列删除一并丢失，无额外清理。

## 7. 遗留与下一步

- 无撤销、无忽略原因与备注；
- 报告已拆分已处理/已忽略计数，但列表摘要与统计接口尚未暴露忽略数；
- 下一步按 STATE §7 继续挑小步 CR（法规问答会话多轮、整改与事件联动等）。

## 8. 决策记录

1. **独立两列而非单状态枚举**：与既有 `acknowledged_*` 迁移方式一致，避免改动存量语义；
2. **忽略优先展示**：同一条意见若先处理后忽略，页面与报告以忽略为准，符合「最终无需动作」的实际含义；
3. **仅提供批量端点**：单条忽略复用批量端点（1 条），与前端按 run 的操作模型一致，减少接口面。
