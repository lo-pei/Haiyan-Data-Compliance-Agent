# CR-20261213-258 · 产品审查列表按结论与取证状态筛选

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-258 |
| 项目版本 | v0.217.0 → v0.218.0 |
| 变更类型 | feat（产品审查列表：结论/取证维度筛选） |
| 日期 | 2026-12-13 |
| 责任人 | A（产品审查） |
| 关联里程碑 | M1 内测 · 产品审查可用性 |
| 关联 CR | CR-219（列表状态/标题筛选）；CR-224（筛选/页码入 URL）；CR-246（页大小）；CR-198（留存清理） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

产品审查列表已支持状态与标题关键词筛选（CR-219），但 STATE §7 记录的「无结论/取证状态维度筛选」仍是空白：想只看「发现高风险项」或「取证失败」的记录，只能逐页翻。

本条给列表补上结论（verdict）与取证（fetch_status）两个服务端筛选维度，并与既有筛选、页码、页大小一起写入地址栏。

## 2. 变更内容

- 后端：
  - `domains/compliance/product.py` 的 `list_products` 新增可选 `verdict`（`is not None` 判断，空串代表「结论未定稿」）与 `fetch_status`，与租户/状态/关键词条件并列，`total` 同条件；
  - `GET /api/v1/product-reviews` 新增 `verdict`（`high_risk|attention|no_issue|pending`）与 `fetch_status`（`ok|failed|skipped`）查询参数，非法值 422；`pending` 在路由层映射为 `verdict=""`，供页面筛出未定稿/失败记录。
- 前端：
  - `lib/api.ts` 的 `listProductReviews` 筛选对象新增 `verdict` / `fetchStatus`（后者拼为 `fetch_status`）；
  - 产品审查页新增「结论」「取证」两个下拉：结论含未定稿、取证含未抓取；与状态一起即时生效、回第 1 页；
  - `readProductListState` 读取 `verdict` / `fetch` 并做白名单校验，回写地址栏（非默认才写）；重置筛选一并清空；空态文案覆盖新筛选项。
- 测试：`tests/test_product_reviews_api.py` 新增 `test_list_filters_by_verdict_and_fetch`（直接落三条记录：高风险/需关注/未定稿+取证失败；验证单维、组合、未定稿映射与非法值 422）。
- 无迁移、无新增配置、无权限变化。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | `GET /product-reviews` 新增可选 `verdict` / `fetch_status`，向后兼容；非法值 422 |
| 前端 | 产品审查列表可按结论与取证筛选，筛选/页码/页大小经地址栏恢复 |
| 数据库 | 无迁移（仅查询条件，`verdict` 无索引，数据量小可接受） |
| 配置与运维 | 无新增 |
| 权限/安全 | 不变（仍为 `review:read`、租户内） |
| 审计 | 不变（列表读取不写审计） |

## 4. 兼容性与迁移

- 不带新参数时行为与旧版一致；
- `verdict=pending` 是页面约定值，等价于 `ProductReview.verdict == ""`；其余取值精确匹配；
- 地址栏参数：`verdict`（结论）与 `fetch`（取证），非法值回落「全部」并在回写中清理；
- 回滚：revert 本 CR 提交，前端两个下拉消失、后端回到无新参数的签名。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests\test_product_reviews_api.py -q`：**16 passed**（含新增用例）；
- `.venv\Scripts\python.exe -m ruff check src/idca/domains/compliance/product.py src/idca/api/routers/product_reviews.py tests/test_product_reviews_api.py`：All checks passed；
- `npm run typecheck`（`apps/web`）：通过；
- `npm run build`：通过（`/product-review` 7.93 kB / First Load 120 kB）；
- 全量 `.venv\Scripts\python.exe -m pytest -q`：**778 passed, 6 skipped**（697.85s；新增用例使总数由 777 增至 778）；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| `?verdict=high_risk` | 只返回高风险结论记录 |
| `?verdict=pending` | 只返回结论未定稿（含失败）记录 |
| `?fetch_status=failed` | 只返回取证失败记录 |
| `verdict=attention&fetch_status=ok` | 两条件同时生效 |
| `?verdict=bogus` / `?fetch_status=bogus` | 422 |
| 页面切换结论/取证下拉 | 回第 1 页重查，地址栏写入 `verdict`/`fetch` |
| 点「重置」 | 四项筛选清空、地址栏参数移除 |
| 无命中 | 空态提示「可调整状态、结论、取证或产品名称」 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；接口行为由测试覆盖，页面交互为代码路径核对 + 类型检查与构建通过。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重新构建前端并重启 API；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- 结论筛选为精确枚举，不支持多选；
- `verdict` 未加索引，数据量大时组合筛选的 `count` 可能变慢，留待真实规模验证；
- 产品列表仍无页码跳转；
- 未增加「复核状态」筛选（`reviewer_status`），如有需要可另起一条。

## 8. 决策记录

1. **`pending` 作为「未定稿」的对外取值**：数据库用空串表示未定稿，不能让调用方传空串筛选（与「不传」无法区分），路由层用 `pending` 映射到 `verdict == ""`，语义与页面下拉一致。
2. **服务层用 `is not None` 判断 verdict**：空串是有效筛选值，不能沿用 `if verdict:` 的 truthy 判断。
3. **前端参数名用 `fetch`**：与详情字段 `fetch_status` 区分，地址栏更短；读取时仍做白名单校验。
