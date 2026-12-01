# CR-20261202-037 · 令牌改 httpOnly Cookie 并支持刷新

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-037 |
| 项目版本 | v0.18.0 → v0.19.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（前后端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261201-006（认证与 RBAC，本 CR 修正其令牌存储方式） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

前端把访问令牌放在 `localStorage`（`idca.token`），任何一次 XSS 都能直接读走并长期冒用；令牌有效期 8 小时，也没有续期手段，过期只能重新登录。这是 STATE 里「上线前必须改造」的阻塞项，也是 P2 工程遗留表第一行。

本次把浏览器侧凭证改为 httpOnly Cookie，新增刷新与登出接口；Authorization 头继续保留给评测脚本与命令行调用。

## 2. 变更内容

**2.1 令牌与配置（`platform/security.py`、`platform/config.py`）**

- access / refresh 令牌都带 `typ` 声明；`decode_access_token` 只接受 `typ="access"`，新增 `decode_refresh_token` 只接受 `typ="refresh"`，避免拿刷新令牌直接调业务接口。
- 兼容：历史令牌没有 `typ` 字段时按 `access` 处理。
- Cookie 名收敛到常量 `ACCESS_COOKIE=idca_access`、`REFRESH_COOKIE=idca_refresh`。
- 新增配置：`refresh_token_days=14`、`cookie_secure=False`（生产 HTTPS 必须置 True）、`cookie_samesite="lax"`。

**2.2 认证接口（`api/routers/auth.py`）**

| 方法 | 路径 | 行为 |
| --- | --- | --- |
| POST | `/api/v1/auth/login` | 校验账号后同时下发两个 httpOnly Cookie：`idca_access`（`Path=/`）、`idca_refresh`（`Path=/api/v1/auth`） |
| POST | `/api/v1/auth/refresh` | 读刷新 Cookie → 校验类型 → 重新签发 access 并轮换 refresh；无 Cookie 或类型不符返回 401 |
| POST | `/api/v1/auth/logout` | 删除两个 Cookie，返回 `{logged_out: true}` |
| GET | `/api/v1/auth/me` | 不变 |

响应体仍返回 `access_token`（给评测脚本、curl 与将来的 CLI 用）；浏览器前端不再读取该字段。

**2.3 认证依赖（`api/deps.py`）**

`get_current_user` 改为「Authorization 头优先，没有则读 `idca_access` Cookie」。两条通道共用同一套 `decode_access_token` 校验，租户上下文写入与原来一致。

**2.4 CORS（`api/main.py`）**

`allow_credentials` 由 `False` 改为 `True`；来源仍是显式白名单，未使用通配符。

**2.5 前端（`apps/web`）**

- `lib/api.ts`：删掉 `getToken()` 与 `localStorage` 中的令牌，所有请求改 `credentials: "include"`；新增 401 自动续期——先 `POST /auth/refresh`，成功则原请求重放一次，失败才清本地用户信息并跳登录页（登录页自身不跳，避免死循环）。
- `downloadReport` 同样走 Cookie，并带一次刷新重试。
- `BASE` 从固定 `127.0.0.1` 改为「跟随页面主机名 + :8000」，避免页面在 `localhost` 而接口在 `127.0.0.1` 时被 SameSite 判为跨站、Cookie 不发送；`NEXT_PUBLIC_API_BASE` 仍可覆盖。
- 登录页改为用 `GET /auth/me` 探活，不再读本地令牌；工作台与复核页去掉 `getToken()` 前置判断，交给 401 统一处理；顶栏「退出」改为调用 `POST /auth/logout` 后再回登录页。
- `localStorage` 仅保留展示用的用户信息（`idca.user`），不含凭证。

**2.6 测试（`tests/test_auth.py`）**

