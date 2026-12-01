# CR-20261202-038 · 登录失败锁定与刷新令牌吊销

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-038 |
| 项目版本 | v0.19.0 → v0.20.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-037（Cookie 化，本 CR 补齐其遗留的吊销与锁定） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-037 把令牌搬到 httpOnly Cookie 后，遗留两件事：登出只清 Cookie，已泄露的刷新令牌在 14 天内仍可换新；登录页文案「连续失败 5 次将锁定账号」是假的，服务端没有任何失败计数。这两项是 STATE §4「未开始」里的会话管理最后一环，也是 P2 工程遗留表最后一条。

## 2. 变更内容

**2.1 数据模型（`platform/models.py` + 迁移 `0010_login_lockout`）**

- `users` 增加 `failed_attempts`（默认 0）与 `locked_until`（可空）。
- 新表 `revoked_tokens`：`jti` 主键、`tenant_id`、`user_id`、`expires_at`（与被吊销令牌 `exp` 一致）、`revoked_at`；`tenant_id` / `user_id` 建索引。

**2.2 令牌（`platform/security.py`）**

- access 与 refresh 令牌都写入 `jti=uuid4`。access 的 `jti` 目前只用于留痕，吊销名单只作用于 refresh。

**2.3 认证服务（`domains/auth/service.py`）**

| 场景 | 行为 |
| --- | --- |
| 账号不存在 | 401「邮箱或密码错误」 |
| 锁定期内 | 401「账号已锁定，请 N 分钟后重试」，**密码正确也不放行** |
| 密码错误 | `failed_attempts += 1`；达到阈值写入 `locked_until = now + 15 分钟`，计数清零 |
| 密码正确 | 清零 `failed_attempts` 与 `locked_until` |
| 非激活账号 | 401，不累加计数 |

- 新增 `is_refresh_revoked(jti)` 与 `revoke_refresh(payload)`；后者顺带删除已过期、不可能再被重放的名单记录，避免表无限增长。
- SQLite 不保存时区，读回的 `locked_until` 为 naive，统一按 UTC 补齐后再比较。

**2.4 接口（`api/routers/auth.py`）**

- `POST /auth/refresh`：先查 `jti` 是否已吊销，命中即 401；通过则**轮换**——把旧 refresh 的 `jti` 写入名单，再签发新 access + refresh。
- `POST /auth/logout`：读取刷新 Cookie，能解码就吊销其 `jti`，再清两个 Cookie；令牌已过期或损坏时只清 Cookie，不报错。
- `POST /auth/login` 行为由服务层承载，接口签名不变。

**2.5 配置（`platform/config.py`）**

新增 `login_max_attempts=5`、`login_lock_minutes=15`，对应环境变量 `IDCA_LOGIN_MAX_ATTEMPTS`、`IDCA_LOGIN_LOCK_MINUTES`。

**2.6 前端（`apps/web/src/app/login/page.tsx`）**

无代码改动：登录页文案「连续失败 5 次将锁定账号」现在与实现一致；锁定提示由后端 `message` 经既有错误条展示。

**2.7 测试（`tests/test_auth.py`）**

新增 4 项：

1. 连续 5 次密码错误后账号锁定，锁定期内用正确密码仍 401 且提示含「锁定」；
2. 失败 3 次后成功登录会清零计数，再失败 4 次仍可正常登录；
3. 登出后把旧刷新令牌塞回 Cookie，`/auth/refresh` 返回 401；
4. 刷新会轮换令牌，旧 refresh 重放返回 401。

锁定用例使用「每次新注册的独立邮箱」（`_new_account`），避免污染 `conftest` 的 4 个预置账号，否则后续用例会连带失败。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`platform/security.py`、`platform/config.py`、`domains/auth/service.py`、`api/routers/auth.py` |
| 接口 API | 是，向后兼容 | 登录/刷新/登出路径与响应结构不变；刷新新增「旧令牌立即失效」语义 |
| 数据模型/迁移 | 是 | 迁移 `0010_login_lockout`：`users` 加 2 列、新增 `revoked_tokens` |
| 配置/环境变量 | 是 | 新增 `IDCA_LOGIN_MAX_ATTEMPTS`、`IDCA_LOGIN_LOCK_MINUTES` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 是 | 上线前需 `alembic upgrade head`；`revoked_tokens` 长期写入，PG 环境可加定期清理任务 |
| 权限/安全 | 是 | 暴力破解有锁定兜底；登出与轮换后旧刷新令牌立即不可用 |

