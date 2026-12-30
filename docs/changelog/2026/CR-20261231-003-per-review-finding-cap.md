# CR-20261231-003 · P1-B 每审查命中结论上限：API `finding_limit`（默认 100）+ `matched_finding_count` 全量计数

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-003 |
| 项目版本 | v0.406.0 → v0.407.0 |
| 变更类型 | feat（影响清单 API 新增可选 `finding_limit` 查询参数与每审查 `matched_finding_count` 字段；无数据库迁移） |
| 日期 | 2026-12-31 |
| 责任人 | A（法规更新域与前端集成） |
| 关联 CR | CR-20261230-024（可能相关折叠线索）、CR-20261230-028（影响清单列表上限）、CR-20261231-001（审查/任务分页）、CR-20261231-002（可能相关分页） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

到 CR-20261231-002 为止，影响清单已具备：审查/任务分页、可能相关折叠区分页、全量 `summary` 计数。但**单个审查**的 `matched_findings` 仍无上限——遇到超大审查（异常多命中结论）会一次性撑大响应，也是影响清单大租户防护的最后一块缺口。

本 CR 增加每审查命中结论上限与全量计数：
- 领域层 `build_impact` 增加 `max_findings_per_review` 参数（`None` 不截断，保持内部/提示生成行为不变）；`build_impact` 的审查 payload 新增 `matched_finding_count`（该审查精确命中总数，始终全量）；`matched_findings` 仅保留按既有排序（严重度 → rule_id → id）的前 N 条；
- 新增常量 `IMPACT_FINDINGS_PER_REVIEW_LIMIT = 100`；
- API 新增可选 `finding_limit`（1–500，默认在函数体内读模块常量 100）；
- 前端审查条目在 `matched_finding_count > matched_findings.length` 时显示截断提示（共 N 条，仅显示前 M 条，其余请打开原审查查看）；
- 复查提示生成（`impact_notices`）继续调用不带截断参数的 `build_impact`，不受影响。

**范围边界**：不新增每审查内 findings 的分页控件（仅上限 + 计数提示）；不改 `summary` 语义、不改 `possible_related`、不改数据库（head 仍 `0099`）、不改权限/审计。

## 2. 实现

### 领域层 / 模型（`src/idca/domains/law/impact.py`、`src/idca/api/schemas.py`）

- 新增常量 `IMPACT_FINDINGS_PER_REVIEW_LIMIT = 100`。
- `build_impact(..., max_findings_per_review=None)`：
  - 每个展示审查先取全部命中 entries 写入 `findings_by_id`（保证任务查询与 `summary.affected_finding_count` 仍为全量），再按上限切片构造 `matched_findings`；
  - 审查 payload 新增 `matched_finding_count: len(entries)`（该审查全量命中数，不受本页/每审查上限影响）；`max_findings_per_review=None` 时 `matched_findings` 与旧版完全一致；
  - docstring 说明三组分页/截断参数及内部调用不传的约定。
- `LawImpactReviewRead` 增加 `matched_finding_count: int = 0`（默认值兼容旧构造）。

### API 路由（`src/idca/api/routers/law.py`）

- `get_corpus_update_impact` 新增 `finding_limit: Annotated[int | None, Query(ge=1, le=500)] = None`；未传时函数体内读 `IMPACT_FINDINGS_PER_REVIEW_LIMIT` 并传 `max_findings_per_review`；非法参数 422；docstring 更新。

### 前端（`apps/web`）

- `src/lib/types.ts`：`LawUpdateImpactReview` 增加 `matched_finding_count: number`。
- `src/lib/api.ts`：`getLawUpdateImpact` 的 params 增加 `findingLimit?`（查询参数 `finding_limit`）。
- `src/app/law/page.tsx`：新增常量 `FINDINGS_PER_REVIEW_LIMIT = 100` 并在 `loadImpact` 请求中传入 `findingLimit`；受影响审查的命中结论列表下方，当 `review.matched_finding_count > review.matched_findings.length` 时显示 `text-warn` 提示：「共 N 条命中结论，仅显示前 M 条（按严重度、规则编号排序）；其余请打开原审查查看。」

### 后端/数据

