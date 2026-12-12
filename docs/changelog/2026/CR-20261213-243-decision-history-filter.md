# CR-20261213-243 · 复核历史支持按结论筛选

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-243 |
| 项目版本 | v0.202.0 → v0.203.0 |
| 变更类型 | feat（复核历史：可按结论过滤） |
| 日期 | 2026-12-13 |
| 责任人 | A（复核与报告） |
| 关联里程碑 | M1 内测 · 人工复核可追溯 |
| 关联 CR | CR-187 / CR-188（复核历史与分页）；CR-218（批量恢复）；CR-234 / CR-237（同类筛选口径） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

复核历史在每次采纳/驳回时追加一行，重跑审查也不覆盖；一个问题较多的文档累积几十上百条后，只能按时间倒序翻页，无法只看驳回记录来追溯争议。STATE §7 已记录「历史无按结论/操作者/时间筛选」。

本条先补按结论筛选（采纳 / 驳回），操作者与时间筛选留待后续。

## 2. 变更内容

- 后端：
  - `domains/reviews/service.py` 的 `list_decisions` 新增可选 `decision`，作为查询与计数的同一条件；
  - `GET /api/v1/reviews/{id}/decisions` 新增 `decision`（`accepted|rejected`）查询参数，`Query(pattern=...)` 白名单校验，非法值 422。
- 前端：
  - `lib/api.ts` 的 `listFindingDecisions` 支持结论参数并统一用 `URLSearchParams` 拼查询串；
  - 审查详情「复核记录」标题栏新增结论下拉（全部 / 采纳 / 驳回），切换后回第 1 页、清空勾选；
  - 空态区分「尚无复核记录」与「当前结论筛选下没有复核记录」；
  - 结论筛选为本地状态（不入 URL、不写 sessionStorage），刷新回到「全部」；页码仍按审查持久化到 sessionStorage（既有行为）。
- 测试：`tests/test_finding_decisions.py` 新增 `test_decision_history_filter`（3 条记录按结论过滤、筛选 + 分页同条件、非法值 422）。
- 无迁移、无新增配置、无权限变化。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | `GET /api/v1/reviews/{id}/decisions` 新增可选 `decision`，向后兼容；非法值 422 |
| 前端 | 审查详情「复核记录」可按结论筛选 |
| 数据库 | 无迁移 |
| 配置与运维 | 无新增 |
| 权限/安全 | 不变（仍为 `review:read`、租户内） |
| 审计 | 不变（读取历史不写审计） |
| 规则 DSL / Prompt | 无 |

## 4. 兼容性与迁移

- 不带 `decision` 时行为与旧版一致；
- 恢复历史结论、单条/批量复核后的列表刷新仍沿用当前结论筛选，页码越界自动钳到最后一页；
- 回滚：revert 本 CR 提交，前端下拉消失，后端忽略未知参数前的行为恢复为无筛选签名。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests\test_finding_decisions.py -q`：**14 passed**（含新增 `test_decision_history_filter`）；
- 全量 `.venv\Scripts\python.exe -m pytest -q`：**776 passed + 6 skipped**（563.22 秒；较上轮 +1 为新增 `test_decision_history_filter`）；
- `.venv\Scripts\python.exe -m ruff check .`：All checks passed；
- `npm run typecheck`（`apps/web`）：通过；
- `npm run build`：通过（`/reviews/[id]` 9.9 kB / First Load 121 kB）；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 不带 `decision` | 全部历史，行为与旧版一致 |
| `?decision=accepted` | 只返回采纳记录，`total` 为筛选后条数 |
| `?decision=rejected` | 只返回驳回记录 |
| `?decision=accepted&limit=1&offset=1` | 第二页仍为采纳记录，`total` 为筛选后总数 |
| `?decision=maybe` | 422（白名单） |
| 页面切换「采纳 / 驳回」 | 回第 1 页、勾选清空、空态区分筛选无命中 |
| 恢复某条历史后 | 列表按当前结论筛选刷新，页码越界钳制到最后一页 |
| 刷新页面 | 结论筛选回到「全部」，页码按 sessionStorage 保持 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；接口行为已由测试覆盖，页面交互为代码路径核对 + 类型检查与构建通过。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重新构建前端并重启 API；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- 历史仍无按操作者与时间筛选；
- 结论筛选不入 URL，刷新回到全部；
- 历史页大小固定 10 条、无页码跳转；
- 批量恢复只覆盖当前页勾选，不跨页。

## 8. 决策记录

1. **白名单用 `Query(pattern=...)`**：与其它枚举筛选一致，非法值 422，不静默忽略。
2. **筛选只加在读取条件**：写入、恢复与批量恢复逻辑不变，历史仍只追加不修改。
3. **前端筛选为本地状态**：历史区已有「页码存 sessionStorage」的约定；结论筛选属临时视图，不扩大 URL 状态面，也避免刷新后出现「地址栏有参数但控件不在当前视图」的歧义。
4. **切换筛选清空勾选**：勾选只对当前结果有意义，跨筛选保留容易误恢复。
