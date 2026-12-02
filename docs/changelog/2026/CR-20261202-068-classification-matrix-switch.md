# CR-20261202-068 · 分级矩阵模板切换

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-068 |
| 项目版本 | v0.42.0 → v0.43.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-061（分类分级起步）、CR-20261202-066（台账分页）、CR-20261202-067（定时/增量同步） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

计划书 §4.3 要求分级策略内置 GB/T 43697-2024、GB/T 35273-2020 与金融 JR/T 0197 三套模板，但此前只有一套 `classification.yaml`，且租户无法选择。本次把矩阵拆成多套外置模板，按租户切换，并补上「切换后如何作用于已有数据」的路径：

1. **三套内置模板**：个人信息保护、通用数据分类分级、金融数据安全分级，规则与元数据均外置可版本化。
2. **租户级切换**：设置页选择模板，保存到租户配置并写审计。
3. **已有数据刷新**：数据库源支持 `full=true` 全量同步，忽略表结构指纹重新采样识别；CSV 源重新导入即可按新模板刷新。

## 2. 变更内容

**2.1 矩阵模板与识别器**

- 新增 [src/idca/knowledge/matrices](../../../src/idca/knowledge/matrices) 三套 YAML：
  - `pii-35273.yaml`：个人信息保护（GB/T 35273-2020），原 14 条规则，默认模板；
  - `gb43697.yaml`：数据分类分级（GB/T 43697-2024），补充设备标识、网络身份与重要数据，共 17 条；
  - `finance-jrt0197.yaml`：金融数据安全分级（JR/T 0197-2020），补充账户、交易、资产、征信与授信，共 19 条。
- [src/idca/knowledge/classification.py](../../../src/idca/knowledge/classification.py)：新增 `MATRIX_IDS` / `DEFAULT_MATRIX_ID` / `normalize_matrix_id` / `available_matrices` / `matrix_info`；`load_matrix(matrix_id)` 按模板缓存；`classify_field(..., matrix_id=)` 按租户模板匹配；五档级别与标签三套模板保持一致。
- 删除旧 `classification.yaml`，规则内容迁入 `matrices/pii-35273.yaml`。

**2.2 租户配置**

- 迁移 `0020_classification_matrix`：`tenant_settings.classification_matrix`（varchar(40)，默认空）。
- [src/idca/platform/models.py](../../../src/idca/platform/models.py)：`TenantSettings.classification_matrix`，空值表示默认模板。
- [src/idca/domains/settings/service.py](../../../src/idca/domains/settings/service.py)：读取当前模板、校验并保存切换；历史非法值回落默认模板。

**2.3 接口**

- 新增 `GET /api/v1/settings/classification`（`settings:read`）：返回当前模板、全部内置模板元数据与最近操作人/时间。
- 新增 `PUT /api/v1/settings/classification`（`settings:write`）：切换模板，非法 ID 返回 400，写审计 `classification_matrix_updated`（`matrix` 与 `previous`）。
- `POST /api/v1/assets/sources/{id}/sync` 新增可选 `full=true`：忽略已存表结构指纹，重新采样全部表并按当前模板识别；审计补 `full`。
- `GET /api/v1/assets/stats` 增加 `matrix_id` / `matrix_name` / `matrix_standard`，`matrix_version` 改为当前租户模板版本。

**2.4 服务层**

- [src/idca/domains/assets/service.py](../../../src/idca/domains/assets/service.py)：导入与同步统一读取租户模板，`classify_field(..., matrix_id=)`；`sync_source(full=)` 控制是否跳过未变表；`stats` 返回当前模板信息。

**2.5 前端**