## 4. 兼容性与迁移

- 升级前的旧 refresh 令牌没有 `jti`，`revoke_refresh` 直接跳过、`is_refresh_revoked` 返回 False，仍可正常刷新，最长 14 天后自然淘汰。
- 已登录用户无需重新登录；迁移只加列与建表，`users` 的 `failed_attempts` 有 `server_default=0`。
- 刷新改为轮换后，**多标签页并发刷新**会让先到的那次令牌作废，后到的可能 401 一次；前端 401 重试一次后回登录页，属已知代价，见 §8。
- 锁定阈值与时长可配；`login_max_attempts<=0` 时应视为关闭锁定（当前未做显式校验，默认值即 5）。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic` 通过 |
| 后端测试 | 86 passed（新增 4 项锁定 / 清零 / 登出吊销 / 轮换重放） |
| 迁移 | demo 库 `alembic upgrade head` 到 `0010_login_lockout`；`alembic check` 无漂移 |
| 在线接口 | 重启后端后 `/healthz` 应返回 0.20.0；登录 5 次错误后第 6 次提示锁定 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0009_review_error`：删除 `revoked_tokens`、去掉 `users` 两列，已锁定账号解锁、失败计数丢失；
3. 回滚后前端登录页脚注「连续失败 5 次将锁定账号」会重新变成不实描述，需同步改回或删除。

## 7. 关键决策

**D-1 锁定计数按账号存库，不按 IP**

内存计数在重启后失效、多进程不共享；存库可持久，且与「账号被针对性爆破」的主要威胁对齐。代价是攻击者可以故意锁定他人账号（DoS），因此把阈值设成 5 次、锁定时长 15 分钟，并允许配置。

**D-2 命中阈值时计数清零**

锁定期结束后重新从 0 累计。若保留计数，解锁后的第一次错误会立刻再次锁定，对正常用户不友好。

**D-3 刷新令牌做轮换而非仅黑名单**

只加黑名单不改轮换，同一 refresh 可无限换发；轮换后每次刷新都产生新 jti，旧的自然进名单，重放检测顺带完成。仍不做「重放即吊销整条令牌链」的强检测（需要 token family 表），列入遗留。

**D-4 登出吊销失败不阻断登出**

刷新令牌损坏或过期时，`decode_refresh_token` 会抛 401；若直接冒泡，用户会卡在「登出报错」。因此捕获后只清 Cookie，登出语义始终成功。

**D-5 吊销名单懒清理**

每次写入前删掉 `expires_at < now` 的记录，不引入定时任务。刷新频率是每 8 小时一次，表规模可控。

## 8. 已知限制

- 没有 token family：轮换后若旧 refresh 被重放，只拒绝这一次，不会把该用户整条令牌链吊销。
- 无多设备会话管理，无法「查看并踢掉某个设备」。
- 锁定是账号级：可被用来故意锁死他人账号，无验证码 / 无 IP 维度 / 无解锁入口（只能等 15 分钟或由管理员改库）。
- `revoked_tokens` 只有懒清理，长期运行需要运维侧定期巡检。
- 多标签页并发刷新可能互相顶掉，见 §4。
- 审计日志未实现，锁定与吊销未落审计流水。

## 9. 下一步

1. 语义通道真实模型评测（仍被 API Key 阻塞）。
2. 构造「非标准写法但实质合规」样本，恢复精确率区分能力（高风险召回 0.947 未过 0.95）。
3. 前端容器化并入 compose，形成一键启动。
4. 审查任务队列化与 `running` 超时回收。
