# CR-20261205-180 · 开放接口请求级审计

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261205-180 |
| 项目版本 | v0.139.0 → v0.140.0 |
| 变更类型 | feat（开放接口请求级审计：`/open/v1` 每请求旁路落库、查询接口 + 读留痕、留存清理脚本与开关；迁移 0059） |
| 日期 | 2026-12-05 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 试点 · D5 开放接口（GA 前） |
| 关联 CR | CR-20261204-156（开放 API Key 与只读接口，v0.117.0）、CR-20261205-179（按 Key 限流，v0.139.0，上一 CR） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-156（v0.117.0）交付了 D5 的 M2 只读开放接口与受限 API Key，审计只覆盖 Key 生命周期（`api_key_created` / `api_key_revoked`）与限流配置（`api_key_limits_updated`），请求级审计被明确列为 GA 前工作：STATE §7 写「请求级审计（只审计 Key 生命周期与限流配置变更）与版本化弃用策略……仍缺」，§8 第 7 条写「请求级审计与版本化仍留待 GA 前」。

试点集成方接入 OA / GRC 系统后，单靠 Key 管理接口无法回答几个运维问题：某把 Key 今天调了多少次、错误率如何、401 是哪些（集成方配置错了还是 Key 被吊销了）、429 集中发生在哪个时段。平台对内部接口已有 `audit_logs`，但开放接口的调用方不是用户而是 Key，且需要逐请求留痕（含失败请求）才能支撑对账与排障。

本 CR 实现**请求级审计**：

- `/open/v1` 每个请求写一行 `open_api_request_logs`（方法、路径、状态码、耗时、IP、UA、trace_id、调用方归属）；
- **401 也记录**（Key 无效 / 吊销 / 过期时无归属，用于排查集成方配置）；429 / 403 经身份归属调整能定位到具体 Key；
- 旁路写入（独立会话提交，失败只记日志，不影响开放接口可用性），可用开关整体关闭；
- 查询接口 `GET /api/v1/open-api-request-logs`（`audit:read`，读操作留痕）；
- 留存清理脚本（默认 30 天，`--dry-run` 预演，实际删除写审计）。

## 2. 变更内容

### 2.1 模型与迁移（`platform/models.py`、迁移 0059）

- 新表 `open_api_request_logs`（`OpenApiRequestLog`）：`id`、`tenant_id`（默认空串）、`key_id`（默认空串）、`method`、`path`、`status_code`、`duration_ms`、`ip`、`user_agent`、`trace_id`、`created_at`；只追加不修改，无外键（Key 吊销不删流水）；
- 三个索引：`(tenant_id, created_at)`、`(key_id, created_at)` 与 `created_at`；
- 迁移 `0059_open_api_request_logs`（down_revision `0058_open_api_rate_limit`）：建表 + 建索引；downgrade 逆序删除。

### 2.2 流水写入（`domains/open_api/request_log.py`，新增）

- `is_open_api_path(path)`：`/open/v1` 前缀判定（等于前缀或以 `/` 开头）；
- `record_request(...)`：`open_api_request_log_enabled` 关闭时直接返回；以独立会话写入并提交，任何异常只 `logger.warning`，绝不向上抛；路径 255 / UA 255 / IP 64 / trace_id 36 截断；
- 只记录方法与路径，**不落请求体、查询参数与响应内容**（查询参数可能含敏感检索词，且审计用途用不到）；
- `list_requests(session, tenant_id, ...)`：租户内按 `key_id` / `status_code` / 时间范围过滤，`created_at` 倒序 + `id` 兜底分页（与审计查询同口径）；
- `purge_requests(session, days, dry_run=False)`：按 `created_at` 删除过期行，`days<=0` 返回 0（不清理），`dry_run` 只统计。

### 2.3 中间件与身份归属（`api/main.py`、`api/deps.py`）

- `attach_trace_id` 中间件升级：对 `/open/v1` 请求在响应后旁路记录真实状态码与耗时；未处理异常路径先按 500 记录再向上抛出（该请求随后由外层渲染为 500 响应），保证失败请求也留痕；非开放路径不新增任何行为；
- `get_api_key_context` 在 `ratelimit.enforce` **之前**写入 `request.state.tenant_id` / `api_key_id`：429 与 scope 不足的 403 均发生在鉴权通过之后，调整后能在流水里归属到具体 Key；
- 401（缺 Key / 无效 / 吊销 / 过期）在写入身份前即被拒，流水行 `tenant_id` / `key_id` 为空——这是有意的：此类请求本就无法归属，保留方法/路径/状态即可支撑「集成方 Key 配错了」类排查。

