# CR-20261204-149 · 投递详情与批量重投

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-149 |
| 项目版本 | v0.111.0 → v0.112.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端与前端） |
| 关联里程碑 | M1 内测 · 通知投递运营 |
| 关联 CR | CR-20261204-120（投递控制台）、CR-20261204-102（查询与手动重投）、CR-20261204-104（留存清理） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

投递列表只有摘要（通道、事件、目标、状态、错误），看不到原始载荷：排查失败时无法确认「当时到底发了什么」，核对推送内容也只能翻审计或代码。失败记录只能逐条点「重投」，一场渠道故障后几十条失败要一条条点，效率很低。

## 2. 变更内容

### 2.1 投递服务（`platform/alert_delivery.py`）

- 新增 `payload_dict(item)`：把 ORM 上的原始 JSON 字符串防御式解析成 dict，坏 JSON 或非对象一律回 `{}`（详情接口与重投共用同一口径）。
- 新增 `get_record(session, tenant_id, delivery_id)`：租户内按 ID 取记录，替代路由里散落的查询。
- 新增 `retry_many(session, items, *, sender=None, now=None)`：逐条重投并汇总 `{attempted, succeeded, failed, items:[{id, delivered, attempts, error}]}`；单条失败不影响后续。
- `retry_due` / `retry_one` 改用 `payload_dict`，与详情展示口径一致。

### 2.2 接口

- `GET /api/v1/alert-deliveries/{delivery_id}`（`workflow:read`）：投递详情，附带解析后的原始载荷 `payload` 与 `payload_digest`；ORM 的 `payload` 是 JSON 文本，先解析再组装，不能直接交给同名字段；不存在或跨租户 404。
- `POST /api/v1/alert-deliveries/retry-batch`（`workflow:write`）：批量重投失败记录，`{ids}` 1–20 个、按出现顺序去重。**先整批校验再发送**：逐条取记录（不存在或跨租户 404、状态非 `failed` 422「只有失败的投递可以重投」），任一条不合规则整批不发；通过后调 `retry_many` 逐条重投，最后写审计 `alert_deliveries_retried`（请求 ID、成功、失败、尝试数）。
- 批量路由声明在 `/{delivery_id}` 之前，避免被动态路径吞掉。

### 2.3 Schema

- `AlertDeliveryDetail(AlertDeliveryRead)`：`payload: dict`。
- `AlertDeliveryRetryBatchRequest`：`ids` 1–20。
- `AlertDeliveryRetryResult` / `AlertDeliveryRetryBatchRead`：单条结果与 `{attempted, succeeded, failed, items}` 汇总。

### 2.4 前端（`/deliveries`）

- 失败行可勾选；工具栏「全选本页失败」与「批量重投（n）」；调用后提示「批量重投完成：成功 X 条，失败 Y 条（共 Z 条）。」并刷新列表、清空勾选。
- 每行新增「详情 / 收起详情」：展开显示载荷签名 `sha256:{payload_digest}` 与格式化 JSON；拉取失败给出错误提示。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移 |
| 接口 | 新增详情与批量重投两个接口；列表接口不变 |
| 前端 | `/deliveries` 页面 |
| 测试 | `tests/test_alert_deliveries_api.py` 新增 4 项用例并扩展权限断言 |

## 4. 兼容性与迁移

- 无需数据迁移；新增接口为纯增量。
- 详情载荷含标题、责任人邮箱等内部信息，与库中明文口径一致，仍限 `workflow:read` 租户内可见。
- 批量重投沿用单条重投的发送与写回逻辑，不改变自动重试的退避与 5 次上限语义。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_alert_deliveries_api.py -q` → **11 passed**。新增覆盖：详情载荷回读（含 `payload_digest`、缺失 404、跨租户 404）；批量重投（ID 去重、审计 `alert_deliveries_retried` 计数）；整批校验（失败+已送达混合 422 且发送函数从未被调用、缺失/跨租户 404、`calls == []`）；批量上限（21 个 422、空列表 422）；审计员批量重投 403。

**5.2 静态检查**：`ruff check src tests scripts` 全部通过；`apps/web` 下 `npx tsc --noEmit` 无错误。

**5.3 全量回归**：`pytest -q` → **465 passed + 6 skipped**；设 `IDCA_TEST_POSTGRES_URL`（嵌入式 PostgreSQL 16）后 **470 passed + 1 skipped**，SQLite 与 PostgreSQL 两档均为本次改动后实测。

## 6. 回滚方案

1. 前端回退 `/deliveries` 页面改动（新增接口未被调用，可独立回滚）。
2. 移除 `GET /alert-deliveries/{id}` 与 `POST /alert-deliveries/retry-batch` 两个路由及对应 schema。
3. 保留 `payload_dict` / `get_record` / `retry_many` 无副作用（单条重投只是复用同一实现）；无数据迁移，无回滚数据操作。

## 7. 遗留与下一步

- 批量重投上限 20 条：一次渠道故障积累更多失败时需分批操作，或走 `scripts/retry_alert_deliveries.py`。
- 手动重投（单条/批量）仍不受自动重试的 5 次上限约束，也没有并发锁：多副本同时重投可能重复投递。
- 列表仍无成功率统计与详情页路由；日期筛选只到天、无快捷区间。
- 载荷明文保存标题、责任人邮箱等内部信息，无加密与脱敏。

## 8. 决策记录

- **先整批校验再发送**：批量操作要么整批可执行、要么整批拒绝，避免「前几条已重投、后面因一条非法而中止」的半完成状态；校验只读记录，不发送。
- **ID 去重而非报错**：用户全选时可能出现重复点击或重复提交，去重是幂等语义，比 422 更符合预期；数量上限按去重后的 1–20 校验。
- **详情解析放在服务层 `payload_dict`**：坏 JSON 回 `{}` 的兜底只有一处，详情展示与重投共用，避免两处口径漂移。
- **静态路由声明在动态路由之前**：与 `/law/qa-records/feedback-stats` 同理，防止 `/{delivery_id}` 吞掉 `retry-batch`。