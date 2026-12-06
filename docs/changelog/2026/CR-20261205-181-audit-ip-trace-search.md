# CR-20261205-181 · 审计检索支持 IP 与追踪 ID

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261205-181 |
| 项目版本 | v0.140.0 → v0.141.0 |
| 变更类型 | feat（审计检索：`trace_id` 提升为 `audit_logs` 带索引的一等列并经迁移 0060 回填；列表与导出支持按 IP / 追踪 ID 精确过滤；CSV 新增「追踪ID」列；前端审计页加筛选） |
| 日期 | 2026-12-05 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 运营可观测性 |
| 关联 CR | CR-20261202-046（审计日志与 `AuditContext`）、CR-20261202-048（审计查询接口）、CR-20261202-050（审计留存与导出，列「不支持按 IP、trace_id 检索」）、CR-20261205-180（开放接口请求级审计，v0.140.0，上一 CR） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

平台从 CR-046 起把 `trace_id` 写进审计流水，但只作为 `detail` JSON 的一个键：CR-048 的审计查询只支持 `event` / `actor_email` / 时间，CR-050 与 STATE §7 一直把「检索不支持按 IP、trace_id 查（只存不查）」列为已知限制。响应包与 `X-Trace-Id` 头从 CR-005 起就带追踪号，CR-180 的开放接口请求级审计也用同一个 `trace_id` 贯通；可一旦用户拿着响应头里的追踪号来问「这次请求在平台侧做了什么」，内部审计流水里却查不到。

IP 同理：受信代理解析（`IDCA_TRUSTED_PROXIES`）已经把真实客户端 IP 落库，但检索入口只能导出 CSV 再翻。两处缺口都让「可追溯」停留在「有数据」而非「查得到」。

本 CR 把这两条检索路径补上：

- `trace_id` 从 `detail` JSON 提升为 `audit_logs` 的带索引列（迁移 0060 从存量 `detail.trace_id` 分批回填）；
- `GET /api/v1/audit-logs` 与 `/audit-logs/export` 新增 `ip` / `trace_id` 精确过滤；
- 导出 CSV 增加「追踪ID」列；
- 前端「审计日志」页新增 IP 与追踪 ID 输入，查询/导出沿用当前筛选。

## 2. 变更内容

### 2.1 模型与迁移

- [src/idca/platform/models.py](../../../src/idca/platform/models.py)：`AuditLog` 新增 `trace_id: String(36)`（默认空串、带索引 `ix_audit_logs_trace_id`）。`detail` 里的同名字段保留不动。
- 迁移 [0060_audit_log_trace_id.py](../../../alembic/versions/0060_audit_log_trace_id.py)：
  - `batch_alter_table` 加列（`nullable=False, server_default=""`）+ 建索引；
  - 按 `id` 游标分批（每批 500 行）把存量 `detail.trace_id` 回填到列上，值截断到 36 字符；`detail` 非对象或无该键的行保持空串；
  - downgrade 删索引与列（列值可由 `detail` 重建，回滚不丢原始数据）。

### 2.2 写入与查询

- [src/idca/platform/audit.py](../../../src/idca/platform/audit.py)：
  - `record_audit` 在写 `detail` 的同时写 `trace_id=ctx.trace_id`；
  - `list_audit_logs` 新增 `ip` / `trace_id` 过滤（精确匹配，均为可选）。
- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：`AuditLogRead` 暴露 `trace_id`。

### 2.3 接口与导出

- [src/idca/api/routers/audit.py](../../../src/idca/api/routers/audit.py)：
  - `GET /api/v1/audit-logs` 与 `GET /api/v1/audit-logs/export` 新增 `ip`、`trace_id` 查询参数；
  - 查询与导出留痕的 `detail` 新增 `filter_ip` / `filter_trace_id`（带 `filter_` 前缀，理由见 §8 D-3）；
  - 导出 CSV 表头在「IP」后新增「追踪ID」，每行写 `item.trace_id`。

### 2.4 前端

- [apps/web/src/app/audit/page.tsx](../../../apps/web/src/app/audit/page.tsx)：筛选区新增「IP」「追踪 ID」两个输入（精确匹配，随查询/导出生效），页面说明同步。
- [apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts)：`listAuditLogs` / `exportAuditLogs` 增加 `ip` / `traceId` 参数（按 `trace_id` 传输）。
- [apps/web/src/lib/types.ts](../../../apps/web/src/lib/types.ts)：`AuditLogItem` 增加 `trace_id`。

### 2.5 测试与文档

- 新增 [tests/test_audit_filters.py](../../../tests/test_audit_filters.py) 5 个用例（见 §5）。
- 既有 `tests/test_audit_retention.py::test_export_csv` 的表头断言随「追踪ID」列更新。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | `audit_logs` 加一列 + 一个索引；迁移 0060 对存量行做一次分批 UPDATE（耗时与流水行数成正比） |
| 后端接口 | 两个审计接口新增可选查询参数与响应字段，均为增量 |
| 导出格式 | CSV 多一列「追踪ID」（位于「IP」与「User-Agent」之间） |
| 前端 | 审计页新增两个筛选输入；无路由与权限变化 |
| 运维 | 无新增配置项、无新增脚本；迁移随 `alembic upgrade head` 自动执行 |
| 审计自身 | 查询/导出留痕多记两个过滤条件字段（`filter_ip` / `filter_trace_id`） |

## 4. 兼容性与迁移

