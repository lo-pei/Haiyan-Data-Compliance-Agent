# CR-20261222-388 · 深色主题顶栏菜单 hover 闪白、文字不可见修复

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-388 |
| 项目版本 | v0.303.0 → v0.303.1 |
| 变更类型 | fix（前端：深色主题顶栏菜单 hover 对比度） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验修复 |
| 关联 CR | CR-384（个人设置中心：深色主题 + 硬编码浅灰兜底）、CR-386（顶栏/字号/滚动条）；用户反馈：鼠标放上去闪白，看不见选项的字 |
| Git commit | 见包含此文件的提交 |

## 1. 问题原因

- 深色主题 `html[data-theme="dark"]` 将 `--ink` 设为浅色 `#e8ecf1`，并把部分硬编码浅灰的**静态**类（`.bg-[#e9e8e5]`、`.bg-[#eceae6]` 等）改为深色 `#242b33`；但遗漏了 `hover:bg-[#e9e8e5]` / `hover:bg-[#eceae6]` 等 **hover 变体**。
- `TopBar` 的菜单按钮为 `text-ink-muted hover:text-ink hover:bg-[#e9e8e5]`：深色下 hover 时背景仍是亮色 `#e9e8e5`，文字却是浅色 `#e8ecf1`，于是出现「闪白且看不见文字」；下拉菜单项/其他使用 `hover:bg-[#eceae6]`、`hover:bg-[#f1f0ed]` 的控件也存在同类风险。

## 2. 修复内容

- `apps/web/src/components/TopBar.tsx`：
  - 侧栏开关按钮：`hover:bg-[#e9e8e5]` → **`hover:bg-side-active`**（主题 token：浅色 rgba(0,0,0,.07)，深色 rgba(255,255,255,.1)）；
  - 文件/编辑/视图/帮助按钮：hover 同步改 `hover:bg-side-active`；打开态 `bg-[#e9e8e5]` → **`bg-side-active`**；
  - 快捷键/关于弹窗关闭按钮：`hover:bg-[#eceae6]` → **`hover:bg-side-hover`**；
  - 菜单项保持 `hover:bg-[#f1f0ed]`（CR-384 已有深色兜底）并验证生效。
- `apps/web/src/app/globals.css`：在深色主题兜底中补齐所有常见 hover 硬编码浅灰：
  `.hover:bg-[#eceae6]:hover`、`.hover:bg-[#e9e8e5]:hover`、`.hover:bg-[#e2e0db]:hover`、`.hover:bg-[#f3f2ef]:hover`、`.hover:bg-[#f5f5f4]:hover`、`.hover:bg-white:hover` → 深色背景 `#2d353e`（其余 hover:bg-[#f1f0ed] 已由既有规则设为 `#262d35`）。这同时修复插件页/知识库/个性化弹窗中同类的 hover 闪白。
- 不改布局、字号、滚动条、菜单内容与快捷键；浅色主题 hover 视觉保持相近（使用侧栏 token）。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过。
- Headless Chrome（1440×820；登录后先测浅色，再页面内 `document.documentElement.dataset.theme="dark"` 模拟深色）：
  - 浅色：header bg `rgb(245,245,244)`；hover「文件」后按钮 bg `rgba(0,0,0,0.07)`、color `rgb(20,27,36)`；
  - 深色：header bg `rgb(36,43,51)`；hover「文件」后按钮 bg `rgba(255,255,255,0.1)`（叠在深色 header 上为深灰）、color `rgb(232,236,241)`，文字清晰可见；不再出现亮色 `#e9e8e5`；
  - 深色打开「文件」菜单：菜单 bg `rgb(29,35,42)`、默认项 color `rgb(232,236,241)`；hover「新建对话」后 item bg `rgb(38,45,53)`、color `rgb(232,236,241)`，全部选项可见；
  - 截图 `var` 临时验证（未入仓库）：顶栏「文件」呈深灰高亮，下拉菜单文字/快捷键清晰。

## 4. 回滚方案

`git revert <本次提交>`：恢复 TopBar 的 `#e9e8e5/#eceae6` 硬编码 hover 类，删除 globals 中深色 hover 兜底块；同步版本号/changelog。

## 5. 遗留与下一步

- 深色主题下仍有少量硬编码浅色控件未逐一扫描（本次按 hover 类全局补齐常见色值并验证顶栏/菜单）；如发现其他深色对比度问题，继续按类值补兜底或迁移到语义 token。
- 浅色 hover 背景由 `#e9e8e5` 改为侧栏 token `rgba(0,0,0,.07)`，略透明但观感接近；如需保持原实色，可增加专用语义 token。
- 本提交与并行 CR-387（知识库工具）分开独立提交，CR-387 已先行落库；本次只改 TopBar/globals、版本与文档。
