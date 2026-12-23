# CR-20261223-404 · Electron 初始窗口改为紧凑 900×560（居中、不自动最大化、桌面断点降至 880px）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-404 |
| 项目版本 | v0.310.0 → v0.310.1 |
| 变更类型 | fix（桌面窗口默认尺寸 / 小窗口桌面布局断点） |
| 日期 | 2026-12-23 |
| 责任人 | A（桌面体验） |
| 关联里程碑 | M1 内测 · 桌面软件版 |
| 关联 CR | CR-399（Electron 原生壳）、CR-401（无边框 / 自定义窗口控制）、CR-402（海晏图标）、CR-403（登录页窗口按钮） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户反馈：软件版在未手动放大、未点击最大化时，初次打开占用屏幕比例过大、高度也很大；希望默认是一个很小巧的窗口。

原 `desktop/main.cjs` 初始 `width: 1320, height: 900, minWidth: 1024, minHeight: 680`；在 1536×864 屏幕上窗口接近铺满（约 1481×824 物理像素），高度也超过可用高度。

## 2. 变更内容

### 2.1 `desktop/main.cjs` 初始窗口

| 参数 | 旧 | 新 |
| --- | --- | --- |
| width | 1320 | **900** |
| height | 900 | **560** |
| minWidth | 1024 | **860** |
| minHeight | 680 | **500** |
| center | 未指定 | **true**（主屏工作区居中） |

- 不新增 `maximize()` / 不持久化上次最大化状态：初次打开始终 900×560；手动拖拽 / 点击最大化按钮仍由用户控制。
- 保留 frameless、preload、icon、白底 `#f7f6f4`、自定义窗口按钮等 CR-399/401 行为。

### 2.2 桌面布局断点 1024px → 880px

为让 900px 窗口仍显示桌面侧栏（而非切到移动端菜单），同步降低 shell / 登录页相关 Tailwind 断点：

- `AppShell.tsx`：内容行 `lg:flex-row` → `min-[880px]:flex-row`；移动 header `lg:hidden` → `min-[880px]:hidden`；侧栏 `lg:flex` → `min-[880px]:flex`（内容区 padding 的 lg 保持不动）。
- `TopBar.tsx`：桌面顶部菜单栏 `lg:flex` → `min-[880px]:flex`。
- `login/page.tsx`：`lg:grid-cols-[1.05fr_1fr]` → `min-[880px]:grid-cols-[1.05fr_1fr]`；左侧品牌区 `lg:flex` → `min-[880px]:flex`；右侧移动标题 `lg:hidden` → `min-[880px]:hidden`；标题 `lg:mt-0` → `min-[880px]:mt-0`。
- 其他页面 / 组件的 lg 断点不变；窗口 <880px（最小 860）时既有移动菜单 / 单栏布局仍生效。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `desktop/main.cjs`；`AppShell.tsx` / `TopBar.tsx` / `login/page.tsx` 少量断点类 |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 其他窗口 | 是 | 900–1024px 宽度现在显示桌面侧栏（而不是移动菜单）；最大 / 还原、登录页窗口控制、白底不变 |
| 浏览器视口 | 是（边缘） | 900–1024px 宽浏览器也会使用桌面侧栏 / 双栏登录页（断点共用），需知悉 |

## 4. 兼容性与迁移

- 无迁移。仅影响新启动的 Electron 窗口初始尺寸（已开窗口不热更新；需关闭后从 `海晏.lnk` / `海晏.cmd` 重开）。
- `minWidth 860 / minHeight 500` 允许继续缩小；860–879px 时回落到既有移动菜单布局。
- Edge/Chrome 回退模式的 window-size 仍是 CR-397 的 1320×900（未在 Electron 存在时使用）；如需要 fallback 也紧凑可另行调整。
- 最大化 / 还原状态未持久化，下次启动仍为 900×560。

## 5. 验证方式与结果

- 修改后待重启 Electron 核验初始窗口 bounds（期望约 900×560 居中，物理像素随 DPI 缩放）；待 `npx tsc --noEmit` / `node --check desktop/main.cjs` / `check_changelog.py --mode all` 收尾。
- 未做多分辨率矩阵；按 1536×864 屏幕估算 900×560 逻辑像素约占 59% 宽 / 65% 高（DPI 1.25 下物理约 1014×630，约 66%×73%），比原 1320×900 明显更紧凑。

## 6. 回滚方案

`git revert <本次提交>`；或把 `desktop/main.cjs` width/height/minWidth/minHeight 改回 1320/900/1024/680、移除 `center: true`；把 `AppShell.tsx` / `TopBar.tsx` / `login/page.tsx` 的 `min-[880px]:` 断点改回 `lg:`。

## 7. 遗留与下一步

- 未按屏幕大小自适应（例如 1366×768 上 900×560 仍占一定比例）；如需可后续按 `screen.getPrimaryDisplay().workAreaSize` 计算。
- fallback Edge/Chrome 仍 1320×900。
- 未持久化用户最后窗口大小；每次启动回归 900×560（符合「初次打开很小巧」）。
- 900–1024px 的桌面布局变更为共用 CSS 断点，浏览器窄窗口也会显示侧栏；如不希望可在 AppShell 外优先判断窗口宽度 / 单独媒体查询。

## 8. 决策记录

- **900×560**：在保留桌面侧栏（改小断点到 880px）的前提下尽量紧凑；高度从 900 大降到 560。
- **断点 1024→880**：否则 900px 会因 Tailwind `lg` 默认 1024 切换成移动端，侧栏消失；只改 AppShell / TopBar / 登录页相关类，风险可控。
- **minWidth 860 / minHeight 500**：给用户继续手动缩小留空间；<880 回退移动菜单。
- **不自动最大化**：初始使用 `center: true` 且不调用 maximize；窗口最大化按钮仍由页面自定义窗口控件提供。
