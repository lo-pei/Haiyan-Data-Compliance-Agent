# CR-20261227-002 · 修复代码审核 9 条 high（桌面边界、RLS、脚本注入、焦点与动画）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261227-002 |
| 项目版本 | v0.368.2 → v0.368.3 |
| 变更类型 | fix |
| 日期 | 2026-12-27 |
| 责任人 | A（代码质量） |
| 关联里程碑 | 阶段三「工程与交付」 |
| 关联 CR | CR-20261227-001（全库审核报告，本 CR 修复其中 9 条 high） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

[全库代码审核报告-20261227](../../代码审核报告-20261227.md) 给出 113 条评论，其中 high 9 条已逐条读码确认。本轮按用户指令只修这 9 条：

1. `desktop/main.cjs` 缺 `will-navigate`，外站页面可带着 preload 桥运行；
2. 所有 IPC 只做窗口反查，不校验 sender 来源；
3. `idca:open-path` 接受任意绝对路径，仅按扩展名白名单放行；
4. `FORCE RLS` 不约束超级用户，而默认 compose 用 `POSTGRES_USER` 连接，默认部署 RLS 实际关闭；
5. `scan-authed.mjs` 把 `target` 插值进 `shell:true` 命令，存在命令注入；
6. `splash-wave.html` 视口为 0 时 `createImageData(0, rows)` 抛 `IndexSizeError`；
7. `globals.css` 全局移除按钮/链接焦点轮廓，键盘用户失去焦点指示；
8. `docs/design/splash/V5-像素浪花动画页.html` 的 rAF 永久循环，播完仍逐帧重算全网格；
9. `test-knowledge-lib.mjs` 的隐私测试在模块加载后才替换 `fetch`，且只覆盖 `fetch`。

## 2. 变更内容

### 2.1 桌面壳信任边界（high 1–3）

`desktop/main.cjs`：

- 新增 `APP_ORIGIN`：由 `IDCA_DESKTOP_URL` 解析，作为唯一可信来源。
- `will-navigate` / `will-redirect` 只放行同源导航；外部 http(s) 交给 `shell.openExternal`，其余（`file:`、`javascript:` 等）直接取消。
- 新增 `isTrustedSender(event)`：校验 `event.senderFrame.url` 与应用同源；`windowFromEvent` 在来源不可信时返回 `null`，所有窗口 IPC 自动退化为空操作；`idca:app-quit`、`idca:save-desktop-file`、`idca:open-path` 显式拒绝不可信来源。
- `idca:open-path` 增加目录约束：只允许系统桌面、后端默认 `projects/`、`recent/`（`process.cwd()` 与 `desktop/` 上级目录各兜底一次）、用户通过 `idca:choose-folder` 选择的本地项目文件夹，以及后端 `.idca-local-projects.json` 中已登记的本地项目目录；可用 `IDCA_DESKTOP_OUTPUT_ROOTS`（`path.delimiter` 分隔）覆盖。路径先 `path.resolve` + `fs.realpath`，再按前缀校验（`path.relative` 不以 `..` 开头），扩展名白名单保持不变。用户选择的文件夹写入 `userData/output-roots.json`，重启后仍可打开历史产出。
- 同段顺手修掉审核 medium 的 `did-fail-load` 重试问题：只重试主框架、忽略 `-3`（用户取消）、单飞（同一时刻只挂一个定时器）、上限 10 次、`did-finish-load` 重置、窗口关闭清理定时器。

### 2.2 运维脚本命令注入（high 5）

`apps/web/scripts/scan-authed.mjs`：

- 删除 `shell:true` 的字符串拼接；参数改为 argv 数组。
- `CDP_PORT` 必须是 1–65535 的整数；`BASE_URL` / `API_URL` 用 `new URL` 规范化（仅 http/https、去掉查询串与末尾斜杠）；`REVIEW_ID` 只接受 `[A-Za-z0-9_-]{1,64}`。
- 每个 CLI 参数再经 `SAFE_CLI_ARG` 白名单校验，含空格/引号/`&|<>^%` 等元字符时直接返回失败项，不执行命令。
- Windows 上 `npx` 是 `.cmd`，Node 24 在 `shell:false` 下直接 spawn 会 `EINVAL`（本机实测），因此仅在 Windows 经 `cmd.exe /d /s /c` 转发，且参数已被白名单限死；POSIX 直接 `spawnSync("npx", args)`。

### 2.3 前端可访问性与动画（high 6–8）

- `apps/web/public/splash-wave.html`：`W/H` 取 `Math.max(1, …)`，`cols/rows` 同样下限 1，最小化/隐藏导致视口为 0 时不再抛 `IndexSizeError`。
- `apps/web/src/app/globals.css`：删除 CR-351 的 `button/summary/a/[role=button]/[role=option]:focus-visible { outline: none }` 整组覆盖，删除 CR-451 的 `input/textarea:focus(-visible) { outline: none !important }`；保留全局 `:focus-visible` 焦点环。局部的法规检索框与账号设置表单仍按自身作用域覆盖（有 `focus-within` 阴影 / 边框反馈）。
- `docs/design/splash/V5-像素浪花动画页.html`：`p === 1` 后不再调度 rAF；`prefers-reduced-motion: reduce` 时通过 `start` 偏移直接渲染终帧；resize 后若动画已结束补一帧终帧（否则画布被清空不重绘）。

