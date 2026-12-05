# CR-20261205-179 · 开放接口按 Key 限流（QPS + 每日配额）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261205-179 |
| 项目版本 | v0.138.0 → v0.139.0 |
| 变更类型 | feat（开放接口按 Key 限流：进程内 QPS 滑动窗口 + 库内每日配额、429 + Retry-After、限流响应头与 Key 级覆盖；迁移 0058） |
| 日期 | 2026-12-05 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 试点 · D5 开放接口（GA 前） |
| 关联 CR | CR-20261204-156（开放 API Key 与只读接口，v0.117.0）、CR-20261205-178（上一 CR） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-156（v0.117.0）交付了 D5 的 M2 只读开放接口（`/open/v1` 四条路由）与受限 API Key，限流被明确列为 GA 前工作：STATE §7 已知限制写「无按 Key 限流（QPS/日配额与 429）」，§8 第 7 条写「限流/请求级审计/版本化留待 GA 前」。试点集成接入 OA / GRC 系统后，单靠「单租户有效 Key 上限 20」既防不住循环调用或失控重试把服务打满，也无法体现与客户约定的调用量。

本 CR 实现按 Key 的两级限流：

- **QPS**：固定 1 秒滑动窗口，进程内计数；
- **每日配额**：UTC 日界，计数落 `api_key_usage` 表（跨重启、跨副本共享）；
- 超限返回 **429**（新增错误码 1010）+ `Retry-After`；放行时回写 `X-RateLimit-*` / `X-Quota-*` 响应头，便于集成方自适应；
- 全局默认 **5 QPS / 每日 10 000 次**（0 关闭），单个 Key 可在签发时或事后通过管理接口覆盖。

## 2. 变更内容

### 2.1 模型与迁移（`platform/models.py`、迁移 0058）

- `ApiKey` 新增两列 `rate_limit_qps` / `daily_quota`（Integer、可空；NULL = 跟随全局配置，0 = 该 Key 关闭该类限制）；
- 新表 `api_key_usage`：`key_id`（String(36)）+ `day`（String(10)，UTC `YYYY-MM-DD`）复合主键，`count` 非空默认 0，附加 `ix_api_key_usage_day` 索引（按日清理/统计用）；
- 迁移 `0058_open_api_rate_limit`（down_revision `0057_report_word_layout`）：加两列 + 建表建索引；downgrade 逆序删除。

### 2.2 限流核心（`domains/open_api/ratelimit.py`，新增）

- `resolve_limits(key)`：Key 级覆盖优先，NULL 回落 `Settings.open_api_rate_limit_qps`（默认 5）/ `open_api_daily_quota`（默认 10 000）；负值按 0 处理；
- `consume_qps(key_id, limit, now=None)`：1 秒滑动窗口（`deque` 时间戳，`time.monotonic()`），`limit<=0` 不限制；返回（是否放行，窗口内剩余次数）；
- `utc_day()` / `seconds_until_utc_midnight()`：UTC 日界；配额耗尽的 `Retry-After` 为距日界秒数（至少 1，含 +1 取整余量）；
- `daily_usage` / `_increment_daily_usage`：先 `UPDATE ... count = count + 1`，`rowcount == 0` 时 `INSERT` 新行；并发首写撞唯一键时回滚后按 UPDATE 重试；
- `enforce(session, key)`：先 QPS（超限抛 429「请求过于频繁（每秒上限 X 次），请稍后重试」`retry_after=1`），再每日配额（已用 ≥ 限额抛「当日调用配额已用尽（每日上限 X 次），请明日再试」，`retry_after` 为到 UTC 零点的秒数）；放行才自增并返回 `RateLimitState`；
- `reset_qps_windows()`：清空进程内窗口（测试隔离用）。

### 2.3 错误与配置（`platform/errors.py`、`platform/config.py`）

- 新增 `RateLimitExceededError(AppError)`：`code=1010`、`status_code=429`、默认消息「请求过于频繁」，携带可选 `retry_after`；
- `app_error_handler` 构造响应后按 `exc.retry_after` 写 `Retry-After` 头（对不带该属性的错误无影响）；
- `Settings` 新增 `open_api_rate_limit_qps = 5`、`open_api_daily_quota = 10000`（0 关闭该类限制）。

### 2.4 鉴权链接入（`api/deps.py`）

