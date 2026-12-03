# CR-20261203-095 · 归档密钥托管/轮换、投递记录表与 S3 SigV4

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-095 |
| 项目版本 | v0.59.0 → v0.60.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 运维） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-088（归档加密/签名/HTTP 投递/调度，留下「无密钥托管、无投递记录、无 S3 原生签名」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-088 把归档链路补成「加密 → 清单 → 签名 → 投递」，但离可运维还差三块：

1. **密钥无法轮换**：只有一个 `IDCA_REVIEW_ARCHIVE_KEY`，换钥等于旧归档再也解不开；
   密钥也只能写在环境变量里，KMS/Secret 挂载与集中托管没有入口；
2. **投递没有账**：文件传没传、重试几次、失败原因都只在脚本输出里，事后无法对账；
3. **投递方式单一**：只有按路径 PUT 的 HTTP 网关，AWS S3 兼容存储必须依赖第三方网关签名。

本条补「密钥环 + 托管入口」「投递记录表」「S3 SigV4 原生投递」。

## 2. 变更内容

**2.1 密钥托管与轮换（不新增迁移）**

[archive.py](../../../src/idca/domains/reviews/archive.py)：

- 新增 `KeyRing`：`active_id` + `{key_id: key}`，加密用活动密钥、解密按文件内的
  `key_id` 选择；
- 密钥来源按优先级：KMS 地址 → 密钥环 JSON → 密钥文件（可由 KMS/Secret 挂载）→
  旧单密钥（等价于 ID `default`）；
- `fetch_key_ring(url, token)`：GET 返回 `{active, keys}`，失败抛 `ArchiveDeliveryError`，
  不静默降级为明文；
- 加密文件格式升级为 `IDCA2`：`IDCA2` + 1 字节 key_id 长度 + key_id + nonce + 密文；
  key_id 为空时仍写旧 `IDCA1` 格式；`decrypt_file` 同时兼容两种格式；
- `key_id_of(path)` 供运维识别归档用了哪把钥。

[config.py](../../../src/idca/platform/config.py) 新增 `IDCA_REVIEW_ARCHIVE_KEYS`、
`IDCA_REVIEW_ARCHIVE_KEY_FILE`、`IDCA_REVIEW_ARCHIVE_ACTIVE_KEY`、
`IDCA_REVIEW_ARCHIVE_KMS_URL`、`IDCA_REVIEW_ARCHIVE_KMS_TOKEN`；旧单密钥配置继续可用。

**2.2 投递记录表（迁移 0027）**

- 迁移 [0027_archive_deliveries.py](../../../alembic/versions/0027_archive_deliveries.py)
  新建 `archive_deliveries`：`tenant_id`、`archive_file`、`target_url`、`backend`（http/s3）、
  `status`（success/failed）、`attempts`、`bytes`、`error`、`created_at`，
  索引 `(tenant_id, created_at)`；
- `deliver_files` / `deliver_s3` 改为返回逐文件 `DeliveryResult`；失败时抛出的
  `ArchiveDeliveryError` 携带已尝试文件的结果；
- 清理流程在删除前把结果逐条写表；**投递失败先提交失败记录再抛错**，数据库一行不删；
- 新增 `GET /api/v1/reviews/archive-deliveries`（`review:read`）：租户内分页、时间倒序，
  `status=success|failed` 可筛；
- 审计 `reviews_purged` 增加 `key_id`，`encrypted` 改为按实际密钥判断。

**2.3 S3 原生投递（SigV4，不引入 boto3）**

- 新增 `S3Target` 与 `sign_s3_request`：按 AWS Signature V4 计算
  `x-amz-content-sha256`、`x-amz-date`、`Authorization`，支持 `x-amz-security-token`；
- `deliver_s3(target, archive_root, paths)`：留空 endpoint 走
  `https://{bucket}.s3.{region}.amazonaws.com/{key}`；填 endpoint（MinIO/本地网关）走
  `{endpoint}/{bucket}/{key}`；支持 `prefix`，路径按段 URL 编码；
- 配置 `IDCA_REVIEW_ARCHIVE_S3_BUCKET` 非空时优先于通用 HTTP 网关；
- 仍保持单个文件两次尝试、失败即中止删除。

**2.4 脚本与配置样例**

- [purge_reviews.py](../../../scripts/purge_reviews.py) 输出密钥 ID 与「对象存储（HTTP / S3）」，
  错误文案改为「归档或投递失败，未删除任何记录」；
