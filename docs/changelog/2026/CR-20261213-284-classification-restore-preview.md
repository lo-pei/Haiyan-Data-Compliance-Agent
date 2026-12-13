# CR-20261213-284 · 分级规则版本恢复前增加差异预览

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-284 |
| 项目版本 | v0.243.0 → v0.244.0 |
| 变更类型 | feat（分级矩阵：恢复预览） |
| 日期 | 2026-12-13 |
| 责任人 | A（数据资产） |
| 关联里程碑 | M1 内测 · 分级配置可用性 |
| 关联 CR | CR-130 ~ 134（分级规则历史与恢复）；CR-279（复核恢复预览同款交互） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

分级矩阵的自定义规则支持变更历史与「恢复此版」，但恢复会立即覆盖当前规则，操作者事前看不到会新增、修改、删除哪些规则；STATE §7 明确记录「恢复无预览/差异对比」。本条在恢复前增加只读预览。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/settings/service.py`：新增 `preview_classification_restore(tenant_id, version)`：
  - 版本不存在 → `NotFoundError("规则版本不存在")`；
  - 取当前 `classification_custom_rules` 与目标快照 `rules`，复用 `diff_rules(当前, 目标)` 生成 added/changed/removed；
  - 返回两侧规则数、当前/目标矩阵与 `matrix_changed`，不写任何数据。
- `src/idca/api/schemas.py`：新增 `ClassificationRestorePreviewRead`。
- `src/idca/api/routers/settings.py`：新增 `GET /settings/classification/history/{version}/preview`（`settings:write`），只读。
- `tests/test_classification_rule_history.py`：新增 `test_restore_preview_compares_current_with_snapshot`，覆盖差异、预览不写数据与版本不存在 404。

**2.2 前端**

- `apps/web/src/lib/types.ts`：新增 `ClassificationRestorePreview`。
- `apps/web/src/lib/api.ts`：新增 `previewClassificationRuleVersion`。
- `apps/web/src/app/settings/page.tsx`：历史行的「恢复此版」改为「预览恢复」，先请求预览并在行内展开：
  - 显示「当前 N 条 → 第 X 版 M 条」与 added/changed/removed 摘要；
  - 目标版本保存时矩阵与当前不同时提示「恢复只改自定义规则，不切换当前矩阵」；
  - 无差异时提示「恢复不会改变规则内容（仍会记一版历史）」；
  - 「确认恢复」才调用既有恢复接口，成功后关闭预览并刷新历史。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | settings 领域层、API schema / router、前端 `/settings` |
| 接口 API | 是 | 新增只读 `GET /settings/classification/history/{version}/preview` |
| 数据模型/迁移 | 否 | 复用 `classification_rule_versions.rules` 快照，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本部署 |
| 权限/安全 | 否 | 与恢复一致使用 `settings:write`，只读不写 |
| 审计 | 否 | 预览不写审计；确认恢复仍写 `classification_rules_restored` |

## 4. 兼容性与迁移

- 预览为新增只读接口，不影响既有历史与恢复调用；
- 恢复语义不变：仍只恢复自定义规则、不切换矩阵，并把恢复动作作为新版本留档；
- 回滚：revert 本 CR 提交并重新部署，历史行回到直接恢复。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_classification_rule_history.py -q`：6 passed；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：783 passed, 6 skipped（574.37s）；
- `.venv\Scripts\python.exe -m ruff check`（改动文件）：All checks passed；
- `npm run typecheck`：通过；`npm run build`：通过（`/settings` 15.2 kB / First Load 127 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 当前规则比目标版本多一条且一条被改 | `changes` 含 changed(rule-a) 与 removed(rule-b) |
| 预览后检查当前配置与历史 | 规则仍为 2 条、历史版本数不变（预览不写数据） |
| 版本不存在 | 404 |
| 目标矩阵与当前不同 | `matrix_changed=true`，页面提示恢复不切换矩阵 |
| 无差异 | `changes=[]`，页面提示仍会记一版历史 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；前端以类型检查与生产构建验证；
- 预览只给规则级摘要（复用 `diff_rules`），不展示单条规则字段级差异。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更需回滚；
3. 已产生的恢复记录与历史版本保留，读取不受影响。

## 7. 遗留与下一步

- 恢复仍不重算历史字段，也不提示「哪些字段按旧版本识别」；
- 预览为规则级摘要，字段级差异与历史留存清理仍未做；
- 下一步按 STATE §7 继续挑小步 CR（事件响应通知通道、产品审查 run 间对比等）。

## 8. 决策记录

1. **复用 `diff_rules`**：恢复时追加历史用的就是同一函数，预览与真实恢复结果一致；
2. **预览用 `settings:write`**：预览只对能执行恢复的人有意义，避免只读角色看到写操作细节；
3. **矩阵差异只提示不阻断**：恢复本来就不切矩阵，提示即可，保持既有恢复语义。
