# CR-20261210-206 · 投递失败原因归类统计

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-206 |
| 项目版本 | v0.165.0 → v0.166.0 |
| 变更类型 | feat（投递统计新增失败原因固定桶；概览条展示；无迁移） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M1 内测 · 运维可观测性 |
| 关联 CR | CR-201/204（投递统计）；STATE §7「无失败原因归类」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

「失败 2 条」不足以指导运维：是超时、域名挂了、还是对方 5xx？本 CR 把失败记录的 `last_error` 归类到**固定桶**并计入统计与概览条：超时 / 域名解析 / 证书·TLS / HTTP 4xx / HTTP 5xx / 连接失败 / 其他 / 无错误信息——只用于聚合展示，不改变原始错误文本。

## 2. 变更内容

### 2.1 归类与统计（`platform/alert_delivery.py`）

- `classify_failure_reason(message)`：关键词匹配固定桶（timeout → 超时；dns/getaddrinfo → 域名解析；ssl/tls/certificate → 证书/TLS；HTTP 4xx/5xx；connection refused/reset/connect → 连接失败；空 → 无错误信息；其余 → 其他）；顺序保证「connect timeout」判为超时而非连接失败。
- `delivery_stats` 新增 `by_reason`：取窗口内失败行的 `last_error` 归类计数，按次数降序取前 5。
- 说明：`record_delivery` 对失败行会把空错误归一为「推送失败」（归类 → 其他），因此「无错误信息」桶主要覆盖历史/脚本直写行。

### 2.2 读模型与前端

- Schema：`AlertDeliveryReasonStat`；`AlertDeliveryStatsRead.by_reason` 默认空列表（只增字段）。
- `/deliveries` 概览条新增「失败原因：超时（n）、域名解析（n）…」（top 5）。

### 2.3 测试

- `tests/test_alert_delivery_stats.py` 增补 `test_stats_failure_reasons`：超时 / 域名解析 / HTTP 5xx / 其他 / 无错误信息各 1（空错误桶用直写行覆盖），成功行不计入；合计等于 failed。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移 |
| 后端接口 | `GET /alert-deliveries/stats` 响应新增 `by_reason`（只增） |
| 前端 | 投递页概览条新增失败原因段 |
| 配置与运维 | 无新增 |
| 角色 | `workflow:read` |

## 4. 兼容性与迁移

- 纯增量：旧客户端忽略新字段；回滚 = 撤回本 CR 提交。

## 5. 验证方式与结果

### 5.1 静态检查

- `ruff check .`：通过；`tsc --noEmit`：0 错误。

### 5.2 聚焦测试

```text
pytest tests/test_alert_delivery_stats.py -q
→ 4 passed in 5.14s（含新增原因归类用例）
```

### 5.3 浏览器实测

- 概览条显示「失败原因：无错误信息（2）」（演示投递行的 last_error 为空）；console 无错误。

### 5.4 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 710 passed, 6 skipped in 234.72s (0:03:54)（709 项基线 + 新增 1 项失败原因归类用例）
```

## 6. 回滚方案

- 撤回本 CR 提交：移除归类函数、`by_reason` 与前端段落；无迁移与数据变化。

## 7. 遗留与下一步

- 归类为关键词启发式：长尾错误（自定义文案、非英文）落「其他」，原始文本仍可在详情查看；
- 无按原因筛选列表与下钻、无按事件 × 原因的交叉统计；统计窗口仍为 days 参数（1–30），无任意起止日期。

## 8. 决策记录

1. **固定桶而非自由聚类**：运维需要稳定的口径做环比；固定桶可解释、可测试，新增桶是版本化变更而非模型漂移。
2. **只统计失败行**：成功行 `last_error` 为空没有归类意义；合计应与 `failed` 相等，便于核对。
3. **前 5 截断**：概览条空间有限；完整列表可按失败筛选查看原始错误。
4. **不改原始错误文本**：归类只存在于统计视图，详情仍展示原始 `last_error`，避免丢失排障信息。