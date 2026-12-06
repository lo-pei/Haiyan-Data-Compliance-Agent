# CR-20261206-183 · 开放接口管理页面（Key 管理与请求流水）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261206-183 |
| 项目版本 | v0.142.0 → v0.143.0 |
| 变更类型 | feat（新增 `/open-api` 管理页面：接入信息、API Key 管理、请求流水；纯前端） |
| 日期 | 2026-12-06 |
| 责任人 | A（前端） |
| 关联里程碑 | M2 试点 · 开放 API GA 前收口 |
| 关联 CR | CR-156（开放 API 首版与 Key 管理接口）、CR-179（按 Key 限流与 limits 端点）、CR-180（请求级审计与查询接口）、CR-182（`/open/v1/meta` 版本元信息，上一 CR） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

开放接口的后端能力经四个 CR 已闭环：Key 签发/列表/吊销（CR-156）、按 Key 限流与覆盖端点（CR-179）、请求级审计与查询接口（CR-180）、版本元信息 `/meta` 与集成方 OpenAPI 子集（CR-182）。但 STATE §7 一直点名两处消费端缺口：**「管理接口暂无前端页面」**与请求流水的**「无前端页面」**——管理员只能在 Swagger 或 curl 里签发 Key、吊销、调限流、翻流水，审计员也无法在控制台核对集成方调用情况。

本 CR 补齐唯一缺失的消费端：新增「开放接口」页（`/open-api`），三块内容对应三类已存在的数据源：

1. **接入信息**：公开 `GET /open/v1/meta`（版本、弃用状态、文档入口）；
2. **Key 管理**：`/api/v1/api-keys`（列表/签发/吊销/限流覆盖），仅平台/租户管理员；
3. **请求流水**：`/api/v1/open-api-request-logs`（Key/状态码/时间筛选），含审计员。

无后端改动、无数据库迁移——本 CR 只消费 v0.142.0 已交付且已有测试覆盖的契约。

## 2. 变更内容

### 2.1 类型与 API 客户端

- [apps/web/src/lib/types.ts](../../../apps/web/src/lib/types.ts) 新增 5 个类型：
  - `ApiKeyItem`：`id` / `name` / `key_prefix` / `permissions` / `created_by` / `created_by_email` / `created_at` / `last_used_at` / `expires_at` / `revoked_at` / `rate_limit_qps` / `daily_quota`（与后端 `ApiKeyRead` 字段一致）；
  - `ApiKeyCreated = ApiKeyItem & { key: string }`（明文只在创建响应出现一次）；
  - `OpenApiRequestLogItem`：`id` / `tenant_id` / `key_id` / `method` / `path` / `status_code` / `duration_ms` / `ip` / `user_agent` / `trace_id` / `created_at`；
  - `OpenApiRequestLogPage`：`{ items, total, limit, offset }`；
  - `OpenApiMeta`：`version` / `deprecated` / `sunset_at` / `sunset_header` / `app_version` / `docs`。
- [apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts) 追加 6 个请求函数，全部复用既有 `request<T>` 封装（Cookie 会话、401 自动续期一次、`payload.code !== 0` 抛 `ApiError`）：
  - `getOpenApiMeta()`：`GET /open/v1/meta`（公开端点）；
  - `listApiKeys()` / `createApiKey(payload)` / `revokeApiKey(keyId)` / `updateApiKeyLimits(keyId, payload)`；
  - `listOpenApiRequestLogs(params)`：`URLSearchParams` 拼 `api_key_id` / `status_code` / `since` / `until` / `limit` / `offset`，与审计页查询参数写法一致。

### 2.2 页面