- [.env.example](../../../.env.example) 补密钥环、KMS、S3 与留存配置样例（不含真实密钥）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/{archive,retention}.py`、`platform/{config,models}.py`、`api/{schemas,routers/reviews}.py`、脚本 |
| 接口 API | 是 | 新增 `GET /reviews/archive-deliveries`；归档相关接口无变化 |
| 数据模型/迁移 | 是 | 迁移 0027 新建 `archive_deliveries` |
| 配置/环境变量 | 是 | 新增密钥环/KMS/S3 配置，默认全部留空，升级零行为变化 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 是 | 需执行 `alembic upgrade head`；S3/KMS 需注入凭据 |
| 权限/安全 | 是 | 密钥只从环境变量/密钥文件/KMS 读取，不落库不落日志；投递记录含目标 URL 与错误摘要 |

## 4. 兼容性与迁移

- 未配置新变量时行为与 CR-088 完全一致：单密钥仍写 `IDCA1`，HTTP 网关投递逻辑不变；
- 配置密钥环后新归档写 `IDCA2` 并带 `key_id`；旧 `IDCA1` 归档仍可用单密钥解开，
  也可用显式密钥解开（`decrypt_file(path, key)`）；
- `deliver_files` 返回值由「成功数」改为「逐文件结果」，仓库内唯一调用方已同步；
- `archive_deliveries` 只增不删，无历史回填；升级前发生过的投递没有记录；
- 回滚：`alembic downgrade 0026_classification_rule_versions` 删除投递表，代码回退后
  归档仍按旧单密钥/HTTP 逻辑运行；已写 `IDCA2` 的归档需用本 CR 代码或密钥环解密。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**266 passed + 6 skipped**（基线 259 + 7 项新增）；
- `ruff check src tests scripts eval`：通过；
- `alembic upgrade head` + `alembic check`：无漂移；
- 本次无前端改动，`tsc` 不需要重跑。

**5.2 新增用例**

| 用例 | 断言 |
| --- | --- |
| `test_key_ring_rotation_keeps_old_archives_readable` | k1 加密、轮换到 k2 后旧归档仍可解；缺 key_id 报错；`IDCA1` 旧格式仍可解 |
| `test_key_ring_rejects_bad_config` | 非 JSON、空 keys、active 不存在均报错 |
| `test_fetch_key_ring_from_kms_service` | 带 Bearer 请求 KMS，解析 active 与密钥 |
| `test_deliver_s3_signs_put` | 路径风格 URL、`AWS4-HMAC-SHA256` 凭据范围、签名头、内容哈希正确 |
| `test_delivery_failure_records_rows` | 投递失败先落 `failed` 记录（attempts/error），审查与风险项不删 |
| `test_archive_uses_key_ring_active_key` | 清单与报告带 `key_id=k2`，归档可解密 |
| `test_archive_deliveries_listed_and_tenant_scoped` | 只返回本租户记录、`status` 可筛、非法状态 422 |

**5.3 行为说明**

- 投递记录按文件写，清单/签名属根目录、`tenant_id` 为空串；
- 成功投递的记录与删除在同一事务提交；失败记录单独提交后再抛错；
- KMS 拉取失败按投递失败处理，不会写明文归档。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0026_classification_rule_versions`（只删投递记录表）；
3. 清空 `IDCA_REVIEW_ARCHIVE_KMS_URL` / `IDCA_REVIEW_ARCHIVE_KEYS` / `IDCA_REVIEW_ARCHIVE_KEY_FILE`
   并回填 `IDCA_REVIEW_ARCHIVE_KEY` 即回到单密钥；已加密归档需保留原密钥。

## 7. 遗留与下一步

- 只实现通用密钥环与 HTTP KMS 适配，未接 AWS KMS/Aliyun KMS SDK，也没有密钥吊销、
  轮换审计与「旧密钥删除」流程；
- 密钥环全量下发到进程内存，无按需解密与信封加密（DEK/KEK）；
- 投递记录无留存清理、无失败重投入口，页面未接入（只有 API）；
- S3 只做单次 PUT，不支持分片、断点续传、SSE-KMS、对象锁与生命周期策略；
- SigV4 依赖本机时钟，偏差过大时 S3 会拒绝；无自动校时与签名调试输出；
- 通用 HTTP 网关仍不支持预签名 URL 刷新与并发上传。

## 8. 决策记录

- **密钥环放在配置/文件/KMS，而不是新建密钥表**：归档密钥属于部署密钥，不应与业务数据同库；
  表里只留 `key_id`，避免数据库泄露直接带走解密能力；
- **`IDCA2` 带 key_id**：轮换的前提是能回答「这份归档用哪把钥」，key_id 必须随文件走；
- **KMS 用通用 HTTP 契约而不是云 SDK**：私有化交付既有 AWS 也有 MinIO/自建密钥服务，
  统一 `{active, keys}` 契约比绑定某家 SDK 更可移植；
- **投递记录按文件而不是按批次**：失败排障要定位到具体文件与重试次数，批次汇总不够用；
- **失败先落记录再抛错**：投递失败也要可对账，且不能让「没有记录」被误读成「没有尝试」；
- **S3 优先于 HTTP 网关**：配置了 bucket 就说明目标是 S3，避免两套地址同时配置时行为不确定。
