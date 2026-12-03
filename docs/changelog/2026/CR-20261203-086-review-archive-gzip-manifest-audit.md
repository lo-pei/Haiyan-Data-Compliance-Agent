# CR-20261203-086 · 审查归档按租户拆分、gzip 与清单审计

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-086 |
| 项目版本 | v0.53.0 → v0.54.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 运维脚本） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-083（清理前归档 NDJSON，留下「跨租户单文件、无压缩/清单/审计」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-083 让清理先归档再删除，但归档本身还有四个问题：

1. **跨租户单文件**：一个文件里混着多个租户的审查与原文引用，交付单租户时要人工筛选，也不符合「数据按租户隔离」的直觉；
2. **未压缩**：原始 NDJSON 与数据库体积接近，长期留存成本高；
3. **无校验**：搬到冷备或对象存储后，无法证明文件完整、条数一致；
4. **清理不留痕**：谁在什么时候删了多少条审查，审计流水里没有记录。

本条把归档改为「按租户 gzip + SHA-256 清单 + 清理审计」，仍然不引入对象存储依赖，部署侧只要目录可写即可。

## 2. 变更内容

**2.1 gzip 与清单**

[archive.py](../../../src/idca/domains/reviews/archive.py)：

- `write_archive` 改为写 gzip NDJSON（`.ndjson.gz`），仍是临时文件 + `os.fsync` + 原子替换；
- 新增 `sha256_file(path)` 与 `write_manifest(path, entries)`：清单为 `manifest-<时间戳>-<pid>.json`，逐份记录租户、相对路径、条数、字节数与 SHA-256。

**2.2 按租户拆分与审计**

[retention.py](../../../src/idca/domains/reviews/retention.py)：

- 归档前按 `tenant_id` 分组，每个租户写 `<archive_dir>/<tenant_id>/reviews-<时间戳>-<pid>.ndjson.gz`；
- `PurgeReport` 改为 `deleted / archived / archive_paths / manifest_path / tenants`（`archive_path` 单值字段移除）；
- 删除提交后按租户写审计 `reviews_purged`：`count`、`retention_days`、`archived`、清单文件名，操作者固定 `ops-script`；
- 归档写入失败仍然在删除之前抛出，一行不删；dry-run 不写文件、不写审计。

**2.3 脚本与前端**

- [purge_reviews.py](../../../scripts/purge_reviews.py)：输出改为「已归档 N 条至 M 个租户文件，清单 <路径>」；
- [audit/page.tsx](../../../apps/web/src/app/audit/page.tsx)：审计页事件筛选补「审查留存清理」（危险色）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/{archive,retention}.py`、`scripts/purge_reviews.py`、`apps/web` 审计页 |
| 接口 API | 否 | 纯运维能力，无 HTTP 接口变化 |
| 数据模型/迁移 | 否 | 无新表、无迁移 |
| 配置/环境变量 | 否 | 仍用 `IDCA_REVIEW_ARCHIVE_DIR` 与 `IDCA_REVIEW_RETENTION_DAYS` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 归档目录按租户自动建子目录；cron 调用方式不变 |
| 权限/安全 | 是 | 归档按租户隔离；清单含哈希，搬运可校验；清理写审计 |

## 4. 兼容性与迁移

- 归档文件格式由 `.ndjson` 变为 `.ndjson.gz` 且按租户分目录：**历史归档文件不受影响**，仍在原目录，可用 `gzip -d` 之外的方式直接读取；
- `PurgeReport.archive_path` 移除，仓库内唯一调用方（脚本与测试）已同步；
- 无库结构变更，`alembic check` 无漂移；
- 清理审计只对升级后发生的清理生效，历史清理无法追溯。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**235 passed + 6 skipped**（新增 1 项分租户 + 清单校验）；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic check`：无漂移。

**5.2 新增/调整用例（`tests/test_review_retention.py`）**

| 用例 | 断言 |
| --- | --- |
| `test_archive_splits_by_tenant_with_manifest` | 两个租户各一份 gzip；清单逐份校验条数、字节数、SHA-256 与实际文件一致 |
| `test_purge_removes_expired_terminal_reviews` | 归档文件存在；`reviews_purged` 审计按租户写入、操作者为 `ops-script`、`count/retention_days` 正确 |
| 其余用例改写 | gzip 读取、清单存在性、dry-run 不写清单、归档失败不删 |

**5.3 脚本冒烟（临时 SQLite）**

- 造 2 条 90 天前的 `completed` 审查，跑 `purge_reviews.py --days 30 --archive-dir var/_archive_demo`：
  - 输出「已归档 2 条至 1 个租户文件，清单 …/manifest-20261203T031441Z-23988.json」「删除 2 条审查记录」；
  - 目录结构 `<archive>/<tenant_id>/reviews-*.ndjson.gz` + 根清单；
  - 清单条目 `records=2 / bytes=829 / sha256=eb59cc…`，与文件字节一致；
  - 库内 `reviews=0`，审计 `reviews_purged` 1 条（`actor_email=ops-script`，`detail.archived=2`）。

## 6. 回滚方案

1. 代码层：`git revert <本 CR 提交>`，归档恢复单文件 NDJSON；
2. 数据层：已生成的 gzip 归档可直接 `gzip -d` 还原；回滚不回写数据库（审查已删除）；
3. 审计行可保留，不参与业务逻辑。

## 7. 遗留与下一步

- 仍无对象存储投递、服务端加密与归档留存期管理（本地目录 + 清单）；
- 清理不自动调度（需部署侧 cron），不在 API 进程内定时删数据；
- 清单没有签名，只有哈希，无法防篡改；
- 大库清理一次性读入全部审查，无分批与进度。

## 8. 决策记录

- **按租户拆文件而不是单文件加 `tenant_id` 字段**：交付与删除单个租户数据时不用再筛选；也避免单文件过大；
- **gzip 而不是 zip**：单流压缩、可直接 `gzip -d` / `zcat`，无需引入第三方库；
- **清单独立文件**：清单本身不压缩、便于人工核对；哈希覆盖压缩后字节，搬运前后可直接比对；
- **清理审计写在 domain 层**：脚本与将来的调度器共用同一套审计口径，操作者固定 `ops-script` 以区分真实用户；
- **仍不引入对象存储 SDK**：当前交付形态是私有化单机，目录可写即可；接入 S3/MinIO 需要新的依赖与凭据管理，单独评估。
