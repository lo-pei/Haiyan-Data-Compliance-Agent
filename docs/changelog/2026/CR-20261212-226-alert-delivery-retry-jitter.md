# CR-20261212-226 · 通知投递重试加入确定性抖动

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261212-226 |
| 项目版本 | v0.185.0 → v0.186.0 |
| 变更类型 | feat（通知投递：失败重试打散） |
| 日期 | 2026-12-12 |
| 责任人 | A（平台通知） |
| 关联里程碑 | M1 内测 · 运维稳定性 |
| 关联 CR | CR-96/114（投递记录与重试）；CR-139/140（法规与同步退避抖动先例） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

投递失败后的重试固定为 `300 × 2^(n-1)` 秒。一次 Webhook 故障或 SMTP 不可用会让同一批记录同时进入失败态，之后又在同一秒一起到期；`scripts/retry_alert_deliveries.py` 每次把到期行整批取出重发，远端恢复瞬间会同时收到一波重投。法规来源与数据源同步的退避已先后加入确定性抖动（CR-139/140），投递重试是最后一处仍无抖动的退避。

本条给投递重试加同样的确定性抖动：同一条记录同一尝试次数总得到同一延迟，便于对账；不同记录之间错开重试时刻。

## 2. 变更内容

- `platform/config.py`：新增 `alert_delivery_retry_jitter_ratio`（`Field(default=0.1, ge=0, le=MAX_BACKOFF_JITTER_RATIO)`，即 0~1/3，越界启动报错）。
- `platform/alert_delivery.py`：
  - 新增 `_jitter_factor(seed, ratio)`：SHA-256(seed) 前 8 字节映射到 `[0,1)`，换算为 `[1-ratio, 1+ratio]` 倍率；
  - `retry_delay_seconds` 新增可选关键字参数 `jitter_ratio`（默认 0，保持旧行为）与 `seed`：先算 `300 × 2^(n-1)` 并封顶，再乘抖动系数，结果钳制到 `[1, RETRY_MAX_SECONDS]`；
  - `record_delivery` 用 `event:target:channel` 派生种子（落库前尚无记录 ID），`mark_attempt` 用 `记录 ID:尝试次数`；
  - 两处均读取 `IDCA_ALERT_DELIVERY_RETRY_JITTER_RATIO`。
- `.env.example`：新增 `IDCA_ALERT_DELIVERY_RETRY_JITTER_RATIO=0.1` 与注释。
- `tests/test_alert_deliveries.py`：
  - 新增 `test_retry_delay_jitter_is_deterministic_and_bounded`（同种子一致、±10% 内、未失败不抖动、封顶不突破、不同种子能打散）；
  - 新增 `test_record_delivery_jitter_applied_to_next_attempt`（首次失败 270~330 秒、重试一次 540~660 秒）；
  - 既有精确时间断言显式把抖动置 0，继续验证纯倍增与封顶。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端 | 投递重试延迟带确定性抖动；`/deliveries` 的「下次」时间随之变化 |
| 接口 API | 无变化 |
| 数据库 | 无迁移（只改写入 `next_attempt_at` 的取值） |
| 配置/环境变量 | 新增 `IDCA_ALERT_DELIVERY_RETRY_JITTER_RATIO`（默认 0.1，0 关闭） |
| 权限/安全 | 不变 |

## 4. 兼容性与迁移

- `retry_delay_seconds` 新增参数均为可选，默认无抖动，旧调用与测试可复现固定值；
- 默认开启 0.1：失败后的下次重试时间在基准值上下浮动 ±10%，仍不超过 1 天封顶、不会为 0；
- 抖动确定性：同一记录同一尝试次数只平移一次，不会在每次读取时变化；设 `0` 可回到精确旧行为；
- 无数据库变更，`alembic check` 无漂移。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `tests/test_alert_deliveries.py`：**10 passed**（新增 2 条）；
- 全量 `uv run pytest -q`：**769 passed + 6 skipped**；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无新迁移）；
- 本 CR 无前端改动，未跑 `tsc` / `next build`。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_retry_delay_jitter_is_deterministic_and_bounded` | 同种子两次结果相等且落在 540~660（基准 600）；`attempts=0` 恒为 0；封顶后仍为正且 ≤ 86400；8 个种子至少 2 个不同值 |
| `test_record_delivery_jitter_applied_to_next_attempt` | 首次失败的下次时间在 270~330 秒；`mark_attempt` 后第二次在 540~660 秒 |
| `test_record_delivery_success_and_failure`（回归） | 抖动关闭时首次失败仍精确为 300 秒 |

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重启 API 与重试脚本；
2. 投递重试回到固定 `300 × 2^(n-1)` 秒；
3. 无需数据回滚：已写入的 `next_attempt_at` 仍有效，只是后续重算回到旧口径。

## 7. 遗留与下一步

- 抖动只打散重试时刻，多副本同时跑 `retry_alert_deliveries.py` 仍可能重复投递（无并发锁，STATE §7 未变）；
- 抖动按记录 ID/事件派生，同一条记录每次尝试的偏移不同，无法从时间反推尝试次数；
- 手动重投不受抖动与 5 次上限约束（既有行为）；
- 投递留存清理仍只清已送达记录，失败记录长期保留。

## 8. 决策记录

1. **默认 0.1 而非关闭**：与法规来源、数据源同步的默认保持一致；±10% 足以错开同批失败，又不改变「越失败越慢」的退避曲线。
2. **确定性哈希而非随机数**：便于排障时复现「为什么这条记录在 12:05 重试」，也避免同一记录反复读取时出现不同时间。
3. **落库前用事件 + 目标 + 通道作种子**：`AlertDelivery.id` 在 flush 前为空，用业务键派生；`mark_attempt` 时记录已有 ID，改用 ID + 尝试次数。
4. **复用 `MAX_BACKOFF_JITTER_RATIO`**：与其它退避共用 1/3 上限，配置越界在启动时即报错，避免出现「等 0 秒」的极端。
