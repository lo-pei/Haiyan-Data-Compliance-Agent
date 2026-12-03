# CR-20261203-096 · 归档文件与投递记录留存、失败投递重试

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-096 |
| 项目版本 | v0.60.0 → v0.61.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 运维） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-095（归档 KMS/投递记录/S3 SigV4，留下「投递记录无留存清理与失败重投、归档留存期未做」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-095 已经逐文件记录投递结果，但记录只增不删、失败只能人工看；本地归档文件同样只增不删。
生产上会同时出现两个问题：

1. **归档目录无限增长**：加密归档、清单、签名都留在本机，磁盘迟早被吃满；
2. **投递记录无限增长且无法补救**：失败记录没有重投入口，运维只能自己写脚本按 URL 重传。

本条补「归档文件留存清理 + 投递记录留存清理 + 失败文件重试」三条命令，均支持 dry-run。

## 2. 变更内容

**2.1 留存与重试模块**

新增 [archive_retention.py](../../../src/idca/domains/reviews/archive_retention.py)：

- `purge_archives(retention_days, archive_dir, dry_run)`：按文件修改时间删除过期归档、
  清单与签名，删除后清理空租户目录；按租户写审计 `review_archives_purged`
  （删除数、留存天数）；`retention_days<=0` 长期保留；
- `purge_delivery_records(retention_days, dry_run)`：按 `created_at` 删除过期
  `archive_deliveries` 行，dry-run 只统计；
- `retry_failed_deliveries(archive_dir, limit, dry_run)`：取失败记录里的文件（去重），
  只处理本地仍存在的文件；按当前 HTTP/S3 配置重传，成功与失败都**追加**新记录，
  本地缺失计入 `skipped`，单个文件失败不阻断后续文件；
- 复用 CR-095 的 `s3_target`（重命名为公开函数）与 `tenant_of`（原 `_tenant_of`）。

**2.2 运维脚本**

| 脚本 | 用途 |
| --- | --- |
| [purge_archives.py](../../../scripts/purge_archives.py) | 按 `IDCA_REVIEW_ARCHIVE_RETENTION_DAYS` 清理本地归档（`--days` / `--dry-run` / `--archive-dir`） |
| [purge_archive_deliveries.py](../../../scripts/purge_archive_deliveries.py) | 按 `IDCA_ARCHIVE_DELIVERY_RETENTION_DAYS` 清理投递记录（`--days` / `--dry-run`） |
| [retry_archive_deliveries.py](../../../scripts/retry_archive_deliveries.py) | 重试失败投递（`--limit` / `--dry-run` / `--archive-dir`），未配置投递目标时退出码 2 |

**2.3 配置**

[config.py](../../../src/idca/platform/config.py) 新增：

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `IDCA_REVIEW_ARCHIVE_RETENTION_DAYS` | 0 | 本地归档留存天数，0 长期保留 |
| `IDCA_ARCHIVE_DELIVERY_RETENTION_DAYS` | 90 | 投递记录留存天数，0 长期保留 |

[.env.example](../../../.env.example) 补两个变量；S3 对象生命周期仍由部署侧配置。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/archive_retention.py`、`retention.py`（函数改名）、三个脚本 |
| 接口 API | 否 | 无 HTTP 接口变化 |
| 数据模型/迁移 | 否 | 复用 `archive_deliveries`，无新表、无迁移 |
| 配置/环境变量 | 是 | 两个留存配置，默认「归档长期保留、投递记录 90 天」 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 是 | 三个脚本需部署侧 cron/定时任务调度 |
| 权限/安全 | 是 | 删除文件不可恢复；重试使用当前投递配置，不读取历史目标 |

## 4. 兼容性与迁移

- 默认 `IDCA_REVIEW_ARCHIVE_RETENTION_DAYS=0`，不改变现有归档留存行为；
- 投递记录默认保留 90 天，首次运行脚本才会删除更早记录；
- `retention._tenant_of` 重命名为公开 `tenant_of`，仓库内调用方已同步，无外部接口；
- 无数据库迁移；回滚只需还原代码与脚本，已删除的文件与记录不可恢复。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**273 passed + 6 skipped**（基线 266 + 7 项新增）；
- `ruff check src tests scripts eval`：通过；
- `alembic check`：无漂移（无迁移）。

**5.2 新增用例（[test_archive_retention.py](../../../tests/test_archive_retention.py)）**

| 用例 | 断言 |
| --- | --- |
| `test_purge_archives_deletes_expired_files_and_audits` | 过期归档与清单删除、未过期保留；字节数正确；按租户写 `review_archives_purged` |
| `test_purge_archives_dry_run_keeps_files_and_audit` | dry-run 不删文件、不写审计 |
| `test_purge_archives_zero_days_is_noop` | 留存 0 长期保留 |
| `test_purge_delivery_records_only_expired` | 只删过期记录，dry-run 不删 |
| `test_retry_failed_deliveries_appends_success` | 本地存在的失败文件重传成功后追加 `success` 记录 |
| `test_retry_skips_missing_local_files` | 本地缺失不尝试投递，计入 skipped |
| `test_retry_requires_delivery_target` | 未配置 HTTP/S3 目标时抛 `ArchiveDeliveryError` |

**5.3 行为说明**

- 归档清理按文件 mtime，不看文件名里的时间戳；复制/恢复会改变 mtime；
- 重试只认本地文件，不探测远端是否已有对象；成功重试不会把旧失败记录改成成功，
  对账时按 `archive_file` 取最新一条；
- 归档清理按租户写审计；根目录清单/签名没有租户，不写审计。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 删除新增脚本即可停止调度；已删除的归档文件与投递记录不可恢复，需从对象存储或备份找回；
3. 无迁移可回退。

## 7. 遗留与下一步

- 只清理本地文件，不调用 S3 API 删除远端对象，也不生成/应用 S3 生命周期规则，远端留存仍靠部署侧；
- 三个脚本都不自带调度，需要 cron/定时任务；进程内只调度审查清理，不含归档与投递记录；
- 归档清理按文件 mtime，迁移/复制后的文件可能被误判为新文件；
- 重试不校验远端对象是否已存在，可能产生重复 PUT；也不会清理已成功的失败历史；
- 归档留存是全局配置，不按租户区分；审计只覆盖租户文件，根目录清单/签名删除无记录；
- 投递记录清理不写审计，删除后无法回答「某次投递记录何时被清掉」。

## 8. 决策记录

- **归档留存默认 0（长期保留）**：删归档是不可逆动作，默认不自动执行；投递记录默认 90 天，
  因为它只是运维日志，不是审计证据；
- **按 mtime 而不是文件名时间**：文件名时间只覆盖本系统生成的文件，mtime 对所有落盘文件一致；
- **重试追加新记录而不是改旧记录**：投递历史只增不改，成功/失败都能追溯到尝试次数；
- **重试只处理本地文件**：远端对象是否存在无法低成本判断，缺文件说明归档已不可重放，直接跳过；
- **不把归档清理放进 RetentionWorker**：归档与投递记录清理频率远低于审查清理，
  混在一起会让一次失败连带影响审查留存。
