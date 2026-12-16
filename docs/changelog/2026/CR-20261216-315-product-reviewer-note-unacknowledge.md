# CR-20261216-315 · 复核意见「已处理」撤销

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261216-315 |
| 项目版本 | v0.274.0 → v0.275.0 |
| 变更类型 | feat（产品审查：复核意见已处理标记可撤销） |
| 日期 | 2026-12-16 |
| 责任人 | A（产品审查） |
| 关联里程碑 | M1 内测 · 产品审查 |
| 关联 CR | CR-20261213-288（批量已处理）、CR-20261216-313（撤销忽略） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

「已处理」与「忽略」此前都只能单向设置：忽略的撤销已由 CR-313 补齐，已处理仍是单向。误标已处理的意见不会回到待处理视图，复核清单的完整性依赖人工记忆。本条补上撤销已处理，让两种标记都具备双向操作且互不影响。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/compliance/product.py`：新增 `unacknowledge_notes(tenant_id, product_id, note_ids)`——整批校验（未知/跨租户/跨产品 404、空列表 ValueError），只对已处理的行清空 `acknowledged_at`/`acknowledged_by`，未处理的幂等跳过，一次提交；行上不留撤销人（操作留痕见审计）。
- `src/idca/api/routers/product_reviews.py`：新增 `POST /product-reviews/{id}/reviewer-notes/unacknowledge-batch`（`review:write`）：请求模型 `ProductReviewerNoteUnacknowledgeBatchRequest`（`note_ids` 1–100）；审计 `product_reviewer_notes_unacknowledged`（product_review_id、note_ids、run_ids、count）。
- `tests/test_product_reviews_api.py`：新增 `test_reviewer_notes_batch_unacknowledge`，覆盖清空标记与 `acknowledged_by`、幂等、空列表 422、含未知 ID 整批 404、「忽略」不受撤销影响、报告统计「已处理 0 / 已忽略 1」与审计。

**2.2 前端**

- `apps/web/src/lib/api.ts`：新增 `unacknowledgeProductReviewerNotes`。
- `apps/web/src/app/product-review/page.tsx`：已处理意见行新增「撤销已处理」（按意见记录忙状态，与已处理/忽略按钮互斥禁用），成功后重拉详情。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 产品审查领域、接口、产品审查页 |
| 接口 API | 是 | 新增撤销已处理端点（只增） |
| 数据模型/迁移 | 否 | 复用 `acknowledged_at`/`acknowledged_by` 两列，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端与前端版本部署 |
| 权限/安全 | 是 | `review:write` |
| 审计 | 是 | 新增 `product_reviewer_notes_unacknowledged` |

## 4. 兼容性与迁移

- 新端点只增，旧客户端无感知；
- 撤销只清空处理标记：忽略与已处理互相独立；
- 回滚：revert 本 CR 提交并重新部署，无数据影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `uv run pytest tests/test_product_reviews_api.py -q`：21 passed（含新增 1 项）；
- `uv run ruff check .`、`npx tsc --noEmit`：通过；
- 全量回归见 §5.3。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 已处理 → 撤销 | 200，`acknowledged_at` 为空、`acknowledged_by` 为空字符串 |
| 重复撤销 | 幂等，不报错 |
| 空列表 / 含未知 ID | 422 / 整批 404 |
| 先忽略再撤销已处理 | 忽略标记保留、处理标记清空 |
| 报告统计 | 「已处理 0 / 已忽略 1 / 共 1 条」 |
| 审计 | `product_reviewer_notes_unacknowledged` 记 count 与 product_review_id |

**5.3 全量回归**

```text
uv run pytest -q
→ 798 passed, 6 skipped（v0.274.0 基线 797 + 本 CR 新增 1 项）
```

**5.4 浏览器与构建**

- `npm run build` 通过；
- 预览环境：已处理意见行出现「撤销已处理」，点击后回到待处理、可再次「标记已处理 / 忽略」；console 无错误。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更。

## 7. 遗留与下一步

- 撤销均为单条入口，无「本 run 全部撤销已处理/忽略」；
- 两种标记仍无原因字段，也无标记历史（仅审计可还原）。

## 8. 决策记录

1. **与 CR-313 完全同形**：同样的整批端点结构、幂等语义与审计字段，前端同一套忙状态与按钮风格——降低认知成本，两个撤销路径不会漂移。
2. **撤销清空标记而不记撤销人**：`acknowledged_by` 语义是「谁处理了它」；操作者通过审计还原，与撤销忽略一致。
3. **两边互不影响**：已处理与忽略是两个独立维度（处理过 / 决定不看），撤销其中一边不清除另一边，报告统计分别计数。