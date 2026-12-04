# CR-20261204-164 · 租户级整改附件配额与单任务上限配置

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-164 |
| 项目版本 | v0.123.0 → v0.124.0 |
| 变更类型 | feat（新增设置项，无行为破坏） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-124（整改附件租户配额）、CR-20261204-128（单任务附件数量上限）、CR-20261202-057（`tenant_settings` 与按租户配置回落模式起点） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改附件自 CR-124 / CR-128 起有两道上限：租户总量配额 `IDCA_REMEDIATION_ATTACHMENT_QUOTA_MB`（默认 500 MB）与单任务数量上限 `IDCA_REMEDIATION_ATTACHMENT_LIMIT`（默认 20），**0 均表示不限制**。但两者都只读全局部署配置——同一实例上的所有租户共享同一上限，试点客户无法各自按合同约定配额。STATE §8 下一步第 4 条一直列着「租户级配额与单任务附件上限的设置界面」，§7 也如实记录了「按全局配置、无租户级设置」。

本 CR 把两个上限下沉到 `tenant_settings`（迁移 0047），租户管理员可在设置页覆盖；**未覆盖（NULL）的项回落全局配置，0 表示不限制**，与全局语义、报告配置的「留空回落」语义完全一致。上传链路按「租户覆盖优先、否则全局」解析生效值。

## 2. 变更内容

### 2.1 数据模型与迁移

- `TenantSettings` 新增两列（`platform/models.py`）：`attachment_quota_mb`、`attachment_limit`，均为可空 `Integer`。NULL = 未覆盖、回落全局；0 = 不限制。
- 迁移 `0047_tenant_attachment_limits`（`down_revision = 0046_law_qa_feedback_reason`）：`upgrade` 加两列，`downgrade` 依次删除。

### 2.2 服务层（`domains/settings/service.py`）

- `SettingsService.attachment_limits(tenant_id)`：返回 `(quota, limit, effective_quota, effective_limit)`——前两项为租户覆盖原始值（None = 未配置），后两项为回落全局后的生效值。
- `SettingsService.update_attachment_limits(tenant_id, actor_email, *, quota_mb, limit)`：取或建租户设置行，整表写入两项与 `updated_by`，None 即清除覆盖；返回刷新后的行。

### 2.3 接口（`api/routers/settings.py`、`api/schemas.py`）

- `GET /api/v1/settings/attachments`（`settings:read`）：返回 `AttachmentLimitsRead`——`quota_mb` / `limit`（覆盖原始值，可为 null）、`effective_quota_mb` / `effective_limit`、`global_quota_mb` / `global_limit`、`updated_by`、`updated_at`。
- `PUT /api/v1/settings/attachments`（`settings:write`）：整表替换（null 清除覆盖），校验 `quota_mb ∈ [0, 102400]`、`limit ∈ [0, 1000]`，越界 422；写审计 `settings_updated`，detail 含 `section=attachments`、`quota_mb`、`limit`、`quota_overridden`、`limit_overridden`。返回体与 GET 相同，便于前端一次保存后回填。
- 报告配置 PUT 的审计 detail 顺带补 `section=report` 键（向后兼容，仅新增键）。

### 2.4 上传链路（`domains/compliance/remediation.py`）

- 新增 `_attachment_limits(session, tenant_id)`：先取全局 `get_settings()` 的配额与数量上限，再查租户设置行，覆盖值非 None 时逐项替换。
- `add_attachment` 的配额与单任务数量校验改用该函数解析的生效值；校验顺序、错误文案（「租户附件配额不足」「单个任务附件已达上限 N 个」）不变。
- 覆盖解析保留在 remediation 模块内、继续使用本模块的 `get_settings` 符号，既有 monkeypatch 全局配置的测试不受影响。

### 2.5 前端（`apps/web`）

- `lib/types.ts`：新增 `AttachmentLimits` 类型；`lib/api.ts`：`getAttachmentLimits()` / `updateAttachmentLimits()`。
- 设置页新增「附件存储上限」区块（位于报告配置说明与分级矩阵之间）：展示生效值（配额 X MB / 不限制 · 单任务 X 个 / 不限制）、两个数字输入（空 = 跟随全局，placeholder 给出全局默认值）、「保存」与「清空覆盖」按钮、最近操作人；非负整数校验，保存后回填。

### 2.6 测试

新增 `tests/test_attachment_limits.py`（9 用例）：

