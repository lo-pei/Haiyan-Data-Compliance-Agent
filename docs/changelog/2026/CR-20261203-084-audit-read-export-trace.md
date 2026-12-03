# CR-20261203-084 · 审计流水读取与导出留痕

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-084 |
| 项目版本 | v0.51.0 → v0.52.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261202-049（审计覆盖面扩展，留下「读取、审计 CSV 导出与任务重跑仍不留痕」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审计流水本身是敏感数据：谁能看、谁按什么条件批量拉走，属于需要二次审计的动作。此前 `GET /audit-logs` 与 `/audit-logs/export` 都是「只读不写」——管理员可以反复查询、把最多 5000 条流水导出成 CSV，而流水里不会有任何记录。对照 STATE 已知限制「读取、审计 CSV 导出与任务重跑仍不留痕」，其中任务重跑已由 `review_retried` 覆盖，本条补齐另外两项。

## 2. 变更内容

**2.1 新增两个审计事件**

[routers/audit.py](../../../src/idca/api/routers/audit.py)：

| 事件 | 触发点 | `detail` |
| --- | --- | --- |
| `audit_logs_read` | `GET /api/v1/audit-logs` 每次分页查询 | 筛选条件（`event` / `actor_email` / `since` / `until`）、`limit`、`offset`、本次命中 `total` |
| `audit_logs_exported` | `GET /api/v1/audit-logs/export` 每次导出 | 同一组筛选条件 + 实际导出 `count` |

- 写入时机在查询之后、返回之前：本次查询不会把自己写进结果，分页与总数不受本次写入影响；
- 写流水复用 `record_audit`（旁路提交，失败只记应用日志），不改变接口返回与状态码；
- 403 无权访问仍由鉴权依赖直接拒绝，不写流水（没有可信的 `tenant_id` 与操作者）。

**2.2 前端审计页补事件筛选**

[audit/page.tsx](../../../apps/web/src/app/audit/page.tsx)：事件筛选下拉新增「审计查询」「审计导出」，并补配色（查询为次级灰、导出为告警色），便于按事件单独过滤这两类动作。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `api/routers/audit.py`、`apps/web/src/app/audit/page.tsx` |
| 接口 API | 是 | 响应结构不变；副作用是每次查询/导出各新增一条 `audit_logs_*` 流水 |
| 数据模型/迁移 | 否 | 复用 `audit_logs` 表，无新字段与迁移 |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | — |
| 权限/安全 | 是 | 审计读取与批量导出由「不留痕」变为「可追溯」，属于合规增强；流水量随查询次数增加 |

## 4. 兼容性与迁移

- 无库结构变更，`alembic check` 无漂移；
- 响应体不变，老前端不受影响；
- 行为变化：分页浏览会持续产生 `audit_logs_read` 行（管理员操作，量级可控）；若客户审计留存期较短，这些行同样受 `IDCA_AUDIT_RETENTION_DAYS` 清理；
- 既有测试中「两次请求总数相同」的假设不再成立，已按新语义调整。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**228 passed + 6 skipped**（基线 226 + 2 项新增）；
- `ruff check src tests`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic check`：无漂移。

**5.2 新增用例（`tests/test_audit_query.py`）**

| 用例 | 断言 |
| --- | --- |
| `test_audit_read_writes_event` | 按 `login_success` 查一次后再查 `audit_logs_read`，存在操作者为 admin 的记录，`detail.event=login_success`、`detail.limit=20`、`detail.total>=1` |
| `test_audit_export_writes_event` | 导出后查 `audit_logs_exported`，`detail.event=login_success`、`detail.count>=1` |
| `test_pagination`（调整） | 两次请求之间会多一条查询流水，改为断言总数不减少且分页项数自洽 |

**5.3 未做**

- 未做浏览器实测：本次只在下拉里追加两个选项，无布局与交互变化，靠 `tsc` 与代码检查覆盖。

## 6. 回滚方案

1. 代码层：`git revert <本 CR 提交>`，两个事件与前端筛选项一并移除；
2. 数据层：如已产生 `audit_logs_read` / `audit_logs_exported` 行，可保留（不影响功能）或按事件删除：`DELETE FROM audit_logs WHERE event LIKE 'audit_logs_%'`；
3. 无迁移与配置需要回退。

## 7. 遗留与下一步

- 只记录「查了/导出了多少条」，不记录返回了哪些行的 ID，无法精确还原「某条流水被谁看过」；
- 403 越权尝试不写流水（鉴权依赖早于处理器），若要做「越权探测告警」需在异常处理层统一落点；
- 文档正文查看、单条审查读取仍不留痕，是否纳入取决于客户对「读取审计」的范围定义；
- 审计清理仍直接删除、无归档（同 CR-083 的归档机制未覆盖审计流水）。

## 8. 决策记录

- **在应用层写，不在数据库触发器写**：与现有十二类事件保持同一套 `record_audit` 通道，便于统一脱敏与字段口径；
- **查询后写而不是查询前写**：避免「每次查询结果里都包含本次查询」造成分页漂移，也让 `detail.total` 反映真实返回规模；
- **不记录返回行 ID**：一次 5000 条导出会撑大 `detail`，且流水表本身会被留存清理；改为记录筛选条件 + 条数，需要还原时按条件重查；
- **不把 403 纳入**：鉴权失败时没有可信租户上下文，强行写会污染跨租户隔离断言。
