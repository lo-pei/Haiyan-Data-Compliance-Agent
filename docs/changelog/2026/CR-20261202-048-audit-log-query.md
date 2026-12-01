# CR-20261202-048 · 审计日志查询接口与页面

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-048 |
| 项目版本 | v0.23.0 → v0.24.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（平台 / 前端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-046（审计日志写入，本 CR 补齐读取侧） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-046 把登录成功/失败、账号锁定、登出、令牌吊销写进了 `audit_logs`，但只写不读：安全事件只能连库翻表，租户管理员与只读审计员在界面上看不到任何流水，等保与客户问询场景无法自证。本次补齐查询侧：新增按租户的查询接口与只读页面，支持事件、操作者、时间范围过滤与分页；留存策略不在本 CR 范围。

## 2. 变更内容

**2.1 后端接口**

- 新增 [src/idca/api/routers/audit.py](../../../src/idca/api/routers/audit.py)：`GET /api/v1/audit-logs`，权限码 `audit:read`（`AuditReadUser`），返回 `{items,total,limit,offset}`，按 `created_at` 倒序、同刻按 `id` 倒序兜底。
- 查询参数：`event`、`actor_email`（精确匹配）、`since` / `until`（ISO 时间，含端点）、`limit`（1–100，默认 20）、`offset`。
- 新增 [src/idca/platform/audit.py](../../../src/idca/platform/audit.py) `list_audit_logs()`：租户条件强制注入，事件/操作者/时间范围拼条件，`count` 与分页查询共用同一组条件。
- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py) 新增 `AuditLogRead`（不含 `tenant_id`，租户由令牌决定）与 `AuditLogPage`。
- [src/idca/api/deps.py](../../../src/idca/api/deps.py) 新增 `AuditReadUser`。
- [src/idca/api/main.py](../../../src/idca/api/main.py) 挂载 `audit.router`，前缀 `/api/v1`。
- 权限：`audit:read` 已在 `PERMISSIONS` 中，`tenant_admin`（全量减 `admin:tenant`）、`auditor`、`platform_admin` 与超级管理员具备；`reviewer` 等角色 403。

**2.2 前端页面**

- 新增 [apps/web/src/app/audit/page.tsx](../../../apps/web/src/app/audit/page.tsx)：事件下拉、操作者邮箱、起止日期筛选 + 查询/重置，表格按发生时间倒序展示事件、操作者、IP、详情（`detail` 键值对），底部上一页/下一页。
- 前端先按角色本地判断（`platform_admin` / `tenant_admin` / `auditor` 或超级管理员），无权时显示空态文案；接口返回 403 时同样降级为空态，不报错。
- [apps/web/src/components/AppShell.tsx](../../../apps/web/src/components/AppShell.tsx) 导航「审计日志」由「未开放」改为链接 `/audit`。
- [apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts) 新增 `listAuditLogs()`；[apps/web/src/lib/types.ts](../../../apps/web/src/lib/types.ts) 新增 `AuditLogItem` / `AuditLogPage`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `api/routers/audit.py`、`apps/web/src/app/audit/page.tsx`；改动 `platform/audit.py`、`api/deps.py`、`api/schemas.py`、`api/main.py`、前端 api/types/AppShell |
| 接口 API | 是（新增） | 新增 `GET /api/v1/audit-logs`，不改动既有接口 |
| 数据模型/迁移 | 否 | 复用 `audit_logs`（迁移 0011），无新表无迁移 |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | — |
| 部署清单 | 否 | — |
| 权限/安全 | 是 | 新增接口受 `audit:read` 约束；响应不含 `tenant_id`，租户过滤在服务端强制 |

## 4. 兼容性与迁移

- 纯新增接口与页面，既有接口、数据模型与迁移链（0001–0012）均不变，`alembic check` 无漂移。
- 历史审计流水无需回填，查询直接读 `audit_logs`。
- 无权限角色访问页面看到空态而非崩溃；直接调接口返回 403（`code=1005`）。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests eval alembic` 通过 |
| 单元测试 | **116 passed**（新增 8 项，见下） |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 迁移 | `alembic check` 无漂移（未新增迁移） |

新增用例 [tests/test_audit_query.py](../../../tests/test_audit_query.py)：

- 管理员可分页读取，字段齐全且按时间倒序；
- 只读审计员可读；
- 合规专员 403（`code=1005`）；
- `event` + `actor_email` 组合过滤生效；
- 时间范围过滤（未来起始为 0 条、2000 年起有数据）；
- 跨租户不可见：新建租户 B 管理员登录后，结果只含租户 B 的操作者；
- 分页 `limit/offset` 与 `total` 正确；
- `limit=0` 返回 422。

## 6. 回滚方案

1. `git revert <本 CR 提交>`：删除查询接口、页面与导航入口，`audit_logs` 与写入逻辑不受影响；
2. 无迁移需要回退；
3. 回滚后重启后端与前端即可恢复原状，已产生的审计流水保留在库中。

## 7. 关键决策

**D-1 查询函数放 `platform/audit.py`，不另建 service**

审计查询是单表条件查询，没有跨领域编排；与写入放在一起，读/写两侧共用 `AuditLog` 口径，避免出现两套过滤语义。

**D-2 响应不返回 `tenant_id`**

调用方只能看自己租户（`user.tenant_id` 强制注入），返回该字段既无用途又扩大暴露面。跨租户查看留给平台级运维，不在本接口。

**D-3 事件与操作者用精确匹配，不做模糊搜索**

`actor_email` 是完整邮箱，模糊匹配会误导「搜 admin 命中一堆账号」；事件是枚举，下拉即可。需要模糊检索时再另加参数。

**D-4 前端按角色预判 + 403 兜底**

预判避免无权用户看到空表格误以为无数据；403 兜底覆盖角色与权限码不一致（如自定义角色）的情况。

## 8. 已知限制

- 审计仍只覆盖认证与令牌事件；文档上传、审查、复核决策尚未留痕，因此页面只能看安全事件，不能当操作审计用。
- 无留存期与归档：表持续增长，`offset` 分页在数据量大时会变慢（需按时间范围收窄）。
- `actor_email` 精确匹配，不支持模糊/前缀；不提供按 IP、trace_id 检索。
- 详情列为单行截断，长 JSON 需看库；无导出（CSV/PDF）。
- 时间筛选按日期粒度（前端补 `00:00:00` / `23:59:59`），后端支持任意 ISO 时刻但页面未暴露时分。
- IP 仍取 `request.client.host`，反向代理后记录的是代理地址，需另行解析 `X-Forwarded-For`。

## 9. 下一步

1. 审计覆盖面扩展：文档上传/删除、审查创建、复核决策写入 `audit_logs`。
2. 留存策略：按 `created_at` 归档或清理（配置保留天数），并给页面加导出。
3. 反代场景补真实客户端 IP（受信代理列表 + `X-Forwarded-For`）。
4. 语义通道真实模型评测（STATE §8 第 1 项）。
