# CR-20261206-182 · 开放接口版本化与弃用策略 + 集成方 OpenAPI 子集

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261206-182 |
| 项目版本 | v0.141.0 → v0.142.0 |
| 变更类型 | feat（`/open/v1` 响应统一携带 `X-API-Version`；弃用开关输出 `Deprecation` / `Sunset`（RFC 8594）；新增公开端点 `GET /open/v1/meta` 与面向集成方的 `GET /open/v1/openapi.json` 子集） |
| 日期 | 2026-12-06 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 试点 · 开放 API GA 前收口 |
| 关联 CR | CR-156（开放 API 首版，STATE 口径「版本化弃用仍留待 GA 前」）、CR-179（按 Key 限流）、CR-180（请求级审计，v0.140.0）、CR-181（审计检索，v0.141.0，上一 CR） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

`/open/v1` 开放接口自 CR-156 起提供四条只读路由，CR-179 补了按 Key 限流、CR-180 补了请求级审计，但 STATE §7 / §8 两处一直把**版本化弃用策略与面向集成方的 OpenAPI 子集**列为 GA 前的明确缺口：

1. 集成方无从判断自己对接的是哪一版接口。响应里只有 `X-Trace-Id`，没有版本标识；将来的不兼容变更（v2）无法给出可机读的预告，只能靠变更日志人工通知。
2. 集成方拿不到只含开放接口的 OpenAPI 文档。平台完整 `/openapi.json` 包含全部内部管理接口与 Cookie 登录方案，直接交给第三方等于公开管理面；而只给一份手写文档又容易与代码漂移。

本 CR 把三项收口一次补齐：

- 每个 `/open/v1` 响应（含 401/404/429 等失败响应）统一带 `X-API-Version: v1`；
- 配置开关 `IDCA_OPEN_API_DEPRECATED` 打开后叠加 `Deprecation: true` 与 `Sunset`（RFC 8594，HTTP-date，来自 `IDCA_OPEN_API_SUNSET_AT` 的 ISO 8601 值）；
- 新增公开端点 `GET /open/v1/meta`（版本/弃用/文档入口元信息，无需 Key）与 `GET /open/v1/openapi.json`（从应用完整 schema 裁剪出的集成方子集：只含 `/open/v1` 路径、按 `$ref` 闭包保留所需 schema、注入 `ApiKeyAuth` 安全方案）。

## 2. 变更内容

### 2.1 配置

- [src/idca/platform/config.py](../../../src/idca/platform/config.py)：开放接口配置块新增两项：
  - `open_api_deprecated: bool = False`（`IDCA_OPEN_API_DEPRECATED`）；
  - `open_api_sunset_at: str = ""`（`IDCA_OPEN_API_SUNSET_AT`，ISO 8601 日期或日期时间，如 `2027-06-30`，无时区按 UTC）。

### 2.2 版本与弃用头

- 新建 [src/idca/domains/open_api/version.py](../../../src/idca/domains/open_api/version.py)：
  - `OPEN_API_VERSION = "v1"`（与路径前缀一致，仅不兼容变更时升版）；
  - `sunset_http_date()`：把配置值解析为 RFC 1123 HTTP-date（`Wed, 30 Jun 2027 00:00:00 GMT`），未配置或非法返回空串；
  - `version_headers()`：每次调用实时读取 settings，返回 `X-API-Version`，弃用时追加 `Deprecation: true` 与（可解析时）`Sunset`。
- [src/idca/api/main.py](../../../src/idca/api/main.py)：`attach_trace_id` 中间件在 `is_open_api` 分支把 `version_headers()` 叠加到响应（覆盖成功与失败响应）；CORS `expose_headers` 增加 `X-API-Version`、`Deprecation`、`Sunset`，浏览器端集成方可读取。

### 2.3 集成方 OpenAPI 子集