- `get_api_key_context` 增加 `response: Response` 参数；鉴权与租户上下文设置后调用 `ratelimit.enforce(session, key)`；
- 放行时按开启状态回写 `X-RateLimit-Limit` / `X-RateLimit-Remaining`（QPS > 0 时）与 `X-Quota-Limit` / `X-Quota-Remaining`（日配额 > 0 时）；关闭的限制不出现对应头；
- 401（缺 Key / 无效 / 吊销 / 过期）在 `authenticate` 阶段即被拒，不进入本模块、不消耗额度。

### 2.5 管理接口与 Key 级覆盖（`service.py`、`schemas.py`、`routers/api_keys.py`）

- `ApiKeyService.create` 新增 `rate_limit_qps` / `daily_quota` 参数并落库；
- 新增 `ApiKeyService.update_limits(tenant_id, key_id, changes)`：只接受这两个字段、空变更 400、已吊销 Key 400，返回（记录，变更前快照）供审计；
- 新端点 `POST /api/v1/api-keys/{id}/limits`（`apikey:manage`）：只更新出现的字段，显式 `null` 回落全局；写审计 `api_key_limits_updated`（before / after）；
- `ApiKeyCreate` / `ApiKeyLimitsUpdate`：`rate_limit_qps` 0–1000、`daily_quota` 0–1 000 000；`ApiKeyRead` 透出两字段。

### 2.6 文档（`docs/开放接口接入.md`）

- 适用版本注明按 Key 限流自 v0.139.0 起；管理接口表补 limits 端点；签发请求体补两字段；
- 新增「限流与配额」章节（默认值、Key 级覆盖、0 关闭、429/Retry-After、响应头口径），错误码表补 429 / 1010，原「GA 前待补」移除限流项。

### 2.7 测试（`tests/test_open_api_rate_limit.py`，新增 5 用例）

- `test_qps_window_slides_and_recovers`：假时钟 0.0 / 0.5 / 0.9 / 1.6 验证窗口滑动恢复、Key 间隔离、limit=0 关闭；
- `test_qps_limit_returns_429_with_headers`：qps=2、配额关闭——前两次 200 且 `X-RateLimit-Remaining` 1→0、无配额头；第三次 429（code 1010、消息含「过于频繁」、trace_id、`Retry-After: 1`）；
- `test_daily_quota_enforced_and_persisted`：qps=0、配额 2——前两次 200 且 `X-Quota-Remaining` 1→0、无速率头；第三次 429 含「配额」、`Retry-After` 1–86401；`api_key_usage` 只累计放行的 2 次；
- `test_key_level_override_beats_global_and_zero_disables`：全局 1/1 下，显式 0 连打三次全放行且无限额头；覆盖 2 QPS 前两放行、第三次 429；
- `test_limits_update_endpoint`：签发带 qps=3 → limits 只改 daily_quota → 显式 null 清除 → 空 body 400 → 无权限 403 → 吊销后 400。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `POST /api/v1/api-keys/{id}/limits`；`POST /api/v1/api-keys` 与 `GET /api/v1/api-keys` 的 `ApiKeyRead` 增加可选 `rate_limit_qps` / `daily_quota`；`/open/v1` 放行响应新增 `X-RateLimit-*` / `X-Quota-*` 头，超限新增 429 |
| 数据 | 迁移 0058：`api_keys` 加两列（可空，存量行为与默认一致）、新表 `api_key_usage` |
| 配置 | 新增 `IDCA_OPEN_API_RATE_LIMIT_QPS`（默认 5）与 `IDCA_OPEN_API_DAILY_QUOTA`（默认 10000），0 关闭 |
| 前端 | 无（API Key 管理暂无前端页面） |
| 权限 | 新端点沿用 `apikey:manage`；开放接口鉴权方式与范围不变 |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- 存量 Key 两列为 NULL → 跟随全局默认（5 QPS / 每日 10 000 次）；对正常试点流量无感，只在失控调用时开始拒绝；
- 429 是新增状态码：旧集成方遇到时按标准错误包解析（code 1010），`Retry-After` 是标准 HTTP 头，不破坏既有成功路径；
- 迁移可回滚：downgrade 删表删列；`api_key_usage` 只有计数，回滚丢失的只是当日用量（回滚后限流失效，属预期）；
- 存量测试兼容：`tests/test_open_api.py` 单 Key 最多 4 次开放调用，低于默认 QPS 5，无需调整；
- QPS 为进程内状态：进程重启清零（不会误伤），多副本各自计数（最坏按副本数放大）；
- 每日配额检查与自增不在同一事务：多副本边界并发可能轻微超出（已计入已知限制）。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_open_api_rate_limit.py tests/test_open_api.py`：16 passed（本 CR 新增 5 用例 + 既有 11 用例）。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head`（0001–0058）后 `alembic check`：无漂移，`alembic current` = `0058_open_api_rate_limit (head)`。

