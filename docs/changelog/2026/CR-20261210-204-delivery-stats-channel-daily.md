# CR-20261210-204 · 投递统计扩展：按通道分组与逐日趋势

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-204 |
| 项目版本 | v0.163.0 → v0.164.0 |
| 变更类型 | feat（投递统计增加 by_channel 与 daily；投递页概览条新增通道明细与 7 天迷你趋势条） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M1 内测 · 运维可观测性 |
| 关联 CR | CR-201（投递成功率统计）；STATE §7「无按通道/失败原因分组」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-201 给出「总体成功率 + 失败最多事件」，但仍回答不了两个问题：**哪个通道在失败**（Webhook 还是邮件）、**失败集中在哪几天**。本 CR 扩展同一统计接口：按通道分组 + 近 N 天逐日序列（缺日补 0），前端以「通道明细 + 迷你堆叠柱」呈现。

## 2. 变更内容

### 2.1 统计（`platform/alert_delivery.py`）

- `delivery_stats` 新增：`by_channel`（channel → sent/failed/total，按总量降序）与 `daily`（窗口内每日 `{date, sent, failed, total}`，升序、缺日补 0）。
- 逐日用 `func.date(created_at)` 分组——SQLite 与 PostgreSQL 均可用；日期键统一 `str()` 成 `YYYY-MM-DD`，以 UTC 日期生成窗口（今日为右端）。

### 2.2 读模型与前端

- Schema：`AlertDeliveryChannelStat`、`AlertDeliveryDailyPoint`；`AlertDeliveryStatsRead` 增加两个默认空列表字段（向后兼容）。
- `/deliveries` 概览条：新增「通道：Webhook 送达 x / 失败 y、邮件 …」；新增「近 N 天趋势」——每日一根堆叠迷你柱（失败段 `danger`、送达段 `ink-muted`，按窗口峰值归一，`title` 悬停显示日期与数量）；与列表/重投同步刷新。

### 2.3 测试

- `tests/test_alert_delivery_stats.py` 增补 `test_stats_channel_and_daily`：邮件两行（1 成功 1 失败）+ Webhook 一行 → 通道拆分正确；`daily` 长度等于窗口、送达/失败合计与总量一致、日期升序。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移 |
| 后端接口 | `GET /alert-deliveries/stats` 响应新增 `by_channel` / `daily`（只增字段） |
| 前端 | 投递页概览条扩展 |
| 配置与运维 | 无新增 |
| 角色 | `workflow:read` |

## 4. 兼容性与迁移

- 纯增量：旧客户端忽略新字段；回滚 = 撤回本 CR 提交（统计与前端回退到 CR-201 形态）。

## 5. 验证方式与结果

### 5.1 静态检查

- `ruff check .`：通过；`tsc --noEmit`：0 错误。

### 5.2 聚焦测试

```text
pytest tests/test_alert_delivery_stats.py tests/test_alert_deliveries_api.py -q
→ 14 passed in 10.00s（含新增通道/逐日用例）
```

### 5.3 浏览器实测

- 概览条显示「通道：Webhook 送达 1 / 失败 2」与 7 根趋势迷你柱（`title` 如「2026-12-03 · 送达 0 / 失败 0」）；console 无错误。

### 5.4 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 709 passed, 6 skipped in 232.00s (0:03:52)（708 项基线 + 新增 1 项通道/逐日统计用例）
```

## 6. 回滚方案

- 撤回本 CR 提交：还原统计函数、schema、router 与前端概览条；无迁移、无数据变化。

## 7. 遗留与下一步

- 仍无「失败原因」分组（last_error 归类）与任意起止日期；前端趋势窗口与概览同为 7 天、无 30 天切换（接口支持 days 1–30）；
- 逐日按 UTC 日界分桶，与审计/用量的日界口径一致但可能与用户本地日期相差一天；
- 迷你柱仅悬停提示，无坐标轴；无按事件 × 通道的交叉明细。

## 8. 决策记录

1. **同一接口扩展而非新端点**：聚合本来就一起算，拆端点会产生两套口径与两次查询。
2. **缺日补 0**：前端画趋势需要连续日期序列，后端补齐比前端补更可靠（时区与日界只在后端一处）。
3. **`func.date()` 跨库口径**：SQLite/PG 均可用的日期函数，避免按方言写两套 SQL；日界统一 UTC。
4. **堆叠柱而非双柱**：一根柱上「失败段 + 送达段」能同时看总量与失败占比，宽度受限的概览条也更整洁。
5. **字段默认空列表**：旧数据/旧客户端反序列化不受影响。