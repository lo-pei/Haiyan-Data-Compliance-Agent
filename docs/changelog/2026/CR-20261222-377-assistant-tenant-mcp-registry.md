# CR-20261222-377 · 对话助手租户级 MCP 服务器注册表、token 加密与工具 allowlist

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-377 |
| 项目版本 | v0.297.0 → v0.298.0 |
| 变更类型 | feat（租户 MCP 治理 + 凭据加密 + 迁移 0081） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 架构） |
| 关联里程碑 | M1 内测 · agent 架构补齐（第六轮） |
| 关联 CR | CR-369（真实 MCP 客户端 / 环境级配置）、CR-376（逐工具审计）、CR-374（插件页） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-369 的真实 MCP 客户端只能通过 `IDCA_ASSISTANT_MCP_SERVERS` 环境变量配置：全局共享、无租户隔离、URL/token 只能由部署方改，租户管理员无法自助登记；并且服务器允许全部只读工具（没有工具级 allowlist）。审核报告 §9 的「MCP 租户管理界面 / 凭据加密 / OAuth」仍是遗留。本 CR 补上租户级注册表（API + DB + 加密 + allowlist）；OAuth / 管理界面仍留后续。

## 2. 变更内容

### 2.1 数据模型与迁移 0081

- `platform/models.py` 新增 `AssistantMcpServer`（表 `assistant_mcp_servers`）：
  - `id / tenant_id / connector`（`(tenant_id, connector)` 唯一）、`name`、`url`；
  - `token_encrypted`（AES-GCM 密文，接口不回显）；`permission`（权限码）、`read_only`、`enabled`；
  - `allowed_tools` JSON（空列表 = 该服务器全部安全工具）、`allow_private_networks`、`timeout_seconds`；
  - `created_by / created_at / updated_at`。
- 迁移 `0081_assistant_mcp_servers`：建表 + `(tenant_id, connector)` 唯一约束 + tenant_id 索引；`alembic downgrade 0080_assistant_usage_daily` 可回退。

### 2.2 token 加密（`domains/assistant/mcp_secrets.py`）

- `encrypt_secret(value)` → `v1:` + urlsafe-base64(nonce12 + AESGCM 密文)；AAD 固定 `idca-assistant-mcp-token`；空串保持空。
- 密钥：`IDCA_ASSISTANT_MCP_SECRET_KEY`（新增 config，默认空）→ 留空时用 `SHA-256("idca-assistant-mcp:" + IDCA_JWT_SECRET)` 派生。生产建议显式配置；更换密钥 / JWT secret 会让旧密文解密为空（服务器连接失败但不崩）。
- `decrypt_secret` 对非法/旧格式返回空串；接口层只暴露 `has_token`，不返回密文或明文。

### 2.3 租户 MCP 注册表服务（`domains/assistant/mcp_registry.py`）

- `validate_mcp_fields(...)`：connector 小写字母/数字/`_`/`-` 且 ≤24；name ≤120；permission 必须是平台 `PERMISSIONS` 中的权限码；`allowed_tools` ≤100 个非空 ≤128 字符；timeout 1–60s；URL 必须 http/https 且无 userinfo，公网强制 HTTPS（http 必须显式 `allow_private_networks=true`）。
- `config_from_row(row, settings)` → `McpServerConfig`：`id = "t-<connector>"`、`connector`、解密 token、`permission`、`read_only`、`enabled = row.enabled and settings.assistant_mcp_enabled`、`allowed_tools`、超时 / 私网开关；环境级 `IDCA_ASSISTANT_MCP_SERVERS` 仍保留为全局兜底。
- `load_tenant_mcp_servers(session, tenant_id, settings=None)`、`list_tenant_mcp_servers`、`get_tenant_mcp_server`、`get_tenant_mcp_server_by_connector`。
- `mcp.py`：`McpServerConfig` 新增 `allowed_tools: tuple[str,...]`；`load_mcp_servers` 解析环境变量中的 `allowed_tools`；`discover_server` 与 `build_mcp_tool_specs` 都会按 `allowed_tools` 过滤（先过只读过滤再按 allowlist，空列表表示全部）。

### 2.4 管理 API（`api/routers/assistant.py`）

