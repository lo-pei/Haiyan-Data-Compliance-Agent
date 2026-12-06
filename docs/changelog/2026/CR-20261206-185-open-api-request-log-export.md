# CR-20261206-185 · 开放接口请求流水 CSV 导出与页面自动刷新

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261206-185 |
| 项目版本 | v0.144.0 → v0.145.0 |
| 变更类型 | feat（请求流水按筛选导出 CSV + `/open-api` 页面导出按钮与 15 秒自动刷新） |
| 日期 | 2026-12-06 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 试点 · 开放 API GA 前收口 |
| 关联 CR | CR-180（请求级审计与查询接口）、CR-183（`/open-api` 管理页面）、CR-184（上一 CR；两 CR 均遗留「流水导出与自动刷新仍无」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-183 交付 `/open-api` 请求流水区时留下两处已记录缺口（CR-183 §7、CR-184 §7、STATE §7）：

1. **流水不可导出**：请求流水只能分页浏览（每页 20 条），排障与对账要把数据带到 Excel 时只能手工抄录；同源先例——审计日志（CR-36）与数据地图/台账（CR-78）都已有 CSV/Excel 导出；
2. **页面无自动刷新**：流水区只在筛选/翻页时刷新，排障时想盯实时流量必须反复手动点「查询」。

本 CR 一次闭合两处缺口：新增与列表同筛选口径的 CSV 导出端点（导出行为留痕），页面加「导出 CSV」按钮与「自动刷新（15 秒）」开关。**无数据库迁移**。

## 2. 变更内容

### 2.1 后端

- [src/idca/api/routers/open_api_logs.py](../../../src/idca/api/routers/open_api_logs.py)：
  - 新增 `GET /api/v1/open-api-request-logs/export`（`audit:read`）：沿用列表端点的 `api_key_id` / `status_code` / `since` / `until` 四个筛选参数与 `list_requests` 查询（复用同一排序：时间倒序 + id 兜底），单次上限 `EXPORT_LIMIT = 5000`、不分页；
  - CSV 以 `csv.writer` 生成，前置 BOM（`chr(0xFEFF)`），Excel 直接打开不乱码；列：时间、Key ID、方法、路径、状态码、耗时(ms)、IP、User-Agent、追踪 ID；
  - 导出行为写审计 `open_api_request_logs_exported`（筛选条件 + 实际导出条数），与列表的 `open_api_request_logs_read` 同一留痕口径；
  - `Content-Disposition` 用 `filename*=UTF-8''` 百分号编码「开放接口请求流水.csv」，中文文件名跨浏览器安全。

### 2.2 前端

- [apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts)：新增 `exportOpenApiRequestLogs(params)`——手动 `fetch` + `credentials: "include"`，401 时经 `refreshSession` 重试一次，失败抛 `ApiError`；成功后 `blob` + `URL.createObjectURL` + 隐藏链接触发下载（与 `exportAuditLogs` 同范式）。
- [apps/web/src/app/open-api/page.tsx](../../../apps/web/src/app/open-api/page.tsx)：
  - 请求流水节标题右侧新增两个控件：「自动刷新（15 秒）」checkbox 与「导出 CSV」按钮（导出中禁用并显示「导出中…」）；
  - `refreshLogs` 增加 `silent` 参数：自动刷新走静默模式，不置 `logsLoading`，避免表格每 15 秒闪成「正在加载…」；
  - 自动刷新以 `window.setInterval(AUTO_REFRESH_MS = 15_000)` 实现，仅在有权访问且开关打开时运行，关闭/离开页面即清理定时器；导出使用当前已生效的筛选（与列表同一筛选状态）。

### 2.3 测试与文档

- [tests/test_open_api_request_logs.py](../../../tests/test_open_api_request_logs.py) 新增 2 个用例：
  1. 导出内容与审计：调用两次 `/open/v1/stats` 后按 `api_key_id` 导出——200、`text/csv`、BOM 前缀、表头首列为「时间」、共 3 行（表头 + 2 条）、行内含路径与 200；`status_code=500` 过滤只剩表头；审计查询 `open_api_request_logs_exported` 命中；
  2. 权限与租户隔离：`reviewer`（无 `audit:read`）导出 403；B 租户 Key 的流水不出现在 A 租户审计员的导出结果（只剩表头）。
