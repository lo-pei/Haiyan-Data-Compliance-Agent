# CR-20261202-057 · 报告抬头与默认模板按租户配置

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-057 |
| 项目版本 | v0.31.0 → v0.32.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（报告 / 前端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-053（三套报告模板与抬头配置）、CR-20261202-055（权限与审计） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-053 把报告模板做到三套，但抬头、标题、保密声明只能通过 `IDCA_REPORT_*` 全局环境变量配置：多租户部署时所有客户共用同一抬头，改一次要重启服务；导出接口也必须显式传 `template`，前端默认写死 `standard`。计划书 §17.4 决策 D4 的结论是「内置 3 套 + 占位符配置」，本次据此把占位符与默认模板下沉到租户，不做报告正文的可视化编辑。

## 2. 变更内容

**2.1 数据模型与迁移**

- [src/idca/platform/models.py](../../../src/idca/platform/models.py) 新增 `TenantSettings`（表 `tenant_settings`）：`tenant_id` 唯一，`report_org_name` / `report_title` / `report_confidential` / `default_template` / `updated_by` / `updated_at`。
- 空字符串表示「不覆盖」，回落到全局 `IDCA_REPORT_*`；因此新租户不配置也能正常导出。
- 新增 [alembic/versions/0014_tenant_settings.py](../../../alembic/versions/0014_tenant_settings.py)，`tenant_id` 建唯一索引。

**2.2 服务与接口**

- 新增 [src/idca/domains/settings/service.py](../../../src/idca/domains/settings/service.py)：`get_report`（未配置返回内存默认对象，不落库）、`update_report`、`branding`（租户覆盖 → 全局配置 → 内置默认三级回落）、`default_template`。
- 新增 [src/idca/api/routers/settings.py](../../../src/idca/api/routers/settings.py)：
  - `GET /api/v1/settings/report`（`settings:read`）返回**生效值**（已回落），页面据此展示真正会写进报告的内容；
  - `PUT /api/v1/settings/report`（`settings:write`）保存租户覆盖值，模板用 `Literal` 限定三套之一，非法值 422；写审计 `settings_updated`（机构名、标题、模板、是否覆盖保密声明）。
- [src/idca/platform/permissions.py](../../../src/idca/platform/permissions.py) 增加 `settings:read` / `settings:write`：管理员角色全量，合规专员与只读审计员只给 `settings:read`。
- [src/idca/domains/auth/service.py](../../../src/idca/domains/auth/service.py) 新增 `sync_role_presets()`，在 [api/main.py](../../../src/idca/api/main.py) 启动时把内置角色权限同步到已存在的租户（项目无角色编辑入口，否则老租户拿不到新权限码）。

**2.3 报告导出**

- [src/idca/api/routers/reviews.py](../../../src/idca/api/routers/reviews.py) 的 `download_report`：`template` 改为可选，未传时用租户默认模板；抬头与保密声明按租户生效值注入 `build_markdown` / `build_docx` 的 `branding` 参数（该参数 CR-053 已预留）。

**2.4 前端**

