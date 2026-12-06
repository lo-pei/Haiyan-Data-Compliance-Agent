# CR-20261206-186 · API Key 按日用量趋势

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261206-186 |
| 项目版本 | v0.145.0 → v0.146.0 |
| 变更类型 | feat（按 Key 的按日用量历史接口 + `/open-api` Key 行内趋势迷你柱状图） |
| 日期 | 2026-12-06 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 试点 · 开放 API GA 前收口 |
| 关联 CR | CR-179（按 Key 限流与 `api_key_usage` 表）、CR-184（今日用量列与留存清理；遗留「用量无历史曲线、无按 Key 走势」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-184 交付 Key 列表「今日用量」列时留下已记录缺口（CR-184 §7、STATE §7）：用量只有当日一个数字，**没有历史曲线，也无法按 Key 看走势**——集成方排查「配额为什么突然用光」「昨天有没有异常刷量」只能逐日翻请求流水。

按日用量自 CR-179 起就落在 `api_key_usage` 表（UTC 日界、跨副本共享），留存默认 90 天（`IDCA_OPEN_API_USAGE_RETENTION_DAYS`），数据早已具备，本 CR 只是把它读出来：新增按 Key 的按日用量历史接口，`/open-api` Key 行内展开迷你柱状图。**无数据库迁移**。

## 2. 变更内容

### 2.1 后端

- [src/idca/domains/open_api/ratelimit.py](../../../src/idca/domains/open_api/ratelimit.py)：
  - 新增 `MAX_USAGE_HISTORY_DAYS = 90`（与默认留存对齐，更早的按日行默认已清理）；
  - 新增 `usage_history(session, key_id, *, days)`：取最近 `days` 天（含今日，UTC 日界）的按日计数，**缺日补 0、日期升序**，返回 `[(day, count)]`；入参在函数内再夹取到 `[1, 90]` 兜底。
- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：新增 `ApiKeyUsagePoint(day: str, count: int)`。
- [src/idca/api/routers/api_keys.py](../../../src/idca/api/routers/api_keys.py)：
  - 新增 `GET /api/v1/api-keys/{key_id}/usage-history`（`apikey:manage`）：`days` 查询参数默认 30、`ge=1`、`le=90`（越界 422）；
  - 先经 `ApiKeyService.get(user.tenant_id, key_id)` 做租户级存在性校验——跨租户与不存在的 Key 一律 404，不泄露存在性；
  - 读用量不写审计（与列表读同口径），响应为 `ApiResponse[list[ApiKeyUsagePoint]]`。

### 2.2 前端

- [apps/web/src/lib/types.ts](../../../apps/web/src/lib/types.ts)：新增 `ApiKeyUsagePoint`。
- [apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts)：新增 `getApiKeyUsageHistory(keyId, days = 30)`。
- [apps/web/src/app/open-api/page.tsx](../../../apps/web/src/app/open-api/page.tsx)：
  - Key 表「今日用量」格下新增「趋势」按钮（窄屏并入口在状态列的「用量趋势」），点击在 Key 行下方展开趋势区，再次点击收起；
  - 展开区为 **30 天迷你柱状图**（无图表库：flex 柱、高度按窗口内峰值归一、`bg-ink` 有量 / `bg-line` 零值、`title` 悬停提示「日期 · N 次」），附窗口合计与单日峰值摘要、全零时显「暂无调用记录」；
  - 右上角窗口切换「近 7 天 / 近 30 天 / 近 90 天」（默认 30），切换即重拉；
  - 用 `useRef` 请求序号守卫快速切换 Key/窗口时的过期响应竞态。

### 2.3 测试与文档

- [tests/test_api_key_usage.py](../../../tests/test_api_key_usage.py) 新增 2 个用例：
  1. `test_usage_history_zero_fills_window`：直接落库今日=5/昨日=3/10 天前=2/40 天前=9，`days=7` 返回 7 个升序点、今日在末尾、合计 8（窗口外不计入）；`days=1` 只回今日；`days=0` 与 `days=91` 均 422；
  2. `test_usage_history_tenant_isolation_and_permission`：`reviewer`（无 `apikey:manage`）403；跨租户 Key 与不存在的 key 一律 404。