- **升级**：`alembic upgrade head` 自动加列、建索引并回填；回填只读 `detail`、不删改原字段，失败可重复执行（`trace_id == ""` 条件保证幂等）。历史行 `detail` 里没有 `trace_id`（例如脚本经 `record_audit` 不传上下文）时保持空串，无法按追踪号命中。
- **降级**：`alembic downgrade 0059` 删索引与列；`detail.trace_id` 仍在，重新升级会再次回填。
- **API**：响应新增 `trace_id` 字段、查询新增可选参数，旧客户端不受影响。导出 CSV 列数变化属于**格式扩展**：按表头名解析的调用方不受影响，按固定列序解析的脚本需适配。
- **方言**：回填走 SQLAlchemy `JSON` 类型读写，不依赖各库 JSON 函数（SQLite / MySQL / PostgreSQL 一致）；SQLite 下用 batch 模式加/删列，与既有迁移风格一致。
- **留痕语义**：查询留痕的过滤键用 `filter_ip` / `filter_trace_id`，`detail.trace_id` 仍是本次查询请求自身的追踪号（`record_audit` 自动并入），不会互相覆盖。

## 5. 验证方式与结果

### 5.1 校验命令

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m ruff check src alembic tests scripts
cd apps\web; npx tsc --noEmit
$env:PATH += ";D:\BBB\03-开发\Git\cmd"; .\.venv\Scripts\python.exe scripts\check_changelog.py --mode all
.\.venv\Scripts\python.exe -m pytest -q
```

### 5.2 新增用例（`tests/test_audit_filters.py`，5 个）

- `test_filter_by_ip`：按 IP 过滤只返回该 IP 的流水，且带出对应追踪号；
- `test_filter_by_trace_id`：按追踪 ID 精确命中 1 条，返回项的 `trace_id` / `ip` 正确；
- `test_filter_by_trace_id_and_event`：追踪 ID + 事件组合无交集时总数为 0；
- `test_export_includes_trace_id_column`：按追踪 ID 导出，表头含「追踪ID」，数据行该列与过滤值一致；
- `test_read_audit_records_filters_without_overwriting_request_trace`：`audit_logs_read` 留痕记录 `filter_ip` / `filter_trace_id`，而 `detail.trace_id` 与响应包 `trace_id` 一致（未被过滤条件覆盖）。

### 5.3 迁移回填验证

开发库（`var/idca.db`，升级前 43 条审计流水）执行 0060 后：`detail` 含 `trace_id` 的 38 行全部回填到列上，其余 5 行列为空串；`alembic check` 无漂移。

### 5.4 全量回归

- 聚焦：`tests/test_audit_filters.py` + `test_audit_query.py` + `test_audit_events.py` + `test_audit_retention.py` 共 25 passed。
- 全量：**626 passed + 6 skipped**（上一基线 621 + 6，本 CR 净增 5 个用例）。
- ruff All checks passed；`tsc --noEmit` 无输出；`check_changelog.py --mode all` 通过；`alembic check` 无新操作。

## 6. 回滚方案

1. 代码回滚到 v0.140.0：前端不再发送 `ip` / `trace_id` 参数（多传也会被旧后端忽略），CSV 恢复旧列；新列不影响旧代码读写（旧模型不映射该列）。
2. 数据库回滚：`alembic downgrade 0059` 删除索引与 `trace_id` 列；`detail.trace_id` 保留，重新升级会自动回填。
3. 无需数据修复：本 CR 不修改任何既有字段，新增列可由 `detail` 重建。

## 7. 遗留与下一步

- `ip` / `trace_id` 均为精确匹配：不支持前缀、网段与模糊搜索；从日志里复制带空白的值需自行去空格。
- `ip` 未加索引：过滤总带租户条件（`tenant_id` 有索引），再叠加低基数 IP 的索引收益有限；`trace_id` 高基数且是排障主键，单独建索引。
- 历史行 `detail` 中本来没有 `trace_id` 的（无请求上下文的脚本写入），回填后仍为空，无法按追踪号检索。
- 回填在迁移事务内执行：流水量很大的库首次升级会持锁较久，建议放在维护窗口；分批只控制内存，不缩短总事务时长。
- 审计流水的租户隔离仍只有应用层过滤（`audit_logs` 无 RLS，见 STATE §7）；导出上限 5000 条静默截断等既有口径不变。
- 按追踪号跨「审计流水 ↔ 开放接口请求流水」的一键联查未做，需在两个页面分别查询；可作为后续可观测性统一入口的输入。

## 8. 决策记录

- **D-1 `trace_id` 提升为一等列，而不是查询 `detail` JSON**：跨方言 JSON 过滤写法差异大（SQLite `json_extract` / MySQL `JSON_EXTRACT` / PostgreSQL `->>`），列 + 索引简单稳定，也与 `open_api_request_logs.trace_id` 的既有形态一致。
- **D-2 `detail` 里的同名字段保留**：既有 CSV / API 消费方按 `detail.trace_id` 取值；删掉属于无收益的破坏性变更，36 字节冗余可接受。
- **D-3 查询留痕用 `filter_ip` / `filter_trace_id` 前缀**：`record_audit` 会把本次请求的 `trace_id` 自动并入 `detail`，若过滤键同名，`setdefault` 会让过滤值遮蔽请求追踪号——查询自身的流水反而丢了可追溯性。加前缀两全。
- **D-4 迁移内用 Python 分批回填而非 SQL**：不依赖方言 JSON 函数；按 `id` 游标读一批更一批，内存有界，且 `trace_id == ""` 条件天然幂等。
- **D-5 导出 CSV 增加「追踪ID」列**：排障主路径是拿着响应头的值在表格里搜；代价是列序变化，按表头解析的脚本无需改动，按固定列序的要适配（已在 §4 标注）。
- **D-6 IP 精确匹配且不加索引**：IP 是低基数、随时间漂移的维度，查询总带租户与常见时间条件；给 `ip` 建索引写放大不划算。
- **D-7 空值不过滤**：`ip=` / `trace_id=` 传空串视为未筛选，与既有 `event` / `actor_email` 口径一致。