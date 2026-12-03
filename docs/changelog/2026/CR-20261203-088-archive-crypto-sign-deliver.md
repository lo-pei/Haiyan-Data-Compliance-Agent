# CR-20261203-088 · 归档加密、清单签名、对象存储投递与清理调度

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-088 |
| 项目版本 | v0.55.0 → v0.56.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 运维） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-086（归档 gzip/分租户/清单，留下「无对象存储、加密、清单签名，清理需 cron」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-086 的归档已经有 gzip、按租户拆分与 SHA-256 清单，但仍有三个落地障碍：

1. **明文落盘**：归档含客户审查结论与原文引用，直接放本地磁盘不符合「敏感数据静态加密」要求；
2. **清单可篡改**：SHA-256 只能证明「文件与清单一致」，无法证明「清单本身没被改」；
3. **交付靠人工**：文件只在服务器本地，搬运到冷备/对象存储需要运维手工操作，且没有投递成败记录；
4. **清理依赖外部 cron**：部署侧忘记配 cron 就等于永不清理，留存策略形同虚设。

本条把归档链路补成「gzip → AES-256-GCM 加密 → SHA-256 清单 → HMAC 签名 → HTTP 投递」，
任一环节失败都不删除数据；同时提供可选的进程内清理调度。

## 2. 变更内容

**2.1 归档加密（AES-256-GCM）**

[archive.py](../../../src/idca/domains/reviews/archive.py)：

- `load_archive_key`：只接受 base64 编码的 32 字节密钥，编码或长度不合法直接报错，绝不静默降级为明文；
- `encrypt_file`：加密后删除明文 gzip，文件格式 `IDCA1 + 12 字节 nonce + 密文 + 16 字节 tag`，临时文件 + 原子替换；
- `decrypt_file`：供运维脚本与测试还原 gzip 字节，密钥错误抛 `InvalidTag`。

**2.2 清单签名（HMAC-SHA256）**

`sign_manifest` 输出 `<清单>.json.sig`；`verify_manifest` 用 `hmac.compare_digest` 校验，搬运后先验签再对账。

**2.3 对象存储投递（HTTP PUT）**

- `deliver_files(base_url, archive_root, paths, token, timeout, client)`：按「相对归档目录的路径」PUT 到
  `{base_url}/{相对路径}`，支持 Bearer 令牌；每个文件最多两次尝试，连续失败抛 `ArchiveDeliveryError`；
- 不引入对象存储 SDK：目标可以是 S3/MinIO 网关或预签名上传服务，只要接受按路径 PUT 即可。

**2.4 清理链路顺序与失败保护**

[retention.py](../../../src/idca/domains/reviews/retention.py)：

```
写各租户 gzip → （配了密钥）加密并删除明文 → 写清单（记录 encrypted 与密文哈希）
→ （配了签名密钥）写 .sig → （配了投递地址）PUT 归档+清单+签名 → 全部成功后才删除数据库记录
```

- `PurgeReport` 新增 `signature_path` 与 `delivered`；
- 审计 `reviews_purged` 增加 `delivered`、`encrypted`、`signature`；
- 密钥不合法或投递失败都抛 `ArchiveDeliveryError`（`OSError` 子类），脚本退出码 2。

**2.5 清理调度**

- 新增 [retention_worker.py](../../../src/idca/domains/reviews/retention_worker.py)：`ReviewRetentionWorker` 按固定间隔执行清理，默认关闭；
- [main.py](../../../src/idca/api/main.py) lifespan 启动/停止 worker；
- 配置 `IDCA_REVIEW_PURGE_INTERVAL_HOURS`（默认 0）需与 `IDCA_REVIEW_RETENTION_DAYS > 0` 同时配置才生效；启动后先等一个间隔再执行，失败只记日志、下一轮再试。

**2.6 配置与脚本**

[config.py](../../../src/idca/platform/config.py) 新增：

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `IDCA_REVIEW_ARCHIVE_KEY` | 空 | base64 32 字节 AES-256-GCM 密钥，空则不加密 |
| `IDCA_REVIEW_ARCHIVE_SIGNING_KEY` | 空 | HMAC 密钥，空则不签名 |
| `IDCA_REVIEW_ARCHIVE_UPLOAD_URL` | 空 | 投递基础地址，空则只留本地 |
| `IDCA_REVIEW_ARCHIVE_UPLOAD_TOKEN` | 空 | 投递 Bearer 令牌 |
| `IDCA_REVIEW_ARCHIVE_UPLOAD_TIMEOUT_SECONDS` | 10 | 单次投递超时 |
| `IDCA_REVIEW_PURGE_INTERVAL_HOURS` | 0 | 进程内清理间隔，0 关闭 |