- 同步更新 changelog 索引、STATE、下一步清单与三处版本号。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移、无表结构变化（复用 `api_key_usage`） |
| 后端接口 | 新增 `GET /api/v1/api-keys/{key_id}/usage-history`（纯增量，既有 Key 端点不变） |
| 前端 | `/open-api` Key 列表新增行内趋势展开区；不影响列表数据流与其余区块 |
| 配置与运维 | 无新配置；窗口上限 90 天与现有留存口径一致，更早数据本就被清理 |
| 角色 | 不变：与 Key 列表同权限（`apikey:manage`） |

## 4. 兼容性与迁移

- **升级**：纯增量。新端点不与既有路由冲突（`/{key_id}/usage-history` 在 `/{key_id}/limits`、`/{key_id}/revoke` 之外独立注册）；旧前端不受影响。
- **降级**：回滚本 CR 提交即可——撤掉新端点与前端趋势区，无迁移、无数据回退；`api_key_usage` 数据与留存清理（CR-184）不受影响。
- **版本耦合**：依赖 CR-179 的 `api_key_usage` 表（迁移 0058）与 CR-184 的留存清理；早于 v0.144.0 的后端无 `usage_history`，早于本版本的前端无趋势入口。

## 5. 验证方式与结果

### 5.1 聚焦测试

```text
.venv\Scripts\python.exe -m pytest -q tests\test_api_key_usage.py
→ 5 passed in 4.89s（原 3 用例 + 本 CR 2 用例）
```

### 5.2 静态检查

- `ruff check src alembic tests scripts`：All checks passed。
- `alembic upgrade head` + `alembic check`：无漂移（本 CR 无迁移）。
- `tsc --noEmit`（apps/web）：通过（0 错误）。
- `scripts/check_changelog.py --mode all`：通过。

### 5.3 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 642 passed, 6 skipped in 211.21s（v0.145.0 基线 640 passed + 6 skipped，本 CR 新增 2 个用例）
```

### 5.4 页面走查

本地启动前后端（API 8000 / Web 3000），浏览器登录后打开 `/open-api`：

- 签发一把验证 Key 并对其调用 `/open/v1/stats` 5 次（均 200）；
- 点 Key 行「趋势」：展开 30 天迷你柱状图，30 根柱逐日排布、今日柱 56px 高 `bg-ink`、其余零值柱 2px `bg-line`，摘要「近 30 天合计 5 次 · 单日峰值 5 次（今日）」，网络 `GET /api/v1/api-keys/{id}/usage-history?days=30` 返回 200，console 无错误；
- 切换「近 90 天」：柱数变 90、摘要同步更新，网络 `?days=90` 返回 200；
- 点「收起趋势」：展开行消失。

## 6. 回滚方案

- 回滚 = 撤回本 CR 提交：还原 `ratelimit.py`、`schemas.py`、`api_keys.py`、`page.tsx`、`api.ts`、`types.ts`，撤回 `test_api_key_usage.py` 追加用例；无迁移、无数据回退。
- 本 CR 不写审计、不改既有数据，回滚无追加痕迹需要处理。

## 7. 遗留与下一步

- 趋势只统计「当前 Key」，无租户级聚合走势与多 Key 对比；
- 柱状图无坐标轴刻度与悬浮浮层（仅 `title` 原生提示），移动端柱宽最小 4px、90 天窗口在窄屏可横向滚动；
- 窗口仅 7/30/90 三档，无任意起止日期；
- 按日用量只到日粒度，无小时级流量曲线（小时级排障仍靠请求流水）。

## 8. 决策记录

1. **读用量不写审计**：与 Key 列表读（CR-184）同口径——列表本身已有逐请求级的 `open_api_request_logs` 留痕，读聚合数字不构成敏感操作，不重复写审计。
2. **缺日补 0 由服务端完成**：前端柱状图需要连续日期轴；服务端补齐避免前端处理时区与空洞逻辑。
3. **窗口上限 90 天而非任意**：`api_key_usage` 默认留存 90 天（CR-184），更早数据不存在，上限即口径，避免返回永远为 0 的历史段。
4. **租户级 404 而非空数组**：与 `ApiKeyService.get` 既有语义一致，跨租户不泄露 Key 是否存在（评测对齐 CR-179/184 的隔离测试口径）。
5. **不引入图表库**：单序列迷你柱用 flex + 归一高度即可，30–90 根柱无交互负担；避免为一张小图引入新依赖与打包体积。