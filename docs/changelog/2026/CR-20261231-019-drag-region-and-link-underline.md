# CR-20261231-019 · 拖动区豁免清单补全与回答区链接装饰线自适应

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-019 |
| 项目版本 | v0.407.15 → v0.407.16 |
| 变更类型 | fix（审核报告 medium #45、#49） |
| 日期 | 2026-12-31 |
| 责任人 | C（前端与设计规范维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-401（拖动区首次落地）、CR-20261227-002（焦点可见性）、CR-20261227-004（链接下划线首修），审核报告 medium #45 / #49 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

本批处理审核报告里同属 `apps/web/src/app/globals.css` 的两条 medium：

### #45 · `.app-drag-region` 的 `no-drag` 豁免清单不完整

`apps/web/src/app/globals.css:125-130`（修改前为 144–154 行）只对 `button`、`a`、`input`、`select`、`textarea`、`[role="button"]`、`[role="menu"]`、`[role="menuitem"]`、`[contenteditable="true"]` 恢复 `-webkit-app-region: no-drag`，其余元素一律继承父级的 `drag`。

Chromium 中 `-webkit-app-region` 是**继承属性**（本批已用真实浏览器实测确认：拖动区内的普通 `<div>` 计算值仍为 `drag`），所以在 Electron 无边框窗口里，拖动区内只要放了下面这类元素，点击会被「拖动窗口」吞掉、控件无法操作：

- `<label>`（点标签切换复选框/滑块）
- `<summary>`（原生 `<details>` 折叠标题；项目 `@layer base` 本就给 `summary` 设了 `cursor: pointer`，说明它是被当作交互用的）
- `role="tab"` / `role="switch"` / `role="checkbox"` / `role="radio"` / `role="option"` 等自绘控件
- `audio[controls]` / `video[controls]`
- 带 `tabindex` 的可聚焦容器

现有两处拖动区（`components/TopBar.tsx:289`、`app/login/page.tsx:57`）目前恰好只放了 `button`，所以还没暴露问题；但这是**「以后一定会踩」的隐性规则**：新增控件时没人会想到要先回 `globals.css` 补一条选择器。

目标：把豁免清单收敛成一份「可交互元素 + 可交互 ARIA 角色」的完整集合，新增控件一般不再需要回来补选择器。

### #49 · 回答区链接与正文同色、preflight 重置下划线

`apps/web/src/app/globals.css:844-847`（修改前为 862–868 行）的 `.assistant-markdown a` 用 `color: var(--ink)` 与正文同色，而 Tailwind preflight 有 `a { text-decoration: inherit }`，链接会完全无法识别。

本批复核：该缺陷已在 [CR-20261227-004](CR-20261227-004-frontend-a11y-layout.md) 用 `text-decoration: underline` + `text-underline-offset: 2px` 修复，当前代码确实带下划线（WCAG 1.4.1 的「不依赖颜色区分」已满足），**不属于未修项**。但当时写的 `text-decoration-color: rgba(123, 130, 138, 0.55)` 是**写死的浅灰**：

- 浅色主题白底上混合后约 `#d0d3d6`，下划线淡到几乎看不见；
- 深色主题 `#1c1c1c` 底上混合后约 `#4b4f53`，与背景糊在一起。

目标：把装饰线改为按当前文字色的半透明（`color-mix(in srgb, currentColor 45%, transparent)`），深浅主题都可见，同时保持「回答一律黑白灰」的设计口径。

**范围边界**：只改 `globals.css` 两处规则（拖动区豁免 + 回答区链接装饰线），不动任何组件、不加新类名、不改 `.app-drag-region` 的使用位置与 Electron 主进程行为。

## 2. 实现

### 2.1 `apps/web/src/app/globals.css` · 拖动区豁免（#45）

原来 11 个逗号分隔的独立选择器，改为一条 `.app-drag-region :is(…)` 分组：