[purge_reviews.py](../../../scripts/purge_reviews.py) 输出补签名路径与投递数量。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/{archive,retention,retention_worker}.py`、`api/main.py`、`platform/config.py`、脚本 |
| 接口 API | 否 | 无 HTTP 接口变化 |
| 数据模型/迁移 | 否 | 无新表、无迁移 |
| 配置/环境变量 | 是 | 6 个新配置，默认全部关闭/留空，升级零行为变化 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 是 | 加密/投递需配置密钥与网关；进程内调度需显式开启 |
| 权限/安全 | 是 | 静态加密、清单防篡改、投递令牌；密钥只从环境变量读取，不落库不落日志 |

## 4. 兼容性与迁移

- 默认不加密、不签名、不投递、不调度：升级后行为与 CR-086 一致；
- 历史 `.ndjson.gz` 明文归档不受影响，可手工加密或直接迁移；
- 开启加密后文件名变 `.enc`，清单 `encrypted` 为 true，读取需用同一密钥；
- 投递失败会阻止删除，重跑脚本会用新清单重新归档（旧归档文件保留在原地，需人工清理）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**249 passed + 6 skipped**（基线 237 + 12 项新增）；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无迁移）。

**5.2 新增用例**

| 用例 | 断言 |
| --- | --- |
| `test_encrypt_removes_plaintext_and_roundtrips` | 密文可还原为原 gzip；明文已删除；错误密钥抛 `InvalidTag` |
| `test_load_archive_key_validates_base64_and_length` | 非法编码/长度报错 |
| `test_manifest_signature_roundtrip` | 签名与 HMAC 一致；篡改清单验签失败 |
| `test_deliver_uploads_relative_paths` | 相对路径拼接、Bearer 头、上传计数正确 |
| `test_deliver_raises_after_two_failures` | 503 重试两次后抛 `ArchiveDeliveryError` |
| `test_archive_encrypts_when_key_configured` | 归档 `.enc`、明文不存在、清单 `encrypted=true` 且哈希为密文哈希 |
| `test_archive_signs_manifest` | 生成 `.sig` 且可验证 |
| `test_invalid_archive_key_aborts_before_delete` | 密钥非法时抛错且审查仍在 |
| `test_delivery_failure_keeps_rows` | 投递失败时审查与风险项都不删 |
| `test_delivery_counts_files` | 归档 + 清单共 2 个文件计入 `delivered` |
| `test_retention_worker_runs_once` | 配置保留期后 worker 单次执行删除过期审查并归档 |
| `test_retention_worker_disabled_by_default` | 默认配置下不启动 |

**5.3 行为说明**

- 加密、签名、投递都在删除事务之前完成；任何一步抛错都会跳过删除；
- 进程内调度先等待一个间隔，避免服务启动瞬间触发大库清理。

## 6. 回滚方案

1. 配置层：清空 `IDCA_REVIEW_ARCHIVE_KEY` / `SIGNING_KEY` / `UPLOAD_URL`，并把 `IDCA_REVIEW_PURGE_INTERVAL_HOURS` 置 0，立即回到「本地 gzip + 清单、无调度」；
2. 代码层：`git revert <本 CR 提交>`；
3. 已加密归档需用原密钥 `decrypt_file` 还原；密钥丢失不可恢复，需先备份密钥。

## 7. 遗留与下一步

- 投递是「按相对路径 PUT 到网关」，不支持 S3 SigV4、分片、断点续传与删除远端对象；
- 没有投递成败的历史表，只有审计详情与脚本输出；
- 进程内调度与 API 同生命周期，多副本会同时各跑一次（清理幂等，但会重复归档空批次）；
- 密钥轮换、密钥托管（KMS）与归档留存期管理未做；清单签名只有完整性，不提供不可否认性。

## 8. 决策记录

- **用 HTTP PUT 而不是引入 S3 SDK**：私有化交付形态以网关/预签名服务为主，`httpx` 已是依赖，避免新增 boto3 与凭据管理；
- **加密密钥不合法时中止**：如果密钥配错却继续写明文归档，会制造「以为加密了」的假象，比报错更危险；
- **签名独立文件**：清单内容保持可读，签名单独存放，验签流程与对账流程解耦；
- **投递在删除前**：与「归档失败不删」同一条原则，宁可重复归档也不能丢数据；
- **调度默认关闭且先等一个间隔**：留存删除是高风险动作，默认不自动执行；等待间隔避免重启风暴里反复清理。
