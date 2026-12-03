# CR-20261203-087 · 分级矩阵版本快照与租户自定义规则

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-087 |
| 项目版本 | v0.54.0 → v0.55.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261202-068（矩阵模板切换，留下「不支持在线编辑、自定义规则与版本历史」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

分级矩阵此前只有「当前选了哪套模板」这一个状态：

- 字段上的分级结果只存 `rule_id` / `confidence`，不记录用了哪套矩阵、哪个版本；切换模板或升级矩阵后，历史结论无法解释「当时按什么标准判的」；
- 客户内部的字段口径（员工工号、内部编号、业务专有标识）无处安放，只能改内置 YAML 或永远落「待确认」；
- 审计里只有矩阵 ID，没有规则内容，客户问「谁加了什么规则」查不到。

本条做两件事：给每条分级结果加矩阵与版本快照；允许租户维护最多 20 条自定义识别规则，命中优先于内置规则。

## 2. 变更内容

**2.1 数据模型与迁移（0024）**

[models.py](../../../src/idca/platform/models.py)：

- `Classification` 新增 `matrix_id` / `matrix_version`：识别时写入的矩阵快照；
- `TenantSettings` 新增 `classification_custom_rules`（JSON 数组，默认空）。

[migration 0024](../../../alembic/versions/0024_classification_rules.py)：三个新列，`down_revision = 0023_finding_decisions`。

**2.2 识别逻辑**

[knowledge/classification.py](../../../src/idca/knowledge/classification.py)：

- 抽出 `_parse_rule`，YAML 与自定义规则共用同一套解析；
- 新增 `build_custom_rules(items)`：最多 20 条，坏规则跳过并记日志（避免一条脏数据让整个导入失败）；
- `classify_field(..., custom_rules=...)`：自定义规则排在矩阵规则之前，命中后 `rule_id` 带 `custom:` 前缀，样例正则仍优先于字段名/注释。

**2.3 业务与接口**

- [assets/service.py](../../../src/idca/domains/assets/service.py)：导入/同步时一次读出矩阵与自定义规则，写入 `matrix_id` / `matrix_version`；`_classification_read` 返回这两个字段；
- [settings/service.py](../../../src/idca/domains/settings/service.py)：新增 `classification_custom_rules` 与 `update_classification`；`custom_rules=None` 表示保留原规则；
- [settings.py](../../../src/idca/api/routers/settings.py)：`GET/PUT /settings/classification` 返回并保存自定义规则，审计 `classification_matrix_updated` 增加 `custom_rule_count` 与规则 ID 列表；
- [assets.py](../../../src/idca/api/routers/assets.py)：台账 CSV / Excel 在「规则」后新增「分级矩阵」「矩阵版本」两列。

**2.4 校验**

[schemas.py](../../../src/idca/api/schemas.py) 新增 `ClassificationCustomRule`：`id` 仅字母数字下划线短横、`category` 必填、`level` 限五档、`regex` 必须可编译、`regex` 与 `keywords` 至少一项、列表最多 20 条、ID 不可重复；不合法直接 422。

**2.5 前端**

[settings/page.tsx](../../../apps/web/src/app/settings/page.tsx)：分级矩阵区块下新增「自定义识别规则（JSON 数组）」编辑器，带示例与结构说明，保存后回显条数与服务端校验错误；`sm` 以下单列排布。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`knowledge/classification.py`、`domains/{assets,settings}`、`api/{schemas,routers}`、`apps/web` |
| 接口 API | 是 | `GET/PUT /settings/classification` 增 `custom_rules`；字段分级结果增 `matrix_id` / `matrix_version`；台账导出多两列 |
| 数据模型/迁移 | 是 | 三个新列，迁移 0024；本机 `var/idca.db` 已升级 |
| 配置/环境变量 | 否 | 自定义规则按租户存库，不用环境变量 |
| 规则 DSL | 否 | 与审查规则 DSL 无关 |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移 |
| 权限/安全 | 是 | 规则读写需 `settings:write`，按租户隔离；自定义正则受长度与编译校验 |

## 4. 兼容性与迁移

- 迁移只加列：历史分级记录 `matrix_id` / `matrix_version` 为空，页面与导出显示为空，不伪造历史；
- `PUT /settings/classification` 不传 `custom_rules` 时保留原规则，老前端行为不变；
- 自定义规则只在之后的导入/同步生效，已有字段需对数据库源执行全量同步或 CSV 重新导入；
- 字段分级响应新增键，老前端忽略即可。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**237 passed + 6 skipped**（基线 235 + 2 项新用例）；
- `ruff check src tests alembic`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic upgrade head` + `alembic check`：升级到 0024，无漂移。

**5.2 新增用例（`tests/test_classification_matrix.py`）**

| 用例 | 断言 |
| --- | --- |
| `test_custom_rules_override_builtin_and_record_matrix` | 自定义正则把手机号判为 `internal`（内置规则会判敏感）、`rule_id=custom:phone-internal`；关键词命中工号；`matrix_id`/`matrix_version` 落库；只切矩阵不传规则时保留；空数组清空；导出表头含「分级矩阵」「矩阵版本」 |
| `test_custom_rule_validation` | 未知级别、无匹配条件、非法 ID、坏正则、重复 ID、超过 20 条均 422 |

**5.3 浏览器实测（临时实例 8011 + 前端 3100）**

- 设置页「自定义识别规则」初始为 `[]`，填入一条规则点「保存规则」后显示「已保存 1 条自定义规则」；
- 重新进入页面规则仍在；1440 / 1280 / 1024 / 768 / 390 五档无横向滚动；
- 首版把示例塞在说明段落里，390 宽换行难看，已拆成独立一行并加 `break-all`，复测正常。

## 6. 回滚方案

1. 代码层：`git revert <本 CR 提交>`；
2. 数据层：`alembic downgrade 0023_finding_decisions` 删除三个新列；已保存的自定义规则会丢失，需要先导出 JSON；
3. 内置矩阵与已有分级结果不受影响，回滚后识别恢复为「只用内置规则」。

## 7. 遗留与下一步

- 规则编辑器是 JSON 文本域，没有表单化编辑、单条启停、命中测试与历史版本；
- 自定义规则不参与「矩阵模板」的概念，切模板不会切换规则；也没有按资产/数据源生效的范围控制；
- 规则变更只改审计计数与 ID 列表，不存变更前后的完整内容；
- 已有字段不会自动重算，仍需全量同步或重新导入；
- 矩阵升级（YAML 版本变化）不会自动提示「哪些字段按旧版本识别」。

## 8. 决策记录

- **版本快照存在 `classifications` 而不是 `data_fields`**：分级结论属于 Classification，数据字段只是元数据；手工确认时保留最近一次自动识别的矩阵快照，便于解释来源；
- **自定义规则优先于内置规则**：租户口径应当能覆盖标准模板，否则「自定义」无意义；冲突时靠 `custom:` 前缀可识别；
- **JSON 数组存 `tenant_settings` 而不是新表**：最多 20 条、随设置整体读写，建表反而增加迁移与查询成本；需要单条启停/历史时再拆表；
- **坏规则跳过而不是整体失败**：导入/同步是批量任务，一条历史脏数据不应让整个数据源无法识别；设置接口仍严格校验，正常路径不会写入坏规则；
- **编辑界面用 JSON 文本域**：规则本质是正则与关键词组合，表单化收益低、开发量大；示例与校验错误足以让管理员自查。