- 无迁移（head 仍 `0099_revision_finding_dispositions`）、无权限/审计变更。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/domains/law/impact.py`、`src/idca/api/schemas.py`、`src/idca/api/routers/law.py`、`apps/web/src/lib/types.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/app/law/page.tsx`、`tests/test_law_update_impact.py` |
| 接口 API | 是（新增字段 + 可选参数） | `GET /law/updates/{id}/impact` 的 `reviews[]` 新增 `matched_finding_count`（默认 0 兼容）；新增 `finding_limit`（1–500，默认 100）；`summary` 语义不变；非法参数 422 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 上限为模块 / 前端常量 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 权限依赖、租户过滤与只读性质不变；截断 finding 仍计入任务与全量计数 |
| 审计 | 否 | 无新事件 |

## 4. 兼容性与迁移

- `matched_finding_count` 为新增字段（schema 默认 0）；前端与后端同期升级，旧响应缺该字段时前端 `> ` 比较为 false，不显示提示。
- 单审查命中数 ≤ 100 的审查：`matched_findings` 与旧版一致；> 100 时列表被截断为按严重度/规则/id 排序的前 100 条，`matched_finding_count` 与 `summary.affected_finding_count` 仍为全量，前端提示打开原审查查看。
- 领域层默认 `max_findings_per_review=None` 不截断：`impact_notices` 生成提示仍覆盖全部命中结论；API 默认 100 只影响展示列表。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新增每审查上限测试 | `test_impact_api_limits_findings_per_review_but_counts_full`：1 审查 2 条结论（F-1 high / F-2 medium）；默认返回 2 条、`matched_finding_count=2`；`finding_limit=1` 仅返回 F-1、计数与 `summary` 仍 2；monkeypatch 常量为 1 时不传参数也按 1 截断；领域 `build_impact` 默认仍返回 2 条；`finding_limit=0/501` 均 422 | 通过（与既有匹配测试合跑 2 passed / 22.65s） |
| 既有字段断言 | 更新 `test_impact_matches_single_list_range_and_groups` 的 review key 集与 `matched_finding_count`（新审查 4、旧审查 1） | 通过 |
| 相关回归 | `pytest tests/test_law_update_impact.py tests/test_law_impact_notices.py tests/test_law_impact_withdrawal_service.py tests/test_law_updates.py` | **87 passed**（183.04s，1 既有 alembic 弃用警告） |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 静态检查 | `ruff check` 四个改动 Python 文件 | All checks passed |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 均通过（版本 0.407.0） |

未覆盖：未做真实浏览器下超大审查的截断提示目视验收（由接口集成测试与 tsc 覆盖）；未连真实 PostgreSQL；未重跑全量后端套件。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/law/impact.py src/idca/api/schemas.py src/idca/api/routers/law.py apps/web/src/lib/types.ts apps/web/src/lib/api.ts apps/web/src/app/law/page.tsx tests/test_law_update_impact.py`。
2. 版本与记录：三处版本号回退到 `0.406.0`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤（移除可选参数即可；新增字段有默认值）。

## 7. 遗留与下一步

- 每审查 `matched_findings` 仅有「上限 + 计数提示」，无页内分页（如需浏览第 101 条以后需打开原审查页，或后续加 finding offset 参数与页内翻页）。
- 「可能相关」候选仍不关联整改任务（未精确匹配不强行关联）；可能相关折叠区按审查分页但单审查候选数无上限（与精确清单同一取舍，单个审查候选受其 finding 数约束）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；代码审核余量 medium 38 / low 31 未变。

## 8. 决策记录

1. **上限只作用于展示、不作用于统计与提示**：`findings_by_id` 先收集全量 entries 再切片 `matched_findings`，`summary.affected_finding_count`、任务的 finding 关联与 `generate_notices`（领域默认不截断）均不受影响——避免「为防响应过大而漏算/漏提示」。
2. **新增 `matched_finding_count` 而不是让前端猜**：没有每审查总数，前端无法区分「该审查确实只有 100 条」与「还有更多被截断」；该字段默认 0，向后兼容。
3. **默认 100、可传 `finding_limit`（1–500）**：正常审查命中结论远少于 100，不影响既有租户；异常超大审查可截断并提示用户到原审查查看；`finding_limit` 可让调用方按需调整。
4. **领域层默认不截断（`max_findings_per_review=None`）**：与 `max_reviews`/`review_offset` 的设计一致，内部调用（提示生成、既有测试）保持全量语义；截断只由 API 路由传参数触发。