### 5.4 全量回归

全量 `pytest -q`：615 passed + 6 skipped（本 CR 新增 5 用例，较上一基线 610 + 6 正好增加 5），无失败。

## 6. 回滚方案

- 代码回滚：还原 `platform/models.py`、`platform/errors.py`、`platform/config.py`、`api/deps.py`、`api/schemas.py`、`api/routers/api_keys.py` 与 `domains/open_api/service.py`，删除 `domains/open_api/ratelimit.py` 与 `tests/test_open_api_rate_limit.py`；
- 数据回滚：`alembic downgrade 0057_report_word_layout` 删除 `api_key_usage` 表与两列；回滚后限流完全失效（GA 前可接受）；
- 行为回滚：不降级迁移也可把 `IDCA_OPEN_API_RATE_LIMIT_QPS=0` 与 `IDCA_OPEN_API_DAILY_QUOTA=0` 关掉两类限制（对未覆盖的 Key 立即生效；显式覆盖过的 Key 需单独清零）。

## 7. 遗留与下一步

- QPS 进程内计数：多副本按副本数线性放大；要精确需引入共享存储（Redis）或网关层限流——GA 前视部署形态决定；
- 每日配额检查与自增非同事务：边界并发可轻微超出，按「近似配额」口径接受；
- 只有管理接口、无前端页面（与 Key 管理一致）；无按租户总量的限流（由有效 Key 上限 20 间接兜底）；
- 仍缺请求级审计与版本化弃用策略（D5 剩余 GA 前项）；
- `api_key_usage` 无留存清理：每天每 Key 至多一行，规模可控，暂不建清理脚本。

## 8. 决策记录

1. **QPS 进程内、日配额入库的不对称设计**：QPS 窗口是每请求都读写的热数据，落库会把每个请求变成额外写事务，代价与收益不成比例；每日配额需要跨重启、跨副本语义，且每天每 Key 至多一次插入冲突，落库成本可忽略。
2. **按 Key 而非按租户限流**：Key 是最小爆炸半径，集成方可各自持有独立预算；租户总量由「有效 Key 上限 20 × 全局默认」间接兜底，不另建租户级计数器。
3. **只有放行的请求消耗额度**：QPS 窗口不记录被拒请求，配额只对放行自增——与「限额 = 允许的调用次数」的直觉一致；若被拒也计数，客户端退避期间的重试会让窗口永远无法恢复。
4. **鉴权通过即计入（含 scope 不足的 403 请求）**：403 说明 Key 有效、请求已打到业务入口，同样消耗资源；401（无效 / 吊销 / 过期）在鉴权阶段即拒，不经过限流。
5. **检查与自增非同事务、允许边界轻微超出**：跨 SQLite / PostgreSQL 双库的无锁精确计数不可得；把「恰好不超」换成「至多略超」换取实现简单与吞吐，符合配额作为软约束的定位。
6. **0 = 关闭、NULL = 全局，Key 级覆盖两处可设**：签发时设定方便一开始就对大客户放宽；`POST limits` 支持事后调整与显式 null 回落，避免为改一个值重签 Key（重签意味着明文轮换与集成方停机）。
7. **429 附带 Retry-After，QPS 用 1 秒、配额用到 UTC 零点秒数**：两类超限的可恢复时间尺度完全不同；给客户端准确信号比盲退避更省请求。响应头 `X-RateLimit-*` / `X-Quota-*` 让集成方在没被拒时就能自适应。
8. **默认 5 QPS / 每日 10 000 次**：试点集成的量级（分钟级拉取列表 / 状态）远低于此，默认值意在兜底失控循环而非约束正常流量；GA 时按套餐收紧属运营决策，不改代码。
9. **配额按 UTC 日界**：与平台其它 UTC 口径一致；本地日界会让同一租户跨时区部署的「今日」产生歧义。