- 同步更新 changelog 索引、STATE、下一步清单与三处版本号。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移、无表结构变化（复用 `open_api_request_logs`） |
| 后端接口 | 新增 `GET /api/v1/open-api-request-logs/export`（纯增量，原有列表端点不变） |
| 前端 | `/open-api` 请求流水区新增导出按钮与自动刷新开关；导出走浏览器下载，不改变列表数据流 |
| 配置与运维 | 无新配置；导出的审计事件 `open_api_request_logs_exported` 进入既有审计查询/导出与留存清理链路 |
| 角色 | 不变：导出与列表同权限（`audit:read`） |

## 4. 兼容性与迁移

- **升级**：纯增量。新端点不与既有路由冲突（`/export` 静态路径优先于空路径列表）；旧前端不受影响。
- **降级**：回滚本 CR 提交即可——撤掉导出端点与前端控件，无迁移、无数据回退；已写入的导出审计为追加记录，回滚不影响。
- **版本耦合**：依赖 CR-180 的 `open_api_request_logs` 表（迁移 0059）与 CR-183 的 `/open-api` 页面；早于 v0.143.0 的前端无页面入口，早于 v0.140.0 的后端无流水表。

## 5. 验证方式与结果

### 5.1 聚焦测试

```text
.venv\Scripts\python.exe -m pytest -q tests\test_open_api_request_logs.py
→ 8 passed in 6.26s
```

### 5.2 静态检查

- `ruff check src alembic tests scripts`：All checks passed。
- `alembic upgrade head` + `alembic check`：无漂移（本 CR 无迁移）。
- `tsc --noEmit`（apps/web）：通过（0 错误）。
- `scripts/check_changelog.py --mode all`：通过。

### 5.3 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 640 passed, 6 skipped in 223.47s（v0.144.0 基线 638 passed + 6 skipped，本 CR 新增 2 个用例）
```

### 5.4 页面走查

本地启动前后端（API 8000 / Web 3000），浏览器登录后打开 `/open-api`：

- 请求流水节标题右侧渲染「自动刷新（15 秒）」checkbox 与「导出 CSV」按钮；
- 点击「导出 CSV」触发 `GET /api/v1/open-api-request-logs/export`，服务端返回 200，浏览器触发文件下载，console 无新增错误；
- 勾选「自动刷新（15 秒）」后观察网络请求，列表接口按 15 秒周期静默重发，表格不出现加载闪烁。

## 6. 回滚方案

- 回滚 = 撤回本 CR 提交：还原 `open_api_logs.py`、`page.tsx`、`api.ts`，撤回 `test_open_api_request_logs.py` 追加用例；无迁移、无数据回退。
- 已写入的 `open_api_request_logs_exported` 审计为追加记录，回滚不影响（历史审计保留）。

## 7. 遗留与下一步

- 导出为单次上限 5000 条，超出按时间倒序截断（与审计导出同口径），无分片下载与后台异步导出；
- 导出列固定，无自定义列选择；CSV 无流式写出，5000 条内内存拼串可接受；
- 自动刷新固定 15 秒、无间隔配置与暂停快捷键；页面不可见（后台标签页）时定时器仍按浏览器节流策略触发；
- 流水区仍无时间粒度筛选（日期筛选只到天）、无单条详情跳转。

## 8. 决策记录

1. **导出复用列表筛选与查询函数**：`list_requests` 同为数据源，排序、租户过滤、筛选语义天然一致，避免两套 SQL 漂移。
2. **上限 5000 条而非全量**：与审计日志导出（CR-36）同口径，单租户 30 天留存内正常量级远小于此；超出静默截断并在未来按需补分片。
3. **文件名用 `filename*=UTF-8''`**：中文文件名在 Chrome/Edge/Firefox 均正确解码，避免出现乱码文件名；与审计导出同一实现。
4. **自动刷新用 `setInterval` + 静默模式**：不引入轮询库；静默刷新避免表格周期性闪加载态，体验优先；15 秒为固定常量，够用且不增加后端压力（每页单查询）。
5. **导出写审计**：请求流水属敏感数据，谁在何时按什么条件导出了多少条必须留痕——与 `audit_logs_exported` / 台账导出声明的口径一致。