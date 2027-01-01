# CR-20261231-015 · 桌面 IPC 通道集中定义与订阅回调校验

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-015 |
| 项目版本 | v0.407.11 → v0.407.12 |
| 变更类型 | fix / maintainability（审核报告 low 2 条：#103 IPC 通道名重复书写、#102 订阅回调未校验类型；#101 已在 CR-20261231-004 以注释说明） |
| 日期 | 2026-12-31 |
| 责任人 | A（桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-002（IPC 收敛）、CR-20261231-004（preload send/invoke 分工注释）、CR-20261231-012（桌面壳健壮性），审核报告 low #102/#103 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

| 编号 | 问题 | 处置 |
| --- | --- | --- |
| #103 | IPC 通道名字符串在 `main.cjs` 的 `ipcMain.on/handle/webContents.send` 与 `preload.cjs` 的 `ipcRenderer.send/invoke/on/removeListener` 中共写 14 处，任一处改名都会静默失联（监听注册成功但永无事件） | 新增 `desktop/ipc-channels.cjs` 导出冻结的 `CHANNELS`（10 个通道），`main.cjs` 与 `preload.cjs` 均改为引用常量，仓内不再出现 `idca:` 字面量 |
| #102 | `onMaximizedChange` / `onQuitRequest` 未校验 `callback` 类型；页面误传 `undefined` 或对象时，`ipcRenderer` 监听器内部执行 `callback(...)` 抛出的异常发生在 Electron 内部回调里，调用栈与业务代码脱节，很难定位 | `preload.cjs` 新增 `subscribe(channel, callback, wrap)`：非函数立即 `throw new TypeError("idcaDesktop: <channel> 的订阅回调必须是函数")`；订阅/退订逻辑收敛到一处 |

**范围边界**：新增 `desktop/ipc-channels.cjs`；修改 `desktop/main.cjs`（1 处 require + 10 处通道引用）、`desktop/preload.cjs`（引入常量、新增 `subscribe`）。渲染进程可见的 `window.idcaDesktop` 键名、参数与返回结构完全不变。

## 2. 实现

- `desktop/ipc-channels.cjs`（新增）：`Object.freeze({ windowMinimize, windowToggleMaximize, windowIsMaximized, windowClose, windowMaximized, appQuit, quitRequest, chooseFolder, saveDesktopFile, openPath })`，值即原 `idca:*` 字符串。
- `desktop/preload.cjs`：
  - 顶部 `require("./ipc-channels.cjs")` 取 `CHANNELS`。
  - 新增 `subscribe(channel, callback, wrap)`：校验 `typeof callback === "function"`，否则抛 `TypeError`；内部注册 `(_event, ...args) => wrap(callback, ...args)` 并返回退订函数。
  - 两个订阅方法改为 `subscribe(CHANNELS.windowMaximized, callback, (cb, value) => cb(Boolean(value)))` 与 `subscribe(CHANNELS.quitRequest, callback, (cb) => cb())`。
  - 其余方法全部改用 `CHANNELS.*`。
- `desktop/main.cjs`：顶部 `const { CHANNELS } = require("./ipc-channels.cjs")`；`ipcMain.on/handle` 与两处 `webContents.send` 共 10 处改为 `CHANNELS.*`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `desktop/ipc-channels.cjs`（新增）、`desktop/main.cjs`、`desktop/preload.cjs` |
| 接口 API | 否 | 通道名取值与 `window.idcaDesktop` 暴露面不变 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无（打包时 `desktop/` 整目录随包，新增文件自动包含） |
| 权限/安全 | 是（正向） | 订阅回调类型错误在调用处即暴露，不再出现来源不明的运行时异常 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 通道字符串未变，主进程与渲染进程即使版本不同步也不受影响；`ipc-channels.cjs` 必须与 `main.cjs` / `preload.cjs` 同目录（打包配置已按目录整体携带）。
- 行为差异仅一处：页面传入非函数回调时，从「异步、难定位的异常」变为「调用 `onMaximizedChange`/`onQuitRequest` 时同步抛 `TypeError`」。仓库内两处调用点均传函数，无兼容问题。
- 回滚：`git checkout` 三个文件并删除 `desktop/ipc-channels.cjs`。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 语法检查 | `node --check desktop/main.cjs`、`desktop/preload.cjs`、`desktop/ipc-channels.cjs` | 均通过 |
| 无残留字面量 | Node 脚本扫描 `main.cjs` / `preload.cjs` 是否仍含 `idca:` 字面量 | `legacyLiteral=false` |
| 桥接行为（stub electron） | 用 `Module._load` 注入假 `electron`，加载真实 `preload.cjs` | 暴露 `idcaDesktop` 且 10 个键齐全；`minimize`/`close`/`quit`/`isMaximized` 实际走 `idca:window-minimize`、`idca:window-close`、`idca:app-quit`、`idca:window-is-maximized` |
| 回调校验 | `api.onMaximizedChange(undefined)` | 抛 `TypeError`（`threw=true`） |
| 订阅/退订 | 订阅后触发 `idca:window-maximized` 传 `1` → 回调收到 `true`；调用退订函数后监听器被移除 | `maximizedValue=true`、`afterOff=false` |
| 退出请求 | 订阅后触发 `idca:quit-request` | 回调执行 1 次（`quitCalls=1`），退订后移除（`afterOffQuit=false`） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.12、head 0101） |

未覆盖：未启动真实 Electron 验证窗口控制链路（需图形环境）；`stub` 探针只校验通道名与回调委派，不含真实 IPC 往返。

## 6. 回滚方案

1. 代码：`git checkout -- desktop/main.cjs desktop/preload.cjs` 并删除 `desktop/ipc-channels.cjs`。
2. 版本与记录：三处版本号回退到 `0.407.11`，删除本 CR，回退索引行、`STATE.md`、审核报告进度行与计划表对应段落，并 `build_data_manifest.py --generate`。
3. 无数据库回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 12 / low 约 14（含 `globals.css` #48 手写深色兜底清单、`scan-authed` #94/#95、`eval/agent/tasks.json` #105、`V5` #104 可访问性说明等）。
- 下一批建议：`apps/web/scripts/scan-authed.mjs` 的 #95（`process.exit` 前未等 stdout 刷盘）与 #94（`spawnSync` 阻塞 CDP），或 `globals.css` #48。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **新建独立模块而不是在两个文件里各写常量**：`main.cjs` 与 `preload.cjs` 分属主进程与渲染前环境，无法共享一个已加载的模块实例，但可以共享一个 CommonJS 文件；这是唯一能消除「两处各写一遍」的做法。
2. **`Object.freeze`**：通道表是纯常量，冻结可防止运行时被误改导致主/渲染两侧分叉。
3. **抽 `subscribe` 辅助函数而不是在两个方法里各写一次校验**：两个订阅方法的差异只在「如何转换参数」，注册/退订/校验逻辑完全一致，抽出来才能保证新加订阅时不会漏校验。
4. **非函数回调同步抛 `TypeError` 而非 `console.warn` 后忽略**：订阅了却没有回调是调用方的编码错误，静默忽略会让「事件没反应」变成更难查的问题。
5. **未改动 `minimize`/`close`/`quit` 的 `send` 语义**：#101 记录的是这个取舍，CR-20261231-004 已补注释说明「这些操作可能立即销毁渲染进程，拿不到回复」，本批延续该结论，不再改通道类型。