新增 5 项：登录下发的 Cookie 带 `HttpOnly` 与正确 `Path`；只带 Cookie 可访问 `/auth/me`；`/auth/refresh` 重新签发并可用；把 access 令牌塞进 `idca_refresh` 会被 401 拒绝；`/auth/logout` 后 `/auth/me` 返回 401。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/security.py`、`platform/config.py`、`api/deps.py`、`api/routers/auth.py`、`api/main.py`、`apps/web` |
| 接口 API | 是，向后兼容 | 新增 `/auth/refresh`、`/auth/logout`；`/auth/login` 增加 Set-Cookie；Bearer 仍可用 |
| 数据模型/迁移 | 否 | 无表结构变化 |
| 配置/环境变量 | 是 | 新增 `IDCA_REFRESH_TOKEN_DAYS`、`IDCA_COOKIE_SECURE`、`IDCA_COOKIE_SAMESITE` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 反代需允许 `Set-Cookie` 透传；HTTPS 下需把 `IDCA_COOKIE_SECURE` 置 True |
| 权限/安全 | 是 | XSS 不再能直接窃取令牌；新增令牌类型校验；CORS 允许携带凭证 |

## 4. 兼容性与迁移

- 旧前端（localStorage + Bearer）与旧脚本继续可用，因为 Authorization 头通道未删除，且响应体仍返回 `access_token`。
- 新前端首次加载会因没有 Cookie 而 401，跳登录页重新登录一次即可，无数据迁移。
- Cookie 路径 `/api/v1/auth` 限制刷新令牌只在认证接口发送，业务接口拿不到它。
- SameSite=Lax 下跨站 POST 不会携带 Cookie，天然挡住表单型 CSRF；若将来前后端分属不同站点，需要 `SameSite=None; Secure` 并补 CSRF token（未实现）。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check .` 通过 |
| 后端测试 | 82 passed（新增 5 项 Cookie / 刷新 / 登出用例） |
| 前端类型检查 | `tsc --noEmit` 通过 |
| 在线接口 | 待重启后确认 `/openapi.json` 出现 `/auth/refresh`、`/auth/logout` |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，认证依赖与前端恢复 Bearer + localStorage；
2. 无需回滚数据；已下发到浏览器的 Cookie 会自然过期，必要时在浏览器清除 `idca_access` / `idca_refresh`；
3. 回滚后 `IDCA_COOKIE_*`、`IDCA_REFRESH_TOKEN_DAYS` 配置项失效，可从环境变量中移除。

## 7. 关键决策

**D-1 保留 Bearer 通道，不做纯 Cookie 化**

评测脚本、curl 与将来的 CLI 需要非浏览器入口；两条通道共用同一套解码与校验，风险面没有扩大。代价是 `/auth/login` 仍会在响应体返回令牌，XSS 拿不到它（需要密码才能换），但「响应体不含令牌」这个更强的目标没做到，已列入遗留。

**D-2 刷新令牌放 `/api/v1/auth` 路径**

业务接口（`/documents`、`/reviews`）不发送刷新令牌，即使某个接口日志误打印 Cookie，也拿不到长期凭证。

**D-3 前端 401 自动续期只重放一次**

避免刷新失败时无限递归；登录页不执行跳转，避免未登录时反复刷新页面。

**D-4 接口地址跟随页面主机名**

Cookie 是 host 级、SameSite 看站点。页面在 `localhost:3000` 而接口写死 `127.0.0.1:8000` 时会被浏览器判为跨站，表现为「登录成功但下一个请求 401」。跟随 `window.location.hostname` 后两边同站。

## 8. 已知限制

- 刷新令牌无服务端吊销名单：登出只清 Cookie，已泄露的刷新令牌在 14 天内仍可用（无状态 JWT 的固有代价）。
- 没有刷新令牌轮换检测（重放旧 refresh 不会被识别），也没有「一账号多设备」管理。
- `/auth/login` 响应体仍返回 access 令牌，未做成「仅 Cookie」。
- 开发环境 `cookie_secure=False`，HTTPS 部署时若忘记置 `True`，Cookie 会明文传输。
- 跨站部署（前后端不同站点）尚未支持，需要 `SameSite=None` + CSRF token。
- 登录页文案「连续失败 5 次将锁定账号」仍是既有占位描述，实际未实现锁定。

## 9. 下一步

1. 语义通道真实模型评测（仍被 API Key 阻塞）。
2. 构造「非标准写法但实质合规」样本，恢复精确率区分能力。
3. 前端容器化并入 compose（把 API 地址、Cookie 配置固化成环境变量）。
4. 视需要补刷新令牌吊销（服务端记录 jti）与登录失败锁定。
