# CR-20261204-165 · 租户级自动会签人配置（按严重程度）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-165 |
| 项目版本 | v0.124.0 → v0.125.0 |
| 变更类型 | feat（新增设置项，无行为破坏） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-132（按严重程度自动带出会签人）、CR-20261204-164（租户级附件上限，同一租户覆盖模式）、CR-20261202-057（`tenant_settings` 与按租户配置回落模式起点） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改任务创建时，若未显式填写会签人，会按严重程度从全局 JSON 配置 `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY` 自动带出（CR-132）。但该配置是进程级的：同一实例上的所有租户共享同一份映射，试点客户无法各自指定本组织的会签邮箱；修改还要运维改环境变量并重启。STATE §8 下一步第 4 条一直列着「自动会签人的租户级配置与页面维护」，§7 也如实记录「自动会签人依赖全局 JSON 配置，无租户级与页面维护」。

本 CR 把该映射下沉到 `tenant_settings`（迁移 0048），租户管理员可在设置页按高/中/低三档维护；创建任务时「租户覆盖优先，否则回落全局」。与 CR-164 的附件上限不同，这里采用**整表替换**语义：租户一旦配置，就整体替代全局映射，缺失的严重度不自动带出——避免「全局有、租户只想加一档」时出现难以解释的混合来源。

## 2. 变更内容

### 2.1 数据模型与迁移

- `TenantSettings` 新增列 `remediation_approvers_by_severity`（`JSON`，可空，`platform/models.py`）。NULL = 未配置、回落全局 `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY`；非 NULL 的 JSON 对象整表替换全局映射。
- 迁移 `0048_tenant_remediation_approvers`（`down_revision = 0047_tenant_attachment_limits`）：`upgrade` 加列，`downgrade` 删除。

### 2.2 整改侧生效逻辑（`domains/compliance/remediation.py`）

- 新增常量 `APPROVER_SEVERITIES = ("high", "medium", "low")`，与任务严重度枚举对齐。
- 新增 `_auto_approvers(session, tenant_id, severity)`：查租户设置行，覆盖值是 dict 时取对应档位并 `normalize_approvers` 归一（去空、去重、小写，超 10 位告警并返回空）；否则走既有 `default_approvers(severity)`（读全局配置）。
- `create_task` 的自动带出改调 `_auto_approvers`；显式传入 `approvers` 时仍优先，不受影响。

### 2.3 服务层（`domains/settings/service.py`）

- `SettingsService.remediation_approvers(tenant_id)`：返回 `(override, effective, global)` 三元组——覆盖原始值（None = 未覆盖；入库时已剔除空档，故非空对象即「覆盖存在」）、三档生效映射与三档全局映射，供页面展示「跟随全局/租户覆盖」与生效值。
- `SettingsService.update_remediation_approvers(tenant_id, actor_email, *, by_severity)`：`None` 清除覆盖；非 None 时逐档归一、只保留非空列表后整表写入（空对象 `{}` = 显式关闭自动会签），更新 `updated_by`。

### 2.4 接口（`api/routers/settings.py`、`api/schemas.py`）

- `GET /api/v1/settings/remediation-approvers`（`settings:read`）：返回 `RemediationApproversRead`——`by_severity`（覆盖原始值，可为 null）、`effective_by_severity`、`global_by_severity`、`max_approvers`、`updated_by`、`updated_at`。
- `PUT /api/v1/settings/remediation-approvers`（`settings:write`）：`by_severity` 为 `dict[Literal["high","medium","low"], list[str]] | None`，未知档位键 422，任一档超过 10 位 422（`model_validator`，与 `remediation.MAX_APPROVERS` 一致）；写审计 `settings_updated`，detail 含 `section=remediation_approvers`、`overridden` 与按档计数 `counts`。返回体与 GET 相同。

### 2.5 前端（`apps/web`）

- `lib/types.ts`：新增 `RemediationApproverSeverity`、`RemediationApprovers`；`lib/api.ts`：`getRemediationApprovers()` / `updateRemediationApprovers()`。
- 设置页新增「自动会签人」区块（位于附件上限与分级矩阵之间）：
  - 三档逗号/顿号分隔输入，placeholder 展示全局默认值（未配置时提示「留空则不自动带出」）；
  - 展示三档生效值与来源（跟随部署全局配置 / 租户覆盖）、最近操作人；
  - 「保存会签人」（每档 ≤ `max_approvers` 校验，全部留空时拦截并提示）与「清空覆盖（回落全局）」；
  - `load()` 并行拉取该配置，保存/清空后回填。

### 2.6 测试

新增 `tests/test_remediation_approver_settings.py`（9 用例）：