- 权限：读 `settings:read`，写 `settings:write`（由 `SettingsReadUser` / `SettingsWriteUser` 依赖校验；普通 reviewer 可读不可写，越权 403）。
- `GET /api/v1/assistant/mcp-servers`：本租户服务器列表（`has_token` 而非 token；含 connector/name/url/permission/read_only/enabled/allowed_tools/allow_private_networks/timeout_seconds/created_at/updated_at）。
- `POST /api/v1/assistant/mcp-servers`：创建；重复 connector → 422「该连接器已存在」；字段不合法 422；token 加密存；审计 `assistant_mcp_server_created`（server_id/connector/url/permission/read_only/enabled/allowed_tools 数量/has_token/allow_private_networks，不含 token）。
- `PATCH /api/v1/assistant/mcp-servers/{id}`：只更新传入字段；`token` 传空串清除、非空重新加密、不传保持；审计 `assistant_mcp_server_updated`（`fields` 为修改字段名列表，不含值 / token）。
- `DELETE /api/v1/assistant/mcp-servers/{id}`：删除本租户服务器；审计 `assistant_mcp_server_deleted`。
- `POST /api/v1/assistant/mcp-servers/{id}/test`：对已保存服务器做一次 `tools/list`（经 `discover_server`，应用只读 / allowlist 过滤），返回 `{connected, tools: [原始工具名], error}`，不返回 schema / token。
- 所有接口按 `tenant_id` 查询，跨租户 404；错误不泄漏 token。

### 2.5 options / preferences / 运行时融合

- `preferences._merged_mcp_servers(settings, tenant_servers)`：环境变量服务器 + 租户 DB 服务器，同 connector 时租户覆盖全局。
- `mcp_connector_options(settings, tenant_servers)` / `available_connector_ids` / `build_run_config` / `validate_preferences_payload` / `options_payload` 均支持传入 `tenant_servers`；`GET /assistant/options` 现在会带本租户服务器（`configured/available/server_id/reason` 相应变化），`PUT /assistant/preferences` 能把 `mcp_connectors` 切到租户已配置的服务器，未配置仍 422。
- `run_service.prepare_run` 读取本租户服务器并传给 `build_run_config`（只保留已启用且只读的连接器）；runtime 模型 loop 在发现 MCP 工具时 `load_tenant_mcp_servers` 合并（租户覆盖同 connector 环境变量），`mcp_servers` 状态 / 工具前缀 `mcp__t-<connector>__<tool>` 随租户服务器生效，调用仍走统一闸门 + 逐工具审计（CR-376）。
- 全局总开关 `IDCA_ASSISTANT_MCP_ENABLED=false` 仍会让所有（含租户）MCP 服务器不可用。

### 2.6 配置与测试

- `platform/config.py` / `.env.example` 新增 `IDCA_ASSISTANT_MCP_SECRET_KEY`（默认空，留空派生于 JWT secret）。
- 新增 `tests/test_assistant_mcp_registry.py`（3 项）：
  1. token `encrypt_secret` / `decrypt_secret` 往返、密文不含明文、非法密文返回空；
  2. API 全流程：普通 reviewer 创建 403；非法 connector/permission/http 422；admin 创建成功且不回显 token；列表/options 显示已配置可用；reviewer PUT preferences 可切到该连接器、未知连接器 422；DB `load_tenant_mcp_servers` 得到解密 token 与 allowed_tools；PATCH 改名/禁用/清空 token 后 options 变为不可用；test 端点（monkeypatch `discover_server`）返回工具名；创建/更新审计不含 token；删除后 options 回到未配置；
  3. `allowed_tools` 过滤 `build_mcp_tool_specs`。
- 助手相关测试合计 **40 passed**。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `mcp_registry.py` / `mcp_secrets.py`；改 `mcp.py`、`preferences.py`、`run_service.py`、`runtime.py`、`contracts.py`、`api/routers/assistant.py`、`platform/models.py`、`platform/config.py` |
| 接口 API | 是 | 新增 5 个 `/assistant/mcp-servers` 管理端点（读 `settings:read` / 写 `settings:write`）；`/assistant/options` 的 MCP 目录纳入租户服务器；`/preferences` 接受租户已配置连接器 |
| 数据模型/迁移 | 是 | 迁移 0081 新建 `assistant_mcp_servers` |
| 配置/环境变量 | 是 | 新增 `IDCA_ASSISTANT_MCP_SECRET_KEY`（默认空）；环境变量 MCP 清单仍保留 |
| 规则 DSL | 否 | 未动 |
| Prompt | 否 | 未改 |
| 部署清单 | 否 | 无变化 |
| 权限/安全 | 是 | 租户管理员登记；token AES-GCM 加密存储、接口不回显；URL 校验 / 私网显式开关；allowed_tools 工具级 allowlist；逐工具审计沿用 |