- 新增 [apps/web/src/app/settings/page.tsx](../../../apps/web/src/app/settings/page.tsx)：机构名称、报告标题、保密声明三个输入 + 默认模板下拉，支持「保存」与「恢复全局默认」，显示最近更新人与时间；空值即回落全局配置。
- [AppShell.tsx](../../../apps/web/src/components/AppShell.tsx) 增加「报告设置」导航（仅超级管理员与租户/平台管理员可见）；本地缓存缺失但 Cookie 仍有效时补一次 `/auth/me`，避免导航与用户名显示为空。
- [reviews/[id]/page.tsx](../../../apps/web/src/app/reviews/[id]/page.tsx) 进入详情时按租户默认模板预选导出模板（读取失败静默回落标准模板）。
- [audit/page.tsx](../../../apps/web/src/app/audit/page.tsx) 事件筛选与配色补 `settings_updated`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/settings`、`api/routers/settings.py`、设置页；改动 `platform/models.py`、`permissions.py`、`auth/service.py`、`api/main.py`、`api/deps.py`、`api/schemas.py`、`api/routers/reviews.py`、AppShell、审查详情、审计页、前端 types/api |
| 接口 API | 是（新增 + 语义微调） | 新增 `GET/PUT /settings/report`；`GET /reviews/{id}/report` 的 `template` 由「默认 standard」改为「默认取租户配置」，显式传参行为不变 |
| 数据模型/迁移 | 是 | 迁移 0014 新建 `tenant_settings` |
| 配置/环境变量 | 否 | 无需新增；原 `IDCA_REPORT_*` 降级为全局默认值 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移会带上 0014 |
| 权限/安全 | 是 | 新增两个权限码；写操作要求 `settings:write`，读取要求 `settings:read`；跨租户读写天然隔离（租户取自令牌） |

## 4. 兼容性与迁移

- 新表可空字段全部有服务端默认值，迁移无需回填；未配置租户的 `GET` 返回与旧行为一致的全局配置。
- 启动时同步预置角色权限：`tenant_admin` / `platform_admin` 自动获得两个新权限码；`reviewer` / `auditor` 仅获得 `settings:read`。自建角色不动。
- `download_report` 不传 `template` 时行为从「标准报告」变为「租户默认模板」；默认模板未配置时仍是标准报告，属兼容范围内。
- 审计新增 `settings_updated` 事件，历史查询不受影响。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **159 passed, 4 skipped**（基线 152 + 本次新增 7） |
| 迁移 | 迁移 0014 应用成功（含降级再升级），`alembic check` 无漂移 |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 浏览器验收 | 设置页加载全局默认值 → 改标题与默认模板 → 保存出现「已保存…」提示；导航出现「报告设置」；审查详情导出模板自动选中「管理层摘要」；1440/390 两档无横向溢出、无控制台错误；最近操作人显示邮箱 |

新增用例 [tests/test_report_settings.py](../../../tests/test_report_settings.py)：

1. 未配置租户读取到全局默认值；
2. 保存后再次读取为租户覆盖值；
3. 报告导出使用租户抬头，且未传 `template` 时套用租户默认模板（显式传参仍以参数为准）；
4. 清空后回落到全局默认；
5. 合规专员 / 审计员 / 跨租户写操作 403；
6. 非法模板 422；
7. 保存写审计 `settings_updated`（含操作人邮箱与模板）。

本机操作注意：开发库是 `var/demo.db`，迁移与验证均用 `$env:IDCA_DATABASE_URL='sqlite+aiosqlite:///./var/demo.db'` 指向；默认 `var/idca.db` 若由 `create_all` 建过空壳会导致 `upgrade head` 重放 0001 报错（既有环境问题，未在本次范围）。

## 6. 回滚方案

1. `alembic downgrade 0013_review_job_backoff` 删除 `tenant_settings` 表（租户自定义抬头随之丢失，需提前导出备份）；
2. `git revert <本 CR 提交>`：移除设置页、设置接口与角色同步，`download_report` 恢复 `template="standard"` 默认；
3. 回滚后报告抬头回到 `IDCA_REPORT_*` 全局配置，历史报告文件不受影响。

## 7. 关键决策

**D-1 不做正文模板可视化编辑，只做占位符与默认模板**

计划书 D4 的结论是「内置 3 套 + 占位符配置」。可编辑正文意味着要设计模板 DSL、渲染沙箱与兼容性校验，成本远高于收益；抬头/标题/保密声明覆盖了客户实际提出的定制诉求。

**D-2 空值回落，不区分「未配置」与「显式清空」**

存储空字符串即回落，语义单一：页面展示的是生效值，用户清空某项保存后看到全局值，符合直觉；代价是无法表达「显式留空」的需求（报告抬头留空本身没有业务意义）。

**D-3 启动时同步预置角色权限**

新权限码只加在代码里的预设表中，已存在的租户角色不会自动获得，管理员会直接 403。项目没有角色编辑入口，因此每次启动对齐预置最安全；只更新 `code` 命中预置的角色，自建角色不受影响。

**D-4 导出默认模板下沉到服务端**

前端原本写死 `standard`，多入口（页面、脚本、开放 API）会各写一份默认值。改成后端在 `template` 缺省时取租户配置，前端只做预选展示，口径唯一。

## 8. 已知限制

- 只有抬头、标题、保密声明三项可配，报告正文结构（章节、表格、措辞）仍固定；无版本历史、无草稿、无审批。
- 设置是租户级全局，不能按报告模板分别配置抬头（例如监管举证报告单独写保密声明）。
- 保存即生效，无「预览」与「对比上次」，误改要手工回填；`updated_at` 只记录最后一次。
- 权限同步只覆盖预置角色；若未来开放角色自定义，这套「启动覆盖」会与自定义冲突，需要改为增量补权限。
- 设置页对非管理员不展示入口，但直接访问 URL 时仍会请求接口并展示 403 文案。
- 报告导出不记录审计事件（CR-055 遗留），本次未改变；无法从审计追溯「谁导出了哪份报告」。

## 9. 下一步

1. 语义通道真实模型评测（STATE §8 第 1 项，唯一未过门槛项）。
2. 队列硬化：多副本身份/租约、`review_jobs` 清理策略、`recover_orphans` 接入自动重试（CR-056 遗留）。
3. 报告导出审计与按模板分别配置抬头；若客户要求正文可编辑，再单独立项设计模板 DSL。