- 新建 [apps/web/src/app/open-api/page.tsx](../../../apps/web/src/app/open-api/page.tsx)（`"use client"`，沿用审计页的样式 token 与错误处理模式），三块：
  - **接入信息卡**：读 `getOpenApiMeta()`，展示接口版本、应用版本、弃用状态（弃用时附 `sunset_at`）与两个入口链接——Swagger UI（`meta.docs`）与集成方 OpenAPI 子集（`meta.docs` 把 `/docs` 后缀替换为 `/open/v1/openapi.json`）；`/meta` 失败只降级该卡片，不影响页面其余部分。
  - **API Key 管理**（仅平台/租户管理员，`OPEN_API_ROLES` 之外的逻辑单独用 `MANAGE_ROLES` 判定）：
    - 列表：名称/前缀、权限、限流覆盖（QPS 与每日额度两个数字输入 + 逐行保存）、最近使用、状态（有效/已过期/已吊销，`expires_at` 与当前时间比较在前端计算）；
    - 签发：名称、`review:read` / `report:read` 两个权限复选（默认全选，与后端 `OPEN_API_SCOPES` 白名单一致）、到期日期（按当天 23:59:59 提交）、QPS 与每日额度覆盖（留空 = `null` 跟随全局）；成功后响应中的明文 Key 以高亮块一次性展示，提供复制按钮与「我已保存，隐藏明文」（不写 localStorage、不入 URL，隐藏即从组件内存丢弃）；
    - 吊销：`window.confirm` 二次确认（沿用 `law` 页先例），成功后行内更新为已吊销、限流输入禁用；
    - 限流覆盖：每行两个数字输入 + 保存，空串显式提交 `null` 回落全局，保存前做 0–1000 / 0–1,000,000 的整数校验；
    - `GET /api/v1/api-keys` 返回 403 时降级为「当前账号缺少 Key 管理权限」说明（审计员与只读访问不报错弹窗）。
  - **请求流水**：`Key ID` 文本、状态码下拉（200/401/403/404/429/500）、起止日期筛选 + 重置；每页 20 条上一页/下一页分页；表格展示时间、方法 + 路径、状态码（2xx 绿 / 4xx 黄、401/403 与 5xx 红）、耗时、Key ID、IP、追踪 ID；`audit:read` 403 时整页降级为无权说明（与审计页一致）。
- 页面进入时按 `getUser()` 的角色判定可见性：`platform_admin` / `tenant_admin` / `auditor` 或 `is_superuser`。

### 2.3 导航

- [apps/web/src/components/AppShell.tsx](../../../apps/web/src/components/AppShell.tsx)：`NAV` 在「数据资产」与「审计日志」之间新增 `{ key: "open-api", label: "开放接口", href: "/open-api" }`；新增 `OPEN_API_ROLES = ["platform_admin", "tenant_admin", "auditor"]` 与 `canOpenApi` 判定，`nav` 过滤时按角色展示，避免无权角色点进去直接 403。

### 2.4 测试与文档

- 无后端改动、无数据库迁移、无新增后端用例：页面消费的 6 个端点契约已由 CR-156/179/180/182 的 33 个开放接口用例覆盖，重复造后端测试只增加维护面。
- 前端以 `tsc --noEmit` 为类型门禁；本 CR 同步更新 changelog 索引、STATE、下一步清单与三处版本号。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移、无数据变化 |
| 后端接口 | 无变化（页面只消费既有 6 个端点：`/open/v1/meta`、`/api/v1/api-keys` 的 POST/GET、`/{id}/revoke`、`/{id}/limits`、`/api/v1/open-api-request-logs`） |
| 前端 | 新增 `/open-api` 页与导航项；`types.ts` 追加 5 个类型、`api.ts` 追加 6 个函数；既有页面不受影响 |
| 角色可见性 | 页面：`platform_admin` / `tenant_admin` / `auditor`（或超级用户）；Key 区：前两者；审计员只读请求流水 |
| 配置与运维 | 无新配置；`/open/v1/meta` 与流水查询行为与既有后端口径一致（流水查询照常写审计 `open_api_request_logs_read`） |

## 4. 兼容性与迁移

- **升级**：纯增量。不动后端与数据库；旧页面、旧接口行为完全不变。
- **降级**：回滚本 CR 的前端文件即可（删除 `/open-api` 页、撤回 `types.ts` / `api.ts` 追加与导航项），无数据影响。
- **版本耦合**：页面依赖的 6 个端点自 v0.142.0 起全部存在；更早版本后端缺少 `/open/v1/meta` 时接入信息卡降级为错误提示，其余两块仍可用。

