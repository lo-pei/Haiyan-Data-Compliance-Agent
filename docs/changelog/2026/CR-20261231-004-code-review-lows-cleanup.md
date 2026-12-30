# CR-20261231-004 · 代码审核余量清理：端口硬编码、预览页 meta、CSS 去重与字体回退、Electron 依赖固定、测试脚本清理

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-004 |
| 项目版本 | v0.407.0 → v0.407.1 |
| 变更类型 | fix / chore（审核报告 medium 1 条 + low 8 条处置；无 API/数据模型/迁移变化） |
| 日期 | 2026-12-31 |
| 责任人 | A（前端与桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-002 / 003 / 004 / 005 与 CR-20261228-001 / 002（此前审核修复批次），审核报告 medium #75、low #88/#89/#96/#97/#98/#99/#100/#101 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核报告余量（此前记录：medium 38 / low 31）转向低风险收尾，本批处理 9 条不需产品决策、改动小且可验证的项：

| 编号 | 位置 | 原问题 | 处置 |
| --- | --- | --- | --- |
| medium #75 / low #88 | `apps/web/package.json` | `next start --port 3000`（及 `dev`）硬编码端口，覆盖 `PORT`，容器/PaaS 探测端口不一致 | 脚本改为 `next dev` / `next start`，由 Next 默认 3000 并提供 `PORT` 支持 |
| low #89 | `apps/web/public/shutdown-preview.html` | 缺少 `<meta name="viewport">` 与 `<title>` | 补齐 viewport 与中文标题「正在关闭海晏」 |
| low #98 | `apps/web/src/app/globals.css` | `--font-mono` 栈末位为 `sans-serif` | 末位 generic 改为 `monospace`（保留 CR-449 的 Times 优先与中文字体顺序） |
| low #99 | `apps/web/src/app/globals.css` | `#idca-page-root` 与 `.app-bg-preview` 重复同一组背景声明 | 合并为共享规则，`#idca-page-root` 保留 `min-height` 与 `background-attachment: fixed` |
| low #100 | `desktop/package.json` | Electron 使用 caret 范围 `^45.8.2`，新安装可能漂移 | 固定为 `45.8.2`（package-lock 根依赖同步；已解析版本即 45.8.2） |
| low #101 | `desktop/preload.cjs` | `send` 与 `invoke` 混用易误解 | 补充注释说明分工：最小化/关闭/退出为单向无回复操作（可能立即销毁渲染进程），其余返回数据的用 `invoke`；不改变 IPC 语义 |
| low #96 | `apps/web/scripts/test-knowledge-lib.mjs` | Fake IndexedDB 的 `stats` 计数从未读取/断言 | 删除 `stats` 对象、两处自增与返回字段 |
| low #97 | `apps/web/scripts/test-knowledge-lib.mjs` | `rootA = vaultRoot` 在同一测试中重复赋值一次 | 删除 `createLocalBase` 后的冗余赋值，保留测试末尾赋值 |

**范围边界**：不改接口、模型、迁移（head 仍 `0099`）、不改 Python 后端、不改桌面壳 IPC 行为；`desktop/package.json` 只收紧版本范围，不升级/安装新依赖。

## 2. 实现

- `apps/web/package.json`：`dev: "next dev"`、`start: "next start"`（原带 `--port 3000`）。Next 默认端口 3000；`PORT` 环境变量可覆盖（容器/PaaS 场景）。`scripts/launch_desktop.ps1` 仍按 3000 检测/启动 `npm run dev`，本地行为不变。
- `apps/web/public/shutdown-preview.html`：`<head>` 中 `charset` 后新增 `<meta name="viewport" content="width=device-width, initial-scale=1">` 与 `<title>正在关闭海晏</title>`。
- `apps/web/src/app/globals.css`：
  - `--font-mono` 最后回退从 `sans-serif` 改为 `monospace`；其前的 `"Times New Roman", Times, "Noto Sans SC", "PingFang SC", "Microsoft YaHei"` 顺序保持（不违背 CR-449 统一字体设计）。
  - 将 `#idca-page-root` 与 `.app-bg-preview` 的 `background-color/background-image/background-size/background-position/background-repeat` 合并为共享规则；`#idca-page-root` 单独保留 `min-height: 100dvh` 与 `background-attachment: fixed`；删除重复 block，更新注释。
