# CR-20261213-288 · 产品复核意见支持按 run 批量标记已处理

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-288 |
| 项目版本 | v0.247.0 → v0.248.0 |
| 变更类型 | feat（产品审查：复核意见批量处理） |
| 日期 | 2026-12-13 |
| 责任人 | A（产品审查体验） |
| 关联里程碑 | M1 内测 · 产品审查可用性 |
| 关联 CR | CR-192（独立复核）；CR-200（单条已处理标记）；CR-203（报告处理状态）；CR-285（run 对比） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

独立复核意见已支持逐条「标记已处理」，但每次 run 可能有 3–5 条意见，逐条点击成本高；STATE §7 记录「无批量标记」。本条增加按 run 批量标记，保留单条能力与幂等语义。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/compliance/product.py`：新增 `acknowledge_notes(tenant_id, product_id, note_ids, actor_email)`：
  - ID 去重、空列表 `ValueError`；
  - 一批查询校验归属（租户 + 产品），任一不存在/跨产品 → `NotFoundError("复核意见不存在")`，整批不落；
  - 未处理的统一写 `acknowledged_at` / `acknowledged_by`，已处理的保持首次时间（幂等），一次提交。
- `src/idca/api/schemas.py`：新增 `ProductReviewerNoteAckBatchRequest`（`note_ids` 1–100）。
- `src/idca/api/routers/product_reviews.py`：新增 `POST /product-reviews/{id}/reviewer-notes/acknowledge-batch`（`review:write`），返回更新后的意见列表，写审计 `product_reviewer_notes_acknowledged`（note_ids、run_ids、count）。
- `tests/test_product_reviews_api.py`：新增 `test_reviewer_notes_batch_acknowledge`，覆盖批量成功、重复 ID 去重、幂等、空列表 422、含未知 ID 整批 404 且合法记录不改、审计。

**2.2 前端**

- `apps/web/src/lib/api.ts`：新增 `acknowledgeProductReviewerNotes(productId, noteIds)`。
- `apps/web/src/app/product-review/page.tsx`：
  - 每个 run 的折叠区在存在未处理意见时显示「本 run 全部标记已处理（N）」；
  - 只提交该 run 内 `acknowledged_at` 为空的意见 ID，成功后重新拉取详情；
  - 批量与单条标记互斥禁用，失败在详情区显示错误。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | product 领域层、API schema / router、`/product-review` 页面 |
| 接口 API | 是 | 新增批量标记端点（单条端点保留） |
| 数据模型/迁移 | 否 | 复用 `acknowledged_at` / `acknowledged_by`，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本部署 |
| 权限/安全 | 否 | 仍为 `review:write`；跨租户/跨产品统一 404 |
| 审计 | 是 | 新增 `product_reviewer_notes_acknowledged`，只记 ID 与计数 |

## 4. 兼容性与迁移

- 单条标记接口与报告中的处理计数不变；
- 批量标记不改变主结论，也不删除意见；
- 已处理幂等：重复批量不会刷新首次处理时间与处理人；
- 回滚：revert 本 CR 提交并重新部署，页面回到逐条标记。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_product_reviews_api.py -q -k "acknowledge"`：2 passed；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：784 passed, 6 skipped（686.86s）；
- `.venv\Scripts\python.exe -m ruff check`（改动文件）：All checks passed；
- `npm run typecheck`：通过；`npm run build`：通过（`/product-review` 8.93 kB / First Load 121 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 两条未处理意见一次提交（含重复 ID） | 返回 2 条，均已处理，处理人为当前用户 |
| 重复提交同一批 | 时间与处理人保持首次值（幂等） |
| `note_ids` 为空 | 422 |
| 含未知 ID | 404，同批合法记录不被修改 |
| 页面点击「本 run 全部标记已处理」 | 只提交未处理项，成功后按钮消失、计数更新 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；前端以类型检查与生产构建验证；
- 无「忽略」标记与跨 run 批量处理（可按 run 逐个操作）。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更需回滚；
3. 已写入的已处理标记保留，单条接口仍可读取。

## 7. 遗留与下一步

- 仍无「忽略」与跨 run 批量标记；
- 批量标记不校验意见是否已过时（run 之后主结论可能变化）；
- 下一步按 STATE §7 继续挑小步 CR（事件通知通道、法规问答会话多轮等）。

## 8. 决策记录

1. **按 run 提交而非全部**：页面以 run 为操作单元，按 run 批量最符合复核场景；
2. **整批校验后一次提交**：与法规来源批量确认一致，避免部分成功；
3. **幂等保留首次处理人**：重复操作不覆盖审计语义。
