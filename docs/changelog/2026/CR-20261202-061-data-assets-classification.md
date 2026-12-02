# CR-20261202-061 · 数据资产分类分级起步

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-061 |
| 项目版本 | v0.35.0 → v0.36.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M2 试点（C3 起步） |
| 关联 CR | CR-20261202-060（上一改动）、CR-20261202-045（画像词表由规则推导） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

计划书 §4.3 的 C3 目标包含 6 类连接器、敏感识别器、可配置分级矩阵、数据地图、复核流与台账导出；M2 验收只要求 3 个连接器 + 识别器 + 矩阵。一次性把连接器与地图做完会引入凭据管理、网络访问与大规模 UI，风险集中在不可控处。

本次先做「口径与台账」这一步：数据源/资产/字段元数据落库，CSV 导入字段与样例，按内置矩阵做确定性识别，低置信度与未命中进入待确认，人工可逐条确认。外部库连接器、数据地图与台账导出留到后续 CR。

## 2. 变更内容

**2.1 数据模型与迁移**

- [src/idca/platform/models.py](../../../src/idca/platform/models.py) 新增四张表：
  - `datasources`：租户内数据源（`kind` 为 csv/manual），记录创建人；
  - `data_assets`：数据源下的资产（库表），`(source_id, name)` 唯一；
  - `data_fields`：字段名、类型、注释与样例拼接，`(asset_id, name)` 唯一；
  - `classifications`：每字段一条当前分级（level/category/rule_id/confidence/source/status/reviewed_by/reviewed_at）。
- 新增 [alembic/versions/0017_data_assets.py](../../../alembic/versions/0017_data_assets.py)，四表均带 `tenant_id` 索引。

**2.2 识别器与分级矩阵**

- 新增 [src/idca/knowledge/classification.yaml](../../../src/idca/knowledge/classification.yaml)：13 条规则覆盖身份证、银行卡、护照、生物识别、健康医疗、认证凭据、行踪轨迹、手机号、邮箱、车牌、姓名、地址、统一社会信用代码与业务数据；五档级别 `public/internal/personal/sensitive/unknown`。
- 新增 [src/idca/knowledge/classification.py](../../../src/idca/knowledge/classification.py)：规则自上而下匹配，**样例值命中优先于字段名/注释**，命中第一条即返回；未命中落 `unknown` 并交人工确认。矩阵带版本号，加载时校验级别合法性。

**2.3 服务与接口**

- 新增 [src/idca/domains/assets/service.py](../../../src/idca/domains/assets/service.py)：
  - 数据源创建与列表（带资产/字段计数）、数据源详情（资产 → 字段 → 分级）；
  - `import_csv`：列 `asset, field` 必填，`type/comment/sample` 可选，`sample` 用 `|` 分隔多值；单次上限 5000 行/5 MB，支持 UTF-8(BOM) 与 GBK；按名称 upsert，**人工确认过的分级不被重导覆盖**；
  - `list_fields` 支持按级别/状态过滤与分页；
  - `reclassify_field` 人工确认：`source=manual`、`status=confirmed`、`confidence=1.0` 并记录复核人；
  - `stats`：数据源/资产/字段/各级别数量与矩阵版本。
- 新增 [src/idca/api/routers/assets.py](../../../src/idca/api/routers/assets.py)：
  - `GET /assets/stats`、`GET/POST /assets/sources`、`GET /assets/sources/{id}`、`POST /assets/sources/{id}/import`、`GET /assets/fields`、`PATCH /assets/fields/{id}`；
  - 权限沿用既有 `asset:read` / `asset:write`（管理员全量、数据治理工程师读写、审计员只读）；
  - 审计新增 `data_source_created`、`data_fields_imported`、`data_field_reclassified`。

**2.4 前端**