### 2.4 隐私测试哨兵（high 9）

`apps/web/scripts/test-knowledge-lib.mjs`：

- 在 `require` 编译产物**之前**安装网络哨兵，覆盖 `fetch`、`XMLHttpRequest`、`WebSocket`、`navigator.sendBeacon`；命中即抛错并记录。
- 哨兵全程保留（不只限于该用例），隐私用例同时断言「模块加载期零命中」与「调用本地 API 全程零命中」。

### 2.5 默认部署的 RLS 失效（high 4）

`FORCE ROW LEVEL SECURITY` 不约束超级用户与 `BYPASSRLS`，而官方 postgres 镜像把 `POSTGRES_USER` 建成超级用户。本轮采用审核建议中的「启动时校验角色 + 明确声明边界」：

- `src/idca/platform/db.py` 新增 `warn_if_rls_bypassed()`：PostgreSQL 下查询 `pg_roles.rolsuper OR rolbypassrls`，命中则启动日志告警；`src/idca/api/main.py` 的 lifespan 在 `require_schema()` 之后调用。告警不阻断启动（避免既有部署升级即不可用），但每次启动都会把配置问题暴露出来。
- `deploy/compose/docker-compose.yml` 与 `deploy/compose/.env.example`：明确写出「默认连接是超级用户，RLS 不是默认部署的租户边界，应用层租户过滤仍然生效」，并注明启用 RLS 的前置条件。
- **本轮未切换为非超级用户运行**：应用目前只在请求依赖与助手运行时用事务级 `set_tenant_context()` 设置 `app.tenant_id`；审查 worker 与多处 `commit()` 之后都不会重设上下文。直接切到非超级用户会让 `documents/segments` 读出 0 行、审查任务直接失败。把租户上下文改为事务级自动注入是切换角色的前置条件，列入下一步。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `desktop/main.cjs`、`apps/web/scripts/scan-authed.mjs`、`apps/web/scripts/test-knowledge-lib.mjs`、`apps/web/src/app/globals.css`、`apps/web/public/splash-wave.html`、`src/idca/platform/db.py`、`src/idca/api/main.py`、设计稿 V5 |
| 接口 API | 否 | 未改 HTTP 接口；桌面 IPC 语义收紧（来源校验、路径约束） |
| 数据模型/迁移 | 否 | 未新增迁移；未改任何表结构或策略 |
| 配置/环境变量 | 是 | 新增 `IDCA_DESKTOP_OUTPUT_ROOTS`；compose 与 `.env.example` 增加 RLS 边界说明（未新增变量） |
| 规则 DSL | 否 | 未改规则 |
| Prompt | 否 | 未改提示词 |
| 部署清单 | 是 | compose 只改注释，编排未变；API 镜像 CMD 恢复为单库连接（仅加注释） |
| 权限/安全 | 是 | 桌面壳导航/IPC/文件打开三重边界；启动校验数据库角色并明确 RLS 边界；运维脚本去 shell 注入 |
| 审计 | 否 | 无新增审计事件 |

## 4. 兼容性与迁移

- **数据库连接与 RLS**：默认部署的连接方式未变（仍是 `POSTGRES_USER`），行为与升级前一致；差别是启动日志会明确告警 RLS 对该连接不生效，compose / `.env.example` 也写明了边界与启用前置条件。自建部署若已使用非超级用户，告警不会出现。
- **桌面端打开文件**：`open-path` 不再接受任意绝对路径。默认覆盖系统桌面与 `projects/`、`recent/`；自定义 `projects_root` 时需设 `IDCA_DESKTOP_OUTPUT_ROOTS`，或让用户在应用内重新选择该文件夹（选择后持久化）。
- **键盘焦点环**：全局恢复 `:focus-visible` 轮廓。文本输入框的 `:focus-visible` 对鼠标点击同样命中，因此点击输入框也会显示焦点环，这是可访问性优先的有意变更（WCAG 2.4.7）。
- **无接口/DDL 变更**，已存数据与结论不受影响。

## 5. 验证方式与结果

| 验证项 | 命令 | 结果 |
| --- | --- | --- |
| 桌面壳语法 | `node --check desktop/main.cjs`、`node --check desktop/preload.cjs` | 通过 |
| 扫描脚本语法 | `node --check apps/web/scripts/scan-authed.mjs` | 通过 |
| 本地知识库测试（含新哨兵） | `node apps/web/scripts/test-knowledge-lib.mjs` | 30/30 组通过 |
| Python 静态检查 | `.venv\Scripts\python.exe -m ruff check src/idca/platform/db.py src/idca/api/main.py` | All checks passed |
| 应用可导入 | `.venv\Scripts\python.exe -c "import idca.api.main"` | 通过 |
| 健康检查与认证用例（走 lifespan，SQLite 下告警函数为空操作） | `.venv\Scripts\python.exe -m pytest tests/test_health.py tests/test_auth.py -q` | 19 passed |
| compose 静态校验 | `.venv\Scripts\python.exe scripts/check_compose.py` | 校验通过（编排未变，仅注释） |
| 变更日志校验 | `.venv\Scripts\python.exe scripts/check_changelog.py --mode all` | 通过 |

