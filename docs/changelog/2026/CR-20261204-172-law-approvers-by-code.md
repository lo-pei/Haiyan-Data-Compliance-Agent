# CR-20261204-172 · 法规更新会签人按法规自动带出（租户级配置）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-172 |
| 项目版本 | v0.131.0 → v0.132.0 |
| 变更类型 | feat（租户级法规更新会签人配置 + 创建更新单自动带出，含迁移 0053） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 法规更新流水线 |
| 关联 CR | CR-20261204-092（法规更新会签与回滚）、CR-20261204-165（租户级自动会签人先例）、CR-20261204-167（按严重度租户覆盖先例）、CR-20261204-171（设置区块先例） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规更新单已支持会签（CR-092：会签人 ≤10、通过人数阈值、未达阈值不可应用），但会签人只能**逐单手工填写**——STATE §7「会签人按更新单手填，无租户级审批组或按法规自动选人」与 §8 第 5 条「会签人配置化」是法规更新流水线遗留最久的一项。

每次提交《个保法》《数安法》等不同法规的更新单时，需要重复输入同一组法务邮箱，既易漏填也难保证「该法规必须由对应负责人会签」。本 CR 实现其中的**按法规自动带出**：

- 租户可在设置页维护「法规代码 → 会签人邮箱」映射，另设 `*` 默认组兜底未单独配置的法规；
- 创建更新单时**省略 `approvers` 即自动带出**（先精确法规代码、未命中用 `*`）；显式传空列表表示本次不需要会签；手填列表优先于自动带出；
- 与整改自动会签（CR-114/165）不同，**没有全局环境变量回落**：未配置即不自动带出，保持旧行为。

审批组成员管理（按组织架构选人）仍为遗留，本 CR 的「配置化」落在法规代码维度。

## 2. 变更内容

### 2.1 数据（迁移 0053）

- `tenant_settings.law_approvers_by_code`（JSON，nullable）：租户级法规会签人配置；`NULL` 表示未配置（提交更新单不自动带出）；非 `NULL`（含 `{}`）为**整表替换**的 `{法规代码: [邮箱]}`，特殊键 `"*"` 为未命中法规时使用的默认组。

迁移 `0053_law_approvers_by_code`（down_revision `0052_remediation_email_templates`）加列，downgrade 删列。

### 2.2 键归一化与常量（`domains/law/updates.py`）

- `LAW_APPROVER_DEFAULT_CODE = "*"`、`MAX_LAW_APPROVER_CODES = 20`（单租户最多配置 20 个法规）；
- `normalize_law_code_key(code)`：strip + 大写，`"*"` 原样保留，其余必须匹配 `^[A-Za-z0-9_-]{1,32}$`（与内置语料文件名规则一致），非法值抛中文 ValueError「法规代码「X」不合法：仅限字母、数字、下划线与连字符，最多 32 字符」。

### 2.3 设置服务（`domains/settings/service.py`）

- `law_approvers(tenant_id)`：读取覆盖值并逐键归一化（脏数据告警跳过、非法键忽略），返回 `(原始值, 生效值)`；生效值超过 20 个法规时截断并告警；
- `update_law_approvers(tenant_id, actor_email, *, by_law)`：`None` 清除覆盖；非 `None` 整表替换，键统一归一化、值复用 `normalize_approvers`（去重小写、≤10 位），空列表不落库；超过 20 个法规抛中文 ValueError；
- `law_approvers_for(tenant_id, law_code)`：`生效值[法规代码大写] or 生效值["*"] or []`，供创建更新单自动带出；
- 循环依赖处理：`settings.service` 顶层 import `law.updates` 的常量与键校验；`law.updates.create_update` 内**局部导入** `SettingsService`（注释说明），`api/schemas.py` 的校验器同样局部导入，避免成环。

### 2.4 创建更新单自动带出（`domains/law/updates.py` + `api/routers/law.py`）

