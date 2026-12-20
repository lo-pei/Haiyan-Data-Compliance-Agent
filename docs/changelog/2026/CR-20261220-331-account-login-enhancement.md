# CR-20261220-331 · 登录与账号设置完善（改密码 / 资料 / 管理员用户管理）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261220-331 |
| 项目版本 | v0.283.0 → v0.284.0 |
| 变更类型 | feat（账号体系：个人账号设置 + 管理员用户管理） |
| 日期 | 2026-12-20 |
| 责任人 | A（全栈） |
| 关联里程碑 | M1 内测 · 账号与权限 |
| 关联 CR | 用户试用反馈「完善用户登录功能，包括但不限于账号设置等」；复用 `admin:user` 权限码（原仅预置未使用） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

现有登录只有 login / refresh / logout / me 四个接口：登录后无法改密码、改显示名；也没有管理员维护用户的入口（新账号只能靠脚本 `create_user`）。本 CR 补齐账号闭环：个人账号设置页（显示名、修改密码）、管理员用户管理（列表/新建/改角色/启停/重置密码与解锁），并在登录页与头部做体验增强。

## 2. 变更内容

**2.1 后端（`domains/auth/service.py`、`api/routers/auth.py`、`api/routers/users.py`、`api/schemas.py`、`api/deps.py`、`api/main.py`）**

- 密码策略：新密码 ≥8 位且 ≤128 位、不得与当前密码相同（`PASSWORD_MIN_LENGTH`）。
- `POST /auth/change-password`（已登录）：校验当前密码 → 更新哈希 → 清零失败计数与锁定 → 审计 `password_changed`。
- `PATCH /auth/me`（已登录）：改显示名（strip 非空、≤100 字）→ 审计 `profile_updated`。
- 管理员用户管理（新路由 `/api/v1/users`，权限码 `admin:user`，此前已预置但未使用）：
  - `GET /users` 分页列表（`keyword` 匹配邮箱/显示名），返回角色码/角色名、启用状态、是否锁定、创建时间；
  - `GET /users/roles` 内置角色选项；
  - `POST /users` 新建（邮箱唯一 + 格式、密码策略、至少一个角色）；
  - `PATCH /users/{id}` 修改显示名/角色/启停（不能停用自己、不能改自己角色；跨租户 404）；
  - `POST /users/{id}/reset-password` 重置密码并解除登录锁定。
  - 审计事件：`user_created` / `user_updated` / `user_password_reset`（只记目标用户与角色，不记密码）。
- `deps.py` 新增 `UserManageUser`；`schemas.py` 新增 `ChangePasswordRequest` / `ProfileUpdateRequest` / `RoleRead` / `AdminUserRead` / `AdminUserCreate` / `AdminUserUpdate` / `PasswordResetRequest` / `AdminUserPage`。

**2.2 前端**

- 登录页：密码框「显示/隐藏」切换；记住上次登录邮箱（localStorage `idca.lastEmail`）。
- `AppShell`：头部改为**用户菜单**（显示名 ▾ → 账号设置 / 用户管理（管理员）/ 退出登录）；导航新增「用户管理」（管理员可见）；监听 `idca:user-updated` 事件即时刷新显示名。
- 新增 `/account` 账号设置页：邮箱与角色（只读展示）、显示名编辑、修改密码（当前/新/确认，前端校验）。
- 新增 `/users` 用户管理页：搜索 + 分页列表、新建用户（角色多选标签）、行内编辑（显示名/角色/启用）、行内重置密码；无权限角色显示空态说明。
- `lib/api.ts` / `lib/types.ts`：`changePassword` / `updateProfile` / `listUsers` / `listUserRoles` / `createUser` / `updateUser` / `resetUserPassword` 与对应类型。

**2.3 测试（`tests/test_account_users.py`，新增 4 项）**

- 改密码全流程（错误当前密码/弱密码/同密码 422 → 修改成功 → 旧密码失效、新密码可登录 → 恢复原密码）；
- 显示名更新（空白 422、strip、me 回读、审计）；
- 管理员用户管理（403 权限、租户隔离、创建/重复邮箱/弱密码/未知角色、编辑角色与启停、停用后不可登录、重置密码、不能停用自己/改自己角色、审计）；
- 重置密码解除锁定（5 次失败锁定 → 重置后新密码可登录）。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 认证服务、路由、schema、前端登录/头部/两新页面 |
| 接口 API | 是（只增） | `/auth/me` 增 PATCH；新增 `/auth/change-password` 与 `/users*` 五个端点 |
| 数据模型/迁移 | 否 | 复用 `users` / `roles` / `user_roles`，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随版本部署 |
| 权限/安全 | 是 | 用户管理走既有 `admin:user`（tenant_admin / platform_admin）；不能停用自己/改自己角色；密码策略 ≥8 位；改密/重置清锁定 |
| 审计 | 是 | 新增 `password_changed`、`profile_updated`、`user_created`、`user_updated`、`user_password_reset` |

## 4. 兼容性与迁移

- 只增接口与字段，旧客户端无感知；无迁移。
- 回滚：revert 本 CR（前端两页与新接口一并移除）。

## 5. 验证方式与结果

- 聚焦：`uv run pytest tests/test_account_users.py -q` → 4 passed；`tests/test_auth.py tests/test_login_unlock.py tests/test_account_users.py` → 23 passed；
- `npx tsc --noEmit`、`uv run ruff check src tests`：通过；
- 实机验证（dev 服务器重启 API 后）：`/users` 列表展示 2 个用户与角色/状态/操作；`/account` 展示邮箱、角色、资料与改密表单；经页面修改显示名保存成功、头部即时刷新，再恢复原显示名；
- 全量：`uv run pytest -q` → **813 passed, 6 skipped**（v0.283.0 基线 809 + 本 CR 新增 4 项）。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署前后端；无数据迁移。

## 7. 遗留与下一步

- 未做自助注册与邮件找回密码（依赖 SMTP/邮件验证码，属外部依赖；管理员重置可作为替代路径）；
- 用户无删除接口（用停用替代，保留审计与历史记录）；
- 「修改密码」不吊销其它设备的刷新令牌（无 token family / 多设备会话管理，属既有遗留）；
- 前端无「忘记密码」入口文案（可后续在登录页加提示「请联系管理员重置」，本 CR 未加）。

## 8. 决策记录

1. **复用 `admin:user` 权限码**：权限表里已预置但无端点使用，正好给用户管理；tenant_admin 与 platform_admin 默认拥有。
2. **用户不提供删除，只提供停用**：登录与审计历史都引用用户，删除会破坏可追溯性；停用即时生效（`is_active=false` 后登录与现有 token 的下一次请求会被拒）。
3. **不能停用自己 / 不能改自己角色**：防止管理员把自己锁在系统外；由服务层统一拦截（422）。
4. **重置密码同时解锁**：管理员重置的常见场景就是账号被锁或忘记密码，顺带清零失败计数与 `locked_until` 更符合意图。
5. **显示名更新通过浏览器事件通知头部**：避免全局状态库；`updateProfile` 更新 localStorage 后派发 `idca:user-updated`，`AppShell` 监听刷新。