- `desktop/package.json`：`"electron": "45.8.2"`；`desktop/package-lock.json` 根 `packages[""].devDependencies.electron` 同步为 `"45.8.2"`（`node_modules/electron` 解析版本仍 45.8.2，无需重装）。
- `desktop/preload.cjs`：在 `exposeInMainWorld` 前补充 send/invoke 分工注释（不改变导出的 API 名称、参数与返回值）。
- `apps/web/scripts/test-knowledge-lib.mjs`：删除未使用的 `stats` 计数与 `return` 字段（调用方仅解构 `idb`），删除重复的 `rootA = vaultRoot;` 赋值。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/package.json`、`apps/web/public/shutdown-preview.html`、`apps/web/src/app/globals.css`、`desktop/package.json`、`desktop/package-lock.json`、`desktop/preload.cjs`、`apps/web/scripts/test-knowledge-lib.mjs` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 是（正向） | `PORT` 环境变量现在可覆盖 Next 启动端口（原被 `--port 3000` 覆盖）；未设置时仍为 3000 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无需改动 CI/Docker（CI `npm run start` 默认 3000 不变） |
| 权限/安全 | 否 | 无（preload 仅补注释；`isTrustedSender` 校验不变） |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 本地/桌面启动（`scripts/launch_desktop.ps1` 走 `npm run dev`）默认端口仍为 3000；若宿主显式设置 `PORT`，dev/start 将按新端口监听（审计期望行为；launch 脚本会按 3000 探测并在 3000 不可用时启动 dev，此时若环境有 PORT 需自行保持一致）。
- `.app-bg-preview` 与 `#idca-page-root` 背景计算值不变（同一组变量与属性，仅去重规则）；`#idca-page-root` 的 `min-height`、固定背景不变。
- `--font-mono` 仅在所列字体全部缺失时才落到 generic：由 sans-serif 变为 monospace（Linux 等无 Times/中文字体环境的回退更符合 token 语义）。
- `desktop` Electron 锁定 45.8.2：与 lockfile 已解析版本一致，`npm ci`/`npm install` 无变化。
- 测试脚本仅删死代码，断言语义不变。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 前端库测试 | `node apps/web/scripts/test-knowledge-lib.mjs` | **30/30 组测试通过，0 组失败**（含此前 CR-20261227-002 注入的隐私哨兵） |
| 脚本语法 | `node --check apps/web/scripts/test-knowledge-lib.mjs`、`node --check desktop/preload.cjs` | 通过 |
| JSON 校验 | `node -e` 解析 `apps/web/package.json`、`desktop/package.json`、`desktop/package-lock.json` | json OK |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| CSS 结构 | 人工核对共享规则/独有规则块（背景变量、`min-height`、`background-attachment` 均保留） | 通过（未做浏览器视觉对比） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 均通过（版本 0.407.1） |

未覆盖：未启动桌面壳/Electron 实测窗口控制与退出动画（preload 仅注释、package.json 仅锁版本）；未在浏览器中目视核对 `.app-bg-preview` 与 `#idca-page-root` 背景及 `--font-mono` 回退（合并为等价声明）；未跑全量后端测试（本批无 Python 改动）。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/package.json apps/web/public/shutdown-preview.html apps/web/src/app/globals.css desktop/package.json desktop/package-lock.json desktop/preload.cjs apps/web/scripts/test-knowledge-lib.mjs`。
2. 版本与记录：三处版本号回退到 `0.407.0`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/代码审核报告-20261227.md` 进度行与 `docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 37 / low 约 24（估算值，含迁移尾部文件、test-knowledge-lib Fake IndexedDB 保真度、knowledge-hub-e2e 契约常量/形式化断言、`splash-preview.html`/`shutdown-preview.html` 动画 reduced-motion、`desktop` 保存竞态与托盘失败、迁移索引冗余等）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **`--port 3000` 直接移除而非改为环境变量展开**：`next start`/`next dev` 本身支持 `PORT` 且默认 3000；脚本里写 `${PORT:-3000}` 在 Windows cmd/PowerShell 下不可移植，移除最干净，CI 与本地默认不变。
2. **`--font-mono` 只改末位 generic**：CR-449 明确全站数字/字母统一 Times New Roman，字体栈前缀不动；仅把「所有字体均缺失」时的回退从 sans-serif 改为 monospace，符合 `--font-mono` 命名且不影响正常环境。
3. **preload `send`/`invoke` 选择文档化而不强行统一为 `invoke`**：`close`/`quit` 可能立即销毁渲染进程，invoke 的 Promise 可能永久挂起或在控制台报拒绝；保持 send 并注释说明单向语义，避免引入退出时的未处理错误。
4. **Electron 锁定到 lockfile 已解析版本 45.8.2**：不改安装版本、不引入新下载；仅把 `^45.8.2` 收紧为精确版本，避免 CI 忽略 lockfile 时拉取 45.x 新 minor。