- 新建 [src/idca/domains/open_api/openapi_subset.py](../../../src/idca/domains/open_api/openapi_subset.py)：`build_open_api_subset(full)` 从 `app.openapi()` 深拷贝裁剪：
  - 只保留 `/open/v1` 及子路径；
  - 按 `$ref` 引用闭包递归收集 `components.schemas`（先收集路径直接引用，再逐层展开嵌套引用）；
  - 注入 `ApiKeyAuth`（`apiKey` / header / `X-API-Key`）安全方案并设为顶层默认要求；`/open/v1/meta` 与 `/open/v1/openapi.json` 显式 `security: []` 豁免；
  - 不修改原文档（深拷贝）。

### 2.4 接口与模型

- [src/idca/api/routers/open_api.py](../../../src/idca/api/routers/open_api.py)：
  - `GET /open/v1/meta`（公开，响应 `ApiResponse[OpenApiMetaRead]`）：`version` / `deprecated` / `sunset_at`（配置原值）/ `sunset_header`（实际下发值）/ `app_version` / `docs`；
  - `GET /open/v1/openapi.json`（公开、`include_in_schema=False`）：返回子集，结果缓存在 `app.state.open_api_subset`；模块 docstring 更新为 v0.142 现状。
- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：新增 `OpenApiMetaRead`。

### 2.5 测试与文档

- 新增 [tests/test_open_api_versioning.py](../../../tests/test_open_api_versioning.py) 9 个用例（见 §5）。
- 无数据库迁移、无前端改动。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移；请求审计照常记录（`/meta` 与子集请求也会落一行，Key/租户为空） |
| 后端接口 | `/open/v1` 全部响应新增 3 个头（X-API-Version 恒带，Deprecation/Sunset 视配置）；新增 2 条公开路由 |
| 配置 | 新增 `IDCA_OPEN_API_DEPRECATED` / `IDCA_OPEN_API_SUNSET_AT`，均有安全默认（不弃用、无 Sunset） |
| 前端 | 无改动（管理端不消费这两个端点） |
| 集成方 | 可用 `/meta` 与 `/openapi.json` 自动发现版本与契约；子集可喂给 Swagger UI、代码生成器 |
| 运维 | 弃用节奏：先置 `IDCA_OPEN_API_DEPRECATED=true`（可选 `SUNSET_AT`），到期由人工下线 v1 路由；本 CR 不做自动停服 |

## 4. 兼容性与迁移

- **升级**：纯增量。既有集成方收到的响应只多出 `X-API-Version` 头；不弃用时行为与 v0.141.0 完全一致。
- **降级**：回滚代码即可；无数据与 schema 变化。已下发给集成方的弃用头随回滚消失，需人工通知。
- **弃用头语义**：`Deprecation: true` 与 `Sunset` 同时落在 `/open/v1` 的所有响应上；`Sunset` 只在 `open_api_sunset_at` 可解析时输出，非法值不产生该头（避免发出无法执行的日期）。
- **子集稳定性**：子集从完整 schema 派生，任何 `/open/v1` 路由或 schema 变化自动反映；`app.state` 缓存只在进程内（多副本各自构建，内容一致）。
- **配置读取时机**：`version_headers()` 在请求时读取 settings（`get_settings()` 为 `lru_cache` 单例），测试与运行期切换都即时生效。

## 5. 验证方式与结果

