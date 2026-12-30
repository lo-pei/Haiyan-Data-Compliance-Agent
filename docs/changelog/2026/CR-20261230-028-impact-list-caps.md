# CR-20261230-028 · P1-B 影响清单大租户防护：审查/任务返回列表上限与截断提示（summary 仍全量）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261230-028 |
| 项目版本 | v0.403.0 → v0.404.0 |
| 变更类型 | feat / perf（影响清单 API 展示列表封顶 + 前端截断提示；无数据库迁移、无响应字段结构变化） |
| 日期 | 2026-12-30 |
| 责任人 | A（法规更新域与前端集成） |
| 关联 CR | CR-20261230-010（只读影响清单）、CR-20261230-013（精确复查提示，依赖全量 reviews）、CR-20261230-024（可能相关折叠区上限的先例）、CR-20261230-025（提示列表分页），计划 §4.2.3「大租户：收件箱 20 条/法规页 50 条上限、无分页控件；需 cursor/offset 分页、限流、单次撤回/生成性能」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

`GET /api/v1/law/updates/{update_id}/impact` 的 `reviews` / `tasks` 列表此前无任何上限：大租户若有数百个受影响审查或整改任务，一次响应会把全部审查及其 `matched_findings`、全部任务返回，拖慢页面与后端；`possible_related`（CR-20261230-024）已有 50 条/20 审查上限，精确清单却没有。

**关键约束**：复查提示生成（`impact_notices._generate_once`）直接读取 `build_impact()` 的 `reviews` 列表为每个受影响审查生成提示，若在领域函数里直接截断 `reviews` 会导致超过上限的租户漏生成提示。

因此设计为：
- `build_impact()` 增加 keyword-only 参数 `max_reviews` / `max_tasks`（默认 `None` = 不截断）；**summary 计数始终按全量计算**；
- 仅 API 路由传入上限（审查 50、任务 200），复查提示生成仍调用默认不截断版本；
- 前端按 `summary.affected_*_count` 与列表长度对比显示截断提示，并把分区标题改为全量计数。

## 2. 实现

### 领域层（`src/idca/domains/law/impact.py`）

- 新增常量 `IMPACT_REVIEW_LIST_LIMIT = 50`、`IMPACT_TASK_LIST_LIMIT = 200`。
- `build_impact(session, item, tenant_id, *, max_reviews=None, max_tasks=None)`：
  - 审查按 `created_at desc, id` 排序后遍历：`index >= max_reviews` 的审查不构造返回 payload，但其命中 finding 仍写入 `findings_by_id`（用于任务列表关联与全量计数）；
  - 任务仍对全部命中 finding 查询、按既有 `_task_sort_key`（未关闭优先 → due_at → title → id）排序：`affected_task_count = 全部关联任务数`、`active_task_count = 全部未关闭数`，仅 `tasks_payload` 取前 `max_tasks` 条；
  - `summary.affected_review_count = len(ordered_reviews)`（全量审查）、`affected_finding_count = len(findings_by_id)`（全量命中结论）、`affected_task_count` / `active_task_count` 全量；不传上限时行为与旧版完全一致。
  - 模块 docstring 与函数 docstring 说明截断语义。
- `possible_related` 生成逻辑不变（独立上限 50/20）。

### API 路由（`src/idca/api/routers/law.py`）

- `get_corpus_update_impact` 调用 `build_impact(..., max_reviews=IMPACT_REVIEW_LIST_LIMIT, max_tasks=IMPACT_TASK_LIST_LIMIT)`；docstring 补充「返回列表有展示上限，summary 计数仍为全量」。响应模型字段不变（无需改 schemas）。

### 前端（`apps/web/src/app/law/page.tsx` 的 `LawUpdateImpactPanel`）

