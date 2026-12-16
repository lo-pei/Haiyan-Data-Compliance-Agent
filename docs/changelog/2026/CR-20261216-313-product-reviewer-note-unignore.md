# CR-20261216-313 · 复核意见「忽略」撤销

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261216-313 |
| 项目版本 | v0.272.0 → v0.273.0 |
| 变更类型 | feat（产品审查：复核意见忽略标记可撤销） |
| 日期 | 2026-12-16 |
| 责任人 | A（产品审查） |
| 关联里程碑 | M1 内测 · 产品审查 |
| 关联 CR | CR-20261213-291（复核意见忽略标记）、CR-20261213-288（批量已处理） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

「忽略」标记上线后是单向的：误点忽略的意见无法恢复为待处理，只会从待处理视图中消失。本条新增撤销忽略的批量端点与页面入口，让忽略可以回退；「已处理」与「忽略」保持互相独立。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/compliance/product.py`：新增 `unignore_notes(tenant_id, product_id, note_ids)`——整批校验（未知/跨租户/跨产品 404、空列表 ValueError），只对已忽略的行清空 `ignored_at`/`ignored_by`，未忽略的幂等跳过，一次提交；行上不留撤销人（忽略标记回到干净状态，「谁撤销的」由审计记录）。
- `src/idca/api/routers/product_reviews.py`：新增 `POST /product-reviews/{id}/reviewer-notes/unignore-batch`（`review:write`）：新请求模型 `ProductReviewerNoteUnignoreBatchRequest`（`note_ids` 1–100）；审计 `product_reviewer_notes_unignored`（product_review_id、note_ids、run_ids、count）。
- `tests/test_product_reviews_api.py`：新增 `test_reviewer_notes_batch_unignore`，覆盖清空标记与 `ignored_by`、幂等、空列表 422、含未知 ID 整批 404、「已处理」不受撤销影响、报告统计「已处理 1 / 已忽略 0」与审计。

**2.2 前端**

- `apps/web/src/lib/api.ts`：新增 `unignoreProductReviewerNotes`。
- `apps/web/src/app/product-review/page.tsx`：已忽略意见行新增「取消忽略」（按意见记录忙状态，与已处理/忽略按钮互斥禁用），成功后重拉详情。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 产品审查领域、接口、产品审查页 |
| 接口 API | 是 | 新增撤销忽略端点（只增） |
| 数据模型/迁移 | 否 | 复用 `ignored_at`/`ignored_by` 两列，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端与前端版本部署 |
| 权限/安全 | 是 | `review:write` |
| 审计 | 是 | 新增 `product_reviewer_notes_unignored` |

## 4. 兼容性与迁移

- 新端点只增，旧客户端无感知；
- 撤销只清空忽略标记：忽略与已处理互相独立，撤销忽略不影响已处理状态；
- 回滚：revert 本 CR 提交并重新部署，无数据影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `uv run pytest tests/test_product_reviews_api.py -q`：20 passed（含新增 1 项）；
- `uv run ruff check .`：通过；
- `npx tsc --noEmit`：通过；
- 全量回归见 §5.4。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 忽略后撤销 | 200，`ignored_at` 为空、`ignored_by` 为空字符串 |
| 重复撤销 | 幂等，不报错 |
| 空列表 / 含未知 ID | 422 / 整批 404 |
| 先标记已处理再忽略再撤销 | `acknowledged_at` 保留、忽略标记清空 |
| 报告统计 | 「已处理 1 / 已忽略 0 / 共 1 条」 |
| 审计 | `product_reviewer_notes_unignored` 记 count 与 product_review_id |

**5.3 未覆盖**

- 撤销只按单条意见触发（页面无「本 run 全部撤销」入口）；撤销无二次确认；
- 忽略与已处理的相互独立沿用 CR-291 语义，未合并为互斥状态机。

**5.4 全量回归**

```text
uv run pytest -q
→ 797 passed, 6 skipped（v0.272.0 基线 796 + 本 CR 新增 1 项）
```

**5.5 浏览器与构建**

- `npm run build` 通过；
- 预览环境：已忽略意见行出现「取消忽略」，点击后标记清除回到待处理、可再次「忽略 / 标记已处理」；console 无错误。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更。

## 7. 遗留与下一步

- 已处理（acknowledged）仍无撤销——与忽略同一类需求，可作后续小步；
- 「本 run 全部撤销忽略」未提供；
- 忽略仍无原因字段。

## 8. 决策记录

1. **撤销清空标记而不记录撤销人**：`ignored_by` 的语义是「谁忽略了它」，撤销后忽略事实不存在，标签应回到干净状态；操作者通过审计 `product_reviewer_notes_unignored` 还原。
2. **与已经确立的批量端点同形**（1–100、整批校验、幂等）：前端单条撤销也走批量接口，保持一个写路径。
3. **独立请求模型而非复用忽略模型**：与既有 Ack/Ignore 各自建模的风格一致，未来两边字段可独立演进。