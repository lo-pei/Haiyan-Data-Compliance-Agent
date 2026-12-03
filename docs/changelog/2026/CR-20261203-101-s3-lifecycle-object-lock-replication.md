# CR-20261203-101 · 归档远端生命周期、对象锁与跨区复制

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-101 |
| 项目版本 | v0.63.0 → v0.65.0（与 CR-102 同批发布，版本号合并递增） |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（归档 / 运维） |
| 关联里程碑 | M1 内测（归档链路收尾，计划书 §12 部署与运维） |
| 关联 CR | CR-20261203-095/096（S3 SigV4 投递、本地留存与失败重投）；STATE §8 第 2 项 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

归档链路此前只做到「本地留存清理 + 失败重投」，远端仍是空白：对象存进 S3 后既没有过期策略，
也不能防止提前删除，跨区容灾只能靠对象存储控制台手工配置。本条把这三件事补成可执行、可复核的配置：

- **生命周期**：到期自动删除，避免远端无限堆积；
- **对象锁**：归档对象按合规模式加保留期，保留期内任何账号都删不掉；
- **跨区复制**：源桶开启版本控制并把对象复制到灾备桶。

## 2. 变更内容

**2.1 SigV4 签名扩展（`archive.py`）**

`sign_s3_request` 新增关键字参数 `query`（已排序编码的规范查询串，如 `lifecycle=`）与
`extra_headers`（一并签名）。S3 的桶级配置接口与 `x-amz-object-lock-*` 都要求进签名，否则请求被拒。

**2.2 桶级配置（`domains/reviews/remote_policy.py`）**

| 函数 | 作用 |
| --- | --- |
| `lifecycle_xml(prefix, days, noncurrent_days, abort_days)` | 到期删除 + 非当前版本过期 + 清理未完成分片 |
| `replication_xml(role_arn, dest_bucket, prefix)` | 目标桶自动转 `arn:aws:s3:::…`，`DeleteMarkerReplication=Disabled` |
| `versioning_xml(enabled)` | 复制前置条件：源桶版本控制 |
| `put_bucket_config(target, query, payload)` | 签名 PUT 桶子资源，非 2xx 抛 `ArchiveDeliveryError` |
| `apply_lifecycle` / `apply_replication` | 组合调用；复制默认先开版本控制 |

不引入 boto3，沿用现有 SigV4 实现。

**2.3 对象锁定（`archive.py` + 配置）**

- 新增 `object_lock_headers(days)`：`x-amz-object-lock-mode=COMPLIANCE` + `retain-until-date`；
- `deliver_s3(..., object_lock_days)` 在签名时带上这两个头；
- 新配置 `IDCA_REVIEW_ARCHIVE_S3_OBJECT_LOCK_DAYS`（默认 0，关闭），清理与失败重投两条路径都透传；
- 对象锁必须在**建桶时**开启，已存在的桶无法补开——本条只做「对象级保留」，桶配置需部署侧先行。

**2.4 运维脚本**

| 脚本 | 参数 | 说明 |
| --- | --- | --- |
| `scripts/set_s3_lifecycle.py` | `--days`（缺省取本地归档留存天数）、`--prefix`、`--noncurrent-days`、`--dry-run` | 写入生命周期；dry-run 只打印 XML |
| `scripts/set_s3_replication.py` | `--role-arn`、`--dest-bucket`、`--prefix`、`--no-versioning`、`--dry-run` | 先开版本控制再写复制规则；dry-run 打印两段 XML |

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/archive.py`、`remote_policy.py`（新增）、`retention.py`、`archive_retention.py`、`platform/config.py` |
| 接口 API | 否 | 无新接口，桶配置走脚本 |
| 数据模型/迁移 | 否 | 无新表 |
| 配置/环境变量 | 是 | 新增 `IDCA_REVIEW_ARCHIVE_S3_OBJECT_LOCK_DAYS`（默认 0） |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 是 | 需要具备 `s3:PutLifecycleConfiguration` / `s3:PutReplicationConfiguration` / `s3:PutBucketVersioning` 的凭据；对象锁需建桶时开启 |
| 权限/安全 | 是 | 对象锁保留期内不可删除；复制目标需同账号或已授权角色 |

## 4. 兼容性与迁移

- `sign_s3_request` 新增参数均有默认值，旧调用（对象 PUT）行为不变，签名结果与原实现一致；
- `deliver_s3` 的 `object_lock_days` 默认 0，未配置时请求头与原来完全相同；
- 桶配置脚本只做「覆盖式 PUT」，重复执行结果一致，不会产生多套规则；
- 回滚：还原上述文件即可；已写入桶的生命周期/复制配置需在对象存储侧删除（脚本不含删除逻辑）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**300 passed + 6 skipped**（新增 9 项用例）；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无迁移）。

**5.2 用例覆盖**

| 场景 | 断言 |
| --- | --- |
| 生命周期 XML | 前缀规范化、天数、非当前版本、分片清理；天数 ≤0 报错 |
| 桶地址 | 配 endpoint 走路径风格，未配走虚拟主机 |
| 桶配置签名 | PUT、URL 带 `?lifecycle=`、`authorization` 含 `content-type`、body 为 XML |
| 配置失败 | 403 → `ArchiveDeliveryError`（消息含 `lifecycle`） |
| 复制 | 先 `?versioning=` 再 `?replication=`；角色与目标桶 ARN 正确；缺角色报错 |
| 版本控制 | Enabled / Suspended 切换 |
| 对象锁头 | 0 不产生头；7 天保留期在 6–7 天区间 |
| 对象锁投递 | PUT 头含 `x-amz-object-lock-mode`，且该头在签名列表内 |

**5.3 脚本预演**

`set_s3_lifecycle.py --days 365 --noncurrent-days 30 --dry-run` 与
`set_s3_replication.py --role-arn … --dest-bucket … --dry-run` 均输出预期 XML（生命周期 + 版本控制 + 复制）。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 已将 `object_lock_days` 置 0 即可恢复原投递行为；
3. 桶上的生命周期/复制配置需在对象存储侧删除（脚本不提供删除）。

## 7. 遗留与下一步

- 跨区复制要求目标桶同账号或已授权复制角色，脚本不校验目标桶是否存在、也不校验 IAM 权限；
- 生命周期只做删除，不能保证对象锁；对象锁无法对既有桶补开，需新建桶；
- 无配置漂移检测：控制台改动后脚本不会发现；
- 不支持分片/断点续传、SSE-KMS 与对象锁的「治理模式」（LEGAL_HOLD）；
- 对象锁保留期到点后依赖 S3 自动释放，平台侧不做二次校验。

## 8. 决策记录

- **不引入 boto3**：现有 SigV4 已能覆盖对象 PUT，扩展 query 与额外头后可复用于桶配置，避免新增重依赖；
- **对象锁做对象级而不是桶级**：桶级对象锁只能在建桶时开启，对象级保留期可随归档写入生效，部署侧只需一次性建桶；
- **版本控制与复制合成一条脚本**：复制的前置条件就是版本控制，分开执行容易出现「只配了复制、对象却没版本」；
- **脚本只覆盖不删除**：误删远端合规配置的风险高于收益，删除动作留给对象存储控制台。