```css
.app-drag-region
  :is(
    a, area, button, input, select, textarea, label, summary,
    audio[controls], video[controls],
    [contenteditable]:not([contenteditable="false"]),
    [tabindex]:not([tabindex="-1"]),
    [role="button"], [role="link"], [role="checkbox"], [role="radio"],
    [role="switch"], [role="tab"], [role="menuitem"], [role="menuitemcheckbox"],
    [role="menuitemradio"], [role="option"], [role="slider"], [role="spinbutton"],
    [role="combobox"], [role="textbox"], [role="searchbox"], [role="menu"],
    [role="listbox"], [role="tree"], [role="treeitem"], [role="grid"],
    [role="dialog"], [role="alertdialog"]
  ) {
  -webkit-app-region: no-drag;
}
```

关键取舍：

- `[contenteditable="true"]` 放宽为 `[contenteditable]:not([contenteditable="false"])`，覆盖 `contenteditable=""`（等价 `true`）与 `plaintext-only`。
- 新增 `[tabindex]:not([tabindex="-1"])`：兜住所有「可聚焦但非原生控件」的元素；`-1` 是脚本聚焦、不参与 Tab，保持可拖动。
- 新增 `audio[controls]` / `video[controls]`：无 `controls` 时不带交互，保持可拖动。
- 补 `role="link"` / `checkbox` / `radio` / `switch` / `tab` / `menuitemcheckbox` / `menuitemradio` / `option` / `slider` / `spinbutton` / `combobox` / `textbox` / `searchbox` 与容器类角色 `listbox` / `tree` / `treeitem` / `grid` / `dialog` / `alertdialog`。
- 具体度从 `(0,1,1)` 变为 `(0,2,0)`（`@app-drag-region` + `:is()` 取参数最高值 `[role=…]` 的属性选择器），仍低于任何 `!important`，且 `.app-drag-region { drag }` 依旧是 `(0,1,0)`，覆盖关系不变。

### 2.2 `apps/web/src/app/globals.css` · 回答区链接（#49）

```css
.assistant-markdown a {
  color: var(--ink);
  text-decoration: underline;
  text-decoration-thickness: 1px;
  text-underline-offset: 2px;
  text-decoration-color: color-mix(in srgb, currentColor 45%, transparent);
}
```

`currentColor` 取 `color: var(--ink)`，因此浅色主题得到 `#242424 @45%`、深色主题得到 `#ececeb @45%`，两类主题都不会出现「隐形下划线」。`color-mix` 在项目内已有先例（`.app-main thead`、`::selection`），无需新增依赖。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 仅 `apps/web/src/app/globals.css` 两条规则 |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无（拖动区仅影响 Electron 窗口拖拽交互） |
| 审计 | 否 | 无 |
| 视觉 | 轻微 | 只有回答区链接下划线颜色变深/变亮，其余元素外观不变 |

## 4. 兼容性与迁移

- 无数据库、接口或构建配置迁移；`globals.css` 由 Tailwind 构建时原样产出，` :is()` 与 `color-mix()` 目标浏览器为项目既有的 Chromium / Safari 新版本，与现有 `color-mix` 用法一致。
- `.app-drag-region` 的 HTML 用法不变（仍是父容器加类、交互元素自动豁免），存量两个拖动区（`TopBar.tsx`、`app/login/page.tsx`）行为不变。
- 普通浏览器不受影响：`-webkit-app-region` 只在 Electron 壳内生效。
- 回滚：`git checkout -- apps/web/src/app/globals.css`（或按 §6 反向还原两段规则）。

## 5. 验证方式与结果

