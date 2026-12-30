# CR-20261231-001 · P1-B 影响清单分页：API 支持审查/任务 limit+offset，影响面板翻页替代截断提示

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-001 |
| 项目版本 | v0.404.0 → v0.405.0 |
| 变更类型 | feat（影响清单 API 新增分页查询参数 + 影响面板翻页控件；响应字段不变、无数据库迁移） |
| 日期 | 2026-12-31 |
| 责任人 | A（法规更新域与前端集成） |
| 关联 CR | CR-20261230-010（只读影响清单）、CR-20261230-024（可能相关上限）、CR-20261230-025（提示列表分页）、CR-20261230-028（影响清单列表上限与截断提示） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

CR-20261230-028 给影响清单 API 的 `reviews` / `tasks` 加了 50/200 展示上限，超出时只在页面上显示截断提示，大租户仍无法在界面查看第 2 页之后的受影响审查或整改任务，也不能定位到被截断的条目。

本 CR 把列表上限扩展为真正的分页：
- 领域层 `build_impact` 增加 `review_offset` / `task_offset`，与既有 `max_reviews` / `max_tasks` 组合为切片；`summary` 计数仍为全量，默认不传时行为不变；
- API `GET /law/updates/{update_id}/impact` 新增查询参数 `review_limit`（1–100，默认 `IMPACT_REVIEW_LIST_LIMIT=50`）、`review_offset`（≥0，默认 0）、`task_limit`（1–500，默认 `IMPACT_TASK_LIST_LIMIT=200`）、`task_offset`（≥0，默认 0）；
- 法规页影响面板在受影响审查、受影响整改任务两个分区下方加翻页控件（上一页 / 第 X / Y 页 · 共 N / 下一页），替代原来的「仅显示前 N 条」截断提示。

**范围边界**：不改响应模型字段、不改数据库（head 仍 `0099`）、不改复查提示生成/撤回逻辑（`impact_notices` 继续调用不带分页的 `build_impact` 全量生成）、不改「可能相关」折叠区（独立上限 + 截断提示）；不做大租户限流。

## 2. 实现

### 领域层（`src/idca/domains/law/impact.py`）

- `build_impact(session, item, tenant_id, *, max_reviews=None, max_tasks=None, review_offset=0, task_offset=0)`：
  - 审查切片：`review_start = max(0, review_offset)`、`review_end = None if max_reviews is None else review_start + max(0, max_reviews)`；不在 `[review_start, review_end)` 内的审查不构造返回 payload，但其命中 finding 仍写入 `findings_by_id`（任务查询与全量计数不受分页影响）；
  - 任务切片：`task_start = max(0, task_offset)`、`task_end = None if max_tasks is None else task_start + max(0, max_tasks)`、`shown_tasks = ordered_tasks[task_start:task_end]`；
  - `summary.affected_review_count` = 全部受影响审查数、`affected_finding_count` = 全量命中结论数、`affected_task_count` / `active_task_count` = 全部关联任务及未关闭数，均不受分页影响；
  - docstring 补充分页参数说明。

### API 路由（`src/idca/api/routers/law.py`）

- `get_corpus_update_impact` 增加可选查询参数：`review_limit: Annotated[int | None, Query(ge=1, le=100)] = None`、`review_offset: Annotated[int, Query(ge=0)] = 0`、`task_limit: Annotated[int | None, Query(ge=1, le=500)] = None`、`task_offset: Annotated[int, Query(ge=0)] = 0`；未传 `review_limit`/`task_limit` 时在函数体内读取模块常量（默认 50/200），传 `build_impact(max_reviews=review_limit, max_tasks=task_limit, review_offset=..., task_offset=...)`。
- 非法参数由 FastAPI 校验返回 422；响应模型字段不变。

### 前端（`apps/web`）

- `src/lib/api.ts`：`getLawUpdateImpact(updateId, params?: { reviewLimit?, reviewOffset?, taskLimit?, taskOffset? })` 组装查询串（`review_limit` / `review_offset` / `task_limit` / `task_offset`）。
- `src/app/law/page.tsx`：
  - 新增常量 `REVIEW_LIST_LIMIT = 50`、`TASK_LIST_LIMIT = 200`（与后端默认上限一致）。
  - `LawUpdateImpactPanel` 新增 `reviewOffset` / `taskOffset` 状态与 `reviewOffsetRef` / `taskOffsetRef`；`loadImpact(targetReviewOffset, targetTaskOffset)` 带分页参数请求；若当前页返回空列表但 `summary` 对应总数 > 0 且 offset > 0，按 `floor((total - 1) / limit) * limit` 回退到最后一页并重试一次（最多 2 次请求，同一 `requestSeq` 防陈旧响应）；成功后归一化 offset（总数为 0 时归零）并写回 `impact`。
  - 展开面板从 offset 0/0 开始；错误重试与顶部「刷新」保持当前 review/task offset（复查提示列表继续保持其 notice offset）。
  - 受影响审查/整改任务分区标题仍显示 `summary` 全量计数；移除上一版的截断警告，改为当对应总数超过单页上限时在列表下方渲染 `<nav aria-label="受影响审查分页">` / `<nav aria-label="受影响整改任务分页">`：上一页（offset 0 或加载中禁用）、「第 X / Y 页 · 共 N 个审查/任务」、下一页（`offset + 当前条数 >= 总数` 或加载中禁用），`aria-busy={loading}`。
  - 列表项保持既有审查链接、任务深链 `/remediation?task=`、快照状态说明与截断场景外的所有展示不变。

