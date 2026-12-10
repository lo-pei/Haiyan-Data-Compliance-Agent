# CR-20261210-211 · 法规问答记录归档式清理

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-211 |
| 项目版本 | v0.170.0 → v0.171.0 |
| 变更类型 | feat（运维：过期法规问答记录删除前先按租户归档，复用审查归档链路） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 数据留存收口 |
| 关联 CR | CR-131（审查清理前归档）、CR-133（归档密钥与投递记录）、CR-137（归档留存与重试）、CR-198（产品审查留存清理）；STATE §4「法规问答记录无归档式清理」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规问答记录按 180 天留存（`scripts/purge_law_qa_records.py`），但到期记录此前**直接删除**：一旦误删或事后审计需要回溯，没有任何可恢复副本。审查留存早已实现「归档 → 加密 → 清单 → 签名 → 投递 → 删除」链路（CR-131/133/137），问答记录没有理由用更弱的清理方式。本 CR 把同一条链路复用到问答记录上。

## 2. 变更内容

### 2.1 共享归档助手沉淀（`src/idca/domains/reviews/archive.py`）

- 新增 `stamp` / `tenant_of` / `resolve_key_ring` / `s3_target` / `record_deliveries`：从 `reviews/retention.py` 抽出的通用步骤（时间戳、租户解析、密钥环回落、S3 目标装配、投递记录落库）。
- `reviews/retention.py`、`reviews/archive_retention.py` 改为从 `archive.py` 引用这些助手，行为不变（审查留存回归用例全过）。

### 2.2 新增 `src/idca/domains/law/qa_retention.py`

- `purge_records(session, days, archive_dir, dry_run)`（从 `qa_history.py` 迁入并扩展）：删除前把过期记录按租户写 gzip NDJSON（`law-qa-<UTC戳>-<pid>.ndjson.gz`，与审查归档 `reviews-*` 前缀区分），根目录写 `manifest-law-qa-*.json`（条数、字节数、SHA-256）。
- 加密 / 签名 / 投递**复用** `IDCA_REVIEW_ARCHIVE_*` 配置：密钥环（含 KMS 与轮换）、HMAC 清单签名、S3 SigV4（优先，含对象锁）或 HTTP 网关。首次部署只需一套归档基础设施。
- 投递结果逐文件写 `archive_deliveries`（成功失败都留档；失败先提交记录再抛错）。
- **任一环节失败（写盘、加密、清单、签名、投递）数据库一行不删**；`--no-archive` 是显式跳过归档的直接删除路径。
- 删除按租户写审计 `law_qa_records_purged`（操作者 `ops-script`，detail 含 count / retention_days / archived / delivered / encrypted / key_id / manifest / signature）。此前是单条默认租户审计，多租户下口径不准，本次一并修正。
- `qa_history.py` 移除 `purge_records` 与 `PURGE_DEFAULT_DAYS`，模块注释指向新位置。

### 2.3 脚本与配置

- `scripts/purge_law_qa_records.py`：默认先归档到 `IDCA_LAW_QA_ARCHIVE_DIR`（新配置，默认 `var/law-qa-archives`），新增 `--archive-dir` / `--no-archive`；`--days` 默认仍 180；归档/投递失败退出码 2 且提示「未删除任何记录」。
- `config.py` 新增 `law_qa_archive_dir`。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移（复用 `archive_deliveries`） |
| 后端接口 | 无变化 |
| 前端 | 无变化 |
| 配置与运维 | 新增 `IDCA_LAW_QA_ARCHIVE_DIR`；加密/签名/投递沿用 `IDCA_REVIEW_ARCHIVE_*` |
| 角色 | 不变 |

## 4. 兼容性与迁移

- `qa_history.purge_records` 迁到 `qa_retention.purge_records` 且返回类型由 `int` 改为 `QaPurgeReport`：仅脚本与测试引用，已同步更新；直接调用的外部代码（不存在于仓库内）需改读 `report.deleted`。
- 脚本不传 `--archive-dir` 时行为变化：从「直接删除」改为「先归档再删除」。需要旧行为时显式加 `--no-archive`。
- 无迁移，无需 `alembic upgrade`。

## 5. 验证方式与结果

### 5.1 聚焦测试

```text
tests/test_law_qa_archive.py（新增 12 项）+ test_law_qa / test_review_retention /
test_archive_deliveries / test_archive_retention
→ 55 passed
```

覆盖：归档+删除与 dry-run 不动数据、记录快照/反馈完整入档、多租户拆分与清单 SHA-256、写盘失败不删且无审计、显式不归档直接删、`days<=0` 拒绝、AES-GCM 加密（明文不保留）、清单 HMAC 验签、非法密钥先中止、投递失败落 `failed` 记录且不删、投递成功逐文件落记录、密钥环活动密钥与 `key_id`。

### 5.2 静态检查

- `uv run ruff check .`：通过；`uv run alembic check`：无漂移。

### 5.3 全量回归

```text
uv run pytest -q
→ 724 passed, 6 skipped（详见提交说明；相对 v0.170.0 基线 +12 项新用例）
```

## 6. 回滚方案

- 撤回本 CR 提交：脚本恢复直接删除语义、删 `qa_retention.py`、共享助手调用回退到 `retention.py` 内联；无迁移与数据变化，已产生的归档文件保留在磁盘上不受影响。

## 7. 遗留与下一步

- 失败投递重试 `scripts/retry_archive_deliveries.py` 按单一 `--archive-dir` 找本地文件：问答归档默认目录不同，重试需 `--archive-dir var/law-qa-archives` 单独跑（与审查归档各跑一次）；
- 本地归档留存清理 `scripts/purge_archives.py` 同理需分别指向两个目录；归档文件与投递记录的清理策略没有合并抽象；
- 问答记录仍无单条删除与页面筛选（STATE §7 遗留，候选下一 CR）；
- 归档链路的已知限制沿用审查归档（无云 KMS SDK、无信封加密、对象锁需建桶时开启等）。

## 8. 决策记录

1. **复用而非复制归档基础设施**：密钥、签名、投递目标是部署级资源，为第二类数据复制 15 个环境变量只会增加配置漂移风险；只在本地目录与文件名前缀上区分数据类型。
2. **默认先归档**：留存清理是删除动作，默认应是最安全的语义；「不归档直接删」降级为显式 `--no-archive`，与 `purge_reviews.py` 一致。
3. **`purge_records` 直接迁移而不是保留在 `qa_history`**：历史服务模块不应携带加密与投递依赖；与 `reviews/retention.py` 的模块划分对齐。
4. **共享助手放在 `archive.py` 而非新模块**：这些步骤本就属于归档链路核心，`archive.py` 已是该链路的事实标准位置；新增模块反而造成三处分层。
5. **审计改为按租户**：清理是跨租户的运维动作，原实现把全部删除记到默认租户，多租户部署下审计失真；顺手修正而无需兼容旧口径。