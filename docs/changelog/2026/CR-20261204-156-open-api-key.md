# CR-20261204-156 开放 API Key 与只读接口（D5 · M2 步骤）

| 项目 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-156 |
| 项目版本 | v0.116.0 → v0.117.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（工程） |
| 关联里程碑 | M2 试点 · D5 开放接口 |
| 关联 CR | CR-20261204-152（D1–D7 拍板）、CR-20261204-155（D6 vLLM 部署） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

D5 已于 2026-12-04 拍板为两步走（见《决策与外部阻塞推进》§1.2）：**M2 试点先开 3 个只读接口（审查结果查询、统计、导出状态）并用受限 API Key 鉴权，GA 前再补限流、审计与版本化**。

此前平台所有接口都要求 JWT 用户身份（浏览器 Cookie 或脚本 Bearer），客户 OA / GRC 系统无法以服务身份安全接入；而把管理账号密码交给集成方既不可审计也不可收敛权限。计划书安全要求（§安全）明确敏感字段不得明文落库，API Key 因此只存哈希、明文仅创建时返回一次。

本条交付 D5 的 M2 步骤：`api_keys` 表与迁移、Key 服务、开放只读接口 `/open/v1`（4 条路由覆盖 3 个能力）、管理接口与权限码、测试与接入文档。限流、请求级审计、版本化弃用策略留待 GA 前。

## 2. 变更内容

### 2.1 数据模型与迁移

- `ApiKey`（`api_keys` 表）：`id` / `tenant_id` / `name` / `key_prefix`（展示用前 16 位）/ `key_hash`（SHA-256，唯一约束 `uq_api_keys_key_hash`）/ `permissions`（JSON，只读范围列表）/ `created_by` / `created_by_email` / `created_at` / `last_used_at` / `expires_at` / `revoked_at`；索引 `ix_api_keys_tenant_id`、`ix_api_keys_tenant_created`。
- 迁移 `0045_api_keys`（接 0044），仅新增表，无既有表改动。

### 2.2 密钥服务（`src/idca/domains/open_api/service.py`）

- 生成 `idca_sk_` + `secrets.token_urlsafe(32)`；`hash_api_key`（SHA-256 hex）、`display_prefix`。
- 权限范围白名单 `OPEN_API_SCOPES = {review:read, report:read}`：缺省双范围，空列表与非白名单值（如 `review:write`）一律拒绝——管理类权限不得下放到 Key。
- 单租户有效 Key 上限 20 个；吊销幂等；`expires_at` 到期自动拒绝。
- `authenticate`：前缀与哈希双校验，成功时回填 `last_used_at`（60 秒节流，避免每个只读请求都写库）；SQLite 读回的 naive 时间按 UTC 解释。

### 2.3 鉴权依赖（`src/idca/api/deps.py`）

- `ApiKeyContext`（租户 / Key ID / 权限范围）与 `get_api_key_context`：`X-API-Key` 优先，兼容 `Authorization: Bearer idca_sk_...`。
- 租户上下文顺序：`authenticate` 可能提交 `last_used_at`，`set_tenant_context` 放在其后，保证 PostgreSQL GUC 落在新事务里。
- `require_api_scope()` 按 Key 的权限范围校验；`OpenReviewRead` / `OpenReportRead` 别名。
- 新增权限码 `apikey:manage`：`platform_admin` 与 `tenant_admin` 预置自动覆盖（均从 `PERMISSIONS` 推导），其余角色不变；`sync_role_presets` 随启动同步到既有租户。

### 2.4 开放只读接口（`src/idca/api/routers/open_api.py`，挂载 `/open/v1`）

独立版本化前缀，与内部 `/api/v1` 分离；全部只读、租户取自 Key：

| 方法 | 路径 | 权限范围 | 说明 |
| --- | --- | --- | --- |
| GET | `/open/v1/reviews` | `review:read` | 审查结果列表（`document_id` / `limit` / `offset`） |
| GET | `/open/v1/reviews/{review_id}` | `review:read` | 详情（含风险项与证据），跨租户 404 |
| GET | `/open/v1/stats` | `review:read` | 统计看板 |
| GET | `/open/v1/archive-deliveries` | `report:read` | 导出/归档投递状态（`status` 过滤） |

复用 `ReviewService` 的查询与 `api/presenters.py` 的读模型装配，口径与内部接口一致。

### 2.5 管理接口（`src/idca/api/routers/api_keys.py`，`/api/v1/api-keys`）

- `POST ""`：签发，响应含明文 `key`（仅此一次）；`name` / `permissions` / `expires_at` 可选。
- `GET ""`：本租户列表，只返回前缀，不含明文与哈希。
- `POST "/{key_id}/revoke"`：吊销（幂等），记录保留供追溯。
- 审计事件 `api_key_created` / `api_key_revoked`（actor、IP、UA、trace_id 沿用既有口径）。

### 2.6 复用重构

- 新增 `src/idca/api/presenters.py`（`findings_read` / `review_read`），内部审查路由改为导入别名，开放接口同源复用——避免两处对「覆盖缺口」标注口径漂移。

### 2.7 测试与文档

