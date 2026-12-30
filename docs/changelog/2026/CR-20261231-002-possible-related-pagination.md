# CR-20261231-002 · P1-B「可能相关」折叠区分页：按审查 limit+offset，替代截断提示

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-002 |
| 项目版本 | v0.405.0 → v0.406.0 |
| 变更类型 | feat（影响清单 API 的 `possible_related` 支持按审查分页 + 折叠区分页控件；响应字段不变、无数据库迁移） |
| 日期 | 2026-12-31 |
| 责任人 | A（法规更新域与前端集成） |
| 关联 CR | CR-20261230-024（「可能相关」只读折叠线索首次实现）、CR-20261231-001（影响清单审查/任务分页），计划 §4.2.1 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

CR-20261230-024 的「可能相关」折叠区上限为 20 个审查 / 50 条结论，超出时 `truncated=true`，前端只显示一条「候选较多，仅显示前 N 条；完整情况请按法规/条号到审查页核对」警告，无法翻到后面的候选。

本 CR 将其改为与影响清单审查/任务一致的分页方式：
- 领域层按**审查**分页（`possible_offset` 跳过前若干审查、`possible_limit` 每页审查数上限，默认 `POSSIBLE_RELATED_REVIEW_LIMIT = 20`）；`review_count` / `finding_count` 始终是全量总数，`truncated` 表示「当前页之后还有未展示审查」；
- 去掉原来跨审查的 50 条结论总上限（单个审查的候选数即其命中 finding 数，现实规模可控）；
- API 新增可选查询参数 `possible_limit`（1–50，默认 20）、`possible_offset`（≥0，默认 0）；
- 前端折叠区在审查数超过单页时显示翻页控件（上一页 / 第 X / Y 页 · 共 N 个审查（M 条结论）/ 下一页），替代截断警告。

**范围边界**：不改精确清单 `reviews`/`tasks` 的分页参数与 `summary` 语义、不改响应模型字段、不改数据库（head 仍 `0099`）、不改复查提示生成逻辑（`possible_related` 仍不进入精确计数与提示）；不做大租户限流。

## 2. 实现

### 领域层（`src/idca/domains/law/impact.py`）

- 移除 `POSSIBLE_RELATED_FINDING_LIMIT`；`POSSIBLE_RELATED_REVIEW_LIMIT = 20` 改为每页审查数，常量注释更新为分页语义。
- `_build_possible_related(..., possible_offset=0, possible_limit=None)`：
  - `page_limit = POSSIBLE_RELATED_REVIEW_LIMIT if possible_limit is None else max(0, possible_limit)`、`page_start = max(0, possible_offset)`；
  - `page_reviews = ordered_reviews[page_start : page_start + page_limit]`，按既有 `created_at desc, id` 顺序取页；
  - 每个审查的候选按既有 `_finding_sort_key` 排序并完整返回（不再有 50 条总上限）；
  - 返回 `{note, review_count: 全量审查数, finding_count: 全量候选结论数, truncated: page_start + len(reviews_payload) < review_count, reviews: 当前页}`；空结构仍为 `empty_possible_related()`。
- `build_impact(..., possible_offset=0, possible_limit=None)` 透传给 `_build_possible_related`，docstring 补充分页说明；默认 `possible_limit=None` 时在函数体内读取当前常量（保持 monkeypatch 测试语义）。

### API 路由（`src/idca/api/routers/law.py`）

- `get_corpus_update_impact` 新增 `possible_limit: Annotated[int | None, Query(ge=1, le=50)] = None`、`possible_offset: Annotated[int, Query(ge=0)] = 0`；未传 `possible_limit` 时在函数体内读取 `POSSIBLE_RELATED_REVIEW_LIMIT` 传入；非法参数 422；响应字段与权限不变。

### 前端（`apps/web`）

- `src/lib/api.ts`：`getLawUpdateImpact` 的 `params` 增加 `possibleLimit?`、`possibleOffset?`，分别映射为 `possible_limit` / `possible_offset` 查询参数。
- `src/app/law/page.tsx`（`LawUpdateImpactPanel`）：
  - 新增常量 `POSSIBLE_REVIEW_LIMIT = 20`（与后端默认一致）；
  - 新增 `possibleOffset` 状态与 `possibleOffsetRef`；`loadImpact(targetReviewOffset, targetTaskOffset, targetPossibleOffset)` 带 `possibleLimit`/`possibleOffset` 请求；若当前 `possible_related.reviews` 为空且 `review_count > 0`、`possibleOffset > 0`，按 `floor((review_count - 1) / POSSIBLE_REVIEW_LIMIT) * POSSIBLE_REVIEW_LIMIT` 回退最后一页并重试（最多 2 次请求，同一 `requestSeq`）；成功后归一化 offset（`review_count === 0` 归零）；
  - 展开面板从 0/0/0 开始；错误重试与顶部「刷新」保持当前 review/task/possible 三个 offset；审查/任务分页按钮同步传入当前 `possibleOffsetRef.current`；
  - 「可能相关」`<details>` 内移除旧的 `truncated` 截断警告，改为当 `reviews.length > 0 && review_count > POSSIBLE_REVIEW_LIMIT` 时在列表下方渲染 `<nav aria-label="可能相关分页">`：上一页（`possibleOffset === 0` 或加载中禁用）、`第 X / Y 页 · 共 N 个审查（M 条结论）`、下一页（`possibleOffset + 当前页审查数 >= review_count` 或加载中禁用），`aria-busy={loading}`。

