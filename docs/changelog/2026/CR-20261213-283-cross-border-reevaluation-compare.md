# CR-20261213-283 · 出境评估再评估与版本对比

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-283 |
| 项目版本 | v0.242.0 → v0.243.0 |
| 变更类型 | feat（数据出境：再评估与版本对比） |
| 日期 | 2026-12-13 |
| 责任人 | A（合规评估） |
| 关联里程碑 | M1 内测 · 出境评估可用性 |
| 关联 CR | CR-193 / CR-194（出境评估基建与页面）；CR-278（DPIA 再评估同款模式） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

出境评估此前只能一次性提交，STATE §7 记录「无修改/重评（重新提交生成新评估）」「结果页无重新评估快捷入口」。当出境场景、人数阈值或接收方变化时，需要基于上一次评估回填问卷重新判定，并能看出两次评估之间哪些答案与路径发生了变化。本条复用 DPIA 的版本链模式补上该能力。

## 2. 变更内容

**2.1 模型与迁移**

- `src/idca/platform/models.py`：`CrossBorderAssessment` 新增 `previous_id`（`String(36)`，可空、带索引）与 `version`（`Integer`，默认 1）。
- `alembic/versions/0067_cross_border_versions.py`（`down_revision = 0066_dpia_versions`）：`batch_alter_table` 加两列与 `ix_cross_border_assessments_previous_id`，`downgrade` 反向；不建自引用外键。

**2.2 领域层 `src/idca/domains/compliance/cross_border.py`**

- `create_assessment` 接受 `previous_id`：
  - 上一评估不存在或跨租户 → `LookupError("上一次评估不存在")`；
  - 原评估已有后继 → `ValueError("该评估已有后续版本，请基于最新版本再评估")`；
  - `version = previous.version + 1`，与新记录同事务写入。
- 新增 `compare_assessments`：
  - 同 id → `ValueError("不能与自身对比")`，任一记录不存在 → `LookupError("出境评估不存在")`；
  - 按当前问卷逐题比较原始答案（多选按集合），只列不同项；单选显示选项标签、多选按选项顺序用「；」连接、自填文本超过 80 字截断；
  - 返回两侧摘要、`route_changed`、`changes` 与 `unchanged`。

**2.3 API**

- `src/idca/api/schemas.py`：`CrossBorderCreate` 增 `previous_id`；`CrossBorderRead` 增 `previous_id` / `version`；新增 `CrossBorderVersionBrief`、`CrossBorderAnswerChange`、`CrossBorderCompareRead`。
- `src/idca/api/routers/cross_border.py`：`POST /cross-border` 透传 `previous_id`（`LookupError` → 404、`ValueError` → 422），审计 `cross_border_created` 增 `version` / `previous_id`；新增 `GET /cross-border/{id}/compare?with=`，路径评估为基准。

**2.4 前端**

- `apps/web/src/lib/types.ts`：`CrossBorderAssessment` 增 `previous_id` / `version`，新增版本摘要、答案差异与对比类型。
- `apps/web/src/lib/api.ts`：`createCrossBorder` 支持 `previous_id`；新增 `compareCrossBorder`。
- `apps/web/src/app/cross-border/page.tsx`：
  - 结果页新增「基于此版本再评估」：回填标题与全部问卷答案，表单顶部提示「以 vN 为上一版本、提交后生成 vN+1」，可取消；
  - 结果页显示 `vN`，有上一版本时提供「与上一版本对比」；对比面板展示 `vN → vN`、判定路径是否变化、逐题新旧答案与未变题数，自填文本超过 80 字提示截断；
  - 记录列表显示版本徽标；提交成功后清空对比与再评估状态。

**2.5 测试**

- `tests/test_cross_border.py` 新增 `test_reevaluate_and_compare`：版本链、路径变化、逐题差异、禁止分叉、缺失 404、自身对比 422、跨租户 404 与审计字段。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 出境领域层、API schema / router、前端 `/cross-border` |
| 接口 API | 是 | `POST /cross-border` 增加可选 `previous_id`；新增 `GET /cross-border/{id}/compare?with=` |
| 数据模型/迁移 | 是 | 迁移 0067 给 `cross_border_assessments` 加 `previous_id`、`version` 与索引 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 问卷与规则表未改，`RULE_VERSION` 不变 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 是 | 部署时执行 `alembic upgrade head` |
| 权限/安全 | 否 | 仍用 `workflow:*`；跨租户统一 404 |
| 审计 | 是 | `cross_border_created` 增 `version` / `previous_id` |

## 4. 兼容性与迁移

- 两列可空或有默认值，旧记录自动为 `version=1`、`previous_id=NULL`，列表、详情与报告行为不变；
- 不带 `previous_id` 时与旧版一致；对比为新接口，不影响既有调用；
- 再评估生成新记录、不覆盖历史，各版本报告仍按自身快照导出；
- 回滚：`alembic downgrade 0066_dpia_versions` 删除两列与索引；已生成的再评估记录正文与报告保留，仅失去链信息。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_cross_border.py -q`：20 passed；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：782 passed, 6 skipped（622.44s）；
- `alembic upgrade head` 到 `0067_cross_border_versions`，`alembic check` 无漂移；
- `.venv\Scripts\python.exe -m ruff check`（改动文件）：All checks passed；
- `npm run typecheck`：通过；`npm run build`：通过（`/cross-border` 7.19 kB / First Load 119 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 初评后以 `previous_id` 再评 | `version=2`、`previous_id` 指向初评，路径随人数阈值变化 |
| 对比初评与再评 | 基准为路径评估，`route_changed=true`，`changes` 含人数阈值与目的文本 |
| 从旧版本分叉 | 422，消息含「后续版本」 |
| `previous_id` 不存在 / 跨租户对比 | 404 |
| 自身对比 | 422 |
| 审计 | 最新 `cross_border_created` 含 `version=2`、`previous_id` |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；前端以类型检查与生产构建验证；
- 对比基于当前问卷模板，旧模板已删除的题目不展示；自填文本只显示前 80 字。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新构建部署前端；
2. `alembic downgrade 0066_dpia_versions` 删除 `previous_id`、`version` 与索引；
3. 降级不删评估正文、路径、义务与报告，仅丢失版本链信息；如需留档先按 `/cross-border/{id}/report` 导出。

## 7. 遗留与下一步

- 再评估只能基于最新版本继续，不支持分支；历史记录不可原地修改；
- 对比只做答案与路径差异，不做义务清单逐项差异；
- 未完整体验：问卷仍不自动保存草稿、无模板；
- 下一步按 STATE §7 继续挑小步 CR（分级规则版本恢复预览、事件通知通道等）。

## 8. 决策记录

1. **复用 DPIA 的单向链 + 版本号**：两处评估的行为一致，维护成本最低；禁止分叉避免版本树；
2. **对比按当前问卷逐题比较原始答案**：选项标签取当前模板，避免历史快照缺字段；文本截断只为展示，不改变存储；
3. **不校验问卷版本一致**：规则升级后仍允许再评估，对比只展示答案与路径变化，由人工判断口径差异。
