# CR-20261204-112 · 法规来源监听失败退避与 Webhook 告警

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-112 |
| 项目版本 | v0.74.0 → v0.75.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规库 / 平台） |
| 关联里程碑 | C2 法规问答（计划书 §4.3 知识更新流水线） |
| 关联 CR | CR-20261203-108（来源监听基线）；CR-20261204-111（整改通知写法参照） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-108 的来源监听在抓取失败时只累计 `consecutive_failures` 并写审计；巡检仍按固定间隔
反复打同一个远端，站点长时间不可用时会一直空转，运维也不会收到任何主动提醒。
本条补两件事：失败后按次数指数退避，跨阈值与恢复时推 Webhook，并把「下次检查时间」暴露给前端。

## 2. 变更内容

**2.1 失败退避（`domains/law/watch.py`）**

- 新增 `retry_delay_minutes(interval, failures, max_minutes)`：连续失败 n 次按 `interval × 2^(n-1)`
  倍增（首次失败仍按原间隔），封顶 `IDCA_LAW_WATCH_BACKOFF_MAX_MINUTES`（默认 10080 分钟）且不低于来源间隔；
- 新增 `next_attempt_at(watch)`：停用或从未检查返回 `None`（从未检查视为立即到期），
  否则为 `last_checked_at + 退避间隔`；
- `is_due` 改为按 `next_attempt_at` 判断，自动巡检因此自动延后；`--force` 与手动 `/check` 不受影响。

**2.2 失败 Webhook 告警（`domains/law/alerts.py`）**

- `should_notify(previous, current, threshold)`：只在跨阈值那一刻返回 `law_source_failed`，
  从阈值以上清零返回 `law_source_recovered`，中间态不重复推送；
- `build_payload`：事件、来源 ID/法规代码/名称/地址、状态、连续失败与上次失败次数、阈值、
  错误摘要、最近检查时间、`occurred_at`；
- `send_alert`：`httpx` POST JSON，超时 `IDCA_LAW_WATCH_ALERT_WEBHOOK_TIMEOUT_SECONDS`（默认 5 秒），
  URL 留空直接返回 `False`，网络与远端异常只记日志；
- `watch.notify_check_result(item, result)` 供进程内巡检与 `POST /law/sources/{id}/check` 共用；
  `check_source` 的结果新增 `previous_failures`，用于判定「跨阈值」与「恢复」。

载荷示例（内容为占位）：

```json
{
  "event": "law_source_failed",
  "source_id": "3f2a...",
  "law_code": "PIPL",
  "law_name": "个人信息保护法",
  "url": "https://example.gov.cn/pipl",
  "status": "error",
  "consecutive_failures": 2,
  "previous_failures": 1,
  "threshold": 2,
  "last_error": "远端 502",
  "last_checked_at": "2026-12-04T10:00:00+00:00",
  "occurred_at": "2026-12-04T10:00:00+00:00"
}
```

**2.3 配置（`platform/config.py`，前缀 `IDCA_`）**

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `IDCA_LAW_WATCH_BACKOFF_MAX_MINUTES` | `10080` | 退避封顶分钟数（7 天） |
| `IDCA_LAW_WATCH_ALERT_THRESHOLD` | `2` | 连续失败达到该次数才告警 |
| `IDCA_LAW_WATCH_ALERT_WEBHOOK_URL` | 空 | 留空关闭告警 |
| `IDCA_LAW_WATCH_ALERT_WEBHOOK_TIMEOUT_SECONDS` | `5.0` | 单次推送超时 |

**2.4 接口、页面与脚本**

- `LawSourceRead` 新增 `next_attempt_at`（停用或从未检查为 `null`），列表/详情/创建/更新/检查/确认
  六个响应统一经 `watch.source_read(item)` 构造；
