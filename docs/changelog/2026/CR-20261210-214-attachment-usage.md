# CR-20261210-214 · 整改附件配额使用率展示

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-214 |
| 项目版本 | v0.173.0 → v0.174.0 |
| 变更类型 | feat（整改附件：租户用量接口与设置页占用展示） |
| 日期 | 2026-12-10 |
| 责任人 | A（全栈） |
| 关联里程碑 | M1 内测 · 运维可见性 |
| 关联 CR | CR-120（附件租户配额）、CR-164（租户级附件上限设置）；STATE §7「附件无使用率展示」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

附件配额（默认 500 MB）与单任务数量上限只在上传失败时才被感知：管理员在设置页只能看到「生效上限是多少」，看不到「已经用掉多少」，配额快满时没有任何提示，只能靠上传被 422 拒绝才发现。本 CR 补一个只读用量接口，并在设置页的附件区块实时展示。

## 2. 变更内容

### 2.1 后端

- `remediation.attachment_usage(session, tenant_id)`：租户内 `remediation_attachments` 的件数与字节合计，叠加生效上限（`_attachment_limits`：租户覆盖优先、回落全局）；`quota_mb = 0`（不限制）时 `quota_bytes` 与 `usage_ratio` 为 `None`；`usage_ratio` 保留 4 位小数。
- `GET /api/v1/remediation/attachments/usage`（`workflow:read`）：返回 `{attachment_count, used_bytes, quota_mb, quota_bytes, limit, usage_ratio}`；新读模型 `AttachmentUsageRead`。

### 2.2 前端（设置页「附件存储上限」区块）

- 区块标题下新增一行：`当前已用 X MB · 附件 N 个 · 配额占用 Z%`（配额不限制时省略占比；字节格式化为 MB/KB/B）。
- 用量随设置页初始加载（失败静默不展示），保存 / 清空覆盖后重拉用量以反映新生效配额。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移（聚合查询现有表） |
| 后端接口 | 新增 `GET /remediation/attachments/usage` |
| 前端 | 设置页附件区块新增用量行 |
| 配置与运维 | 无新增 |
| 角色 | `workflow:read` |

## 4. 兼容性与迁移

- 纯增量：新接口与新展示行，不影响上传/下载/删除路径；用量为实时聚合，删除附件即时释放。

## 5. 验证方式与结果

### 5.1 后端测试（`tests/test_attachment_usage.py`，5 项）

- 上传两件后件数与字节按增量反映、生效值回落全局；租户覆盖 `quota_mb=1` 时 `quota_bytes` 与占比正确；`quota_mb=0` 时字节与占比为 `None`；租户隔离（A 上传与覆盖不影响 B 的用量）；`submitter` 无 `workflow:read` 返回 403。

```text
tests/test_attachment_usage.py + test_attachment_limits.py + test_remediation_attachments.py
→ 21 passed
```

### 5.2 前端构建与浏览器实测

- `npm run build` 通过。
- 预览环境设置页：附件区块显示「当前已用 … · 附件 N 个 · 配额占用 Z%」；修改配额保存后占比随新生效值刷新；console 无错误。

### 5.3 全量回归

```text
uv run pytest -q
→ 741 passed, 6 skipped（v0.173.0 基线 736 + 5 项新用例）
```

## 6. 回滚方案

- 撤回本 CR 提交：删除用量接口、服务函数与前端展示行；无迁移与数据变化。

## 7. 遗留与下一步

- 用量为读时聚合（`SUM(size_bytes)`），附件量很大时有读开销，未做缓存；
- 并发上传仍按「检查时已用」判定（两个并发上传可能一起越过配额，既有已知限制不变）；
- 设置页仅在打开时取一次用量，不随上传实时刷新（上传发生在整改页）。

## 8. 决策记录

1. **放在设置页而非整改页**：配额在这里配置，用量与配置同屏才有决策价值；整改页保持任务视角。
2. **接口放在 `/remediation/attachments/usage`**：数据属于整改附件域，权限 `workflow:read` 与附件读路径一致（settings 接口是管理员专用，用量对 reviewer 也有意义）。
3. **返回 `quota_mb=0` 时占比为 `None` 而非 0**：不限制时「占用 0%」是误导性信息，前端据 `quota_bytes` 是否为空决定是否展示占比。
4. **加载失败静默**：用量是辅助信息，不应让整个设置页因它报错（与其他设置项各自的错误处理一致）。