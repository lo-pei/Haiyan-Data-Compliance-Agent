# CR-20261206-184 · API Key 今日用量可见与用量留存清理

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261206-184 |
| 项目版本 | v0.143.0 → v0.144.0 |
| 变更类型 | feat（Key 列表返回当日用量与生效配额；`api_key_usage` 留存清理脚本） |
| 日期 | 2026-12-06 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 试点 · 开放 API GA 前收口 |
| 关联 CR | CR-179（按 Key 限流与 `api_key_usage` 表）、CR-180（请求流水留存清理脚本先例）、CR-183（`/open-api` 管理页面，上一 CR；遗留「Key 用量不可见」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-183 交付 `/open-api` 管理页面时留下两处已记录缺口：

1. **Key 的用量页面不可见**（CR-183 §7、STATE §7）：每日配额已由 CR-179 落库在 `api_key_usage`（`key_id` + UTC 日 + 计数），但管理页面只能看到限流覆盖值，管理员无法知道某个 Key「今天已用多少次、离用尽还有多远」，只能从请求流水条数间接推断；
2. **`api_key_usage` 无留存清理**（CR-179 §7、STATE §7）：按日聚合行长期累积，缺少与 `open_api_request_logs`（CR-180 已有 30 天清理脚本）同口径的留存手段。

本 CR 一次闭合两处缺口：列表接口附带当日用量与生效配额并在页面展示「今日用量」，同时新增按保留期清理 `api_key_usage` 的运维脚本。表自迁移 0058 已存在，**无数据库迁移**。

## 2. 变更内容

### 2.1 后端

- [src/idca/domains/open_api/ratelimit.py](../../../src/idca/domains/open_api/ratelimit.py)：
  - 新增 `daily_usage_map(session, key_ids, day)`：一次 `IN` 查询批量读取指定 Key 在给定 UTC 日的已用次数，无记录视为 0（列表接口 N 个 Key 只查一次库）；
  - 新增 `purge_usage(session, *, days, dry_run=False)`：删除 `day < 截止日` 的用量行并返回条数；`day` 为 ISO 日期字符串，可直接字典序比较；`days <= 0` 视为长期保留直接返回 0；`dry_run` 只计数不删除。
- [src/idca/platform/config.py](../../../src/idca/platform/config.py)：新增 `open_api_usage_retention_days: int = 90`（`IDCA_OPEN_API_USAGE_RETENTION_DAYS`，0 = 长期保留），供清理脚本作默认值。
- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：新增 `ApiKeyUsageRead(ApiKeyRead)`，附 `usage_today: int = 0`（当日 UTC 已用次数）与 `daily_limit: int = 0`（Key 覆盖回落全局后的生效每日配额，0 = 不限）。
- [src/idca/api/routers/api_keys.py](../../../src/idca/api/routers/api_keys.py)：`GET /api/v1/api-keys` 返回类型改为 `list[ApiKeyUsageRead]`——先取本租户 Key 列表，再 `daily_usage_map` 批量取当日用量、`resolve_limits(key)[1]` 计算生效配额。签发/吊销/limits 三个端点响应保持 `ApiKeyRead` 不变。

### 2.2 运维脚本

- 新建 [scripts/purge_api_key_usage.py](../../../scripts/purge_api_key_usage.py)（镜像 `purge_open_api_request_logs.py`）：`--days`（缺省取 `open_api_usage_retention_days`，0 = 长期保留）与 `--dry-run`；先 `require_schema()` 校验库结构；实际删除且条数大于 0 时写审计 `api_key_usage_purged`（含天数与删除数）；缺表/非法天数以退出码 2 结束；不自动调度。

### 2.3 前端

- [apps/web/src/lib/types.ts](../../../apps/web/src/lib/types.ts)：新增 `ApiKeyListItem = ApiKeyItem & { usage_today: number; daily_limit: number }`。
- [apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts)：`listApiKeys()` 返回类型改为 `Promise<ApiKeyListItem[]>`（仅类型标注变化，请求不变）。
- [apps/web/src/app/open-api/page.tsx](../../../apps/web/src/app/open-api/page.tsx)：
  - Key 列表新增「今日用量」列（`usage_today / daily_limit`，`daily_limit <= 0` 显示「不限」，用尽时数字标红）；沿用「最近使用」列的响应式模式（`hidden lg:table-cell`），窄屏把用量并入状态列；
  - 保存限流覆盖与吊销成功后不再本地替换行数据，改为 `refreshKeys()` 重拉列表——生效配额由服务端按「覆盖回落全局」计算，只有重拉才能拿到改后的 `daily_limit` 与最新用量。

### 2.4 测试与文档