用「Tailwind 实际编译产物 + 真实 Chrome 计算样式」验证，而不是只看源码：

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 静态：编译产物含 drag 与 `:is()` 豁免 | `postcss` + `@tailwindcss/postcss`（Tailwind 4.3.5）编译 `globals.css`，正则检查产物 | **10/10 通过**：`.app-drag-region { drag }`、`:is(...)` 豁免、`label`、`summary`、`[role="tab"]`、`[role="switch"]`、`audio[controls]`、`[tabindex]:not([tabindex="-1"])`、旧逐条清单已消失、链接规则使用 `color-mix` |
| 运行时：拖动区内交互元素 | Puppeteer + 真实 Chrome（headless，`file://` 加载内联编译产物的页面，`getComputedStyle` 读 `-webkit-app-region`） | `CSS.supports('-webkit-app-region','drag')=true`；拖动区 `drag`；`button`/`a`/`input`/`label`/`summary`/`[role=tab]`/`[role=switch]`/`audio[controls]`/`[tabindex=0]` **9/9 为 `no-drag`**；普通 `<div>` 与 `[tabindex="-1"]` 仍继承 `drag`（符合预期，也证实该属性在 Chromium 中确实继承） |
| 运行时：链接装饰线 | 同探针，浅色与 `data-theme="dark"` 各取一次 `text-decoration-color` | 浅色 `color(srgb 0.141176 0.141176 0.141176 / 0.45)`（= `#242424` 45%）、深色 `color(srgb 0.92549 0.92549 0.921569 / 0.45)`（= `#ececeb` 45%）；两者均与文字色不同且随主题变化；`text-decoration-line=underline` |
| 控制台 | 同探针收集 `console` error 与 `pageerror` | 0 条 |
| 类型检查 | `apps/web` 下 `npx tsc --noEmit` | 退出码 0 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.16、head 0101） |

未覆盖：未在真实 Electron 无边框窗口里用鼠标拖拽/点击新增的 `label`、`summary` 控件（本机未启动 Electron 图形环境；Chromium 计算值已验证属性正确），未运行 `next build`（仓库约定避免重型构建）。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/src/app/globals.css`；或手工把 `:is(...)` 分组还原为原来 11 条 `.app-drag-region <元素>` 选择器，并把 `.assistant-markdown a` 的 `text-decoration-color` 改回 `rgba(123, 130, 138, 0.55)`、删除 `text-decoration-thickness`。
2. 版本与记录：四处版本号回退到 `0.407.15`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，并重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤（未改模型、迁移或接口）。

## 7. 遗留与下一步

- 审核余量（本批后）：medium 约 10 / low 约 10。
- 下一批候选：medium #51/#52/#53 等桌面壳项已复核（CR-20261231-012），#45/#48/#49 已清；剩余 medium 主要是脚本/测试与预览页相关条目，建议下一批按报告表格顺序挑出仍未处置的编号继续核对（部分条目可能已被前置 CR 覆盖，需要像 #49 一样先复核再决定是否动手）。
- `app/login/page.tsx` 的拖动区与 `TopBar.tsx` 目前只有 `button`，本批未新增实际控件，因此**运行时行为的变化只有在未来往拖动区加 `label`/`summary`/自绘控件时才会体现**；建议后续在拖动区内新增交互元素时直接依赖本规则，不再单独加 `no-drag`。
- P1-B 仍余：站外通知投递、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **用 `:is()` 一份名单而不是继续逐条追加**：逐条写选择器时，每新增一种控件都要改 CSS，且没有明显信号提示「漏了」；`:is()` 分组让豁免集合在一处可读、可评审。
2. **不用 `[tabindex]` 全量匹配**：`tabindex="-1"` 是脚本聚焦用的，元素本身不参与 Tab、也不需要点击豁免；全量匹配会把一些纯做滚动锚点的容器也设成 `no-drag`，反而让顶栏出现「拖不动的缝」。因此用 `:not([tabindex="-1"])`。
3. **保留 `a` 不改为 `a[href]`**：项目里有 `<a>` 靠 `onClick` 触发（如快捷入口），无 `href` 也应可点击；漏掉会造成「点了没反应」的隐性缺陷。
4. **`#49` 记为「复核已修 + 强化」而不是重复修复**：报告条目与 CR-20261227-004 的修复范围重叠，如实记录「下划线已在上一 CR 修好」比再宣称修一次更可靠；本批真正补的是「装饰线写死浅灰」这一未被覆盖的缺陷。
5. **装饰线用 `currentColor` 而不是换一个固定深灰**：固定色在两种主题下必有一种不合适；`currentColor` 让装饰线自动跟随 `--ink`，与「回答一律黑白灰」的口径一致，也不需要新增 token。