## 4. 兼容性与迁移

- 迁移 0081 只新建表，直接 `alembic upgrade head`；`alembic downgrade 0080_assistant_usage_daily` 会删除租户 MCP 配置（请先备份）。
- 环境变量 `IDCA_ASSISTANT_MCP_SERVERS` 仍可用；同 connector 的租户 DB 配置覆盖全局；未配置租户服务器时行为与之前一致。
- 新服务器 id 为 `t-<connector>`；工具名变成 `mcp__t-<connector>__<tool>`（之前环境服务器按原 id）；旧环境服务器不受影响。
- 已有用户偏好中保存的 `mcp_connectors` 在新租户服务器被禁用/删除后，运行时会过滤掉不可用项（不报错）；保存偏好时会 422 需重新选择。
- Token 加密密钥默认派生自 JWT secret：如果已有部署没有单独设置 `assistant_mcp_secret_key`，轮换 JWT secret 需要重新录入 MCP token；生产建议设置独立密钥。

## 5. 验证方式与结果

- `python -m pytest -q tests/test_assistant_mcp_registry.py tests/test_assistant_hooks.py tests/test_assistant_usage.py tests/test_assistant_compression.py tests/test_assistant_streaming.py tests/test_assistant_v2.py tests/test_assistant_runtime.py`：**40 passed**。
- `ruff check .`：通过；`npx tsc --noEmit`：通过（未改前端）。
- 临时 SQLite 库 `alembic upgrade head` + `alembic check`：无漂移。
- 全量回归：`python -m pytest -q` → **879 passed, 6 skipped**（368.26s；含 CR-377 新增 3 项）。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. `alembic downgrade 0080_assistant_usage_daily` 删除 `assistant_mcp_servers`；
2. 删除 `mcp_registry.py`、`mcp_secrets.py`、`tests/test_assistant_mcp_registry.py`；
3. 删除 router 的 5 个 MCP 服务器管理端点、`AssistantMcpServerRead/TestRead` 与 contracts 两个模型；恢复 options/preferences 调用不带 tenant_servers；
4. 删除 `AssistantMcpServer` 模型、`assistant_mcp_secret_key` 配置与 `.env.example` 行；`mcp.py` 恢复 `McpServerConfig` 无 `allowed_tools`（或保留不影响）；`run_service`/`runtime` 去掉 tenant 服务器加载。

## 7. 遗留与下一步

- 没有租户管理员 MCP 管理前端（只有 API；`/plugins` 目前仍只读显示服务端 options 开关）；token 修改 / test 按钮未见 UI；下一步可加设置页或插件页管理。
- 没有 OAuth / 动态 token 刷新 / headers 自定义；只有静态 Bearer token（`mcp.py` 环境配置仍支持 headers，DB 行不支持自定义 headers）。
- 加密密钥轮换没有重加密工具；轮换 `assistant_mcp_secret_key` 后旧密文失效；token 不会在任何 API 响应或审计中回显。
- `allowed_tools` 是精确原始工具名（不支持通配 / 分组）；工具发现仍每次模型运行重新 `tools/list`（无缓存）；租户服务器列表无分页（单租户上限未限制，仅唯一 connector；应后续加数量上限）。
- 租户服务器表未加 PostgreSQL RLS（服务层按 tenant_id 过滤）；管理员审计事件未在审计页加中文筛选标签；`test` 端点同步调用外部 MCP 可能有延迟（超时 1–60s）。
- 运行时 MCP 状态事件仍只显示 server id/connector（`t-<connector>`）；同一租户多用户共享服务器配置是设计预期。

## 8. 决策记录

- **DB 租户注册表 + 环境变量兜底**：既支持租户自助，也不破坏已有部署的环境配置；同 connector 租户优先，便于覆盖全局。
- **token 只存密文，默认从 JWT secret 派生密钥**：避免运维额外配置导致不可用，同时生产可显式设置独立 key；OAuth/多密钥轮换留后续。
- **allowed_tools 过滤在发现与打包两处都做**：即使调用方绕过 discovery 直接构造 tool spec，也不会暴露未允许的原始工具。
- **管理端点用 settings:read / settings:write**：复用平台现有权限码，不新增角色；普通 reviewer 只读可看，不能改。