- 未配置租户：`by_severity` 为 null、生效值与全局一致（默认未启用自动会签，三档均空）、`updated_at` 为 null；
- 写入持久化并归一：大小写、重复、空白被清洗，空档不落库，admin 写、reviewer 复读；
- 覆盖按租户隔离（另一租户不受影响）；
- 创建任务时租户覆盖优先于全局：租户配了 high、全局另有 medium 时，medium 任务**不回落全局**（整表替换）；
- 空对象 `{}` = 显式关闭：覆盖存在但三档均不带出，创建任务无人自动填入；
- 清空覆盖后读取与创建任务均回落全局；
- 非法 payload 422：未知档位键、单档超过 10 位；
- 写权限校验（reviewer / auditor / outsider 均 403）；
- 审计 detail：`section=remediation_approvers`、`overridden`、`counts`，清空后 `overridden=false` 且 `counts={}`。

### 2.7 文档

本 CR；`docs/changelog/README.md` 索引、`STATE.md`、`docs/下一步清单.md` 与三处版本号（0.125.0）同步。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 迁移 0048：`tenant_settings` 加 `remediation_approvers_by_severity` 一列（可空 JSON，无回填） |
| 接口 | 新增 `GET/PUT /api/v1/settings/remediation-approvers`；既有接口无契约变化 |
| 前端 | 设置页新增「自动会签人」区块；类型与 API 客户端各增一处 |
| 测试 | 新增 `tests/test_remediation_approver_settings.py` 9 用例 |
| 配置 | 全局 `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY` 保留为默认值与回落值 |
| 文档 | 本 CR、索引、STATE、下一步清单、版本号三处 |

## 4. 兼容性与迁移

- 加列迁移默认 NULL：**现网行为不变**，所有租户继续回落全局配置，无需数据回填。
- 既有全局配置的 monkeypatch 测试（`test_remediation.py::test_approvers_auto_filled_by_severity`）不受影响：无租户覆盖时 `_auto_approvers` 直接走原 `default_approvers`，读的是模块内 `get_settings()` 符号。
- 审计 `settings_updated` 的 detail 仅新增 `section=remediation_approvers` 一类取值，既有按事件筛选的消费者不受影响。
- 语义提醒：租户覆盖是**整表替换**而非逐档回落。PUT 传空对象 `{}` 表示显式关闭自动会签；要恢复全局行为应传 `null`（页面「清空覆盖」按钮即此语义）。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_remediation_approver_settings.py -q` → **9 passed**（7.88s）。

**5.2 静态检查**：`ruff check src tests` 全部通过；`npx tsc --noEmit` 退出码 0。

**5.3 迁移**：`alembic upgrade head` 应用到本地开发库后，`alembic check` → 「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **511 passed + 6 skipped**（188.26s，退出码 0；SQLite 基线；新增 9 个用例）。

## 6. 回滚方案

1. `alembic downgrade 0047_tenant_attachment_limits` 删除该列（已写入的租户覆盖随之丢失，自动会签回落全局配置，无数据损坏）。
2. 回退 `platform/models.py`、`domains/compliance/remediation.py`、`domains/settings/service.py`、`api/schemas.py`、`api/routers/settings.py` 的相关改动与迁移文件 0048。
3. 删除 `tests/test_remediation_approver_settings.py`，前端回退类型 / API 客户端 / 设置页区块。
4. 版本号回退 0.124.0，STATE / 索引 / 下一步清单回退对应行。

## 7. 遗留与下一步

- 自动会签人仍只有 email 列表：无审批角色/审批组、不能按组织架构选人，也不校验邮箱是否为本租户成员。
- 自动模式通过人数仍固定为全员通过；自动带出的会签人不发通知。
- 页面不提供「全部档位显式关闭」入口（需 API 传空对象 `{}`），避免手滑保存导致自动会签静默失效。
- 整改其余设置项仍未做：重开审批与次数统计、告警邮件模板化与短信通道、转派通知与批量转派。

## 8. 决策记录

- **整表替换而非逐档回落**：附件上限是两列、逐项回落自然；会签人是三个档位的映射，若逐档回落，租户「只配 high」时 medium/low 会悄悄来自全局，来源难以解释。整表替换让「租户覆盖」边界清晰，空档 = 不带出，符合最小惊讶原则；代价是租户需要一次配齐想要的档位（页面 placeholder 已展示全局默认，便于照填）。
- **空对象 `{}` = 显式关闭、null = 清除覆盖**：需要一个可表达的「本租户完全不要自动会签」状态（如已有人工分派流程），与「跟随全局」区分开；API 保留该能力，页面只提供更安全的两个入口。
- **存储时归一化并丢弃空列表**：与 `normalize_approvers`（≤10 位、去重、小写）保持单一实现；入库即规范，读取侧无需再纠错，也让「覆盖存在」的判定简化为「非 NULL 的 dict」。
- **`_auto_approvers` 在无租户覆盖时直接走原 `default_approvers`**：保持既有全局配置 monkeypatch 测试语义不变，避免为租户覆盖改造侵入原函数。
- **测试通过 finally 清除租户覆盖**：用例共享同一临时 SQLite，不清除会污染其他用例的创建任务断言。