# CR-20261228-002 · 截图与登录态扫描脚本加固、E2E 死代码清理

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261228-002 |
| 项目版本 | v0.368.7 → v0.368.8 |
| 变更类型 | fix |
| 日期 | 2026-12-28 |
| 责任人 | A（代码质量） |
| 关联里程碑 | 阶段三「工程与交付」 |
| 关联 CR | CR-20261227-001（审核报告）、CR-20261227-002（high 批次，已修 `scan-authed` shell 注入与 `CDP_PORT` 整数校验）、CR-20261228-001（上一批脚本加固） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审核报告 §5 P2 第 7 条与附录 medium `#27–#35`、low `#90/#92/#93/#94/#95` 共 14 条，集中在三个浏览器自动化脚本：

1. `shoot.mjs`：Chrome 路径与服务地址硬编码、无条件 `--no-sandbox`、溢出断言只量 `documentElement` 且固定 sleep、登录失败静默继续、视口循环复制四份、无顶层 `catch`；
2. `scan-authed.mjs`：`pickReviewId` 逐层取值不判空且吞掉所有失败、`spawnSync` 启动失败时不看 `error`、`path`/`target` 重复描述同一路由、`spawnSync` 阻塞事件循环让 CDP WebSocket 得不到服务、`process.exit(1)` 可能截断管道输出；
3. `knowledge-hub-e2e.mjs`：`waitForTextGone` 与 `selectBaseById` 为死代码、`askEnvelope.data` 未判空直接解引用。

（`#26 CDP_PORT` 校验已在 CR-20261227-002 处置，本批把 `Number.parseInt` 换成 `Number` + `Number.isInteger`，让 `9222.5` 也被拒绝而非静默截断。）

## 2. 变更内容

`apps/web/scripts/shoot.mjs`（重写为 `main()` + 顶层 `catch`）：

- Chrome 改 `CHROME_CANDIDATES` 探测（`CHROME_PATH` → Windows / Linux / macOS 常见路径），地址改 `BASE_URL` 环境变量并做 http(s) 与末尾斜杠归一；找不到 Chrome、缺账号、`BASE_URL` 非法都在启动前抛出明确错误。
- `--no-sandbox` 改为 `IDCA_CHROME_NO_SANDBOX=1` 时显式开启；`--disable-dev-shm-usage` 与颜色配置保留。
- 新增 `waitForLayout()`（两帧 `requestAnimationFrame` + 200ms 过渡）替代固定 300ms；`measureOverflow()` 同时量 `documentElement` 与 `body` 的 `scrollWidth/clientWidth`，溢出时返回最多 5 个越界元素选择器（`tag#id.class`）。
- 新增 `captureViewports()`：把「设置视口 → 等布局 → 度量 → 截图」收敛为一处，工作台 / 审查详情 / 法规 / DPIA / 安全事件五段复用；截图文件名与顺序保持不变。
- 登录段：先等 `#email`，跳转失败时读取页面提示拼进错误信息；工作台 / 审查 / 法规 / 表单的选择器等待统一走 `waitForSelectorOrThrow()`，超时信息带当前 URL。
- 顶层改为 `main().then(...).catch(...)`：失败打印堆栈与已采集结果，`process.exitCode = 1`（不再静默退出 0）。

`apps/web/scripts/scan-authed.mjs`（重写为 `main()` + 顶层 `catch`）：

- 参数校验与 Chrome 探测移入 `main()`，`normalizeBase()` 改为抛错；`CDP_PORT` 用 `Number` + `Number.isInteger` 校验。
- `pickReviewId()`：登录/列表非 2xx、响应非 JSON、缺 `data.access_token`、`items` 非数组分别给告警；整体 try/catch 只兜网络异常，不再把结构错误伪装成「没有审查记录」。
- `runScan()` 改为异步 `execFile`（`SCAN_TIMEOUT_MS = 180s`、`maxBuffer = 20MB`、`windowsHide`）：不再阻塞事件循环，扫描期间 Puppeteer 的 CDP 连接可持续服务；进程起不来（`ENOENT/EACCES`）与超时（`error.killed`）分别返回可读原因，非零退出码用 `typeof error.code === "number"` 判断。
- `targets` 只保留 `{ name, path, selector }`，扫描目标统一按 `${base}${item.path}` 生成，消除 `path` 与 `target` 两处填写漂移；`--target` 仍在白名单 `SAFE_CLI_ARG` 下校验。
- 结尾用 `process.exitCode = 1` 替代 `process.exit(1)`，保证 `console.log` 的 JSON 在管道退出前写完；`--no-sandbox` 同样改为 `IDCA_CHROME_NO_SANDBOX=1` 显式开启。