- `create_update` 新增 `tenant_id: str = ""` 参数：`approvers is None` 时按租户配置取 `law_approvers_for(tenant_id, 法规代码)`，`tenant_id` 为空则不启用；非 `None`（含 `[]`）时按原逻辑归一化，自动带出的人员同样过 `normalize_approvers`；阈值未填时默认全员通过（`normalize_threshold`）；
- 路由：`POST /law/updates` 传 `tenant_id=user.tenant_id`；审计 `law_corpus_update_created` 的 detail 新增 `approvers_source`，取值 `tenant_config`（自动带出且非空）/ `none`（自动带出为空）/ `manual`（手填）/ `explicit_none`（显式空列表），保留原 `approver_count` / `approval_threshold`；
- `domains/law/watch.py`：watch 自动建草稿的 `create_update` 传 `tenant_id=get_settings().default_tenant_id`（更新单与语料全租户共享，自动草稿按部署默认租户的配置带出）；合并进已有待审自动草稿（`_merge_pending_auto_draft`）**不补会签人**，避免静默改写已有人工参数。

### 2.5 设置接口（`api/schemas.py` + `api/routers/settings.py`）

新增 `GET /api/v1/settings/law-approvers`（`settings:read`）与 `PUT`（`settings:write`）：

- GET 返回 `by_law`（覆盖原始值，可为 `null`）、`effective_by_law`（归一化后的生效映射，`{}` 表示无会签人）、`max_approvers=10`、`max_laws=20` 与 `updated_by / updated_at`；
- PUT 载荷 `{by_law: {法规代码: [邮箱]} | null}`（null = 清除覆盖）：pydantic `model_validator` 局部导入常量校验——非法键、单法规 > 10 人、法规数 > 20 均 422「最多配置 20 个法规的会签人」等中文文案（校验失败不落库）；
- 每次 PUT 写审计 `settings_updated`，detail 含 `section=law_approvers / overridden / counts`（法规代码 → 人数）。

### 2.6 请求模型语义变化（兼容性关键）

`LawCorpusUpdateCreate.approvers` 从 `list[str] = []` 改为 `list[str] | None = None`：

- **省略 / null**：按租户配置自动带出（未配置则无会签，与旧行为一致）；
- **显式 `[]`**：本次明确不要会签，不自动带出；
- **非空列表**：手工指定优先，完全覆盖配置。

前端 `/law` 提交表单同步改为「未手填时不传 `approvers`」，避免空输入被当作显式关闭。

### 2.7 前端（apps/web）

- `lib/types.ts` 新增 `LawApprovers` 类型；`lib/api.ts` 新增 `getLawApprovers()` / `updateLawApprovers({ by_law })`；
- 设置页新增「法规更新会签人」区块：动态行（法规代码 + 会签人邮箱，代码输入自动转大写、`*` 排最前并作为默认行）、新增 / 删除行、按 `max_approvers` / `max_laws` 做前端预检、保存与「清除覆盖」按钮、生效摘要与最近操作人；
- `/law` 提交更新单表单的会签人一栏改为「会签人邮箱（可选；留空按租户配置带出）」；填写时仍手工优先。

### 2.8 测试