- 受影响审查分区标题改用全量 `summary.affected_review_count`；当全量计数 > `reviews.length` 时在列表上方显示提示：「共 N 个受影响审查，当前仅显示前 M 个（按审查时间倒序）；其余请按法规或条号到审查页核对。」
- 受影响整改任务分区标题改用全量 `summary.affected_task_count`；截断时提示：「共 N 个受影响整改任务，当前仅显示前 M 个（未关闭优先）；其余请到整改闭环查看。」
- 其余只读列表、任务深链、可能相关折叠区、复查提示区分页与口径说明不变。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/domains/law/impact.py`、`src/idca/api/routers/law.py`、`apps/web/src/app/law/page.tsx`、`tests/test_law_update_impact.py` |
| 接口 API | 是（行为上限，字段不变） | `GET /law/updates/{id}/impact` 的 `reviews` 最多 50 条、`tasks` 最多 200 条；`summary` 计数仍为全量；`possible_related` 上限不变 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 上限为模块常量，暂不做配置项 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 租户过滤与只读性质不变；截断审查下的任务仍只返回当前租户数据 |
| 审计 | 否 | 无新事件 |

## 4. 兼容性与迁移

- 响应字段与类型完全兼容（无新增字段；`summary` 原本即全量计数语义，本次确保截断后仍保持该语义）。
- 受影响租户若匹配审查 > 50 或任务 > 200：接口返回列表变短，用户界面以「标题显示全量 + 截断提示」告知；不改变提示生成（仍为全量审查生成提示）。
- 复查提示生成、`possible_related`、`notes`、权限与状态码不受影响。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新增截断测试 | `pytest tests/test_law_update_impact.py -k truncates_lists`（monkeypatch 上限为 1/1：2 审查 2 finding 2 任务 → API 只返回最新审查与未关闭任务；summary 四项计数全量 2/2/2/1；被截断审查的任务仍带完整 review/rule；`build_impact` 不传上限返回 2/2；`generate_notices` 仍为 2 个审查各生成 1 条提示） | **1 passed**（22.74s） |
| 相关回归 | `pytest tests/test_law_update_impact.py tests/test_law_impact_notices.py tests/test_law_impact_withdrawal_service.py tests/test_law_updates.py` | **84 passed**（190.63s，1 既有 alembic 弃用警告） |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 静态检查 | `ruff check` 三个改动 Python 文件 | All checks passed |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 均通过（版本 0.404.0） |

未覆盖：未做真实浏览器下 >50 审查/ >200 任务的截断提示目视验收（由接口集成测试与 tsc 覆盖）；未连真实 PostgreSQL；未重跑全量后端套件。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/law/impact.py src/idca/api/routers/law.py apps/web/src/app/law/page.tsx tests/test_law_update_impact.py`。
2. 版本与记录：三处版本号回退到 `0.403.0`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤（字段未变，仅取消列表上限）。

## 7. 遗留与下一步

- 影响面板审查/任务当前为「上限 + 截断提示」而非翻页控件；如大租户需要浏览完整清单，需后续把 `max_reviews/max_tasks` 接成 API 查询参数并补分页 UI 与「按更新单定位提示」的分页语义。
- 单审查的 `matched_findings` 未设上限（单个审查通常数十条；若出现超大审查可后续补每审查上限与计数）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；代码审核余量 medium 38 / low 31 未变。

## 8. 决策记录

1. **上限放在 `build_impact` 参数、由 API 路由传入，而非写死领域函数**：复查提示生成依赖全量 `reviews` 为每个受影响审查建提示；默认不截断保证 `impact_notices` 与既有领域调用方行为不变，同时 API 获得大租户防护。
2. **不新增响应字段**：`summary` 本来即全量计数，前端用「summary 计数 > 列表长度」即可判断截断并提示，避免改 schema 与既有 `set(data)`/`summary` 断言，兼容性最小。
3. **截断审查的 finding 仍参与任务查询**：任务列表独立于审查截断，不能因审查未展示而漏掉任务；因此遍历所有命中 finding 填 `findings_by_id`，仅跳过被截断审查的 payload 构造。
4. **上限值 50/200**：审查展示含 findings 数组、体积较大，取 50；任务条目小、按未关闭优先，取 200；均高于常用租户规模，避免正常使用被截断。
