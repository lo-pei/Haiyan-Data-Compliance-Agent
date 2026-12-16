# CR-20261217-323 · 代码审核 P0 修复

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261217-323 |
| 项目版本 | v0.282.0 → v0.282.1 |
| 变更类型 | fix（全库审核 P0：正确性与 CI 有效性） |
| 日期 | 2026-12-17 |
| 责任人 | A（全栈） |
| 关联里程碑 | M1 内测 · 质量加固 |
| 关联 CR | 来源 [代码审核报告-20261216](../../代码审核报告-20261216.md)（Open Code Review 全库扫描 80 条中的 P0 六项）；涉及 CR-191/192（产品审查）、CR-220/289（事件响应）、CR-172/173（法规会签与回滚） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

对全库 313 个文件执行 Open Code Review（`ocr scan`，80 条评论）后，按「正确性与 CI 有效性」选出 6 项 P0：两个前端脚本缺陷使 CI design 扫描链路覆盖小于宣称、法规脚本绕过租户会签、事件逾期口径两处矛盾、观测计数失真、报告渲染双项目符号。本 CR 一次修完，并补回归断言防复发。

## 2. 变更内容

**2.1 CI 脚本（`apps/web/scripts/`）**

- `shoot.mjs`：C4 截图循环的 `[key, path, file]` 解构遮蔽了顶部 `import path from "node:path"`，首轮 `path.join()` 即 `TypeError`（dpia/incidents 段必崩）。循环变量改名 `route`，并加注释说明不得再叫 `path`。
- `scan-authed.mjs`：审查详情扫描的 `target` 指向列表页 `${BASE}/reviews`，与浏览器导航的详情页 `/reviews/{id}` 不一致——详情页从未被扫描。改为与导航同 URL。

**2.2 法规更新脚本（`scripts/diff_law_corpus.py`）**

- `create_update` 未传 `tenant_id` 时会签人自动带出被跳过（`approvers=[]`），而 `apply_update` 仅在 approvers 非空时校验会签 → 脚本路径绕过租户会签配置。补 `tenant_id=get_settings().default_tenant_id`，与 `watch.py` 自动草稿一致。

**2.3 事件逾期口径（`src/idca/domains/compliance/incidents.py`）**

- `sla_state.overdue` 只看 `notified_regulator_at`，与 `stats()`（含 `notify_regulator` 条件）矛盾：无需上报的事件过 72 小时在详情/列表显示「逾期」，看板却计 0。改为 `bool(item.notify_regulator) and notified_at is None and left < 0`，docstring 同步。

**2.4 观测计数（`src/idca/domains/compliance/product.py`）**

- `_observation_counts` 被 ORM 行与 `observe()` 的 dict 两处调用；`getattr(dict, "severity", "info")` 恒得 `info`，无政策路径的 `verdict_basis` 观测计数全记「提示」。改为兼容 dict/ORM。

**2.5 报告渲染（`src/idca/domains/compliance/product.py`）**

- `report_markdown` 给复核意见区每行统一加「- 」，而意见行自带「- [口径] 」前缀，导出出现「- - [质疑]」。改为只给不带前缀（或空行）的行补项目符号，md/docx/pdf 复用同一行源，三格式同修。

**2.6 测试**

- `tests/test_incidents.py`：新增 `test_overdue_ignores_incidents_without_regulator_duty`——低危、非敏感、1 人受影响的事件 100 小时后 `sla.overdue=false` 且 `notify_regulator=false`。
- `tests/test_product_reviews_api.py`：无政策用例断言 `verdict_basis.observations.high >= 1`（防计数退回 info）；复核标记用例断言报告无「- - 」且含「- [质疑]」。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 两个前端脚本、法规脚本、事件域、产品域 |
| 接口 API | 否 | 响应字段不变；事件详情/列表的 `sla.overdue` 语义修正（仅无上报义务事件从 true 变 false） |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端/前端脚本部署；CI design 任务下次运行即为修复后行为 |
| 权限/安全 | 是（收紧） | 法规脚本建单会计入租户会签人，`--apply` 需会签达到阈值才能生效 |
| 审计 | 否 | 事件不变；脚本建单审计沿用 |

## 4. 兼容性与行为变化

- **`diff_law_corpus.py --submit`**：配置了租户级会签人的环境中，新建的更新单 `approvers` 不再为空，`--apply` 前必须先完成会签——这是本修复的目的；未配置会签的租户行为不变。
- **事件 `sla.overdue`**：仅「无需上报监管」的事件从「过 72 小时即逾期」变为「不计逾期」；统计看板口径本来如此，本次是页面与看板对齐。
- 其余为纯缺陷修复，无接口契约变化。
- 回滚：revert 本 CR 即可（无迁移）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `node --check` 通过（shoot.mjs、scan-authed.mjs；运行期需 Chrome 与实际服务，本次未实跑截图/扫描）；
- `uv run ruff check src tests scripts apps`：通过；
- 聚焦：`uv run pytest tests/test_incidents.py tests/test_product_reviews_api.py -q` → 39 passed（期间一次 `test_product_review_with_policy_creates_review` 命中已知 worker 租约 flake，单独复跑与整文件复跑均通过）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 无上报义务事件超时 100h | `notify_regulator=false`、`sla.overdue=false` |
| 有上报义务事件超时未报 | `sla.overdue=true`（既有用例不变） |
| 无政策产品（NO_POLICY_HTML） | `verdict_basis.observations.high >= 1` |
| 产品报告复核意见区 | 无「- - 」、含「- [质疑]」 |

**5.3 全量回归**

```text
uv run pytest -q
→ 805 passed, 6 skipped（v0.282.0 基线 804 + 本 CR 新增 1 项）
```

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署；
2. 无迁移与数据变更；已按修复后口径产生的脚本更新单需按原会签配置处理。

## 7. 遗留与下一步

- 审核报告的 P1–P3 未在本 CR 处理：并发一致性（DPIA 版本/重开 pending/会签阈值/附件配额）、脚本「假成功」族、`--danger` 设计 token、eval 门健全性等，见 [代码审核报告](../../代码审核报告-20261216.md) §5；
- `shoot.mjs` / `scan-authed.mjs` 的修复仅做语法与静态验证，实际运行需起 API+Web 与 Chrome，留待 CI design 任务推送后观察；
- `scan-authed.mjs` 的 shell 插值与无超时（审核 #3，high）未在本 CR 处理，建议随 P2 脚本健壮性批量修复。

## 8. 决策记录

1. **逾期口径以 `stats()` 为准**：看板是运营主口径且 docstring 已声明两者一致，页面向看板对齐比反向修改更符合既有设计意图。
2. **报告补符号而非去符号**：只给无前缀行补「- 」保留现有 Markdown 结构（元信息行仍是列表项），改动面最小且三格式行源一致。
3. **脚本补 tenant_id 而非改 `apply_update` 校验**：先修数据来源的缺口，与 watch 自动草稿对齐；是否对脚本路径强制会签属于策略问题，留给后续决策。