### 2.4 查询接口（`api/routers/open_api_logs.py`、`api/schemas.py`）

- `GET /api/v1/open-api-request-logs`（`audit:read`）：租户内分页 `{items,total,limit,offset}`，`created_at` 倒序；过滤参数 `api_key_id`、`status_code`（100–599）、`since` / `until`、`limit` 1–100 默认 20、`offset`；跨租户不可见；
- 查询行为本身写审计 `open_api_request_logs_read`（筛选条件、分页与命中总数），与 `audit_logs_read` 口径一致；
- 新 schema `OpenApiRequestLogRead` / `OpenApiRequestLogPage`（与审计查询同一响应包，带 `trace_id`）。

### 2.5 配置与清理脚本（`platform/config.py`、`scripts/purge_open_api_request_logs.py`）

- 新增配置：`open_api_request_log_enabled`（默认 True，整体开关）与 `open_api_request_log_days`（默认 30，供清理脚本作默认保留天数；0 表示长期保留）；
- 脚本 `scripts/purge_open_api_request_logs.py`：仿投递记录清理脚本——`require_schema` 前置校验、`--days` 缺省取配置、`--dry-run` 预演；实际删除时写审计 `open_api_request_logs_purged`（days、deleted）；`SchemaNotReadyError` / 非法天数退出码 2；不自动调度。

### 2.6 文档（`docs/开放接口接入.md`、`api/routers/open_api.py`）

- 接入说明：适用版本注明请求级审计自 v0.140.0 起；新增「请求级审计」章节（记录字段、401 无归属、留存 30 天与清理脚本、平台侧查询权限、开关）；§8「GA 前待补」移除请求级审计项（剩版本化弃用与 OpenAPI 子集）；
- 顺带更正 `open_api.py` 模块 docstring：「请求级审计仍属 GA 前」的过时表述改为限流与审计均已接入。

### 2.7 测试（`tests/test_open_api_request_logs.py`，新增 6 用例）

- `test_successful_call_is_logged_and_queryable`：200 调用后按 `api_key_id` 查到 1 行且字段（key/tenant/method/path/status/trace_id/ip）与响应头一致、`duration_ms>=0`；查询行为写 `open_api_request_logs_read` 审计；
- `test_unauthorized_attempt_is_logged_without_key`：伪造 Key 401，落库行 `tenant_id` / `key_id` 为空、状态 401；
- `test_rate_limited_request_logged_with_key`：全局 1 QPS 下两次调用，429 与 200 都归属到具体 Key（库内状态 `[429, 200]`）；
- `test_query_filters_pagination_and_tenant_isolation`：无 `audit:read` 403；limit/offset 两页不重叠；`status_code=500` 过滤为空；B 租户 Key 的流水对 A 租户审计员不可见（但库内归属 B 租户）；
- `test_logging_can_be_disabled`：`open_api_request_log_enabled=False` 时成功后无对应 trace_id 行；
- `test_purge_removes_only_expired_rows`：直插 40 / 31 / 1 天前三行，`dry_run` 只统计、真删只删过期两行、`days=0` 不清理。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET /api/v1/open-api-request-logs`（`audit:read`）；`/open/v1` 每个请求新增一次旁路写入（对响应无影响） |
| 数据 | 迁移 0059：新表 `open_api_request_logs`（三个索引，无外键） |
| 配置 | 新增 `IDCA_OPEN_API_REQUEST_LOG_ENABLED`（默认 true）与 `IDCA_OPEN_API_REQUEST_LOG_DAYS`（默认 30，0 长期保留） |
| 前端 | 无（与 Key 管理一致，暂无页面） |
| 权限 | 查询沿用 `audit:read`；开放接口鉴权方式与范围不变 |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- 纯增量：新表、新端点、新配置；既有 `/open/v1` 响应结构、状态码、限流行为不变，唯一可见差异是每请求多一次独立会话写入；
- 写入失败不影响主流程：独立会话提交，异常只记应用日志（与平台审计写入同口径）；需要时可 `IDCA_OPEN_API_REQUEST_LOG_ENABLED=false` 整体关闭；
- 存量调用从升级时刻起开始记录，无历史回填；
- 表行数按调用量增长：默认 30 天留存 + 清理脚本（部署侧 cron），`IDCA_OPEN_API_REQUEST_LOG_DAYS=0` 可长期保留；
- 迁移可回滚：downgrade 删表；回滚后查询接口与脚本需一并回退代码（属预期）。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_open_api_request_logs.py tests/test_open_api.py tests/test_open_api_rate_limit.py`：22 passed（本 CR 新增 6 用例 + 既有 16 用例）。

