# CR-20261202-049 · 审计覆盖面扩展至上传/审查/复核

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-049 |
| 项目版本 | v0.24.0 → v0.25.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（平台 / 前端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-046（审计日志写入）、CR-20261202-048（查询接口与页面） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-046 只记录认证与令牌事件，CR-048 把这些流水做了可查询页面，但页面上看不到任何业务动作：谁上传了哪份文件、谁发起了审查、谁把风险项判成采纳/驳回，都无迹可循。等保与客户问询场景里，「关键操作可追溯」恰恰是必查项。本次把审计覆盖面扩展到三个业务入口：文档上传、审查创建、复核决策。

## 2. 变更内容

**2.1 审计落点**

- [src/idca/api/deps.py](../../../src/idca/api/deps.py) 新增 `audit_context(request)`：从请求提取 IP、UA、trace_id，供各路由复用（`auth.py` 保持原私有实现不变）。
- [src/idca/api/routers/documents.py](../../../src/idca/api/routers/documents.py)：上传成功后写入 `document_uploaded`，`detail` 含 `document_id`、`filename`、`size_bytes`、`declared_scope`、`status`。
- [src/idca/api/routers/reviews.py](../../../src/idca/api/routers/reviews.py)：创建审查成功后写入 `review_created`，`detail` 含 `review_id`、`document_id`、`document_filename`、`rule_set_version`。
- [src/idca/api/routers/findings.py](../../../src/idca/api/routers/findings.py)：复核决策成功后写入 `finding_decided`，`detail` 含 `finding_id`、`review_id`、`rule_id`、`decision`。
- 三处都先组装响应体再写流水：审计失败只落应用日志，不影响业务结果（沿用 CR-046 的旁路约定）。
- [src/idca/platform/models.py](../../../src/idca/platform/models.py) 更新 `AuditLog.event` 注释，补齐三个新事件名。

**2.2 前端**

- [apps/web/src/app/audit/page.tsx](../../../apps/web/src/app/audit/page.tsx)：事件下拉新增「文档上传 / 审查发起 / 复核决策」，配色区分（决策用强调色）；页头说明改为「登录、上传、审查与复核等关键操作流水」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 改动 `api/deps.py`、`api/routers/documents.py`、`api/routers/reviews.py`、`api/routers/findings.py`、`platform/models.py`（仅注释）、`apps/web/src/app/audit/page.tsx` |
| 接口 API | 否 | 三个 POST 的路径、请求与响应结构均不变 |
| 数据模型/迁移 | 否 | 复用 `audit_logs`，事件名是字符串值，无需迁移 |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | — |
| 部署清单 | 否 | — |
| 权限/安全 | 否 | 无新增权限码；写流水不改变调用方权限判断 |

## 4. 兼容性与迁移

- 纯新增事件，历史流水无需回填；按 `event` 过滤旧事件的行为不变。
- 三个接口各多一次插入与提交：写入失败被 `record_audit` 吞掉，业务响应不受影响。
- 迁移链不变（0001–0012），`alembic check` 无漂移。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests eval alembic` 通过 |
| 单元测试 | **119 passed**（新增 3 项，见下） |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 迁移 | `alembic check` 无漂移 |

新增用例 [tests/test_audit_events.py](../../../tests/test_audit_events.py)：

- 上传后可按 `document_uploaded` 查到流水，`detail.document_id`、`filename`、`status` 与响应一致，操作者为上传人；
- 创建审查后可按 `review_created` 查到流水，`detail.review_id` / `document_id` / `document_filename` 正确；
- 复核决策后可按 `finding_decided` 查到流水，`detail.decision` / `review_id` / `rule_id` 正确。

## 6. 回滚方案

1. `git revert <本 CR 提交>`：移除三处 `record_audit` 调用与前端事件项；
2. 无迁移需要回退，已写入的新事件流水保留在库中（页面回滚后不可见，不影响业务数据）；
3. 回滚后重启后端与前端即可。

## 7. 关键决策

**D-1 审计写在路由层，不写进 service**

`record_audit` 需要 IP、UA、trace_id，这些只有 `Request` 才有；写进 service 会把 HTTP 概念塞进领域层，还会迫使所有 service 调用方构造上下文。

**D-2 只记标识与结果，不落正文与复核意见**

`detail` 记 ID、文件名、规则集版本、决策值即可追溯；把文档正文或复核备注写进审计表会让敏感业务内容多一份副本，违背最小化原则。

**D-3 抽出 `audit_context` 复用**

三个路由都要同样的 IP/UA/trace_id 提取逻辑，复制三份容易漂移（例如有人只改了一处）。统一放 `api/deps.py`，`auth.py` 暂不动以缩小改动面。

## 8. 已知限制

- 报告导出、文档与审查的读取、任务重跑等操作仍未留痕；审计是「关键写操作」级别，不是全量操作日志。
- 审计写入与业务提交不在同一事务：业务成功、审计失败时只有应用日志，无补偿与告警。
- `detail` 不回填历史数据，新旧流水字段结构不完全一致（按事件区分解读）。
- 文件名等业务标识进入审计表，跨租户不可见但同租户审计员可见，需在权限授予时说明。
- 留存清理、归档与导出仍未做（STATE §8 第 5 项剩余部分）。

## 9. 下一步

1. 审计留存策略：按保留天数归档/清理，页面补导出（CSV）。
2. 反代场景补真实客户端 IP（受信代理 + `X-Forwarded-For`）。
3. 语义通道真实模型评测（STATE §8 第 1 项）。