- `/law` 来源行在「最近检查」后展示「下次检查」，失败退避时能直接看到等多久；
- `scripts/check_law_sources.py --dry-run` 列出失败次数与下次检查时间。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/watch.py`、`domains/law/alerts.py`（新增）、`platform/config.py`、`api/schemas.py`、`api/routers/law.py`、`scripts/check_law_sources.py` |
| 前端页面 | 是 | `/law` 来源行新增「下次检查」 |
| 数据模型/迁移 | 否 | 复用 `consecutive_failures` / `last_checked_at` 计算退避 |
| 配置/环境变量 | 是 | 新增 4 个 `IDCA_LAW_WATCH_*` |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 部署侧配置告警 URL 与阈值；退避随代码生效 |
| 权限/安全 | 是 | 仍为 `law:read` / `law:write`；告警载荷含来源地址与错误摘要，不含正文 |

## 4. 兼容性与迁移

- 无迁移、无权限与路由变动，`alembic check` 无漂移；
- `next_attempt_at` 是新增响应字段，旧前端忽略即可；`check_source` 结果新增 `previous_failures`，
  不影响既有调用方；
- 默认不配置告警 URL 时行为等价 v0.74.0（仅多出退避延后与响应字段）；
- 回滚：`git revert <本 CR 提交>`，退避与告警一并移除，来源状态与审计保留。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**368 passed + 6 skipped**（新增 7 项退避/告警用例）；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（本期无迁移）；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖（`tests/test_law_watch_alerts.py`）**

| 场景 | 断言 |
| --- | --- |
| 退避公式 | 0/1 次失败按原间隔，2 次翻倍，3 次再翻倍，超过上限封顶；间隔 0 返回 0 |
| 到期判断 | 从未检查立即到期；失败两次后即使已过原间隔也判未到期；停用不到期 |
| 跨阈值 | 未达阈值不通知、跨阈值通知、阈值以上继续失败不重复、从阈值以上清零才恢复 |
| 载荷字段 | 来源、法规代码、失败计数、阈值、错误摘要、时间齐全 |
| 未配置 URL | `send_alert` 返回 `False` |
| 巡检闭环 | 两次失败推一条 failed，继续失败不重复，恢复推一条 recovered，再成功不重复；来源状态与失败计数正确 |
| 手动检查与接口 | `POST /law/sources/{id}/check` 同样推告警；列表返回 `next_attempt_at` 与连续失败次数 |

测试通过 monkeypatch 注入假 `send_alert` 与假 fetcher，不发起真实网络请求。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 不需要 `alembic downgrade`（无迁移）；
3. 重启 API 后回到固定间隔检查、无告警的行为；已累计的失败次数与审计保留。

## 7. 遗留与下一步

- 退避无抖动（jitter），多来源同时失败会在同一时刻集中重试；
- 告警是单 URL 全局配置，无按法规/按租户分流、无签名、无自定义 Header 与投递记录，失败不重试；
- 恢复告警以「连续失败清零」为准，人工确认变化（ack）不触发恢复通知；
- 变化仍不自动生成待审更新单，也尚无按条文段落定位的指纹；
- 进程内巡检多副本会各跑一次（退避能减少空转，但不做分布式锁）；下一步可做告警投递记录与重试、
  按法规配置接收人、段落级指纹。

## 8. 决策记录

- **退避公式与资产同步保持一致**：`interval × 2^(n-1)`，首次失败不翻倍，避免两个模块语义分叉；
- **只在跨阈值与恢复时告警**：每次失败都推会让站点短期抖动变成告警风暴，阈值默认 2 足以过滤偶发失败；
- **手动检查也走同一告警判定**：手动 `/check` 通常是在排障，跨阈值时同样需要通知，但计数判定保证不重复；
- **`next_attempt_at` 由服务端计算**：前端不做时钟推算，避免浏览器时区与服务器时区不一致导致「到期」误判；
- **不引入迁移**：退避所需数据（失败次数、最近检查时间）已存在，计算式方案不增加表结构。