### 后端/数据

- 无迁移（head 仍 `0099_revision_finding_dispositions`）、无响应字段与权限变更。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/domains/law/impact.py`、`src/idca/api/routers/law.py`、`apps/web/src/lib/api.ts`、`apps/web/src/app/law/page.tsx`、`tests/test_law_update_impact.py` |
| 接口 API | 是（新增可选查询参数） | `GET /law/updates/{id}/impact` 新增 `possible_limit`（1–50，默认 20）、`possible_offset`（≥0）；`possible_related.review_count/finding_count` 仍全量；`truncated` 语义改为「当前页之后还有未展示审查」；非法参数 422 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 上限为模块 / 前端常量 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 权限依赖、租户过滤、只读性质不变 |
| 审计 | 否 | 无新事件 |

## 4. 兼容性与迁移

- 候选审查 ≤ 20 的租户：`possible_related` 返回与旧版一致（全部审查与候选，`truncated=false`），前端不显示分页栏。
- 候选审查 > 20：旧版返回前 20 个审查 + 最多 50 条结论并提示「仅显示前 N 条」；新版返回第 1 页 20 个审查（每个审查候选完整）且 `truncated=true`，可通过 `possible_offset` 翻页查看剩余审查。
- 旧客户端忽略新增查询参数与 `truncated` 新语义即可；响应字段与类型未变。
- `POSSIBLE_RELATED_FINDING_LIMIT` 常量已移除（无外部引用）；`_build_possible_related` 为模块内部函数。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 领域分页 | 更新 `test_impact_possible_related_truncated_limits`：默认 2 审查/3 候选全部返回；monkeypatch `POSSIBLE_RELATED_REVIEW_LIMIT=1` 时第 1 页=最新审查（`truncated=true`）、`possible_offset=1` 第 2 页=旧审查 2 条候选（`truncated=false`）、`possible_offset=9` 空列表（`truncated=false`，计数仍 2/3）；空 diff 空结构不变 | 通过 |
| API 分页 | 新增 `test_impact_api_paginates_possible_related`：3 审查候选；默认全部返回（倒序 `2,1,0`、`truncated=false`）；`possible_limit=1&possible_offset=1` 返回中间审查（`truncated=true`）；`possible_offset=2` 最后一页（`truncated=false`）；`possible_limit=0/51`、`possible_offset=-1` 均 422 | 通过 |
| 定向测试 | `pytest tests/test_law_update_impact.py -k "possible_related or paginates_possible"` | **4 passed**（23.39s） |
| 相关回归 | `pytest tests/test_law_update_impact.py tests/test_law_impact_notices.py tests/test_law_impact_withdrawal_service.py tests/test_law_updates.py` | **86 passed**（183.13s，1 既有 alembic 弃用警告） |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 静态检查 | `ruff check` 三个改动 Python 文件 | All checks passed |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 均通过（版本 0.406.0） |

未覆盖：未做真实浏览器下 >20 个可能相关审查的翻页验收（由接口集成测试与 tsc 覆盖）；未连真实 PostgreSQL；未重跑全量后端套件。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/law/impact.py src/idca/api/routers/law.py apps/web/src/lib/api.ts apps/web/src/app/law/page.tsx tests/test_law_update_impact.py`。
2. 版本与记录：三处版本号回退到 `0.405.0`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤（新增查询参数移除即可；响应字段未变）。

## 7. 遗留与下一步

- 单审查 `matched_findings` 仍未设上限（若出现超大审查可后续补每审查上限与计数）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制、「可能相关」候选未关联任务（未精确匹配不强行关联）。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；代码审核余量 medium 38 / low 31 未变。

## 8. 决策记录

1. **按审查分页而非按结论平铺分页**：`possible_related` 的返回结构是按审查分组（`reviews[].candidates`）；按审查偏移分页与结构天然一致，避免把同一审查的候选拆到两页；单个审查候选数即其命中 finding 数，去掉全局 50 条上限后不再有人为截断。
2. **`truncated` 语义改为「还有下一页」**：原字段表示「被截断」；分页化后它就是「当前页之后还有未展示审查」，前端据此（并配合 `review_count` 与 `offset`）显示翻页控件，不再显示「仅显示前 N 条」警告。
3. **分页参数默认值在函数体内读常量**：与 CR-20261231-001 一致，保留 monkeypatch 常量控制默认上限的测试方式；默认每页 20 个审查与旧版上限一致，前端常量 `POSSIBLE_REVIEW_LIMIT=20` 保持同步。
4. **空页回退与精确清单/提示分页一致**：`possible_offset` 超出或数据变化导致空页时自动回退最后一页（最多 2 次请求、同一 `requestSeq`），避免显示误导性空列表。
