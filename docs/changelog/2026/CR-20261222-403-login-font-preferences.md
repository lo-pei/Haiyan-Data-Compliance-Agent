# CR-20261222-403 · 账号菜单退出图标 + 全局字号回收 / 阅读字号对齐 + 登录预填 + 开机动画开关（未登录不播）+ 登录页窗口按钮

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-403 |
| 项目版本 | v0.309.0 → v0.310.0 |
| 变更类型 | feat/fix（全局字号、登录体验、开机动画偏好、登录页窗口控制） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端 / 桌面体验） |
| 关联里程碑 | M1 内测 · 登录与可读性 |
| 关联 CR | CR-384（个人设置中心 / 字号偏好）、CR-386（上次全局字号上调）、CR-392/402（侧栏字体）、CR-397/401（V5 动画 / 无边框 TopBar） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户本轮反馈：
1. 「退出登录」前加 UI 图标，与上方「账号设置」对齐，字体大小一致；
2. 整个项目字体偏大，用户阅读内容字号与侧边栏一致；
3. 默认账号密码都预填，不用每次输入；
4. 未登录使用时不呈现开机动画；且开机动画可在个人账户设置关闭；
5. 未登录界面右上角没有关闭 / 最大化 / 最小化按钮（CR-401 改成无边框窗口后登录页无 TopBar）；
6. 登录页面字体也调小。

## 2. 变更内容

### 2.1 账号菜单

- `AccountMenu` 退出登录改为与账号设置同款布局（icon + label，`gap-1.5`、`py-1`、`text-[12px]`）；新增 logout 线框图标（h-3 w-3 text-ink-muted，文本仍 text-danger），与上方账号设置 icon 水平 / 字号对齐。

### 2.2 全局字号回收 & 阅读字号与侧栏一致

- `apps/web/src/app/globals.css` 的 Tailwind typography tokens 从 CR-386 的大字号缩回：
  - `--text-xs` 15→12px，`--text-sm` 17→13px，`--text-base` 17→14px，`--text-lg` 19→16px，`--text-xl` 26→22px，`--text-2xl` 32→26px；
  - `body` font-size 17→14px。
- 默认对话阅读字号（md）从 16→**13px**（与侧栏条目 13px 一致）；5 档映射统一缩放：sm 12 / md 13 / lg 15 / xl 17 / xxl 19px（`lib/uiPreferences.ts` 与 CSS `data-font-size`）；`.chat-message-text` fallback 13px；`/preferences` 字号示例 fallback 同步。
- 登录页左侧大标题 `text-[32px]` → `text-[26px]`；其余登录页文本使用缩小后的 text-xs / text-sm 令牌。

### 2.3 登录默认账号 / 密码预填

- `app/login/page.tsx`：初始 state 改为 `DEFAULT_EMAIL` / `DEFAULT_PASSWORD`：
  - 默认 `admin@idca.local` / `Admin#12345`（与 `.env.example` 本地演示默认一致）；
  - 可分别用 `NEXT_PUBLIC_IDCA_DEFAULT_EMAIL` / `NEXT_PUBLIC_IDCA_DEFAULT_PASSWORD` 覆盖；
  - 若已有 `localStorage.idca.lastEmail` 仍优先回填上次邮箱。
- 说明：这是本地演示便利预填，**生产部署必须修改默认凭据并移除/覆盖前端默认密码**（本轮已在 CR §7 标注）。

### 2.4 开机动画：未登录不播 + 账号设置开关

- `AppSplash.tsx`：
  - `SplashPhase` 新增 `checking`（初始）；mount 时读取 `localStorage.idca.splashAnimationEnabled`（缺省视为开）与缓存登录用户 `getUser()`；
  - 若 `disabled`、`!loggedIn` 或 pathname 以 `/login` 开头 → 直接 `idle`（不挂载 iframe、无 5s 等待）；否则 `boot` 后按原 5000ms / reduced-motion 240ms 计时；
  - `checking` 返回 null，避免未登录首屏闪现动画。关闭程序 / 关闭动画逻辑不变。
- `AccountSettings.tsx`「更多设置」tab 增加 **开机动画** 开关（`role=switch`、`aria-checked`）：读写 `localStorage.idca.splashAnimationEnabled`（`"1"` / `"0"`），说明「启动软件时播放 V5 像素浪花动画；关闭后下次启动直接进入页面」。登录后可在账号设置 → 更多设置里关闭。

### 2.5 登录页窗口按钮

