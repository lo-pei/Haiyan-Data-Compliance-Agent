# CR-20261231-012 · 桌面壳健壮性：托盘失败退化、桌面保存原子化、运行时约束与桥接说明

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-012 |
| 项目版本 | v0.407.8 → v0.407.9 |
| 变更类型 | fix（审核报告 medium 3 条：#50 托盘失败后窗口不可恢复、#52 桌面保存非原子、#53 缺 Node 运行时约束；#54 桥接文件说明同步） |
| 日期 | 2026-12-31 |
| 责任人 | A（桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-002（桌面导航/IPC 收敛）、CR-20261231-004（preload send/invoke 注释），审核报告 medium #50/#52/#53/#54 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核报告针对 `desktop/main.cjs`、`desktop/package.json`、`desktop/preload.cjs` 提出的 4 条 medium（其中 #51 `did-fail-load` 重试风暴已在 CR-20261227-002 修复，本批复核确认：仅主框架、忽略 `-3`、单飞 + 上限 10 次）：

| 编号 | 位置 | 问题 | 处置 |
| --- | --- | --- | --- |
| #50 | `main.cjs` `createTray()` / `win.on("close")` | 托盘创建失败时 `tray` 保持 `null`，但关闭窗口仍走「隐藏」分支：窗口被隐藏后再无法从托盘恢复，进程变成不可见 | `close` 处理增加 `if (!tray)` 分支：直接置 `isQuitting = true` 走正常关闭；`createTray` 的 `catch` 改为 `console.warn` 输出原因，便于排障 |
| #52 | `main.cjs` `idca:save-desktop-file` | 先 `fs.access` 探测再 `fs.writeFile` 非原子：并发保存会选中同一文件名互相覆盖；循环下界 `index < 1000` 只探测到 `(998)`，循环结束后直接写入可能已存在的文件 | 改为 `fs.writeFile(candidate, buffer, { flag: "wx" })` 原子创建（`O_EXCL`），遇 `EEXIST` 顺延 `(2)…(1000)`；仍冲突则用带时间戳的文件名兜底，任何情况都不覆盖已有文件 |
| #53 | `desktop/package.json` | 未声明 Node 运行时约束，Electron 及安装链对 Node 版本有最低要求 | 增加 `"engines": { "node": ">=20" }` |
| #54 | `desktop/preload.cjs` 头部注释 | 注释只写了「最小化 / 最大化切换 / 关闭 / 最大化状态」，实际还暴露 `chooseFolder`、`saveFileToDesktop`、`openPath`、`quit`、`onQuitRequest` | 按实际暴露面重写头部说明，保留「不暴露 Node 或任意 IPC」的边界声明 |

**范围边界**：仅改 `desktop/` 下 3 个文件；不改 Web 前端、后端、迁移（head 仍 `0101`）；未新增依赖。

## 2. 实现

- `desktop/main.cjs`：
  - `win.on("close")`：`if (isQuitting) return;` 之后新增 `if (!tray) { isQuitting = true; return; }`，注释说明托盘不可用时隐藏即不可恢复；原有 `event.preventDefault(); win.hide();` 仅在托盘可用时执行。
  - `createTray()` 的 `catch (error)`：输出 `[idca-desktop] 系统托盘创建失败，已退化为普通窗口模式：…`。
  - 桌面保存：删除 `fs.access` 探测循环，改为 1–1000 号候选名逐个 `fs.writeFile(..., { flag: "wx" })`，只吞 `EEXIST`，其它错误继续上抛；全部占用时用 `${stem} (${Date.now()})${ext}` 兜底，同样以 `wx` 写入。
- `desktop/package.json`：新增 `engines.node = ">=20"`（置于 `main` 之后、`scripts` 之前）。
- `desktop/preload.cjs`：头部注释改为完整暴露面清单，并说明 send/invoke 的分工注释保留在下方。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `desktop/main.cjs`、`desktop/preload.cjs`、`desktop/package.json` |
| 接口 API | 否 | IPC 通道名、参数与返回值结构不变 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无新增；`engines` 仅在安装期校验 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是（正向） | 保存到桌面改为不覆盖已有文件，降低误覆盖用户文件的风险；桥接暴露面与注释一致 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 有托盘的环境（Windows / 多数 Linux 桌面）：行为不变，关闭仍隐藏到托盘。
- 无托盘环境：关闭窗口即退出应用（此前会变成不可见后台进程），需通过重新启动使用。
- 桌面保存：命名规则仍为「原名 → 原名 (2)…(1000)」，仅在极端冲突时出现时间戳后缀；不再覆盖同名文件。
- `engines.node >= 20` 只影响 `npm install` 的告警/严格模式（`engine-strict`），现有 Node 20+ 环境无感知。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 语法检查 | `node --check desktop/main.cjs`、`node --check desktop/preload.cjs` | 均通过 |
| 清单校验 | `node -e "console.log(require('./desktop/package.json').engines)"` | 输出 `{ node: '>=20' }` |
| 静态核对 | 人工核对 `close` 分支、`wx` 写入与 `EEXIST` 处理、1000 次上限与时间戳兜底、注释与暴露面一致性 | 通过 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.9、head 0101） |

未覆盖：未启动 Electron 实测托盘不可用场景（需要无托盘桌面环境）、未在双进程并发保存下验证文件名分配（本机未跑桌面安装包）；仅做语法与代码路径核对。

## 6. 回滚方案

1. 代码：`git checkout -- desktop/main.cjs desktop/preload.cjs desktop/package.json`。
2. 版本与记录：三处版本号回退到 `0.407.8`，删除本 CR，回退索引行、`STATE.md`、审核报告进度行与计划表对应段落，并 `build_data_manifest.py --generate`。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 19 / low 约 18（余 V5 设计稿 #55–#59、`scan-authed`/`shoot` 部分项复核、`globals.css` #46–#48 等）。
- 下一批建议：`docs/design/splash/V5-像素浪花动画页.html` 的 #56（哈希整数溢出）/ #57（devicePixelRatio）/ #58–#59（逐帧常量与 resize 节流），或复核 `scan-authed.mjs` / `shoot.mjs` 余项。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境；离线脚本中 `trace_id` 回填与 `segments` 预检仍需人工介入。

## 8. 决策记录

1. **无托盘时关闭即退出，而不是继续隐藏**：隐藏的前提是「有恢复入口」；没有托盘就没有入口，隐藏等于把进程留在后台且用户无法感知。
2. **用 `wx` 取代「探测 + 写入」**：`O_EXCL` 让「判断不存在」和「创建」成为一个原子操作，从根本上消除并发覆盖；错误处理只特判 `EEXIST`，其它 I/O 错误照常上抛避免静默失败。
3. **保留 1000 个顺延名再加时间戳兜底**：顺延名对用户更友好，时间戳兜底保证极端场景（同目录上千个同名文件）也绝不覆盖，取舍偏向「不破坏用户数据」。
4. **托盘失败改为 `console.warn` 而非静默**：这类环境相关失败不易复现，日志是唯一线索；同时不改变降级行为。
5. **`engines` 只写 `>=20` 不设上限**：Electron 45 的安装链对 Node 有最低要求，但项目同时使用 Node 24 验证；写上界会在每次 Node 大版本升级时误报。