- [apps/web/src/app/settings/page.tsx](../../../apps/web/src/app/settings/page.tsx)：页面改为「平台设置」，报告配置下方新增「分级矩阵」区块（模板下拉、标准/规则数/版本、保存与提示）。
- [apps/web/src/components/AppShell.tsx](../../../apps/web/src/components/AppShell.tsx)：导航「报告设置」改名「平台设置」。
- [apps/web/src/app/assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：页头展示当前矩阵名称与版本；数据库源新增「全量同步」按钮。
- [apps/web/src/app/audit/page.tsx](../../../apps/web/src/app/audit/page.tsx)：审计筛选新增「分级矩阵切换」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | knowledge 矩阵与识别器、settings service/router、assets service/router、设置页、数据资产页、导航与审计页 |
| 接口 API | 是（向后兼容） | 新增设置接口；同步接口新增可选参数；统计响应新增字段 |
| 数据模型/迁移 | 是 | 迁移 `0020_classification_matrix` 加一列，有默认值 |
| 配置/环境变量 | 否 | 模板随代码内置；租户选择存数据库 |
| 规则 DSL | 否 | 审查规则 DSL 不变 |
| Prompt | 否 | — |
| 部署清单 | 否 | 新模板 YAML 随包发布 |
| 权限/安全 | 否 | 沿用 `settings:read/write`；读取模板不涉及字段数据 |

## 4. 兼容性与迁移

- 未配置的租户（含历史租户）空值回落 `pii-35273`，默认识别结果与升级前一致。
- `GET /assets/stats` 与同步响应只增字段，旧客户端可忽略。
- 升级执行 `alembic upgrade head`；回滚 `alembic downgrade 0019_asset_sync` 删除 `classification_matrix` 列，租户选择丢失并回落默认模板。
- 切换模板不自动重算历史字段：数据库源执行全量同步、CSV 源重新导入后生效。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **197 passed, 6 skipped**（新增 4 项：模板注册与差异、设置切换/越权/审计、导入按租户模板、全量同步刷新） |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 迁移 | `alembic upgrade head` 成功，`alembic check` 无漂移 |
| 浏览器验收 | 设置页切换 GB/T 43697 显示成功提示与标准/规则数；资产页 `device_id` 识别为「个人信息 · GB-DEVICE」；切金融模板重新导入后 `credit_score` 识别为「敏感个人信息 · JR-CREDIT」，`device_id` 回落待确认；1440/390 无横向溢出、无控制台错误 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`：识别器回到单套矩阵，设置页移除矩阵区块；
2. `alembic downgrade 0019_asset_sync` 删除 `classification_matrix` 列；
3. 默认模板规则与旧 `classification.yaml` 内容一致，无需数据修复。

## 7. 关键决策

**D-1 模板固定 ID + YAML 元数据，而不是数据库可编辑**

沿用「配置优于编码」，模板随代码发版、可版本化审计；暂不开放客户在线编辑规则，避免未经校审的规则直接改变分级结论。

**D-2 切换不自动重算历史字段**

历史样例入库前已掩码，直接重算会让仅靠样例命中的字段降级；且大库重算开销不可控。改为显式「全量同步」或重新导入，口径与操作者意图更清楚。

**D-3 全量同步用参数而不是新接口**

复用现有同步与审计链路，`full=true` 只是忽略指纹；前端独立按钮，避免误触。

**D-4 三套模板共用五档级别与标签**

页面、筛选、台账与导出口径不变；模板差异体现在规则与类别，不引入第二套级别体系。

## 8. 已知限制

- 切换模板后已有字段不自动变化：需数据库源全量同步或 CSV 重新导入；全量同步会重新采样全部表，大库耗时明显。
- 模板为内置 YAML，新增行业模板需发版；不支持租户自定义规则、在线编辑与模板版本历史。
- 三套模板是起步版本，规则仍以关键词/正则与字段名为准，不等同于监管机构的完整映射，需合规顾问校审后再用于正式报送。
- 五档级别固定，GB/T 43697 的核心/重要数据、JR/T 0197 的 1~5 级均为映射后的近似口径。
- 全量同步与手动/定时同步无源级锁，可能并发；CSV 源没有全量同步概念，只能重新导入。
- 历史非法模板 ID 会静默回落默认模板，无迁移提示。
- 设置行的 `updated_by/updated_at` 与报告配置共用，页面「最近操作人」不区分是哪一项设置。

## 9. 下一步

1. 同步历史与失败告警；历史样例一次性脱敏脚本。
2. 模板版本化与租户自定义矩阵（需规则校审流程）。
3. 语义通道真实模型评测（STATE §8 第 1 项）。
