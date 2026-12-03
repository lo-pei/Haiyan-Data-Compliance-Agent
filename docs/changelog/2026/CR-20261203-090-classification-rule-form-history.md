# CR-20261203-090 · 自定义分级规则表单化编辑与变更历史

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-090 |
| 项目版本 | v0.57.0 → v0.58.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-087（自定义规则 JSON 配置，留下「无表单化编辑、单条启停、命中测试与变更历史」）；CR-20261203-089（复核历史分页与恢复） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-087 让租户可以维护最多 20 条自定义识别规则，但保存入口是一个 JSON 文本域，实际使用有三个问题：

1. **写不对**：字段名、级别枚举、正则转义都要手写，拼错只能等 422，报错还定位不到第几条；
2. **看不出改了什么**：保存即覆盖，谁在什么时候把哪条规则改成了什么，没有任何痕迹；
3. **无法对账**：导入/同步结果里只留 `custom:rule-id`，想回溯「这条规则当时是什么配置」只能翻聊天记录。

本条把规则编辑改成结构化表单，并给每次实际变更追加一版快照。

## 2. 变更内容

**2.1 表单化编辑**

[settings/page.tsx](../../../apps/web/src/app/settings/page.tsx) 用规则卡片替换 JSON 文本域：

- 每条规则独立编辑：规则 ID、名称、类别、级别（五档下拉）、正则、置信度、关键词；
- 支持新增（上限 20 条，达到上限按钮禁用）与逐条删除；
- 保存前在前端校验：ID 必填且只含字母/数字/下划线/短横线、ID 不重复、类别必填、
  regex 与 keywords 至少一项、正则必须可编译、置信度 0–1；错误提示带「第 N 条规则」定位；
- 保存成功后用接口返回值回填表单与「已保存 N 条」，避免页面状态与库内不一致。

**2.2 变更历史**

- 迁移 [0026_classification_rule_versions.py](../../../alembic/versions/0026_classification_rule_versions.py)
  新建 `classification_rule_versions`：`tenant_id`、租户内自增 `version`、保存时矩阵 `matrix_id`、
  规则快照 `rules`、变更摘要 `changes`、操作者、时间，`(tenant_id, version)` 唯一；
- [service.py](../../../src/idca/domains/settings/service.py) 的 `update_classification` 在规则内容
  实际变化时追加一版：`diff_rules` 按规则 id 比较两版，输出 `added` / `changed` / `removed`
  三类摘要；只切矩阵不写版本，重复保存相同内容也不写；
- 新增 `GET /api/v1/settings/classification/history?limit=&offset=`（`settings:read`），
  时间倒序分页，返回版本号、规则条数、变更摘要、矩阵、操作者与时间，不返回整份规则快照；
- 设置页「规则变更历史」展示最近 10 版：版本号、规则条数、时间、操作者、矩阵与
  「新增 / 修改 / 删除」的规则名称，可「加载更早的变更」。

**2.3 接口与类型**

- [schemas.py](../../../src/idca/api/schemas.py) 新增 `ClassificationRuleChange`、
  `ClassificationRuleVersionRead`、`ClassificationRuleVersionPage`；
- [settings.py](../../../src/idca/api/routers/settings.py) 新增历史查询接口，并在保存时把
  `actor_id` 传入服务层供快照记录；