**未验证（本机条件限制）**：

- 本机无 Docker / PostgreSQL：RLS 角色校验告警只在 SQLite 下验证了「空操作」分支，PostgreSQL 分支（`pg_roles` 查询与日志）未实跑；「非超级用户运行」的前置改造未做，因此没有任何 RLS 生效的端到端证据。
- Electron 未启动：`will-navigate`/IPC 拒绝/`open-path` 目录约束只做静态检查。
- 浏览器未截图：焦点环与 splash 零视口修复未做像素复核。
- `scan-authed.mjs` 只做了语法检查与 Windows `cmd.exe` 转发验证（`npx --version` 返回 11.12.1），未对真实浏览器执行扫描。

## 6. 回滚方案

1. 代码：`git checkout -- desktop/main.cjs apps/web/scripts/scan-authed.mjs apps/web/scripts/test-knowledge-lib.mjs apps/web/src/app/globals.css apps/web/public/splash-wave.html src/idca/platform/db.py src/idca/api/main.py "docs/design/splash/V5-像素浪花动画页.html"`。
2. 部署：`git checkout -- deploy/api.Dockerfile deploy/compose/docker-compose.yml deploy/compose/.env.example`（三者只有注释变化，回退不影响运行中的容器）。
3. 版本与记录：三处版本号回退到 `0.368.2`，删除本 CR，回退 `docs/changelog/README.md` 索引行与 `STATE.md` 对应段落。
4. 桌面端若已生成 `userData/output-roots.json`，删除不影响运行（只影响历史选择目录的免重选）。

## 7. 遗留与下一步

本轮只修 9 条 high；审核报告余下 **medium 68 / low 36** 未动。建议按报告 §5 分批：

1. **RLS 真正启用（high 4 的完整解）**：先把租户上下文做成事务级自动注入（引擎 `begin` 事件 + contextvar，或 session 级设置并在连接归还池前 `RESET`），覆盖审查 worker 与所有 `commit()` 之后的分支；再用非超级用户 / 无 `BYPASSRLS` 角色连接并做 PG 全链路实测（上传 → 审查 → 复核 → 报告），同时把 `reviews/findings/evidences` 纳入策略。在完成前不要把默认 compose 切到非超级用户——会让 `documents/segments` 读出 0 行。
2. 迁移完整性（P1）：`0005` 回填 `document_filename`、`0001` 补 `(document_id, index)` 唯一约束、`0012` 去掉 `tenant_id` 默认空串、`0021` 统一 `batch_alter_table`、`env.py` 离线路径补版本表处理。
3. 前端（P1）：侧栏 `--sidebar-muted` 对比度、880–980px 聊天列断点、`data-sidebar-ready` fail-open、拖拽区豁免补全、助手正文链接下划线。
4. 运维脚本（P1/P2）：`fetch-codex-manual.mjs` 的 curl `--` 与超时、`setup_branch_protection.ps1` 保留既有 `restrictions` 与 stderr 读取、`launch_desktop.ps1` 引号/`Add-Type` 位置。
5. 桌面与 E2E（P2）：保存文件原子写（`wx` + `EEXIST` 重试）、托盘失败退化、E2E 按域转发 Cookie 与只清理本次创建的数据、`knowledge-hub-e2e.mjs` 错误不吞。
6. 审核预算导致的 6 个迁移文件未复核，可单独 `ocr scan --path alembic --max-tokens-budget 1500000` 补跑。

## 8. 决策记录

1. **只修 high，不动 medium**：按用户指令控制范围，避免一次 CR 混入 68 条 medium 造成验证不可控；medium 按上表分批另立 CR。
2. **RLS 本轮只做「启动校验 + 明确边界」，不切非超级用户**：先尝试了「应用角色 + 超级用户迁移」的完整方案，但读码发现租户上下文是事务级 `set_config(..., true)`，只在请求依赖与助手运行时设置，审查 worker 和多处 `commit()` 之后都会失效；在没有 PostgreSQL 环境可实测的条件下切换角色，会让审查链路静默失败。因此退回审核建议的第三种处置，并把前置改造列入下一步。
3. **Windows 走 `cmd.exe` 转发而不是 `shell:true` 拼接**：Node 24 对 `.cmd` 的 `shell:false` spawn 会 `EINVAL`（已实测），转发时参数先过字符白名单，等价于关闭注入面。
4. **`open-path` 采用「已知输出目录 + 用户选择目录持久化」**：只维护「本次会话产出集合」会让重启后无法打开历史产出；目录白名单 + realpath 前缀校验已能满足边界要求。
