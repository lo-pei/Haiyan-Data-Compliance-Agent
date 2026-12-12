# CR-20261212-233 · 通知投递按失败原因筛选

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261212-233 |
| 项目版本 | v0.192.0 → v0.193.0 |
| 变更类型 | feat（通知投递：失败原因可下钻） |
| 日期 | 2026-12-12 |
| 责任人 | A（平台通知） |
| 关联里程碑 | M1 内测 · 运维排障 |
| 关联 CR | CR-206（失败原因归类统计）；CR-222（投递页 URL 状态） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

投递统计已按固定桶展示失败原因（超时、域名解析、HTTP 5xx 等），但看到「超时 12」后无法只看这 12 条，只能按事件/时间翻列表。本条把失败原因做成筛选条件，页面统计与列表口径打通。

## 2. 变更内容

- `platform/alert_delivery.py`：
  - 新增常量 `FAILURE_REASONS`（与 `classify_failure_reason` 返回值一一对应）；
  - `list_records` 新增 `reason`：无原因时沿用原 SQL 分页；有原因时只取失败记录，按 `classify_failure_reason(last_error)` 读时过滤后再分页，总数取过滤后长度。
- `api/routers/alert_deliveries.py`：`GET /alert-deliveries` 新增 `reason`，不在 `FAILURE_REASONS` 内返回 422「失败原因不在可选范围」。
- `apps/web/src/lib/api.ts`：`listAlertDeliveries` 支持 `reason`。
- `apps/web/src/app/deliveries/page.tsx`：筛选条新增「失败原因」下拉（固定 8 个桶）；`reason` 一并进入地址栏（非默认才写、非法值回落）。
- `tests/test_alert_deliveries_api.py`：新增 `test_filters_by_failure_reason`（超时/域名解析各自命中、已送达不混入、与 `status=sent` 组合为空、未知原因 422）。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | `GET /alert-deliveries` 新增可选 `reason`（固定桶枚举） |
| 前端 | 投递页新增失败原因筛选，URL 同步 |
| 数据库 | 无迁移（读时归类） |
| 配置与运维 | 无新增 |
| 权限/安全 | 仍为 `workflow:read` |

## 4. 兼容性与迁移

- `reason` 可选，缺省与旧版一致；
- 原因筛选隐含「只看失败记录」：与 `status=sent` 组合必然为空，属预期；
- 原因桶是关键词启发式，无法在 SQL 层过滤，单租户失败记录量大时会先全量加载再分页；
- 无数据库变更，`alembic check` 无漂移；
- 回滚：revert 提交并重新构建前端，接口忽略 `reason`。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `tests/test_alert_deliveries_api.py`：**12 passed**（新增 1 条）；
- 全量 `uv run pytest -q`：**773 passed + 6 skipped**；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `npm run build`：通过（`/deliveries` 页面正常生成）；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_filters_by_failure_reason` | `reason=超时` 只含超时记录、不含 DNS 与已送达；`reason=域名解析` 只含 DNS；`reason=超时&status=sent` 为空；未知原因 422 与固定文案 |
| `test_filters_by_time_range`（回归） | 时间筛选不受原因筛选影响 |

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新构建前端镜像；
2. 接口忽略 `reason`，页面下拉消失；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- 原因归类是关键词启发式，长尾落「其他」，同一错误文本可能因新增关键词改变分桶；
- 读时过滤会加载该租户全部失败记录，失败记录量大时需要把归类结果落库（新增列或独立表）；
- 统计看板的失败原因仍是只读展示，未做点击联动（页面筛选条已可手动选择同一桶）；
- 原因筛选与事件筛选可组合，但页面没有「清除全部筛选」按钮。

## 8. 决策记录

1. **复用 `classify_failure_reason` 而不是新建分类**：保证列表筛选与统计展示同一口径，避免两套关键词表漂移。
2. **原因筛选强制只看失败**：已送达记录没有失败原因，若不收窄会因空错误文本落进「无错误信息」桶，造成误读。
3. **读时过滤**：归类依赖关键词表，SQL 无法表达；与事件类别筛选同一取舍，优先跨 SQLite/PostgreSQL 一致。
4. **未知原因 422 而非空列表**：固定桶是接口契约，非法值应显式报错，便于脚本发现拼写问题。