- 新增 [apps/web/src/app/assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：指标条（数据源/资产/字段/敏感字段）、新建数据源、CSV 导入、分级筛选、字段台账与逐条改级；非写角色隐藏创建/导入/改级入口。
- [AppShell.tsx](../../../apps/web/src/components/AppShell.tsx) 的「数据资产」导航从「未开放」改为可用，并按 `asset:read` 角色展示。
- [audit/page.tsx](../../../apps/web/src/app/audit/page.tsx) 事件筛选与配色补三个新事件。
- [lib/types.ts](../../../apps/web/src/lib/types.ts)、[lib/api.ts](../../../apps/web/src/lib/api.ts) 补资产类型与接口封装。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/assets`、`knowledge/classification.*`、`api/routers/assets.py`、数据资产页；改动 models、main、deps、schemas、AppShell、审计页、前端 types/api |
| 接口 API | 是（新增） | 新增 `/api/v1/assets/*` 六个接口 |
| 数据模型/迁移 | 是 | 迁移 0017 新建四张表 |
| 配置/环境变量 | 否 | 矩阵随代码内置，无新增环境变量 |
| 规则 DSL | 否 | 审查规则 DSL 不变；分级矩阵为独立 YAML |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移带上 0017 |
| 权限/安全 | 是（复用） | 启用既有 `asset:read/write`；跨租户按 `tenant_id` 过滤；样例仅截断存储，未掩码 |

## 4. 兼容性与迁移

- 只新增表与接口，不改既有表；升级后旧功能不受影响。
- `asset:read/write` 权限码早已存在，本次无权限矩阵变更；启动时的角色同步会把既有租户角色对齐预设。
- 审计新增三个事件，历史查询不受影响。
- 数据资产页对无 `asset:read` 的角色隐藏入口，直接访问 URL 会看到 403 文案。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **181 passed, 4 skipped**（基线 175 + 本次新增 6） |
| 迁移 | 0017 升级、降级到 0016 再升级通过，`alembic check` 无漂移 |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 浏览器验收 | 新建数据源 → 导入 5 个字段 → 自动分级为敏感 2 / 个人信息 1 / 内部 1 / 待确认 1；人工把 id_card 改为内部数据后提示成功；1440/390 两档无横向溢出、无控制台错误 |

新增用例 [tests/test_assets.py](../../../tests/test_assets.py)：

1. 识别器样例优先与关键字回退，未命中为 unknown；
2. CSV 导入与资产/字段计数、分级结果；
3. 人工确认后重新导入不被覆盖；
4. 分级统计（各级数量与矩阵版本）；
5. 权限：合规专员 403、审计员只读、写操作 403；
6. 审计：数据源创建与字段导入事件。

## 6. 回滚方案

1. `alembic downgrade 0016_report_template_branding` 删除四张表（分级台账数据一并丢失，需先导出）；
2. `git revert <本 CR 提交>`：移除资产接口、识别矩阵、数据资产页与导航；
3. 回滚后工作台/审查/审计/设置功能不受影响。

## 7. 关键决策

**D-1 先 CSV/手工导入，不接真实数据库连接器**

真实连接器涉及凭据存储、网络白名单与方言差异，一旦先做会把风险压在基础设施上；CSV 元数据能完整验证识别与分级口径，后续连接器只需替换采集层。

**D-2 样例命中优先于字段名，命中第一条即返回**

样例值是最强证据（如 18 位身份证号），字段名可能叫 `u_cert` 这类缩写；规则按严重度排序，先命中先返回，避免同一字段被低级别规则抢占。

**D-3 未知不猜，落到待确认**

分级错误的代价高于多一次人工确认；未命中统一 `unknown`，页面与统计都单列，形成最小复核队列。

**D-4 人工确认不被自动识别覆盖**

重导元数据只更新名称/类型/注释/样例，`status=confirmed` 的分级保持不变；否则每次同步都会把人工结论冲掉。

**D-5 复用 asset 权限与现有审计机制**

权限码与角色预设早已为 C3 预留，不需要为本次新增权限；审计沿用旁路写入，导入/确认都可追溯。

## 8. 已知限制

- 无真实数据库连接器（PostgreSQL/MySQL 等），只支持 CSV 元数据导入；无元数据定时同步、无采样比例与行数。
- 样例值是原样截断存储与展示，未做掩码；生产导入前需先在来源侧脱敏，否则页面会成为敏感数据展示面。
- 只有一套内置矩阵，不能切换 GB/T 43697、金融 JR/T 0197 模板，也没有租户级自定义分级策略。
- 无数据地图（系统/库/表/字段四级下钻与热力）、无分级台账 Excel 导出、无批量确认与复核队列分派。
- 字段唯一性按「资产名 + 字段名」，同名资产在不同 schema 下会合并；数据源与资产无删除/改名接口。
- CSV 单次 5000 行、5 MB；大表需人工拆分；识别是确定性规则，缩写字段名与无样例字段容易落到待确认。

## 9. 下一步

1. 真实连接器与元数据同步（PostgreSQL 优先），样例脱敏后再入库。
2. 数据地图与分级台账导出；复核队列批量确认与分派。
3. 分级矩阵模板切换（GB/T 43697 / JR/T 0197）与租户自定义；语义字段识别作为长尾补充。
