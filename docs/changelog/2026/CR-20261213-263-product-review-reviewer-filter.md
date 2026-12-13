# CR-20261213-263 · 产品审查列表按复核状态筛选

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-263 |
| 项目版本 | v0.222.0 → v0.223.0 |
| 变更类型 | feat（产品审查列表：复核状态筛选） |
| 日期 | 2026-12-13 |
| 责任人 | A（产品审查） |
| 关联里程碑 | M1 内测 · 产品审查可用性 |
| 关联 CR | CR-258（结论/取证筛选）；CR-219（状态/关键词筛选）；CR-192 / CR-200（独立复核） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

产品审查列表在 CR-258 补齐了结论与取证筛选，但 STATE §7 记录的「无复核状态维度筛选」仍在：想找「复核失败」或「尚未复核」的记录只能逐页看。本条补上 `reviewer_status` 维度（none / ok / failed）。

## 2. 变更内容

- 后端：
  - `domains/compliance/product.py` 的 `list_products` 新增可选 `reviewer_status`，与租户/状态/关键词/结论/取证条件并列，`total` 同条件；
  - `GET /api/v1/product-reviews` 新增 `reviewer_status`（`none|ok|failed`）查询参数，非法值 422。
- 前端：
  - `lib/api.ts` 的 `listProductReviews` 筛选对象新增 `reviewerStatus`（拼为 `reviewer_status`）；
  - 产品审查页新增「复核」下拉（尚未复核 / 复核完成 / 复核失败），与既有筛选一起即时生效、回第 1 页；
  - `readProductListState` 读取 `reviewer` 并做白名单校验，回写地址栏（非默认才写）；重置筛选一并清空；空态文案覆盖新筛选项。
- 测试：`tests/test_product_reviews_api.py` 新增 `test_list_filters_by_reviewer_status`（三条记录分别 none/ok/failed，验证单维、与结论组合、非法值 422）。
- 无迁移、无新增配置、无权限变化。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | `GET /product-reviews` 新增可选 `reviewer_status`，向后兼容；非法值 422 |
| 前端 | 产品审查列表可按复核状态筛选，筛选/页码/页大小经地址栏恢复 |
| 数据库 | 无迁移（仅查询条件） |
| 配置与运维 | 无新增 |
| 权限/安全 | 不变（仍为 `review:read`、租户内） |
| 审计 | 不变（列表读取不写审计） |

## 4. 兼容性与迁移

- 不带新参数时行为与旧版一致；
- 地址栏参数为 `reviewer`（与字段名区分），非法值回落「全部」并在回写中清理；
- 回滚：revert 本 CR 提交，前端下拉消失、后端回到无新参数的签名。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests\test_product_reviews_api.py -q`：**17 passed**（含新增用例）；
- `.venv\Scripts\python.exe -m ruff check ...`：All checks passed；
- `npm run typecheck`（`apps/web`）：通过；
- `npm run build`：通过（`/product-review` 8.05 kB / First Load 120 kB）；
- 全量 `.venv\Scripts\python.exe -m pytest -q`：**779 passed, 6 skipped**（693.80s；新增用例使总数由 778 增至 779）；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| `?reviewer_status=ok` | 只返回复核完成的记录 |
| `?reviewer_status=failed` | 只返回复核失败的记录 |
| `?reviewer_status=none` | 只返回尚未复核的记录 |
| `reviewer_status=failed&verdict=attention` | 两条件同时生效 |
| `?reviewer_status=bogus` | 422 |
| 页面切换「复核」下拉 | 回第 1 页重查，地址栏写入 `reviewer` |
| 点「重置」 | 五项筛选清空、地址栏参数移除 |
| 无命中 | 空态提示「可调整状态、结论、取证、复核或产品名称」 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；接口行为由测试覆盖，页面交互为代码路径核对 + 类型检查与构建通过。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重新构建前端并重启 API；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- 复核状态筛选为精确枚举，不支持多选；
- `reviewer_status` 未加索引；
- 产品列表仍无页码跳转；
- 复核意见的「已处理」状态筛选仍无（run 内折叠展示，不参与列表筛选）。

## 8. 决策记录

1. **地址栏参数用 `reviewer`**：与 `fetch` 前缀风格一致，避免 `reviewer_status` 冗长；读取时做白名单校验。
2. **不做「已复核」合并口径**：`ok` / `failed` 分开，便于直接筛出失败记录补跑；合并筛选需要新取值，留待真实需求。