### 后端/数据

- 无迁移（head 仍 `0099_revision_finding_dispositions`）、无响应字段与权限变更。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/domains/law/impact.py`、`src/idca/api/routers/law.py`、`apps/web/src/lib/api.ts`、`apps/web/src/app/law/page.tsx`、`tests/test_law_update_impact.py` |
| 接口 API | 是（新增可选查询参数） | `GET /law/updates/{id}/impact` 支持 `review_limit/review_offset/task_limit/task_offset`；响应字段不变；不传时默认 50/200 与上一版一致；非法参数 422 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 上限仍为模块常量 / 前端常量 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 权限依赖与租户过滤不变；分页只影响返回列表切片 |
| 审计 | 否 | 无新事件 |

## 4. 兼容性与迁移

- 旧客户端不传分页参数时：`review_limit`/`task_limit` 回落到 50/200，行为与 CR-20261230-028 一致；`summary` 语义不变（全量计数）。
- 新增参数为可选查询参数，不影响其他端点与复查提示生成；`impact_notices` 仍不传分页参数（全量生成提示）。
- 前端移除截断警告改为翻页栏：提示数与标题全量计数不变；数据变化导致当前页为空时自动回退最后一页，避免误显示空列表。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新增分页测试 | `test_impact_api_paginates_reviews_and_tasks_with_offsets`：3 审查/3 任务；`review_limit=1&review_offset=1&task_limit=1&task_offset=1` 返回 `reviews[1]` 与 `tasks[1]`，summary 3/3/3/3；越界 offset 返回空列表但 summary 全量；`review_limit=0/101`、`task_limit=0/501`、负 offset 均 422；领域 `build_impact(max_reviews=1, max_tasks=2, review_offset=2, task_offset=1)` 返回对应切片且 summary 全量 | 通过（与截断测试合跑 2 passed / 22.41s） |
| 上一批截断测试 | `test_impact_api_truncates_lists_but_summary_full_and_notices_unaffected`（默认不传参时仍按 monkeypatch 常量截断、summary 全量、提示仍 2 条） | 通过 |
| 相关回归 | `pytest tests/test_law_update_impact.py tests/test_law_impact_notices.py tests/test_law_impact_withdrawal_service.py tests/test_law_updates.py` | **85 passed**（179.17s，1 既有 alembic 弃用警告） |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 静态检查 | `ruff check` 三个改动 Python 文件 | All checks passed |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 均通过（版本 0.405.0） |

未覆盖：未做真实浏览器下 >50 审查 / >200 任务的翻页点击与空页回退验收（由接口集成测试与 tsc 覆盖）；未连真实 PostgreSQL；未重跑全量后端套件。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/law/impact.py src/idca/api/routers/law.py apps/web/src/lib/api.ts apps/web/src/app/law/page.tsx tests/test_law_update_impact.py`。
2. 版本与记录：三处版本号回退到 `0.404.0`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤（新增查询参数取消即可；响应字段未变）。

## 7. 遗留与下一步

- 单审查 `matched_findings` 仍未设上限；「可能相关」折叠区（上限 50/20）目前只有截断提示、无分页，如需可后续补 `possible_offset` 参数与翻页。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；代码审核余量 medium 38 / low 31 未变。

## 8. 决策记录

1. **审查与任务各自独立 offset/limit**：两段列表数量级、排序语义不同（审查按时间倒序、任务未关闭优先），合用一个 offset 会互相牵制；同一 API 响应同时返回两段当前页与全量 summary，前端一次请求即可翻任意一侧。
2. **路由默认值在函数体内读模块常量**：保留上一批 `monkeypatch` 模块常量控制默认上限的测试方式，也让常量成为唯一默认来源，不在函数签名里固化旧值。
3. **前端空页回退**：与提示列表分页同样的处理（offset 超出或数据变化时回退最后一页，最多 2 次请求、同一 `requestSeq`），避免删除/状态变化后显示误导性的空列表。
4. **移除截断警告改翻页栏**：分页后用户能浏览全部条目，截断提示不再适用；仅当总数超过单页上限时显示翻页栏，≤1 页时界面与旧版一致。