- `tests/test_open_api.py`（11 个用例）：管理权限 403、签发/列表不泄露、吊销幂等、非只读范围拒绝、只读链路（列表/详情/统计/投递）、缺失/伪造/吊销/过期 Key 401、租户隔离 404 与列表排除、范围 403、Bearer 兼容、哈希落库校验、有效上限。
- 测试库为跨用例共享的单个 SQLite 文件：租户隔离用例不能假定「另一租户没有数据」——断言本租户审查在对方列表中不可见，并用从未写入数据的新租户验证空列表。首轮全量回归曾因执行顺序误报（定向运行通过），已按此口径修正。
- 新增接入文档 `docs/开放接口接入.md`（鉴权、接口清单、错误码、数据边界、GA 前限制），docs 索引登记。
- 测试中显式校验「SQLite 读回 naive 时间按 UTC 比较」的既有约定，不复用内存对象时区。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `idca.domains.open_api`、`api.presenters`、两个路由模块；`deps` / `schemas` / `main` / `permissions` / `models` 增补 |
| 接口 API | 是 | 新增 `/open/v1`（4 条只读）与 `/api/v1/api-keys`（3 条管理）；既有接口行为不变 |
| 数据模型/迁移 | 是 | 新表 `api_keys`，迁移 0045 |
| 配置/环境变量 | 否 | 无新增配置项 |
| 规则 DSL | 否 | 规则集不变 |
| Prompt | 否 | 语义通道不变 |
| 部署清单 | 否 | 无需改动；升级时执行 `alembic upgrade head` |
| 权限/安全 | 是 | 新权限码 `apikey:manage`；Key 仅存哈希、只读白名单、单租户上限 20 |

## 4. 兼容性与迁移

- 需执行 `alembic upgrade head`（0045）新增 `api_keys` 表；未迁移时启动前置校验会给出可读提示。
- 既有用户、角色与 JWT 流程不受影响；新增权限码随 `sync_role_presets` 同步到已存在的预置角色，自建角色不变。
- 开放接口默认关闭：没有有效 Key 时 `/open/v1/*` 一律 401；管理员未签发 Key 即零暴露面。
- Key 明文只在创建响应出现一次，丢失需吊销重签。

## 5. 验证方式与结果

**5.1 定向测试**：`pytest tests/test_open_api.py tests/test_reviews.py -q` → **25 passed**（14.51s；其中新增 11 个用例，审查路由回归 14 个）。

**5.2 静态检查**：`ruff check`（服务、依赖、两个路由、schemas、presenters、models、permissions、迁移、测试）→ All checks passed。

**5.3 全量回归**：`pytest -q`（SQLite）→ **486 passed + 6 skipped**（169.42s；基线 475 + 本 CR 新增 11）。首轮全量曾在共享测试库上暴露租户隔离用例的顺序依赖（定向运行通过、全量 1 failed），按 §2.7 口径修正断言后复跑全绿。

**5.4 变更规范校验**：`python scripts/check_changelog.py --mode all` → **变更日志校验通过**；`alembic check`（本地库 `alembic upgrade head` 到 0045 后）→ **No new upgrade operations detected**（模型与迁移无漂移）。

**5.5 未执行项（如实说明）**：PostgreSQL 本轮未复跑（新表沿用应用层租户过滤，与 `archive_deliveries` 等后期表一致，无 RLS 迁移）；限流与请求级审计未实现（GA 前工作）；无真实客户 OA/GRC 集成方联调。

## 6. 回滚方案

- 代码：移除 `/open/v1`、`/api/v1/api-keys` 路由注册与新增模块即可；`apikey:manage` 权限码保留无害。
- 数据：`alembic downgrade 0044_law_qa_prompt_version` 删除 `api_keys` 表（吊销记录一并消失；如需保留审计可先导出）。
- 已签发的 Key 随表删除立即失效，集成方需切回 JWT 方案。

## 7. 遗留与下一步

- **GA 前补齐**：按 Key 限流（QPS/日配额 + 429）、请求级审计、`/open/v1` 弃用与版本迁移策略（见接入文档 §7）。
- D2 私有化语义回归仍待 GPU（CR-155 遗留）。
- D4 占位符与可配置项清单（试点交付包）为下一项。

## 8. 决策记录

- **只存 SHA-256 哈希而非可逆加密**：Key 的用途只是比对，哈希即可；可逆加密反而扩大泄露面。明文仅创建时返回一次，符合计划书「敏感字段不明文落库」要求。
- **独立 `/open/v1` 前缀**：外部接口与内部 `/api/v1` 生命周期不同（对外开放、弃用窗口更长），独立前缀避免内部版本升级牵连集成方。
- **X-API-Key 与 Bearer 双兼容**：`X-API-Key` 是主流约定；兼容 `Authorization: Bearer idca_sk_...` 让现成 Bearer 客户端零改造，且与 JWT 前缀天然可区分。
- **默认双只读范围、管理审计前置**：三个试点能力正好覆盖 `review:read` + `report:read`；Key 生命周期属敏感操作先行审计，请求级审计后置到 GA（与限流一起做）。
- **上限 20 + 60 秒 last_used 节流**：没有限流时先约束签发规模；使用时间只作旁路信息，无需每请求写库。
- **读模型抽到 `api/presenters.py`**：内部与开放接口对「覆盖缺口」的判定必须同源，否则同一审查两个口径。