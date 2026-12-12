# CR-20261213-240 · 数据出境评估列表支持状态/路径筛选并写入地址栏

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-240 |
| 项目版本 | v0.199.0 → v0.200.0 |
| 变更类型 | feat（数据出境：列表可筛选、可还原） |
| 日期 | 2026-12-13 |
| 责任人 | A（数据出境） |
| 关联里程碑 | M1 内测 · 数据出境评估 |
| 关联 CR | CR-193（出境评估后端）；CR-194（前端页）；CR-237 / CR-238 / CR-239（同类 URL 状态口径） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

`/cross-border` 的评估记录只按创建时间倒序、固定每页 10 条，没有状态与判定路径筛选：评估一多，想只看草稿或只看「申报安全评估」的记录只能逐页翻。STATE §7 两条已知限制分别记录了「列表无筛选与页码跳转」与「前端列表无状态/路径筛选与页码跳转」。

本条把状态与判定路径筛选补到服务端（保证 total 与分页口径一致），并把筛选与页码写入地址栏，刷新与分享可还原。

## 2. 变更内容

- 后端：
  - `domains/compliance/cross_border.py` 的 `list_assessments` 新增可选 `status` / `route`，条件叠加在 `tenant_id` 之后，`total` 与列表查询同条件；
  - `GET /api/v1/cross-border` 新增 `status`（`completed|draft`）与 `route`（`security_assessment|standard_contract_or_certification|exempt|boundary`）两个可选查询参数，`Query(pattern=...)` 白名单校验，非法值 422；分页参数不变。
- 前端：
  - `lib/api.ts` 的 `listCrossBorder` 增加筛选参数并统一用 `URLSearchParams` 拼查询串；
  - `/cross-border` 列表头新增「状态」「判定路径」两个下拉，切换即回第 1 页；空态区分「还没有记录」与「没有符合筛选条件的评估」；
  - 新增 `readCrossBorderListState()`：`status` / `route` 白名单、`page`（非正整数回落第 1 页）；挂载后先恢复再发首次列表请求，非默认才写回地址栏（`replaceState` 不产生历史栈）；
  - 列表返回后按 `total` 计算最后一页，地址栏带来的越界页钳制到最后一页（无记录回第 1 页）；
  - 问卷模板与列表请求拆分：模板只拉一次，列表由筛选/页码驱动，模板加载与列表加载各有独立加载态。
- 测试：`tests/test_cross_border.py` 新增 `test_list_filters`（状态筛选、路径筛选、组合 + 分页同条件、非法枚举 422）。
- 无迁移、无新增配置、无权限变化。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | `GET /api/v1/cross-border` 新增可选 `status` / `route`，向后兼容；非法值 422 |
| 前端 | `/cross-border`：列表可按状态/路径筛选，筛选与页码可刷新、分享还原 |
| 数据库 | 无迁移 |
| 配置与运维 | 无新增 |
| 权限/安全 | 不变（仍为 `workflow:read`，租户过滤不变） |
| 审计 | 不变（列表读取不写审计） |
| 规则 DSL / Prompt | 无 |

## 4. 兼容性与迁移

- 不带 `status` / `route` 时列表行为与旧版一致（全部记录、按创建时间倒序）；
- 新增的枚举校验只影响非法值：旧调用方不会传这两个参数，不受影响；
- 前端报告导出按记录 id 请求，不受列表筛选影响；
- 回滚：revert 本 CR 提交，前端参数被忽略，后端回到无筛选签名。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests\test_cross_border.py -q`：**19 passed**（含新增 `test_list_filters`）；
- 全量 `.venv\Scripts\python.exe -m pytest -q`：**775 passed + 6 skipped**（555.97 秒；较上轮 +1 为新增 `test_list_filters`）；
- `.venv\Scripts\python.exe -m ruff check .`：All checks passed；
- `npm run typecheck`（`apps/web`）：通过；
- `npm run build`：通过（`/cross-border` 6.16 kB / First Load 118 kB）；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| `GET /cross-border`（无参数） | 全部记录，行为与旧版一致 |
| `?status=draft` | 只返回草稿，`total` 与筛选同条件 |
| `?route=exempt` | 只返回判定为豁免的记录 |
| `?status=completed&route=exempt&limit=1` | 组合条件 + 分页，返回项均满足两个条件 |
| `?status=done` / `?route=unknown` | 422（查询参数白名单） |
| 页面默认进入 | 两个下拉为「全部」，第 1 页 |
| 页面切换状态/路径 | 回第 1 页重查，地址栏写入 `status` / `route` |
| `?status=draft&route=exempt&page=2` | 恢复筛选与页码；越界时钳到最后一页 |
| 空结果 | 文案区分「还没有记录」与「没有符合筛选条件的评估」 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；列表筛选属服务端过滤，接口行为已由测试覆盖，页面交互为代码路径核对 + 类型检查与构建通过。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重新构建前端并重启 API（后端查询参数与前端筛选一并消失）；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- 列表仍无页码跳转与页大小切换（固定每页 10 条）；
- 草稿记录不显示「待补几项」，需要进详情才能看到缺失清单；
- 结果页仍无「复制结论 / 重新评估」快捷入口；
- 下一步候选：审计页日期快捷区间，或产品审查列表页大小切换。

## 8. 决策记录

1. **筛选放服务端**：评估记录可能跨多页，前端读时过滤会破坏分页与 `total` 口径。
2. **枚举用 `Query(pattern=...)` 白名单**：与导出 `format` 校验一致，非法值直接 422，而不是静默忽略后返回全部记录。
3. **状态与路径分成两个参数**：页面上是两个独立下拉，合成一个枚举会让「只看草稿 + 某一历史路径」无法表达。
4. **模板与列表请求拆分**：地址栏恢复要求先确定筛选再请求列表，模板不应随筛选重复拉取，也避免恢复期间多打一次列表请求。