新增 `tests/test_settings_law_approvers.py` 10 个用例：键归一化（大小写 / `*` / 非法值）、未配置租户无自动会签、保存归一化与持久化（去空去重小写、空列表不落库）、精确代码优先与 `*` 兜底、手填优先与显式空列表关闭、租户隔离与清除覆盖、空对象显式持久化、非法载荷 422 且不落库、写权限（reviewer/auditor/outsider 403、只读 200）、审计写入（section/counts/清除后 overridden=false）。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET/PUT /api/v1/settings/law-approvers`；`POST /api/v1/law/updates` 的 `approvers` 省略语义变为「按租户配置自动带出」，审计 detail 增 `approvers_source` |
| 数据 | 迁移 0053：`tenant_settings.law_approvers_by_code` 列（nullable JSON） |
| 配置 | 无新增环境变量（纯租户级设置） |
| 法规更新 | 会签要求不变（≤10 人、阈值默认全员通过、非会签人 403）；来源监听自动草稿按默认租户配置带出会签人 |
| 前端 | 设置页「法规更新会签人」区块；`/law` 会签人输入文案与提交逻辑 |
| 权限 | 沿用 `settings:read / settings:write` 与 `law:write` |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- 列与设置接口均为纯增量；升级后不配置任何东西时，创建更新单行为与旧版一致（无自动会签，`approvers_source=none`）；
- `approvers` 默认值由 `[]` 改为 `None`：省略字段的调用方从「无会签」变为「按配置自动带出」——未配置租户无感知；显式传 `[]` 的既有客户端行为不变（仍为不会签）；
- 配置遵循与 CR-164/165/167/169/170 相同的租户覆盖模式：`NULL` 未配置、整表替换、清除覆盖写 null；但**无全局环境变量回落**——全局名单会跨租户带入人员，责任边界不清；
- 更新单全租户共享：自动带出使用**创建者租户**的配置，watch 自动草稿使用 `IDCA_DEFAULT_TENANT_ID` 对应租户的配置；其他租户不可见、也不影响既有待审单；
- 脏数据（键非法、值非列表、单人超限）读取时跳过并告警，不阻塞设置读取与建单。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_settings_law_approvers.py tests/test_law_updates.py tests/test_law_watch.py`：48 passed（本 CR 新增 10 例）。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head`（0053）后 `alembic check`：无漂移（No new upgrade operations detected）。

### 5.4 全量回归

`pytest`：575 passed + 6 skipped（本 CR 新增 10 例；跳过项为既有外部依赖用例）。

## 6. 回滚方案

- 代码回滚：还原 `domains/law/updates.py`、`domains/law/watch.py`、`domains/settings/service.py`、`api/schemas.py`、`api/routers/settings.py`、`api/routers/law.py` 与前端四处文件即可；设置端点为纯新增，回滚不影响其它设置；
- 数据回滚：`alembic downgrade 0052_remediation_email_templates` 删除该列（租户已保存的会签人映射随之丢失，更新单上已带出的 `approvers` 不受影响）；
- 审计不可删，`settings_updated`（section=law_approvers）记录保留。

## 7. 遗留与下一步

- **审批组成员管理未做**：仍按邮箱名单配置，无审批角色 / 审批组 / 组织架构选人，也不校验邮箱是否为本租户成员；
- `*` 只有一层默认组：不支持按法规族前缀或正则匹配（如 `PIPL*`）；
- 结构化款/项 diff 与并排视图、回滚走会签仍为遗留（STATE §8 第 5 条剩余两项）；
- 合并进已有待审自动草稿时不补会签人：自动带出只发生在新建单时；
- 自动带出的会签人不发通知（与整改自动会签同一限制）；
- 更新单全租户共享：名单由建单者租户的配置决定，其他租户的会签人若要参与需手工补填。

## 8. 决策记录

1. **按法规代码精确匹配 + `*` 默认组**：法规更新没有「严重程度」维度，按法规是最自然的责任划分；`*` 兜底让租户只维护例外，不必枚举所有法规。
2. **无全局环境变量回落**（与整改自动会签 CR-114/165 不同）：全局名单会把人员带进所有租户的更新单，跨租户责任边界与隐私都不清；未配置即保持「手工填写」，行为最保守。
3. **`approvers` 用 Optional 区分三态**（省略=自动 / `[]`=关闭 / 列表=手填）：只加自动带出而不给关闭开关会让「这次不需要会签」无法表达；前端空输入不再传 `[]`，避免误触显式关闭。
4. **整表替换语义**（与既有租户覆盖一致）：`null` 清除覆盖、`{}` 显式「全部关闭」、非空映射整体生效；不做按键合并，避免「删不掉的旧键」。
5. **键统一大写作键**：与内置语料的法规代码（PIPL / DSL / CSL）一致，避免大小写重复配置；`*` 是唯一保留键。
6. **watch 自动草稿用默认租户配置**：自动草稿无「创建者」，按部署默认租户解析是唯一确定性选择；合并既有草稿不补会签人，避免静默改写人工已确认的参数。
7. **循环依赖方向**：`settings.service` 依赖 `law.updates` 的常量与校验（顶层 import），`law.updates` 反向只做局部 import——依赖方向单一，避免模块成环。
8. **自动带出的人员仍过 `normalize_approvers`**：配置写入时已归一化，读取/建单再归一化一次，防历史脏数据把重复或大写邮箱带进会签名单。