- 未配置租户回落全局（覆盖原始值为 null、生效值等于全局、`updated_at` 为 null）；
- 写入持久化并返回生效值（admin 写，reviewer 复读）；
- 逐字段 null 回落（`quota_mb=0` 不限制、`limit=null` 回落全局）;
- 覆盖按租户隔离（另一租户不受影响）；
- 越界值 422（-1 / 1001）；
- 写权限校验（reviewer / auditor / outsider 均 403）；
- 审计 detail 含 `section=attachments` 与覆盖标记；
- 上传链路租户覆盖优先：全局不限制时租户上限 1 仍拒绝第二个附件；清空覆盖后回落 monkeypatch 的全局上限。

### 2.7 文档

本 CR；`docs/changelog/README.md` 索引、`STATE.md`、`docs/下一步清单.md` 与三处版本号（0.124.0）同步。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 迁移 0047：`tenant_settings` 加 `attachment_quota_mb` / `attachment_limit` 两列（可空，无回填） |
| 接口 | 新增 `GET/PUT /api/v1/settings/attachments`；既有接口无契约变化 |
| 前端 | 设置页新增「附件存储上限」区块；类型与 API 客户端各增一处 |
| 测试 | 新增 `tests/test_attachment_limits.py` 9 用例 |
| 配置 | 全局 `IDCA_REMEDIATION_ATTACHMENT_QUOTA_MB` / `IDCA_REMEDIATION_ATTACHMENT_LIMIT` 保留为默认值与回落值 |
| 文档 | 本 CR、索引、STATE、下一步清单、版本号三处 |

## 4. 兼容性与迁移

- 加列迁移默认 NULL：**现网行为不变**，所有租户继续回落全局配置，无需数据回填。
- 无接口参数变化；审计 `settings_updated` 的 detail 仅新增键（`section` 等），历史查询与前端筛选不受影响。
- PUT 为整表替换：只传一项时另一项视为清除覆盖（回落全局）——与 `PUT /settings/report` 的「未传即清除覆盖」语义一致，前端总是同时提交两项。
- 0 = 不限制的语义与 CR-124 / CR-128 的全局配置保持一致。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_attachment_limits.py tests/test_remediation_attachments.py tests/test_report_settings.py -q` → **28 passed**（20.57s）。

**5.2 静态检查**：`ruff check src tests scripts alembic` 全部通过；`npx tsc --noEmit` 退出码 0。

**5.3 迁移**：`alembic upgrade head` 应用到本地开发库后，`alembic check` → 「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **502 passed + 6 skipped**（214.10s，退出码 0；SQLite 基线；新增 9 个用例）。

## 6. 回滚方案

1. `alembic downgrade 0046_law_qa_feedback_reason` 删除两列（已写入的租户覆盖值随之丢失，上传校验自动回落全局配置，无数据损坏）。
2. 回退 `platform/models.py`、`domains/settings/service.py`、`api/schemas.py`、`api/routers/settings.py`、`domains/compliance/remediation.py` 的相关改动与迁移文件 0047。
3. 删除 `tests/test_attachment_limits.py`，前端回退类型 / API 客户端 / 设置页区块。
4. 版本号回退 0.123.0，STATE / 索引 / 下一步清单回退对应行。

## 7. 遗留与下一步

- 附件使用率展示（已用字节 / 配额、进度条）仍未做；并发上传仍可能略超配额（沿用 CR-124 结论）。
- 设置页的数字输入只有顶部整块提示，无逐字段错误定位；配额以 MB 为单位，无按百分比预警。
- 整改其余设置项仍为全局或未做：重开审批与次数统计、自动会签人的租户级配置与页面维护、告警邮件模板化与短信通道。

## 8. 决策记录

- **NULL = 回落、0 = 不限制**：沿用 CR-124 / CR-128 的全局语义，同时与报告配置「留空回落」的租户覆盖模式对齐，管理员不需要区分「未设置」与「显式清零」之外的第三种状态。
- **PUT 整表替换而非 PATCH**：与 `PUT /settings/report`、`PUT /settings/classification` 的交互一致，避免「未传 = 保留」与「传 null = 清除」的二义；前端总是同时提交两项。
- **覆盖解析放在 remediation 模块内并复用模块级 `get_settings` 符号**：让 `add_attachment` 的生效值解析与既有 monkeypatch 测试（直接替换 `idca.domains.compliance.remediation.get_settings`）保持兼容，避免测试改造扩散。
- **审计复用 `settings_updated` 并加 `section` 键**：不新增事件名，历史审计页的事件筛选与既有 `settings_updated` 消费者不受影响；报告配置的 detail 顺带补 `section=report`，使两类设置可按同一键区分。
- **范围校验放在 schema 层（`ge=0, le=102400` / `le=1000`)**：与既有 Pydantic 校验风格一致，非法值直接 422，服务层只处理合法值。
- **测试通过 finally 清除租户覆盖**：用例共享同一临时 SQLite，不清除会污染其他用例的全局回落断言。