## 5. 验证方式与结果

### 5.1 前端类型检查

```text
cmd /c "cd apps\web && npx tsc --noEmit"
→ 通过（0 错误）
```

### 5.2 开放接口聚焦测试（确认后端契约未受影响）

```text
.venv\Scripts\python.exe -m pytest -q tests\test_open_api.py tests\test_open_api_rate_limit.py tests\test_open_api_request_logs.py tests\test_open_api_versioning.py
→ 31 passed in 15.94s
```

### 5.3 静态检查

- `ruff check src alembic tests scripts`：All checks passed（本 CR 无 Python 改动，跑通确认无残留）。
- `alembic upgrade head` + `alembic check`：无漂移（本 CR 无迁移）。
- `scripts/check_changelog.py --mode all`：通过（本文件八节齐全、README 索引与 STATE 版本一致）。

### 5.4 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 635 passed, 6 skipped（与 v0.142.0 基线一致；本 CR 无后端用例新增）
```

### 5.5 页面走查

未启动浏览器做像素级走查：本 CR 的页面结构与样式直接沿用审计页（表格、筛选、分页、错误与无权空态均为已验证模式），交互正确性以 `tsc` 与接口契约为准；浏览器截图验收仍由既有 `design` CI（登录态扫描）覆盖，本页未加入扫描列表（见 §7）。

## 6. 回滚方案

- 回滚 = 撤回本 CR 的前端提交：删除 `apps/web/src/app/open-api/`，撤销 `types.ts`、`api.ts` 的追加与 `AppShell.tsx` 的导航项；无迁移、无数据、无配置需要回退。
- 页面产生的副作用只有既有接口自身的审计（`api_key_created` / `api_key_revoked` / `api_key_limits_updated` / `open_api_request_logs_read`），回滚不影响这些历史记录。

## 7. 遗留与下一步

- 请求流水为只读列表 + 快捷筛选：无 CSV/Excel 导出、无自动刷新与时间快捷区间；筛选不写入 URL，刷新回第一页。
- Key 的用量（`api_key_usage` 当日已用配额）页面不可见，只能从流水条数间接推断；单租户 20 个有效 Key 的上限只在签发失败时由后端 422 提示。
- 限流覆盖逐行保存、无改动高亮与「清空=跟随全局」的显式提示文案（输入框 placeholder 已提示「全局」）。
- 审计员看不到 Key 列表（接口本身要求 `apikey:manage`），排查「这个 Key ID 是谁的」需要管理员配合；后续可考虑对审计员开放只读 Key 元信息端点。
- 页面未纳入设计扫描 `design` CI 的登录态扫描列表；截图基线暂无本页。
- 服务端分页固定每页 20 条，无页大小切换与页码跳转（与审计页一致）。

## 8. 决策记录

1. **三块合成一页而非拆三页**：接入信息、Key 管理与请求流水同属「开放接口运营」闭环，共享同一角色组与同一后端域；拆页只会增加导航噪音。导航项命名为「开放接口」，与 `/open/v1` 的对外叫法一致。
2. **页面角色含审计员，但 Key 区仅管理员**：请求流水对 `audit:read`（含审计员）开放，若对审计员隐藏整页会失去唯一入口；Key 区独立按 `MANAGE_ROLES` 判定并在 403 时降级为说明，与后端权限边界一一对应。
3. **限流覆盖用「行内输入 + 逐行保存」而非批量表单**：后端 `POST /{id}/limits` 是单 Key 端点；页面总是两个字段全量提交（空串 → `null`），与后端「显式 null 回落全局」语义对齐，避免 `exclude_unset` 的「未传即不改」在 UI 上产生歧义。
4. **明文 Key 只存组件内存**：不写 localStorage、不入 URL、不进日志；「隐藏明文」即丢弃，行为与后端「明文只出现一次」的口径一致。
5. **不新增后端测试**：6 个端点的契约测试已在 CR-156/179/180/182 建立；本 CR 为消费端，回归以全量 pytest 确认零影响，前端以 tsc 门禁，未为纯展示逻辑引入新测试框架。