`apps/web/scripts/knowledge-hub-e2e.mjs`：

- 删除未被调用的 `waitForTextGone()` 与 `selectBaseById()`（后者与 `selectBase` 近乎重复）。
- `askEnvelope` 先 `.json().catch(() => null)` 再校验 `code === 0` 与 `data` 非空，失败时抛出带 `status` 与响应体前 300 字符的错误。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/scripts/{shoot,scan-authed,knowledge-hub-e2e}.mjs` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 是 | `shoot.mjs` 新增 `BASE_URL`；两个脚本新增 `IDCA_CHROME_NO_SANDBOX` |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是 | `--no-sandbox` 不再默认关闭；`scan-authed` 改为异步执行，不再长时间阻塞事件循环 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- `shoot.mjs` 原地址硬编码 `http://127.0.0.1:3000`，现在读 `BASE_URL`，缺省值与原来一致，默认行为不变。
- 两个脚本的 `--no-sandbox` 由默认开启变为需要 `IDCA_CHROME_NO_SANDBOX=1`：容器内跑 Chrome（root 用户）时需显式设置，本机普通用户不受影响。
- `scan-authed.mjs` 的 JSON 输出结构（`{ scans, failures }`、每条 `page/viewport/status/findings`）与退出码语义保持不变，只有失败项的 `status` 在进程未能启动时为 `null`。
- `knowledge-hub-e2e.mjs` 仅为删除死代码与提前校验，断言项不变。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 语法 | `node --check` 三个脚本 | 通过 |
| `CDP_PORT` 非法 | `CDP_PORT=9222.5 node apps/web/scripts/scan-authed.mjs` | 退出 1，`CDP_PORT 必须是 1-65535 的整数，当前为 9222.5` |
| 缺账号 | `node apps/web/scripts/scan-authed.mjs`（无 `IDCA_EMAIL`） | 退出 1，`缺少 IDCA_EMAIL / IDCA_PASSWORD，无法挂载登录态` |
| 缺账号（截图） | `node apps/web/scripts/shoot.mjs`（无 `IDCA_EMAIL`） | 退出 1，打印堆栈 + `{ "results": [], "errors": [] }` |
| Chrome 探测 | 未设 `CHROME_PATH` 时两脚本均找到本机 Chrome | 通过（进入后续校验） |
| 真实截图 / 扫描 | 需 3000 + 8000 + 登录 + 本机 Chrome，本轮未跑 | 未验证（改动集中在参数与错误路径，度量与截图输出结构保持） |
| E2E 全流程 | 需真实 API + Next.js + Chrome | 未跑；仅语法与死代码删除 |

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/scripts/shoot.mjs apps/web/scripts/scan-authed.mjs apps/web/scripts/knowledge-hub-e2e.mjs`。
2. 版本与记录：三处版本号回退到 `0.368.7`，删除本 CR，回退 `docs/changelog/README.md` 索引行与 `STATE.md`、审核报告进度行。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 审核余量：medium 38 / low 31。
- 下一批候选：`test-knowledge-lib.mjs` 的 Fake IndexedDB 保真度（medium `#36–#41`、`#96/#97`）、`knowledge-hub-e2e` 的契约常量与形式化断言（medium `#22–#24`）、`apps/web/package.json` 端口（low `#88`）与迁移尾部索引项。
- RLS 覆盖面与事务级租户上下文仍待单独 CR；`alembic upgrade head --sql` 在 `0060_audit_log_trace_id` 的数据迁移处仍失败（离线模式 `fetchall()` 为 None）。

## 8. 决策记录

1. **`--no-sandbox` 改显式开关**：默认关闭沙箱在 CI 容器里方便，但把安全边界交给了运行环境；改为 opt-in 后本机行为不变，容器场景需显式声明，取舍写进脚本头部注释。
2. **`spawnSync` → `execFile`**：`scan-authed` 的价值就是让外部工具通过 CDP 扫描同一浏览器，`spawnSync` 期间事件循环停摆会让 CDP 心跳与页面交互失效；异步化后仍用同一消息协议，只是不再自锁。
3. **度量不再只看 `documentElement`**：`html` 上 `overflow: hidden` 时横向滚动可能出现在 `body`，只量根元素会漏报；同时输出越界元素便于定位，避免「有溢出但不知道是谁」。
4. **死代码直接删除**：`waitForTextGone` / `selectBaseById` 无调用点，保留只会让后来者误以为有覆盖；如需使用再从历史版本取回。
5. **`askEnvelope` 判空后抛错**：E2E 里 `TypeError: Cannot read properties of undefined` 会把 502/HTML 错误页掩盖成脚本缺陷，先判空能直接看到 HTTP 状态与响应体片段。
