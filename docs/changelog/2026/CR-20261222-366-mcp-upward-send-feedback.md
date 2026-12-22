# CR-20261222-366 · 对话页：MCP 连接器面板向上展开、移除已优化状态行、发送按钮随输入变深

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-366 |
| 项目版本 | v0.291.9 → v0.291.10 |
| 变更类型 | fix（前端：对话页快捷操作与输入框反馈） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-359（快捷操作 / 发送按钮）、CR-354（提示词优化状态行）；用户反馈：MCP 面板应向上弹出否则看不全；不需要「已优化 · 模板扩写 · 再点魔棒还原」这一行；输入内容时发送按钮蓝色加深，删除内容后变淡 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

- **MCP 连接器飞层向上展开**（`apps/web/src/app/page.tsx`）：MCP 飞层定位从 `absolute left-full top-0` 改为 `absolute bottom-0 left-full`，底边与「MCP · 连接器」菜单项底边对齐、向上展开；面板与 8 个连接器完整可见。窄屏 `<640px` 内联布局保持 `max-sm:static` 不变。
- **移除已优化状态行**：删除输入框上方 `已优化 · {引擎} · 再点魔棒还原` 整行及附带 TooltipHint；同时清理仅服务于该行的 `optimizeEngineLabel` 函数、`optimizeResult` state 与 `PromptOptimizeResult` 类型导入。魔棒激活底色、`aria-pressed`、hover/aria-label「还原优化前的提示词」与再次点击还原原稿的逻辑不变。
- **发送按钮随输入切换**：composer 内新增 `hasInput = input.trim().length > 0`；空输入仍为 `disabled`、背景淡蓝 `#9cc2ee`（原 disabled 色 `#cfdbea` 不再使用）；输入非空后背景转为深蓝 `#4176e6`、hover `#3567d2`（原 `#9cc2ee` / `#86b2e7`）；删除清空后回落淡蓝并恢复 disabled。保留 `transition-colors duration-150`，颜色变化有过渡。

## 2. 影响范围

仅 `apps/web/src/app/page.tsx` 与 `docs`、版本号文件（`pyproject.toml` / `src/idca/__init__.py` / `uv.lock` / `docs/changelog/STATE.md`）。无后端、接口、迁移、配置、规则 DSL、Prompt、部署清单与权限改动。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过。
- Headless Chrome（127.0.0.1:3000 dev，真实 API 登录）实测：
  - 修复前 1440×900：MCP 面板 top=726、bottom=1032（超出视口 900），后 3 个连接器开关 bottom>900；修复后 top=449、bottom=755，8/8 开关在视口内，scroll box clientHeight=scrollHeight=256。1280×800、1024×768、768×900、390×844 下面板与 8/8 开关均在视口内。
  - 发送按钮：空输入 `disabled=true`、背景 `rgb(156,194,238)`（#9cc2ee）→ 输入后 `disabled=false`、`rgb(65,118,230)`（#4176e6）→ 清空后回到 #9cc2ee 且 disabled。
  - 提示词优化实跑：点击魔棒后 textarea 内容变更、魔棒 `aria-pressed=true`，DOM 不再出现「已优化 / 模板扩写 / 模型生成」字样。
- 未跑 `npm run build`：当前 dev server 占用 `.next`，按项目惯例避免覆盖；以类型检查与真实页面验证为准。

## 4. 回滚方案

使用 `git revert <本次提交>`（父提交 `adb8407`）回退全部改动；若只手改代码：MCP 类名 `bottom-0` 改回 `top-0`，恢复优化状态行与 `optimizeEngineLabel` / `optimizeResult`，发送按钮恢复 `bg-[#9cc2ee] hover:bg-[#86b2e7] disabled:bg-[#cfdbea]` 旧样式并同步版本号与 changelog。

## 5. 遗留与下一步

- MCP 面板保留 `max-h-64` 内部滚动；当前 8 个连接器刚好全显，后续新增连接器仍可滚动。
- 发送按钮的 active 判定为 `trim()` 后非空，纯空白仍视为空；该交互目前只作用于对话页底栏发送按钮。

## 6. 决策记录

- MCP 面板采用 `bottom-0` 与触发项底边对齐，既保持向右展开的级联关系，又避免全局调整菜单位置；`max-sm:static` 的窄屏内联不受影响。
- 删除整行状态文案：优化态已由魔棒按钮底色 / `aria-pressed` / 提示文案表达，用户明确不需要额外文字；一并移除仅为此服务的状态与 helper，避免死代码。
- 颜色取自用户反馈两档参考值：淡蓝 `#9cc2ee`（空）→ 深蓝 `#4176e6`（有输入）；hover 沿用加深一档的旧规律取 `#3567d2`。