### 5.1 校验命令

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m ruff check src alembic tests scripts
cd apps\web; npx tsc --noEmit
$env:PATH += ";D:\BBB\03-开发\Git\cmd"; .\.venv\Scripts\python.exe scripts\check_changelog.py --mode all
.\.venv\Scripts\python.exe -m pytest -q
```

### 5.2 新增用例（`tests/test_open_api_versioning.py`，9 个）

- `test_meta_is_public_and_reports_version`：`/open/v1/meta` 无需 Key，字段齐全（version/deprecated/sunset_at 空/sunset_header 空/app_version 与包版本一致/docs 指向 /docs）；
- `test_version_header_present_even_when_unauthorized`：错误 Key 的 401 响应也带 `X-API-Version`；
- `test_version_header_present_on_unknown_open_path`：`/open/v1` 前缀下 404 也带版本头；
- `test_version_header_absent_outside_open_api`：`/api/v1` 响应不带该头；
- `test_deprecation_headers_when_enabled`：monkeypatch 配置后 `Deprecation: true`、`Sunset` 等于 2027-06-30 的 HTTP-date、meta 字段同步；
- `test_deprecation_without_sunset_when_value_invalid`：非法日期只发 `Deprecation`、不发 `Sunset`；
- `test_openapi_subset_exposes_only_open_paths`：子集路径恰为 `/open/v1` 五个业务/元信息路径、`/api/v1` 不出现、`ApiKeyAuth` 方案正确、meta 豁免鉴权、`ApiKeyRead` 等管理面 schema 被裁剪；
- `test_openapi_subset_refs_all_resolve`：子集内所有 `$ref` 都在裁剪后的 `components.schemas` 中可解析；
- `test_full_openapi_unchanged_after_subset`：完整 `/openapi.json` 仍含管理面、未被注入 security、子集文档不在其路径中。

### 5.3 聚焦回归

`tests/test_open_api.py` + `test_open_api_rate_limit.py` + `test_open_api_request_logs.py` + 本 CR 新文件共 31 passed（既有 22 + 新增 9）。

### 5.4 全量回归

- 全量：**635 passed + 6 skipped**（上一基线 626 + 6，本 CR 净增 9 个用例）。
- ruff All checks passed；`tsc --noEmit` 无输出；`check_changelog.py --mode all` 通过；`alembic check` 无新操作（无迁移）。

## 6. 回滚方案

1. 代码回滚到 v0.141.0：版本头与两条公开路由消失；既有四条业务路由不受影响。
2. 无数据库变更，无需数据修复。
3. 若已对外宣告弃用（`IDCA_OPEN_API_DEPRECATED=true`）后回滚，应同步通知集成方弃用计划暂停，避免误判下线时间。

## 7. 遗留与下一步

- 弃用只做「信号」（响应头 + 元信息），不做自动停服：`Sunset` 到期后 v1 路由仍可访问，下线动作由发布流程人工执行（与 STATE §8 的 GA 节奏一致）。
- 不支持多版本并存（无 `/open/v2` 路由与按版本路由分发）；升版时的并行期方案待首个不兼容变更出现时设计。
- 子集不含 webhooks / 示例值增强；`servers` 未写入（由部署侧按实际域名注入）。
- `/meta` 与子集请求同样写开放接口请求流水（Key/租户为空），高频轮询 `/meta` 会放大写入，与 CR-180 的既有口径一致，暂不豁免。
- 管理端仍无开放接口 Key 管理页面（前端缺口沿用 STATE §7）。

## 8. 决策记录

- **D-1 版本头由中间件统一叠加，而不是各路由手动加**：中间件按 `/open/v1` 前缀判断（复用 `request_log.is_open_api_path`），成功与失败响应（401/404/429）都覆盖，路由代码零改动、不会漏。
- **D-2 弃用头用配置开关而非代码常量**：弃用是运营动作（发版即生效、无需改代码），开关 + 日期两个配置即可驱动；`Sunset` 只在可解析时输出，防止把脏配置原样撒给集成方。
- **D-3 子集从完整 schema 裁剪而不是手写**：手写文档必然漂移；`app.openapi()` 是唯一事实来源，路径过滤 + `$ref` 闭包保证子集永远与代码一致，且管理面 schema 不会被误带出。
- **D-4 子集注入顶层 `security` 并在公开端点显式豁免**：FastAPI 的鉴权走依赖而非 security scheme，完整 schema 里没有可机读的 Key 要求；顶层默认 + 两处 `security: []` 让 Swagger「Authorize」与代码生成器都能正确带 Key。
- **D-5 `X-API-Version` 取值 `v1` 与路径前缀同源**：集成方看到一个版本概念（URL 里的 v1 = 头里的 v1），不引入第二套版本命名。
- **D-6 子集缓存到 `app.state`**：裁剪一次 O(路径数 + schema 数)，缓存后零成本；多副本各自构建，内容确定性一致，无需跨进程共享。
- **D-7 `sunset_at` 保留字符串配置并回显原值**：管理员需要看到自己配置了什么；解析与格式化集中在 `version.py`，meta 同时给原值与实际下发值。`/meta` 与子集端点公开（无需 Key）是刻意的：集成方在拿到 Key 之前就要能发现版本与契约。