- 前端 [types.ts](../../../apps/web/src/lib/types.ts)、[api.ts](../../../apps/web/src/lib/api.ts)
  补对应类型与 `listClassificationRuleVersions`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/settings/service.py`、`api/routers/settings.py`、`api/schemas.py`、`platform/models.py`、设置页 |
| 接口 API | 是 | 新增历史查询接口；`PUT /settings/classification` 请求/响应不变 |
| 数据模型/迁移 | 是 | 迁移 0026 新建 `classification_rule_versions` |
| 配置/环境变量 | 否 | 无新增配置 |
| 规则 DSL | 否 | 自定义规则结构与匹配逻辑不变 |
| Prompt | 否 | — |
| 部署清单 | 是 | 部署需执行 `alembic upgrade head` |
| 权限/安全 | 是 | 历史沿用 `settings:read`，租户过滤；快照记录操作者邮箱 |

## 4. 兼容性与迁移

- 历史表是新增表，不改变 `tenant_settings.classification_custom_rules` 的存储与读取，
  存量规则照常生效；升级后第一次保存才产生第 1 版，之前没有可追溯记录；
- `PUT /settings/classification` 的语义与校验保持原样（JSON 数组、最多 20 条、非法 422），
  前端表单只是把同样的结构可视化；
- 规则不变时保存不写历史，避免「点一次多一版」的噪音；
- 历史查询接口为只读新增，旧前端不受影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**254 passed + 6 skipped，另有 1 项既有审计排序用例偶发失败**
  （`test_audit_read_writes_event`：同一整秒内两条审计流水的 `created_at` 相同、按随机 UUID 兜底导致顺序不定，
  与本次改动无关，已由 CR-20261203-091 修复）；本 CR 新增的两个用例均通过；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：无漂移；
- `npx tsc --noEmit`（`apps/web`）：通过。

**5.2 新增用例（[test_classification_rule_history.py](../../../tests/test_classification_rule_history.py)）**

| 用例 | 断言 |
| --- | --- |
| `test_rule_history_records_version_and_changes` | 新增两条规则产生 1 版（两条 added）；重复保存不增版；改一条/删一条/加一条时同版含 changed/removed/added，版本号 +1；`limit/offset` 分页正确 |
| `test_rule_history_is_tenant_scoped` | 另一租户的合规专员可读设置，但历史为空，看不到 A 租户的规则快照 |

**5.3 浏览器验收**

临时库 + 真实页面（puppeteer）：

- 设置页不再有 JSON 文本域（`#custom-rules` 不存在），规则以卡片表单呈现；
- 新增一条规则（ID `ui-rule`、类别、关键词、级别内部），保存后出现「第 1 版 · 1 条规则」与「新增：ui-rule」；
- 改名「内部工号」并调为敏感个人信息后保存，出现「第 2 版 · 1 条规则」与「修改：内部工号」；
- 接口复核：`custom_rules` 为修改后的规则，历史 `total=2`，第 2 版 `changes=[{"action":"changed","id":"ui-rule","name":"内部工号"}]`；
- 1440 / 1280 / 1024 / 768 / 390 五档均无横向溢出，控制台除未登录时的预期 401 外无报错。

## 6. 回滚方案

1. 代码层：`git revert <本 CR 提交>`；
2. 数据层：`alembic downgrade 0025_decision_restore`（删除历史表，规则本体不受影响）；
3. 前端回退后恢复 JSON 文本域，`tenant_settings` 中的规则数据仍可直接编辑。

## 7. 遗留与下一步

- 只做了「看历史」，没有「恢复到某一版」；历史快照虽已存整份规则，但接口未返回、页面未展示；
- 仍无单条启停、命中测试（拿一段样例值试跑规则）与规则排序优先级调整；
- 变更摘要是按 id 的粗粒度判断：改一个字段与整条重写都记为 `changed`，不展示字段级差异；
- 历史无留存清理（会长随保存次数增长），也无按操作者/时间筛选；
- 同一租户并发保存会撞 `(tenant_id, version)` 唯一约束，当前未做重试；页面为单管理员操作，风险低；
- 规则仍按租户全局生效，不按数据源/资产限定；矩阵升级仍不提示旧版本字段，也不自动重算。

## 8. 决策记录

- **表单 + 前端校验而不是继续用 JSON**：自定义规则是给数据治理人员用的，不该要求会写 JSON；
- **只在实际变化时记版本**：保存动作本身不是变更，避免历史被重复点击淹没；
- **存整份快照而不是只存 diff**：diff 便于阅读，快照才能支撑后续「恢复到某一版」与对账；
- **版本号按租户自增而不是全局**：页面按租户展示与排序，租户内连续更直观；唯一约束兜底；
- **历史接口不返回整份规则**：列表只需要摘要，避免一次拉回 20 条规则 × N 版；
- **切矩阵不写规则版本**：规则内容没变，矩阵切换已有独立审计事件，混在一起会让历史语义模糊。
