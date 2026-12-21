# CR-20261221-356 · 账号资料扩展（头像 / 邮箱 / 手机号 / 微信）与每日优化额度

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-356 |
| 项目版本 | v0.290.2 → v0.291.0 |
| 变更类型 | feat（后端：账号资料字段扩展、头像接口、每日优化额度与配额接口；前端仅类型 / API 封装） |
| 日期 | 2026-12-21 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | 用户反馈：账号设置弹窗需可上传头像并裁剪、绑定邮箱 / 微信 / 手机号、设置账号名称；左下角显示剩余额度（圈） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

账号设置要「丰富相关功能」（头像、绑定邮箱 / 微信 / 手机号、账号名称），左下角要显示「剩余额度」环——前者需要资料字段与头像上传接口，后者需要真实的用量数据源：给「优化提示词」加每用户每日额度（跨副本计数的用量表），额度接口供额度环显示。

## 2. 变更内容

- **迁移 `0076_account_profile_quota`**：`users` 加 `avatar`（Text，data URL）、`phone`（String 30）、`wechat`（String 60），默认空串；新表 `prompt_optimize_usage`（`id/tenant_id/user_id/day/count`，`(user_id, day)` 唯一）与索引；模型 `User` 与 `PromptOptimizeUsage` 同步。
- **资料更新**（`domains/auth/service.py` `update_profile` + `PATCH /api/v1/auth/me`）：`ProfileUpdateRequest` 改为可选字段 `display_name / email / phone / wechat`，仅更新显式传入的字段；邮箱小写 + 格式校验（`邮箱格式不正确`）+ 唯一性校验（`该邮箱已被其他账号使用`）；显示名为空仍 422（与 CR-331 一致）；审计 `profile_updated` 只记 `display_name / email_changed / phone_chars / wechat_chars`。
- **头像**：`PUT /api/v1/auth/me/avatar`（`{avatar: data:image/(png|jpeg|webp);base64,…}`；前缀校验、base64 严格解码、解码后 ≤200KB，否则 422）；`DELETE /api/v1/auth/me/avatar` 清空；`UserRead` 增加 `avatar / phone / wechat` 三字段（登录、/me、资料更新等响应统一带回）；审计 `profile_updated` 只记 `avatar_chars` / `avatar_cleared`，不记正文。
- **每日优化额度**：`domains/prompts/quota.py`（先 UPDATE 后 INSERT 的计数，`(user_id, day)` 唯一；UTC 日界；`quota<=0` 不限制）；配置 `IDCA_PROMPT_OPTIMIZE_DAILY_QUOTA`（默认 50，0 关闭）；`POST /api/v1/prompts/optimize` 在每分钟限流后检查并消耗额度，超限 429 `今日优化额度已用尽（每日上限 N 次），请明日再试` + `Retry-After`（到 UTC 日界）；按用户隔离。
- **额度接口** `GET /api/v1/auth/me/quota` → `{optimize_daily_quota, optimize_used_today, optimize_remaining}`（剩余 -1 表示不限额）。
- **前端 API 封装**（供 CR-357 弹窗 / 额度环使用）：`lib/api.ts` — `updateProfile(payload)` 改为对象入参（显示名 / 邮箱 / 手机号 / 微信），新增 `updateAvatar` / `clearAvatar` / `getMyQuota`，`storeUser` 统一写缓存并派发 `idca:user-updated`；`lib/types.ts` — `User` 增加 `avatar/phone/wechat`、新增 `AccountQuota`；`/account` 页 `updateProfile({ display_name })` 适配。
- **测试**：新增 `tests/test_account_profile_quota.py` 3 项（资料字段更新 + 邮箱校验 + 部分更新 + 审计不含正文；头像上传 / 清除 / 格式与大小校验 / 审计；未登录 401）；`tests/test_prompt_optimize.py` +2 项（每日额度超限 429 + 按用户隔离；`GET /auth/me/quota` 默认 50 与优化后 -1）；用例 fixture 同时清空 `prompt_optimize_usage`。

## 3. 影响范围

- 迁移 0076（users 三列 + 新表）；`/api/v1/auth` 新增 3 个端点、`PATCH /auth/me` 可选字段扩展（旧调用只传 `display_name` 行为不变）；`UserRead` 增加 3 个字段；`POST /prompts/optimize` 增加每日额度检查（默认 50 次/日）。
- 前端：`updateProfile` 签名变更（唯一调用方 `/account` 已适配），其余为新增函数。

## 4. 验证方式与结果

- `uv run alembic upgrade head` + `alembic check`：无漂移（0075 → 0076，`alembic current` = `0076_account_profile_quota (head)`）；
- `uv run pytest tests/test_account_profile_quota.py tests/test_assistant_prefs.py tests/test_prompt_optimize.py tests/test_account_users.py -q`：**30 passed**；
- `uv run ruff check src tests`：All checks passed；`npx tsc --noEmit`：通过；
- 全量回归（839 passed + 6 skipped）在 CR-357 提交前复跑确认。

## 5. 回滚方案

revert 本 CR（含迁移 0076 downgrade：删表、删三列）；旧客户端不感知新字段。

## 6. 遗留与下一步

- 邮箱 / 手机号 / 微信为自述绑定，无验证码或 OAuth 验证（外部服务未接入）；
- 额度目前只统计「优化提示词」调用；对话本体接入 LLM 后可将用量并入同一额度或独立额度；
- CR-357：左下角账号区（头像 + 名称 + 额度环）、账号菜单弹窗化与账号设置弹窗（头像上传裁剪、绑定、账号名称）。

## 7. 决策记录

- 头像入库存 data URL（≤200KB）而非文件存储：体量小、随 `UserRead` 直接返回、无需额外存储路径与清理逻辑；
- 「绑定邮箱」允许本人修改登录邮箱（格式 + 唯一性校验），不引入验证邮件（无邮件验证服务范围）；
- 每日额度落库 `prompt_optimize_usage`（而非进程内计数）：跨副本一致、重启不丢，口径与 `api_key_usage` 每日配额一致（UTC 日界）；
- 额度检查放在每分钟限流之后、调用模型之前：放行即消耗，失败也计数（防连敲）。