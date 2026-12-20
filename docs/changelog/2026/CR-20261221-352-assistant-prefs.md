# CR-20261221-352 · 账号级助手偏好：user_assistant_prefs 表与 /auth/me/preferences

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-352 |
| 项目版本 | v0.288.10 → v0.289.0 |
| 变更类型 | feat（后端 + 前端：账号级「助手偏好」存储与本人读写接口） |
| 日期 | 2026-12-21 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 提示词优化按钮（阶段 1 · CR-B） |
| 关联 CR | 设计文档 [提示词优化按钮设计规划-20261221.md](../../提示词优化按钮设计规划-20261221.md) §6.5 / §8 阶段 1 CR-B；用户要求：优化提示词时「必要时可以阅读用户为该账号设置的通用人设提示词、个性、常用行为风格」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

「优化提示词」按钮的元提示改写需要可选的账号级风格依据（通用人设提示词、个性、常用行为风格）。账号当前只有显示名 / 密码，没有人设与风格设置；本 CR 先落存储与本人读写接口，供后续优化接口按登录用户读取。

## 2. 变更内容

- **迁移 `0075_user_assistant_prefs`**：新建 `user_assistant_prefs`（`id` / `tenant_id` / `user_id` 唯一索引 / `persona_prompt` Text / `personality` String(200) / `behavior_style` String(200) / `updated_at`）；模型 `UserAssistantPrefs` 同步（`platform/models.py`）。
- **服务 `domains/auth/preferences.py`**：`get_preferences(session, user_id)`、`save_preferences(session, user, ...)`（首次保存即插入；三字段 strip 后入库，空串表示清空）。只按登录用户本人定位，不存在跨用户读写路径。
- **接口（`routers/auth.py`，均 `CurrentUser`）**：
  - `GET /api/v1/auth/me/preferences` → `{ persona_prompt, personality, behavior_style }`，未设置返回三个空串；
  - `PUT /api/v1/auth/me/preferences` → 同结构（整表覆盖）；`persona_prompt` ≤500、`personality` ≤200、`behavior_style` ≤200（超限 422）；写审计 `assistant_prefs.update`（只记三字段字数，不记正文）。
- **前端**：`/account` 新增「助手偏好」区块（通用人设提示词 textarea ≤500、个性 input ≤200、常用行为风格 input ≤200、保存/加载/失败三态 + 说明「只对当前账号生效，不会读取其他项目或其他人的对话」）；`lib/api.ts` 新增 `getMyPreferences` / `updateMyPreferences`，`lib/types.ts` 新增 `AssistantPrefs`。
- **测试 `tests/test_assistant_prefs.py` 5 项**：读写往返与清空（含 strip）、按用户隔离（同租户他人 / 异租户读不到）、长度校验（501/201/201 → 422，500/200/200 放行）、未登录 401、审计只记字数不含正文。

## 3. 影响范围

- 新增表 1 张（迁移 0075）；`/api/v1/auth` 新增 2 个端点；`/account` 页新增 1 个区块；无现有接口行为变化。

## 4. 验证方式与结果

- `uv run alembic upgrade head` + `uv run alembic check`：无漂移（0074 → 0075）；
- `uv run pytest tests/test_assistant_prefs.py -q`：5 passed；全量 pytest：818 passed + 6 skipped（813 基线 + 新增 5）；
- `npx tsc --noEmit`（apps/web）：通过；`uv run ruff check src tests`：通过。

## 5. 回滚方案

revert 本 CR（含迁移 0075 downgrade 删表）。偏好无存量依赖。

## 6. 遗留与下一步

- 下一 CR（CR-353）：`POST /api/v1/prompts/optimize` 读取本人偏好并注入元提示；
- 审计页暂无专门的「助手偏好」事件中文标签（沿用按事件名查看）。

## 7. 决策记录

- 独立表而非给 `users` 加列：不拉宽登录查询、便于后续扩字段；
- PUT 整表覆盖（缺省字段按空串处理）：接口语义简单，前端每次提交三个字段；
- 上限用 Pydantic `Field(max_length=…)`：超限由 FastAPI 统一 422；
- 审计只记字数：偏好属账号敏感文本，不落审计正文。