- 新增 `components/DesktopWindowControls.tsx`：检测 `window.idcaDesktop` 桥，存在时才渲染 — 最小化、最大化 / 还原（图标与 aria 状态随窗口变化）、关闭程序（调用传入 `onClose`）。窗口按钮样式与 TopBar 一致（h-7 w-7、hover:bg-side-active）。
- `app/login/page.tsx` 顶部增加 `app-drag-region` 固定条（h-9，可拖动无边框窗口），右侧渲染 `<DesktopWindowControls onClose={requestProgramClose} />`；关闭仍走程序生命周期事件（凝缩黑点动画）；普通浏览器不显示按钮。
- 未登录界面右上角现在有最小化 / 最大化 / 关闭按钮。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`（退出图标）、`globals.css`（全局字号 tokens / 阅读 fallback）、`uiPreferences.ts`、`preferences/page.tsx`（fallback）、`login/page.tsx`（预填 / 标题 / 窗口按钮 / 拖拽条）、`AppSplash.tsx`（登录 / 开关判断）、`AccountSettings.tsx`（开机动画开关）、新增 `DesktopWindowControls.tsx` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无（开机动画偏好存 localStorage） |
| 配置/环境变量 | 是（可选） | `NEXT_PUBLIC_IDCA_DEFAULT_EMAIL` / `NEXT_PUBLIC_IDCA_DEFAULT_PASSWORD` 可覆盖默认预填 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是（登录预填风险） | 默认凭据硬编码为前端 fallback，仅适合本地演示；生产部署必须替换账号凭据并移除/覆盖默认密码 |
| 视觉 | 是 | 全局 token 字号下调（CR-386 的反向回收）；侧栏 / 登录页更小；对话阅读默认 13px |

## 4. 兼容性与迁移

- 无迁移。通过 `localStorage.idca.splashAnimationEnabled` 保存开机动画偏好（"0" 关闭；其它/缺失为开）；清理该键恢复默认。
- 通过 `NEXT_PUBLIC_IDCA_DEFAULT_EMAIL/PASSWORD` 覆盖预填；未设置则使用演示默认。`idca.lastEmail` 仍优先覆盖邮箱（密码仍默认预填）。
- AppSplash 基于 `getUser()` localStorage 判断已登录；如果 localUser 被清但 Cookie 仍有效，则不播开屏直接进入页面（登录页 effect 会自动跳转）。未登录或无本地缓存时不再出现 5s 黑屏。
- 字号 tokens 全局缩小，所有使用 text-xs/sm/base/lg/xl/2xl 的页面都会一起变小；显式 `text-[…px]` 的局部（除登录页标题外）保持不变，后续可按页调。
- 登录页新增的窗口控制仅在 Electron 桥存在时显示；普通浏览器仍为原登录页（多一条透明拖拽 header，不阻挡交互）。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过（上述改动后复验）。
- 未重跑后端全量测试：最近一次 **927 passed, 6 skipped**（CR-387 收尾），本轮全部为前端代码 / CSS / 登录默认值，无后端 / 数据变更。
- 通过 Electron remote debugging（CDP）实际验证登录页：临时清 Cookie 后 reload → path=`/login`、`window.idcaDesktop` 存在、按钮 aria-label 有「最小化窗口 / 最大化窗口 / 关闭程序」、邮箱值 `admin@idca.local`、密码预填（长度 11）；恢复 cookies 后 reload 回到 `/`。登录页截图确认字号 / 布局 / 预填与三按钮可见。
- 未自动化验证：账号设置 → 更多设置 → 开机动画开关后重启是否跳过 V5（逻辑为 localStorage `idca.splashAnimationEnabled="0"` → AppSplash checking→idle）；未登录 `/` 刷新跳过开屏；账号菜单 logout icon 的实际渲染（代码审查，与账号设置同 item / h-3 icon / 12px）。建议本地逐项点验。
- `python scripts/check_changelog.py --mode all`：通过；启动器 PowerShell 语法解析通过。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. 恢复 `globals.css` tokens (15/17/17/19/26/32) 与 body 17px；恢复 `uiPreferences.ts` 5 档 13/16/18/20/22 与 CSS/fallback；登录页 h1 改回 32px；
2. 删除 `DesktopWindowControls.tsx` 与 login 页 header import / 使用；删除 login 页 default credentials 常量 & 初值改回 `""`；
3. `AppSplash.tsx` 初始 phase 改回 boot，去掉 getUser / pathname / localStorage 判断；删除 `AccountSettings.tsx` 开机动画 state / effect / 开关 UI；
4. AccountMenu 退出登录恢复无图标、text-xs block 样式。

## 7. 遗留与下一步

- **安全**：默认账号密码写在前端 fallback，任何访问者都可看到；仅适合本地演示 / 内测。上线前必须移除 `Admin#12345` 回退或改为环境注入且不提交实际密码，并强制修改默认管理员密码。
- AppSplash 登录判断基于 localStorage 缓存用户，不验证 Cookie；若缓存与登录态不一致会多/少播一次开屏（不影响功能）。
- 开机动画开关只存本机 localStorage，不随账号跨设备同步；只在「登录后」设置（登录页无该入口）。关闭后当前已加载页面不会立刻停，下次启动生效。
- 全局字号下调后个别显式固定 px 的页面元素可能仍显大 / 布局空格变化；待逐页目测再微调。侧栏已在上轮缩过。
- 登录页的关闭按钮走 `requestProgramClose`（触发全局凝缩动画），无边框窗口拖动依赖新 header 的 `app-drag-region`；未做多屏 / 高 DPI 实测。
- `DesktopWindowControls` 与 TopBar 现有窗口按钮逻辑有重复（TopBar 仍内联 min/max/close），后续可合并为一个组件。

## 8. 决策记录

- **全局 token 回收到接近 CR-386 之前**：用户连续两轮反馈字体大；只缩侧栏不够，统一缩 tokens 并让阅读默认 13px 与侧栏 13px 一致。
- **默认凭据预填 + 可 env 覆盖**：满足本地不用重复输入；记录安全风险，生产需移除。
- **开机动画开关存 localStorage**：不改数据库 / 接口；属本机显示偏好（与侧栏宽度一致）；默认开启，未登录 / 登录页永远不播。
- **登录判断用 getUser 缓存而非 fetchMe**：避免在 `/` 未登录时触发 fetchMe 的 401 重定向流程，进入登录页更快；边缘不一致记录为遗留。
- **登录页窗口按钮用独立小组件 + 顶部拖拽条**：不改 TopBar 现有实现；Electron 桥存在才显示，普通浏览器无影响。
