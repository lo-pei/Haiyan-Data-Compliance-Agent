# CR-20261213-278 · DPIA 支持再评估与版本对比

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-278 |
| 项目版本 | v0.237.0 → v0.238.0 |
| 变更类型 | feat（DPIA：再评估与版本对比） |
| 日期 | 2026-12-13 |
| 责任人 | A（合规评估） |
| 关联里程碑 | M1 内测 · DPIA 可用性 |
| 关联 CR | CR-20261203-102（DPIA 评分与报告基建）；CR-245 / CR-269（列表分页与跳转） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

DPIA 原为一次性问卷：每轮评估都是互不关联的独立记录，无法表达「同一处理活动在上次结论之后改了哪些措施、风险是否下降」，STATE §7 也明确记录「无再评估与版本对比」。实际 DPIA 会随处理活动与措施变化反复评估，需要一条可追溯的版本链和一份只读的差异视图。

## 2. 变更内容

**2.1 模型与迁移**

- `src/idca/platform/models.py`：`DpiaAssessment` 新增 `previous_id`（`String(36)`，可空，带索引，指向上一次评估）与 `version`（`Integer`，默认 1）。
- `alembic/versions/0066_dpia_versions.py`（`down_revision = 0065_review_job_progress`）：`batch_alter_table` 增加两列与 `ix_dpia_assessments_previous_id`，`downgrade` 反向删除；不建自引用外键，避免 SQLite 批处理与 `alembic check` 漂移。

**2.2 领域层 `src/idca/domains/compliance/dpia.py`**

- `create_assessment` 接受 `previous_id`：
  - 上一评估不存在或跨租户 → `LookupError("上一次评估不存在")`；
  - 场景不一致 → `ValueError("再评估需保持与原评估相同的场景")`；
  - 原评估已有后继（`previous_id == previous.id` 计数 > 0）→ `ValueError("该评估已有后续版本，请基于最新版本再评估")`；
  - `version = previous.version + 1`，与新记录同事务写入。
- 新增 `compare_assessments`：按两侧答案并集比较，只把选项 key 不同的题计入 `changes`（问题文本、新旧 key / 标签 / 分值），相同项计入 `unchanged`；输出 `score_delta`、`risk_changed` 与 `risk_direction`（low < medium < high）；同 id 对比 → `ValueError("不能与自身对比")`，任一记录不存在 → `LookupError`。

**2.3 API**

- `src/idca/api/schemas.py`：`DpiaCreate` 增 `previous_id`；`DpiaRead` 增 `previous_id` / `version`；新增 `DpiaVersionBrief`、`DpiaAnswerChange`、`DpiaCompareRead`。
- `src/idca/api/routers/dpia.py`：`POST /dpia` 透传 `previous_id`（`LookupError` → 404、`ValueError` → 422），审计 `dpia_created` 增 `version` 与 `previous_id`；新增 `GET /dpia/{id}/compare?with=`，路径评估为基准、`with` 为对比对象。

**2.4 前端**

- `apps/web/src/lib/types.ts`：`DpiaAssessment` 增 `previous_id` / `version`，新增 `DpiaVersionBrief`、`DpiaAnswerChange`、`DpiaCompare`。
- `apps/web/src/lib/api.ts`：`createDpia` 支持 `previous_id`；新增 `compareDpia(assessmentId, withId)`。
- `apps/web/src/app/dpia/page.tsx`：
  - 详情新增「基于此版本再评估」：回填标题、场景与答案，表单标题变为「再评估（基于 vN）」并提示「场景需保持一致」，可取消；提交按钮变「生成再评估」；
  - 详情与记录列表显示 `vN`；有上一版本时提供「与上一版本对比」；
  - 对比面板：`vN → vN`、得分差（含符号）、风险等级变化方向、逐题新旧选项表与未变项数；切换详情时收起旧对比，面板只对当前详情渲染。

**2.5 测试**

- `tests/test_dpia.py` 新增 `test_dpia_reevaluate_and_compare`，覆盖版本链、场景校验、禁止分叉、对比口径、跨租户与审计字段。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/compliance/dpia.py`、API schema / router、前端 `/dpia` |
| 接口 API | 是 | `POST /dpia` 增加可选 `previous_id`；新增 `GET /dpia/{id}/compare?with=` |
| 数据模型/迁移 | 是 | 迁移 0066 给 `dpia_assessments` 加 `previous_id`、`version` 与索引 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 是 | 部署时执行 `alembic upgrade head` |
| 权限/安全 | 否 | 仍用 `workflow:read` / `workflow:write`；跨租户统一 404 |
| 审计 | 是 | `dpia_created` 增 `version` / `previous_id`，不记录答案 |

## 4. 兼容性与迁移

- 迁移两列均可空或有默认值，旧记录自动为 `version=1`、`previous_id=NULL`，列表、详情、报告行为不变；
- `POST /dpia` 不带 `previous_id` 时与旧版一致；对比为新增接口，不影响既有调用；
- 再评估生成新记录、不覆盖历史，各版本报告仍按自身快照导出；
- 回滚见 §6：降级只删两个链字段，评估正文、得分与报告不受影响，但再评估链信息不可恢复。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_dpia.py -q`：13 passed；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：780 passed, 6 skipped（593.17s）；
- `alembic upgrade head` 成功到 `0066_dpia_versions`，`alembic check` 无漂移；
- `.venv\Scripts\python.exe -m ruff check`（改动文件）：All checks passed；
- `npm run typecheck`：通过；`npm run build`：通过（`/dpia` 5.82 kB / First Load 118 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 初评后以 `previous_id` 再评 | 新记录 `version=2`、`previous_id` 指向初评，得分随选项变化 |
| 对比初评与再评 | 基准为路径评估，`score_delta=-40`、`risk_direction=down`，`changes` 含安全措施与第三方两题 |
| 再评估更换场景 | 422，提示场景需一致 |
| 从已有后继的旧版本再评估 | 422，消息含「后续版本」 |
| `previous_id` 不存在 / 跨租户 | 404 |
| 同一评估与自身对比 | 422 |
| 跨租户读取对比 | 404 |
| 审计 | 最新 `dpia_created` 含 `version=2`、`previous_id` |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；前端以类型检查与生产构建验证；
- 对比只覆盖选项 key 差异，不校验模板升级导致的选项文案变化。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新构建部署前端；
2. `alembic downgrade 0065_review_job_progress` 删除 `previous_id`、`version` 与索引；
3. 若已产生再评估记录，先按 `GET /dpia/{id}/report` 导出报告留档；降级不删评估正文与得分，只丢版本链信息。

## 7. 遗留与下一步

- 再评估只能基于最新版本继续，不支持分支；历史记录不可原地修改；
- 对比只列选项差异与分值差，不做逐题分值归因，也不显示模板已删除的题目；
- 记录列表未按版本链分组或折叠，仍按创建时间平铺；
- 下一步按交接顺序：复核历史恢复差异预览、地图字段级导出、审查详情「重跑后历史不可恢复」的重映射。

## 8. 决策记录

1. **单向链 + 版本号而非独立版本表**：查询与列表保持扁平，实现成本最低；配合「禁止从旧版本分叉」避免版本树；
2. **场景必须一致**：不同场景基础分与题目集不同，跨场景对比会误导风险判断；
3. **对比不重算分值**：分值与风险以创建时快照为准，避免模板升级让历史结论漂移；
4. **接口采用路径基准 + `with` 参数**：URL 语义直观，便于前端直接高亮「上一版本 → 当前版本」。