### 5.2 静态检查

- `ruff check src alembic tests scripts`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head` 后 `alembic current` = `0059_open_api_request_logs (head)`，`alembic check`：无漂移。

### 5.4 全量回归

全量 `pytest -q`：621 passed + 6 skipped（本 CR 新增 6 用例，较上一基线 615 + 6 正好增加 6），无失败。

## 6. 回滚方案

- 代码回滚：还原 `platform/models.py`、`platform/config.py`、`api/schemas.py`、`api/main.py`、`api/deps.py`、`api/routers/open_api.py`，删除 `api/routers/open_api_logs.py`、`domains/open_api/request_log.py`、`scripts/purge_open_api_request_logs.py` 与 `tests/test_open_api_request_logs.py`；
- 数据回滚：`alembic downgrade 0058_open_api_rate_limit` 删除 `open_api_request_logs` 表（流水为旁路数据，丢失不影响业务）；
- 行为回滚：不降级迁移也可把 `IDCA_OPEN_API_REQUEST_LOG_ENABLED=false` 关掉写入（查询与脚本仍在，只是没有新数据）。

## 7. 遗留与下一步

- 同步写入：每请求一次独立库写，高 QPS 下存在写放大；规模化后可视需要改为异步队列 / 批量刷盘；
- 未鉴权请求同样落库：恶意刷 401 会放大写入，依赖入口层限流 / WAF 配合（开放前缀的 Key 级限流对 401 不生效）；
- 无前端页面：查询只有 API（与 Key 管理一致）；
- 留存清理需部署侧 cron 调度，30 天为全局配置、不按租户区分；
- 只记方法 / 路径 / 状态 / 耗时 / IP / UA / trace_id：不落请求体与查询参数（隐私最小化），排查具体参数问题仍需 trace_id 关联应用日志；
- 版本化弃用策略与面向集成方的 OpenAPI 子集仍属 GA 前工作（D5 剩余项）。

## 8. 决策记录

1. **中间件旁路而不是路由依赖**：路由依赖只在进入业务层后执行，401 / 404 / 429 等「没进业务」的请求全部漏记——而这些恰恰是排障最需要的；中间件能看到真实最终状态码。
2. **独立会话提交、失败吞掉**：请求级审计是观测能力，不能因为它把开放接口拖挂；与 `record_audit` 的 best-effort 口径一致。代价是流水与业务状态无事务一致性（本就无需一致）。
3. **同步写、不做队列**：试点量级（秒级个位数 QPS）下同步写代价可忽略，换来顺序性与实现简单；异步化留到规模化需要时再做，属性能优化而非正确性修正。
4. **401 也记录但归属为空**：集成方最常见的问题是 Key 配错 / 未随轮换更新，这类请求必须留痕；无归属是事实而非缺陷，按 trace_id 与方法/路径即可定位。
5. **429 / 403 归属到 Key（deps 调整）**：鉴权已通过、请求已打到限流或 scope 检查，应算在具体 Key 头上，否则「某 Key 一直 429」无法从流水看出；`request.state` 的两行赋值前移没有其它副作用。
6. **只记元数据不落请求体 / 查询参数**：审计要回答「谁在什么时候以什么结果调了什么接口」，不需要业务内容；开放接口查询参数可能含敏感检索条件，落库反而扩大敏感面。
7. **查询复用 `audit:read` 并给读操作留痕**：请求流水与审计日志是同一敏感级别（含 IP、UA），复用现有权限避免新造权限码；「谁查了调用流水」本身也应被审计。
8. **默认开启 + 30 天留存 + 手动清理**：GA 前试点正需要这些数据做对账；默认值在存储与可观测之间取平衡，与平台其它留存（审计 180 天、投递 90 天）一样由脚本 + cron 控制，不引入调度器。
9. **异常路径按 500 记录后 re-raise**：未处理异常在中间件层还没有响应对象，但「这次调用失败了」必须留痕；记录后照常抛出，让外层错误处理渲染 500，不改变错误语义。