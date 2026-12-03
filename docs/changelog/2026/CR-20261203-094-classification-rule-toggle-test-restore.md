# CR-20261203-094 · 自定义规则单条启停、命中测试与版本恢复

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-094 |
| 项目版本 | v0.58.3 → v0.59.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-090（规则表单化与变更历史，留下「无单条启停、命中测试、恢复到某一版」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-090 把自定义规则改成表单并记录了变更历史，但仍有三处用不起来：

1. **只能删不能停**：临时失效某条规则只能删除，历史里留一条「删除」，恢复要靠记忆重填；
2. **写完不知道命不命中**：规则里的 regex / keywords 是否写对，只能等导入或同步后翻台账；
3. **历史只能看不能回**：改坏了想退回上一版，只能对着变更摘要手工重填。

本条补上「单条启停 + 命中测试 + 恢复到某一版」，且不新增迁移。

## 2. 变更内容

**2.1 单条启停（`enabled`）**

- [schemas.py](../../../src/idca/api/schemas.py) 的 `ClassificationCustomRule` 新增 `enabled: bool = True`；
- [classification.py](../../../src/idca/knowledge/classification.py) 的 `build_custom_rules` 跳过 `enabled=false` 的规则，
  停用规则仍保存在 JSON 与版本快照里，可随时勾回；
- [service.py](../../../src/idca/domains/settings/service.py) 的 `diff_rules` 先补齐可选字段默认值再比较，
  历史规则没有 `enabled` 时按启用处理，避免「只是保存一次」被误记成变更。

**2.2 命中测试**

- 新增 `classify_preview(name, comment, sample, matrix_id, custom_rule_items)`：
  复用 `classify_field` 的匹配顺序（自定义优先于内置、样例优先于字段名），返回
  `source`（custom / builtin / default）、级别、类别、规则 ID、规则名与置信度；
- 新增 `POST /api/v1/settings/classification/test`（`settings:read`）：
  按当前租户**已保存**的规则与矩阵试跑，不写库、不写审计；
- 设置页新增「命中测试」区块：字段名 + 注释 + 样例值，结果显示来源、级别、类别、规则与置信度。

**2.3 恢复到某一版**

- 新增 `POST /api/v1/settings/classification/history/{version}/restore`（`settings:write`）：
  取该版本快照，按当前矩阵写回 `tenant_settings.classification_custom_rules`；
  恢复本身作为一次新变更追加一版（不修改、不删除历史），并写审计
  `classification_rules_restored`（恢复来源版本、矩阵、规则条数与 ID）；
- 版本不存在返回 404；恢复不改变当前分级矩阵；
- 设置页每条历史新增「恢复此版」，成功后回填表单、刷新历史并提示
  「已恢复到第 N 版；本次恢复会作为新的一版记入历史」；
- 审计页事件筛选与配色补「规则版本恢复」。

**2.4 前端表单**

- 每条规则卡片头部新增「启用」勾选框，停用卡片整体降透明度并标注「已停用」；
- 保存时 `enabled` 一并提交，变更历史会把它记成该规则的 `changed`。

**2.5 版本常量**

`src/idca/__init__.py` 的 `__version__` 随本次发版同步到 `0.59.0`（沿用 CR-093 的手工同步约定）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `knowledge/classification.py`、`domains/settings/service.py`、`api/routers/settings.py`、`api/schemas.py`、设置页、审计页 |
| 接口 API | 是 | 新增试跑与恢复两个接口；`custom_rules` 增 `enabled` 字段（默认 true，向后兼容） |
| 数据模型/迁移 | 否 | `enabled` 存在既有 JSON 内，无新表、无迁移 |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | 内置规则不受影响，只影响租户自定义规则 |
| Prompt | 否 | — |
| 部署清单 | 否 | — |
| 权限/安全 | 是 | 试跑只读（`settings:read`）；恢复需 `settings:write` 并写审计；停用规则不参与识别 |

## 4. 兼容性与迁移

- 历史自定义规则没有 `enabled` 字段时按启用处理，行为与升级前一致；
- `PUT /settings/classification` 请求体新增可选字段，旧前端不传也合法；
- 恢复只写 `tenant_settings` 与版本表，不回溯已识别的字段，恢复后需重新导入或全量同步才影响存量数据；
- 无数据库迁移，回滚只需还原代码。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**259 passed + 6 skipped**（基线 256 + 3 项新增）；
- `ruff check src tests scripts eval`：通过；
- `alembic check`：无漂移（无迁移）；
- `npx tsc --noEmit`（`apps/web`）：通过。

**5.2 新增用例（[test_classification_rule_history.py](../../../tests/test_classification_rule_history.py)）**

| 用例 | 断言 |
| --- | --- |
| `test_disabled_rule_is_skipped_by_classification` | 停用规则时试跑回落到内置矩阵；启用后命中 `custom:ui-disabled` 且级别/名称正确 |
| `test_restore_rule_version_applies_snapshot_and_audits` | 恢复第 1 版后规则名/级别/启用状态回到快照；追加一版且摘要为 `changed`；审计 `classification_rules_restored`；版本不存在 404 |
| `test_rule_test_rejects_empty_name` | 字段名为空返回 422 |

**5.3 浏览器验收**

- 新增规则保存生成第 1 版；命中测试显示「来源 自定义规则 · custom:ui-rule」；
- 取消「启用」保存生成第 2 版，再试跑回落到内置矩阵；
- 点第 1 版的「恢复此版」后表单重新勾选、提示恢复成功、试跑再次命中自定义规则，历史新增第 3 版；
- 1440 / 1280 / 1024 / 768 / 390 五档无横向溢出，控制台除未登录时的预期 401 外无报错。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 无迁移可回退；已保存的 `enabled=false` 规则在回滚后会被旧代码忽略该字段（按启用处理），不影响可用性；
3. 若需让停用规则彻底消失，回滚前先在设置页删除。

## 7. 遗留与下一步

- 命中测试只按「已保存」配置跑，表单里改了但没保存的规则不参与；
- 恢复没有预览与差异对比，也不支持批量恢复或撤销恢复；
- 停用只是软开关，规则仍计入 20 条上限，也不支持拖拽排序调整优先级；
- 恢复不重算历史字段，也不提示「当前台账里有多少字段是按旧规则识别的」；
- 命中测试一次只跑一个样例，不支持批量样例或从台账里直接选字段。

## 8. 决策记录

- **`enabled` 放 JSON 而不是新表**：规则本来就在 JSON 里，加字段零迁移；历史快照天然包含启用状态；
- **停用在匹配前过滤而不是匹配后跳过**：避免「记住最后一条命中」之类的歧义，也让试跑结果与导入完全一致；
- **试跑复用 `classify_field` 而不是另写一套**：试跑与真实导入必须同源，否则测试通过、导入不生效；
- **恢复 = 追加新版本**：历史只增不改，恢复动作本身也要可追溯；
- **恢复不切矩阵**：用户恢复的是规则内容，矩阵切换有独立的设置入口与审计事件。
