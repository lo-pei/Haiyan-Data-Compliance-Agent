# CR-20261210-216 · 审计日志清理前归档

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-216 |
| 项目版本 | v0.175.0 → v0.176.0 |
| 变更类型 | feat（运维：过期审计流水删除前先按租户归档，复用审查归档链路） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 数据留存收口 |
| 关联 CR | CR-211（问答记录归档式清理，同一链路）、CR-131/133/137（审查归档）；STATE §7「审计清理为直接删除（无归档）」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审计流水是按 180 天留存的安全证据，此前到期**直接删除**：误删或事后核查需要回溯时没有任何可恢复副本，与其「证据链」定位相矛盾。问答记录已在 CR-211 接入归档链路，审计日志作为更敏感的一类数据没有理由继续裸删。本 CR 把同一链路接到审计留存清理上，并让「清理」本身也按租户留痕。

## 2. 变更内容

### 2.1 新增 `src/idca/platform/audit_retention.py`

- `purge_audit_logs(session, retention_days, archive_dir, dry_run)`（自 `platform/audit.py` 迁入并扩展）：删除前把过期流水按租户写 gzip NDJSON（`audit-<UTC戳>-<pid>.ndjson.gz`），根目录写 `manifest-audit-*.json`（条数、字节数、SHA-256）；无租户归属的流水归入 `_platform` 目录。
- 加密 / 签名 / 投递**复用** `IDCA_REVIEW_ARCHIVE_*` 配置（密钥环、HMAC 签名、S3 SigV4 含对象锁、HTTP 网关）；本地目录由 `IDCA_AUDIT_ARCHIVE_DIR`（默认 `var/audit-archives`）指定。
- 投递结果逐文件写 `archive_deliveries`（失败先提交记录再抛错）；**任一环节失败数据库一行不删**；`archive_dir=None` 是显式跳过归档的直接删除路径。
- 删除后按租户写审计 `audit_logs_purged`（操作者 `ops-script`，detail 含 count / retention_days / archived / delivered / encrypted / key_id / manifest / signature）。
- `platform/audit.py` 移除旧 `purge_audit_logs`（纯删除、返回条数），模块注释指向新位置。

### 2.2 脚本与配置

- `scripts/purge_audit_logs.py`：默认先归档到 `IDCA_AUDIT_ARCHIVE_DIR`，新增 `--archive-dir` / `--no-archive`；`--days` 默认仍取 `IDCA_AUDIT_RETENTION_DAYS`；归档/投递失败退出码 2 且提示「未删除任何记录」。
- `config.py` 新增 `audit_archive_dir`。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移（复用 `archive_deliveries`） |
| 后端接口 | 无变化 |
| 前端 | 无变化 |
| 配置与运维 | 新增 `IDCA_AUDIT_ARCHIVE_DIR`；加密/签名/投递沿用 `IDCA_REVIEW_ARCHIVE_*` |
| 角色 | 不变 |

## 4. 兼容性与迁移

- `audit.purge_audit_logs` 迁到 `audit_retention.purge_audit_logs` 且返回类型由 `int` 改为 `AuditPurgeReport`：仅脚本与测试引用，已同步更新。
- 脚本不传 `--archive-dir` 时从「直接删除」改为「先归档再删除」；需要旧行为时显式加 `--no-archive`。
- 无迁移；`audit_logs_purged` 审计事件为新增事件名（此前清理不写审计）。

## 5. 验证方式与结果

### 5.1 聚焦测试

```text
tests/test_audit_archive.py（新增 11 项）+ test_audit_retention / test_audit_filters
→ 22 passed
```

覆盖：归档+删除与 dry-run、全字段入档（event/actor/ip/trace/detail）、多租户拆分与 `_platform` 归目录、清单 SHA-256、写盘失败不删且无审计、显式不归档、AES-GCM 加密、HMAC 验签、非法密钥先中止、投递失败落 `failed` 记录且不删、投递成功逐文件落记录、密钥环活动密钥。

### 5.2 脚本端到端（临时库）

```text
alembic upgrade head → 种子 2 条（1 过期 1 新鲜）
--dry-run：命中 1 条（不归档不删除）
实际运行：归档 1 条至 1 个租户文件 + 清单，删除 1 条；归档内容含 event/actor/trace_id，
审计 audit_logs_purged 落库（ops-script，detail 含 archived=1/manifest）。
```

### 5.3 静态检查与全量回归

- `uv run ruff check .`、`alembic check`：通过。

```text
uv run pytest -q
→ 752 passed, 6 skipped（v0.175.0 基线 741 + 11 项新用例）
```

## 6. 回滚方案

- 撤回本 CR 提交：脚本恢复直接删除语义、删 `audit_retention.py`、恢复 `audit.purge_audit_logs`；无迁移与数据变化，已产生的归档文件保留在磁盘上。

## 7. 遗留与下一步

- 失败投递重试 `scripts/retry_archive_deliveries.py` 需以 `--archive-dir var/audit-archives` 单独跑；本地归档留存清理 `scripts/purge_archives.py` 同理分目录执行；
- 审计归档与审查/问答归档共用密钥与投递目标（一次部署一套归档基础设施），无按数据类型独立的密钥；
- 平台级无租户流水归入 `_platform` 目录，与真实租户目录并列，消费方需知晓该约定。

## 8. 决策记录

1. **复用而非复制链路**：与 CR-211 同因——密钥与投递目标是部署级资源，复制配置只会产生漂移。
2. **默认先归档**：留存清理是删除动作，默认最安全语义；「不归档直接删」降级为显式 `--no-archive`，与 `purge_reviews.py` / `purge_law_qa_records.py` 一致。
3. **新模块放 `platform/`**：审计属于平台层，留存清理与写入/查询分开（与 `domains/*/retention.py` 的划分一致）；模块注释说明其对归档链路的跨层引用。
4. **空租户归 `_platform` 目录**：避免了空目录名落到归档根目录、与清单/签名混淆，同时归档记录保留原始空 `tenant_id` 不篡改数据。
5. **清理写 `audit_logs_purged`**：此前清理不留痕；既然清理会删除证据，本身就更需要有记录（与 `reviews_purged` / `law_qa_records_purged` 同一口径）。