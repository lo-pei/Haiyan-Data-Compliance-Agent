# CR-20261204-113 · 整改任务附件上传、下载与删除

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-113 |
| 项目版本 | v0.75.0 → v0.76.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（整改闭环 / 平台） |
| 关联里程碑 | C4 合规运营（计划书 §4.2 整改闭环） |
| 关联 CR | CR-20261203-105（整改闭环基线）；CR-20261204-111（通知写法参照） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改闭环此前只有任务字段与流转记录：责任人提交复验时，补充的截图、制度文件、告知
截图只能放在描述文本里或走线下沟通，复验人无法在系统内直接核对证据，事后也无法证明
「当时提交的是哪一版材料」。本条补最小可用的附件能力：上传留证、详情回显、下载核对、
删除纠错，并把上传/删除写入审计。

## 2. 变更内容

**2.1 数据模型与迁移**

- 迁移 `0036_remediation_attachments` 新建 `remediation_attachments`：
  `id` / `tenant_id` / `task_id`（级联删除）/ `filename` / `content_type` /
  `size_bytes` / `sha256` / `storage_path` / `uploaded_by` / `created_at`；
  索引 `tenant_id`、`task_id` 与 `(tenant_id, task_id)`；
- `platform/models.py` 新增 `RemediationAttachment`，不改动既有表结构。

**2.2 服务层（`domains/compliance/remediation.py`）**

- `ALLOWED_ATTACHMENT_EXTENSIONS`：pdf / doc / docx / txt / md / png / jpg / jpeg / xlsx / xls / zip；
- `add_attachment`：校验文件名与扩展名、拒绝空内容、计算 SHA-256，
  复用 `LocalStorage.save(tenant_id, f"remediation-{task_id}/{attachment_id}", ...)`，
  每个附件独立目录，避免同名文件互相覆盖；
- `list_attachments` / `get_attachment`（强制 `tenant_id` + `task_id` 双匹配）/
  `delete_attachment`（先删记录，文件已缺失不阻断）。

**2.3 接口（`api/routers/remediation.py`）**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/remediation/tasks/{task_id}/attachments` | `workflow:write` | 表单 `file`；201 返回附件元信息；超 `IDCA_MAX_UPLOAD_MB` 返回 413（`code=2003`），扩展名不允许 422 |
| GET | `/remediation/tasks/{task_id}/attachments` | `workflow:read` | 附件列表，按上传时间正序 |
| GET | `/remediation/tasks/{task_id}/attachments/{attachment_id}` | `workflow:read` | `FileResponse` 下载，保留原始文件名 |
| DELETE | `/remediation/tasks/{task_id}/attachments/{attachment_id}` | `workflow:write` | 删除记录与磁盘文件 |

- 任务详情、创建与流转响应新增 `attachments` 字段（`RemediationAttachmentRead`）；
- 上传写审计 `remediation_attachment_uploaded`（任务、附件 ID、文件名、大小、SHA-256），
  删除写 `remediation_attachment_deleted`（不含正文）；跨租户一律 404。

**2.4 前端（`/remediation`）**

- 详情卡片新增「附件」区块：文件选择、上传按钮、文件名/大小/上传人/时间列表、
  下载与删除操作；上传成功后自动刷新详情；失败信息就地展示；
- 「附件」请求复用现有 `downloadFile` 下载助手（401 时先刷新会话）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`domains/compliance/remediation.py`、`api/schemas.py`、`api/routers/remediation.py`、`alembic/versions/0036_*` |
| 前端页面 | 是 | `/remediation` 详情新增附件上传、列表、下载与删除 |
| 数据模型/迁移 | 是 | 迁移 0036 新建 `remediation_attachments` |
| 配置/环境变量 | 是 | 复用 `IDCA_STORAGE_ROOT` 与 `IDCA_MAX_UPLOAD_MB`（默认 200），不新增变量 |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 存储目录需可写并纳入备份；API 启动自动迁移到 0036 |
| 权限/安全 | 是 | 沿用 `workflow:read` / `workflow:write`；扩展名白名单；租户隔离；审计只记元信息与哈希，不记文件内容 |

## 4. 兼容性与迁移

- 新增表与新增响应字段，既有调用方忽略 `attachments` 即可；
- `alembic upgrade head` 建表，无数据回填；未上传过附件的任务返回空数组；
- 附件文件位于 `<IDCA_STORAGE_ROOT>/<tenant_id>/remediation-<task_id>/<attachment_id>/`，
  删除任务时数据库记录级联删除，磁盘文件留待运维清理（避免误删共享目录）；
- 回滚：`git revert <本 CR 提交>` 并 `alembic downgrade 0035_law_update_approvals`（仅当确认不再需要附件记录）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**373 passed + 6 skipped**（新增 5 项附件用例）；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：无漂移（迁移头 0036）；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖（`tests/test_remediation_attachments.py`）**

| 场景 | 断言 |
| --- | --- |
| 上传与回显 | 201、文件名/大小/SHA-256/上传人正确；列表与任务详情均返回该附件 |
| 下载 | 200，响应体与上传内容一致，`Content-Disposition` 含原文件名 |
| 删除 | 200、`deleted=true`；列表清空、再次下载 404 |
| 审计 | `remediation_attachment_uploaded` / `remediation_attachment_deleted` 均落库 |
| 格式限制 | `.exe` 上传 422，提示允许的格式 |
| 大小限制 | 路由层 `max_upload_mb=0` 时 413（`code=2003`） |
| 租户隔离 | 其他租户上传/列表/下载该任务均 404 |
| 只读角色 | `auditor` 可列表（200），上传/删除 403 |

测试使用临时存储目录，不写真实文件系统之外的路径，也不发起外部请求。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0035_law_update_approvals` 删除附件表（会丢失附件元信息）；
3. 如需保留材料，先备份 `<IDCA_STORAGE_ROOT>/<tenant_id>/remediation-*/` 目录；
4. 重启 API 后任务详情不再返回 `attachments`，其余整改功能不受影响。

## 7. 遗留与下一步

- 删除任务不清理磁盘附件目录，需运维按租户目录做留存清理；
- 无单文件类型与大小以外的内容校验（不扫描病毒、不做图片压缩），也不生成缩略图；
- 附件不可在线预览、无版本与备注、无按类型筛选；
- 未限制单任务附件数量与累计容量，多人并发上传不做配额控制；
- 下一步可做附件配额、任务关闭后禁止追加、附件与复验意见绑定，以及通知投递记录与失败重试。

## 8. 决策记录

- **复用 `LocalStorage` 而非新建存储抽象**：现有上传链路已稳定，附件只需独立目录避免同名覆盖，
  保持同一 `IDCA_STORAGE_ROOT` 便于备份与迁移；
- **扩展名白名单而非 MIME 白名单**：浏览器上报的 `content_type` 不可信，按扩展名校验更直接，
  仍保留 `content_type` 仅用于下载响应；
- **删除先删库再删文件、文件缺失不报错**：以数据库为事实来源，避免磁盘残留导致记录删不掉；
- **任务删除不级联删文件**：文件系统操作不可回滚，先保数据一致性，清理交给留存脚本。
