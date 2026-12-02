# CR-20261202-050 · 审计留存清理、CSV 导出与真实客户端 IP

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-050 |
| 项目版本 | v0.25.0 → v0.26.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（平台 / 运维） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-048（查询接口与页面）、CR-20261202-049（覆盖面扩展） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-048/049 之后审计日志已可查询、可筛选，但留下三个运维缺口：

- 表只增不减，无留存期，长期运行会拖慢查询与备份；
- 页面只能翻页看，监管问询需要把流水带出去，没有导出；
- IP 取直连地址，上反向代理后记录的全是代理内网 IP，追溯失真。

本次补齐：可配置保留天数的清理脚本、按当前筛选导出 CSV、受信代理下的真实客户端 IP 解析。

## 2. 变更内容

**2.1 留存清理**

- [src/idca/platform/config.py](../../../src/idca/platform/config.py) 新增 `IDCA_AUDIT_RETENTION_DAYS`（默认 180，`0` 表示不清理）与 `IDCA_TRUSTED_PROXIES`（逗号分隔）。
- [src/idca/platform/audit.py](../../../src/idca/platform/audit.py) 新增 `purge_audit_logs(session, *, retention_days, dry_run)`：删除 `created_at` 早于截止时间的流水，返回删除（dry-run 为命中）条数；`retention_days <= 0` 直接返回 0。
- 新增 [scripts/purge_audit_logs.py](../../../scripts/purge_audit_logs.py)：支持 `--days` 覆盖配置、`--dry-run` 只统计；不建表，依赖既有迁移。

**2.2 CSV 导出**

- [src/idca/api/routers/audit.py](../../../src/idca/api/routers/audit.py) 新增 `GET /api/v1/audit-logs/export`（`audit:read`）：沿用 `event` / `actor_email` / `since` / `until` 过滤，单次最多 5000 条、按时间倒序；输出带 BOM 的 UTF-8 CSV（时间、事件、操作者邮箱、操作者ID、IP、User-Agent、详情），`detail` 以紧凑 JSON 写入。
- [apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts) 新增 `exportAuditLogs()`（401 自动续期一次），[apps/web/src/app/audit/page.tsx](../../../apps/web/src/app/audit/page.tsx) 筛选栏新增「导出 CSV」，按已应用的筛选条件导出。

**2.3 真实客户端 IP**

- [src/idca/api/deps.py](../../../src/idca/api/deps.py) 新增 `client_ip(request)`：直连地址命中 `IDCA_TRUSTED_PROXIES` 时取 `X-Forwarded-For` 最左地址，否则用直连地址；`audit_context()` 改用它。
- [src/idca/api/routers/auth.py](../../../src/idca/api/routers/auth.py) 删除私有 `_audit_context`，统一复用 `deps.audit_context`，登录/刷新/登出与业务路由的 IP 解析口径一致。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 改动 `platform/config.py`、`platform/audit.py`、`api/deps.py`、`api/routers/auth.py`、`api/routers/audit.py`、前端 `lib/api.ts` 与审计页；新增 `scripts/purge_audit_logs.py` |
| 接口 API | 是（新增） | 新增 `GET /api/v1/audit-logs/export`，既有接口响应不变 |
| 数据模型/迁移 | 否 | 复用 `audit_logs`，无迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_AUDIT_RETENTION_DAYS`（默认 180）、`IDCA_TRUSTED_PROXIES`（默认空） |
| 规则 DSL | 否 | — |
| 部署清单 | 是（运维） | 清理需由 cron/计划任务调用脚本；反代部署需配置受信代理地址 |
| 权限/安全 | 是 | 导出受 `audit:read` 约束；仅受信代理的转发头被采信，避免伪造 IP |

## 4. 兼容性与迁移

- 默认行为不变：不配置受信代理时 IP 仍取直连地址；清理不自动执行，需显式调用脚本。
- 导出为新增接口；历史流水无需回填，CSV 直接读 `audit_logs`。
- 迁移链不变（0001–0012），`alembic check` 无漂移。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests eval alembic scripts/purge_audit_logs.py` 通过 |
| 单元测试 | **125 passed**（新增 6 项，见下） |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 迁移 | `alembic check` 无漂移 |
| 脚本冒烟 | `purge_audit_logs.py --dry-run` 对 demo 库输出「保留 180 天：命中 0 条审计流水」 |

新增用例 [tests/test_audit_retention.py](../../../tests/test_audit_retention.py)：

- 过期流水被删除、近期流水保留；
- `dry_run` 只统计不删除；`retention_days=0` 不清理；
- 导出 CSV 状态 200、`text/csv`、BOM、表头与 `login_success` 行正确、`Content-Disposition` 为附件；
- 复查导出对 `reviewer` 返回 403；
- 受信代理下 `X-Forwarded-For: 203.0.113.9, 10.0.0.1` 登录，审计流水 `ip` 记为 `203.0.113.9`。

## 6. 回滚方案

1. `git revert <本 CR 提交>`：移除导出接口、清理函数与脚本、IP 解析改动；
2. 无迁移回退；已清理的流水不可恢复（回滚前先用 `--dry-run` 确认范围）；
3. 前端回滚后隐藏导出按钮，审计页其余功能不受影响。

## 7. 关键决策

**D-1 清理用脚本，不做接口与启动钩子**

留存删除是破坏性运维动作，挂在启动钩子上会「重启即删」，暴露成接口又需要新的高危权限。脚本可由 cron/计划任务按窗口执行，先 `--dry-run` 再实删；`retention_days=0` 显式表达「不清理」。

**D-2 导出上限 5000 条且沿用同一组过滤条件**

导出不引入第二套查询语义；上限防止一次请求拖垮进程，超出时按时间倒序截断，更早的数据需先收窄时间范围。CSV 加 BOM 保证 Excel 打开中文不乱码。

**D-3 只采信受信代理的 X-Forwarded-For**

无条件相信转发头等于允许任何人伪造 IP，审计证据会失效。改为白名单：直连地址在 `IDCA_TRUSTED_PROXIES` 内才取最左地址，其余场景仍记录直连地址。

## 8. 已知限制

- 清理不会自动调度，需部署侧配置 cron/计划任务；也没有「归档到冷存储」而是直接删除。
- 导出最多 5000 条，超出部分被截断且不提示；导出无进度与异步任务，大筛选下响应较慢。
- 受信代理为静态列表，代理扩缩容需同步改配置；链路上有多级代理时只取最左地址，未做可信跳数校验。
- 审计检索仍不支持按 IP、trace_id 查询（只存不查）。
- CSV 中 `detail` 为 JSON 字符串，字段随事件类型不同，需按事件解读。

## 9. 下一步

1. 语义通道真实模型评测（STATE §8 第 1 项，唯一未过门槛的是 17-001 空泛目的）。
2. 前端容器化并入 compose。
3. 用 CDP 挂载登录态，把工作台、审查详情与审计页纳入设计扫描。
4. RLS 在真实 PostgreSQL 上的越权验证。
