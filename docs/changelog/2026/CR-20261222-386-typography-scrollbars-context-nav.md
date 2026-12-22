# CR-20261222-386 · 透明滚动条、WorkBuddy 字号尺度、技能滑动开关、上下文弹层、右侧对话导航、侧栏滑动淡入

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-386 |
| 项目版本 | v0.302.1 → v0.302.2 |
| 变更类型 | feat（右侧对话位置导航、技能滑动开关）+ fix（滚动条白底、字号、上下文弹层、侧栏动画） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-385（插件/技能自助与滚动条稳定）、CR-384（设置中心/字体偏好）、CR-374（顶栏/侧栏）、CR-370（字号） |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

- **取消纵向滚动条白底**（`globals.css`）：`html { scrollbar-color: rgba(123,130,138,.42) transparent; scrollbar-width: thin; }` + `::-webkit-scrollbar` 8px / track transparent / 圆角滑块（hover 加深）/ corner transparent；侧栏、主内容、消息区与弹层的滚动条都不再有白色轨道。`<main>` 的 `[scrollbar-gutter:stable]` 保留，切 tab 宽度仍稳定。
- **参考 WorkBuddy 整体调大字号**（`globals.css`、`AppShell.tsx`、`page.tsx`）：
  - 设计 token：`--text-xs 14→15`、`--text-sm 16→17`、`--text-base 17`、`--text-lg 19`、`--text-xl 24→26`、`--text-2xl 28→32`；body 16→17px、line-height 1.6→1.65。
  - 侧栏：导航行 14→16px、图标 16→18px、品牌 IDCA 16→20px、历史对话 14→15px；左下账号名保持 14px（遵守此前「左下角字样太大」的反馈）。
  - 对话页：空态主标题 28→38px；输入框 `text-sm leading-6` → `text-base leading-7`；消息正文随 `text-sm` 变 17px（仍受设置中心 `--chat-font-size` 偏好覆盖）。
  - 页面标题（`font-serif text-2xl`）随 token 28→32px；次要说明随 `text-xs` 14→15px。
- **Skill 滑动开关**（`plugins/page.tsx`）：新增 `SlidingSwitch`（`role=switch`、`aria-checked`、`aria-label`，28×16、绿色 `#12a37b` / 灰 `#d6d3cd`、白色滑块平移），复刻对话页 MCP 列表的开关样式；技能卡片与插件页 MCP 连接器卡片都替换为滑动开关（MCP 未配置禁用；技能仍可启停，删除/上传云端操作保留在下方）。
- **上下文弹层重新排版**（`page.tsx`）：
  - 宽度 256→**340px**，内边距 `p-3→p-4`；`contextPanelOffset` 计算同步使用 340，不再溢出右侧视口；
  - 首行「上下文已用」+ 右侧大号 28px 百分比；第二行「已用 / 上下文窗口」+ 等宽 `~15.8K / 128.0K`；提示语另起一行；
  - 进度条 6→8px；图例 2→2.5px 色块、`space-y-2`、右侧 token 等宽不换行；剩余空间、今日助手区增加上分隔与留白。
  - 实测 1440×820：弹窗 340×423，x=1084..1424（右侧留 16px），`scrollWidth <= clientWidth`，没有横向溢出。
- **右侧对话位置导航（悬停 + 快速跳转）**（`page.tsx`）：
  - 消息区外包 `relative` 容器；右侧 16px 处悬浮竖排短横线（每条用户提问一个，当前项 20px 深色，其余 10px 浅色；深色高亮随滚动位置变化）。
  - 悬停/键盘聚焦后，在左侧展开 360px 圆角浮层：按顺序列出用户提问摘要（截断），当前提问加粗并显示长横线；点击任意行平滑滚动到对应消息（`scrollIntoView` 等价的容器内 `scrollTo({behavior:"smooth"})`），并把该条设为当前；离开后浮层隐藏。
  - 当前项根据消息区滚动位置计算（阅读锚点约 35% 视口高度 / 最多 180px，滚到底部强制高亮最后一条）；`messages.length` 变化与容器尺寸变化时重算；移动端 `<md` 隐藏。
  - 消息列表右侧留白 `pr-1→pr-8`，不遮挡消息卡片；给用户消息加 `data-message-id` / `data-message-role="user"`。
- **侧边栏收起/展开滑动+渐变**（`AppShell.tsx`）：
  - 侧栏不再条件卸载，始终挂载；外层 `width` + `opacity` 300ms ease-out 过渡（248px ↔ 0），内层 200ms 透明度 + `translate-x-4 ↔ 0` 滑动；
  - 收起时 `pointer-events-none`、`border-r-0`、`aria-hidden=true`；`motion-reduce:transition-none` 尊重减少动态偏好；主内容随 flex 宽度平滑重排。
  - 实测 1440×820 点击收起：90ms 时 width=138px/opacity=.56 → 420ms 后 0px/0；展开 90ms 时 110px/.44 → 248px/1。

## 2. 验证方式与结果

- `npx tsc --noEmit` 通过；`ruff check src tests`（本轮未改后端）先前通过；`check_changelog` 通过。
- Headless Chrome 1440×820 实测：
  - 字号：body=17px、侧栏导航=16px、品牌=20px、空态 hero=38px、textarea=17px；`scrollbar-color` 为 `rgba(123,130,138,.42) rgba(0,0,0,0)`、`scrollbar-width=thin`；
  - 发 3 轮对话：用户提问 3、导航按钮 3、消息滚动区 [570,1857]；滚到顶部高亮第 1 条、滚到底部高亮第 3 条；悬停浮层出现 3 个按钮、可见；点击第 1 条后 scrollTop=1287→0、高亮第 1 条；
  - 上下文弹层文本完整、宽 340 高 423、无横向溢出，界面截图确认层级与留白正常；
  - 侧栏收起/展开中间帧均处于 0–248，opacity 渐变，最终 0/1；`aria-hidden` 正确；
  - 插件页：8 个 MCP 开关 + 切到技能后 5 个技能开关，均为 `role=switch`；点首个内置技能 `aria-checked` false→true→（再点）恢复 false，API 查询 5 个内置均为 disabled，未留测试数据。
- 未改后端/迁移；未跑全量 pytest。

## 3. 影响范围

`apps/web/src/app/globals.css`、`apps/web/src/app/page.tsx`、`apps/web/src/app/plugins/page.tsx`、`apps/web/src/components/AppShell.tsx` + docs/版本号文件。本提交同时包含并行 actor 在我们上次提交后对 README/知识库文档的补充改动（未触碰其新功能）。

## 4. 回滚方案

`git revert <本次提交>`：还原 globals 字号 token/body/滚动条样式，AppShell 侧栏条件渲染与字号/图标、page.tsx 上下文弹层宽度/结构、最小化导航数据与 effect、plugins 页滑动开关与旧按钮；同步版本号/changelog。

## 5. 遗留与下一步

- 字号 token 为全局统一调整（text-xs 14→15 / text-sm 16→17），密集表格页可能出现轻微换行/高度变化，需继续按页面抽查；本次只对聊天、插件页、侧栏做了截图级验证。
- 右侧导航只列用户提问（未列助手回答）；若一轮提问很长，摘要按单行截断；`<md` 隐藏。
- 上下文弹层仍锚定底栏上方并可能覆盖输入框上方内容（同前），未做上/下方自动翻转；窄屏用 `max-w-[calc(100vw-2rem)]` 兜底。
- 侧栏收起时仅用 `aria-hidden + pointer-events-none`，内部链接仍在 tab 顺序中（未加 `inert`）；如需要可后续补。