- 新增 [tests/test_api_key_usage.py](../../../tests/test_api_key_usage.py) 3 个用例：
  1. 列表返回 `usage_today` 与生效 `daily_limit`（全局回落 1234 / Key 覆盖 7 / 覆盖 0 = 不限，调用两次 `/open/v1/stats` 后用量为 2）；
  2. 租户隔离（他租户 Key 与其用量不出现在本租户列表）与吊销后用量仍可追溯；
  3. `purge_usage` 预演计数不删、实删留新、幸存集校验、`days=0` 不清理。
- 同步更新 changelog 索引、STATE、下一步清单与三处版本号。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移、无表结构变化（复用迁移 0058 的 `api_key_usage`） |
| 后端接口 | `GET /api/v1/api-keys` 响应新增 `usage_today` / `daily_limit` 两个字段（纯增量，旧调用方不受影响）；其余端点不变 |
| 前端 | `/open-api` Key 列表新增「今日用量」列；保存限流覆盖/吊销后重拉列表（多一次列表请求） |
| 配置与运维 | 新配置 `IDCA_OPEN_API_USAGE_RETENTION_DAYS`（默认 90）；新脚本 `scripts/purge_api_key_usage.py` 需部署侧 cron 调度 |
| 角色 | 不变：列表仍要求 `apikey:manage`（平台/租户管理员） |

## 4. 兼容性与迁移

- **升级**：纯增量。响应只加字段；旧前端忽略新字段仍可用；新前端依赖字段缺失时用量显示为 `NaN` 的概率只在跨版本混跑时出现，前后端同版本发布即可规避。
- **降级**：回滚本 CR 提交即可——后端撤掉新增字段与脚本（无迁移可回退），前端撤掉列与类型；已写入的 `api_key_usage` 行不受影响。
- **版本耦合**：`api_key_usage` 表自 v0.139.0（迁移 0058）存在；早于该版本的后端无此表，脚本会以退出码 2 提示缺表。

## 5. 验证方式与结果

### 5.1 聚焦测试

```text
.venv\Scripts\python.exe -m pytest -q tests\test_api_key_usage.py tests\test_open_api.py tests\test_open_api_rate_limit.py tests\test_open_api_request_logs.py
→ 25 passed in 12.43s
```

### 5.2 静态检查

- `ruff check src alembic tests scripts`：All checks passed。
- `alembic upgrade head` + `alembic check`：无漂移（本 CR 无迁移）。
- `tsc --noEmit`（apps/web）：通过（0 错误）。
- `scripts/check_changelog.py --mode all`：通过。

### 5.3 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 638 passed, 6 skipped in 203.04s（v0.143.0 基线 635 passed + 6 skipped，本 CR 新增 3 个用例）
```

### 5.4 页面走查

未启动浏览器做像素级走查：新列沿用「最近使用」列的既有响应式模式（`hidden lg:table-cell` + 状态列 `lg:hidden` 补充行），样式与错误处理均复用页面既有模式；交互正确性以 `tsc` 与接口契约为准。

## 6. 回滚方案

- 回滚 = 撤回本 CR 提交：还原 `ratelimit.py`、`schemas.py`、`routers/api_keys.py`、`config.py`，删除 `scripts/purge_api_key_usage.py` 与 `tests/test_api_key_usage.py`，撤回前端三文件改动；无迁移、无数据回退。
- 脚本已写入的审计（`api_key_usage_purged`）为追加记录，回滚不影响。

## 7. 遗留与下一步

- 用量只显示「当日总量 / 每日配额」，无历史曲线、按 Key 走势与导出；跨日界（UTC）后归零属预期。
- QPS 仍为进程内 1 秒滑动窗口计数（多副本按副本数放大），本次未改。
- 清理脚本不自动调度，需部署侧 cron；`api_key_usage` 按日聚合、体积小，默认 90 天仅为统一口径。
- 请求流水导出与自动刷新仍无（CR-183 遗留，未在本 CR 范围）。

## 8. 决策记录

1. **新增 `ApiKeyUsageRead` 而非给 `ApiKeyRead` 加字段**：用量只在列表场景有意义，签发/吊销/limits 响应保持原模型，schema 即文档，也避免每个响应都多查一次用量。
2. **`daily_limit` 由服务端计算**：生效值 = Key 覆盖（NULL 回落全局，0/负值按关闭），只有服务端拿得到全局配置；前端只展示，不重算。
3. **前端改后重拉列表而非本地合并**：覆盖值变化会连带改变生效配额，本地替换拿不到服务端计算结果；多一次列表请求换正确性，列表本身已是常规刷新路径。
4. **`purge_usage` 按 `day` 字符串比较**：`day` 为 ISO `YYYY-MM-DD`，字典序即时间序，避免 SQLite/PostgreSQL 日期函数差异；`days <= 0` 长期保留，与 `purge_open_api_request_logs` / `purge_law_source_changes` 同口径。
5. **无数据库迁移**：表与索引自迁移 0058 已存在，本 CR 只读写既有结构，不新增列。