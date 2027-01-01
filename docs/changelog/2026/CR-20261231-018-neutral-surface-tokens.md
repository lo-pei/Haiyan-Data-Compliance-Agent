# CR-20261231-018 · 浅灰中性面 token 化与深色兜底清单清理

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-018 |
| 项目版本 | v0.407.14 → v0.407.15 |
| 变更类型 | refactor / maintainability（审核报告 medium #48：`globals.css` 深色兜底依赖手写转义的 Tailwind 任意值类清单） |
| 日期 | 2026-12-31 |
| 责任人 | C（前端与设计规范维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-387（hover 态深色兜底）、CR-20261227-004（前端可访问性），审核报告 medium #48 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核 medium #48 指出：`apps/web/src/app/globals.css` 用一段**手写转义的 Tailwind 任意值选择器清单**（如 `html[data-theme="dark"] .bg-\[\#f1f0ed\]`）给组件里硬编码的浅灰背景做深色兜底，要求清单与组件源码保持同步（审核报告行号为 `702-709`，实际代码块位于修改前的 724–745 行）。

问题在于：

1. 组件每新增一个 `bg-[#xxxxxx]` 浅色面，就必须记得回到 `globals.css` 追加一条转义选择器，否则深色主题会静默漏兜（亮块 / 闪白）。
2. 清单里 `#e9e8e5`、`#e2e0db`、`#f3f2ef` 三组规则在组件中已无任何使用，属于死规则。
3. 转义类选择器可读性差，且与 Tailwind 的 `@theme inline` 色彩体系割裂。

目标：把清单覆盖的浅灰中性面收敛为**主题变量驱动的语义 token**，组件改用普通 Tailwind 工具类（`bg-soft` / `bg-chip` / `hover:bg-chip-hover` / `bg-surface`），随后删除整段手写转义清单，让深色主题由 `:root` 与 `html[data-theme="dark"]` 的变量自动切换。

**范围边界**：只迁移旧清单明确覆盖的类（`#f1f0ed`、`#eceae6`、`#f5f5f4`、裸露的 `bg-white` 及对应 `hover:` 变体）。语义色、主题预览色块、深色提示条（`#1f1f1f`）、骨架/滑块/进度条颜色、半透明白（`bg-white/15`）均不改；旧清单未覆盖的其他浅色（`#f4f3f0`、`#f7f6f4`、`#e9e7e3`、`#d9dee5`、`#fff1ee` 等）不在本批范围，记入遗留。

## 2. 实现

### 2.1 `apps/web/src/app/globals.css`

- `@theme inline` 新增（位于 `--color-danger` 之后）：
  - `--color-soft: var(--soft);`
  - `--color-chip: var(--chip);`
  - `--color-chip-hover: var(--chip-hover);`
  - 附注释说明浅灰中性面统一走 token，组件不要再写任意十六进制背景类。
- `:root` 新增：`--soft: #f1f0ed; --chip: #eceae6; --chip-hover: #eceae6;`
- `html[data-theme="dark"]` 新增：`--soft: #303030; --chip: #282828; --chip-hover: #333333;`
- 删除原 724–745 行的整段手写转义选择器清单（含注释），改为一行说明性注释；保留相邻的 `html[data-theme="dark"] .border-line { border-color: var(--line); }`（非任意值清单，且中的 `--line` 本身已是深色变量）。

### 2.2 组件替换（9 个文件）

| 旧类 | 新类 | 浅色 | 深色（旧 → 新） | 处数 |
| --- | --- | --- | --- | --- |
| `hover:bg-[#f1f0ed]` | `hover:bg-soft` | `#f1f0ed` 不变 | `#303030` → `#303030` | 28 |
| `bg-[#f1f0ed]` | `bg-soft` | `#f1f0ed` 不变 | `#303030` → `#303030` | 5 |
| `bg-[#eceae6]` | `bg-chip` | `#eceae6` 不变 | `#282828` → `#282828` | 5 |
| `hover:bg-[#eceae6]` | `hover:bg-chip-hover` | `#eceae6` 不变 | `#333333` → `#333333` | 5 |
| `bg-[#f5f5f4]` | `bg-chip` | `#f5f5f4` → `#eceae6`（极微变深） | `#282828` 不变 | 1 |
| 裸 `bg-white` | `bg-surface` | `#ffffff` 不变 | `#282828` → `#242424`（与 `--surface` 一致） | 15 |

涉及文件（均按类名精确匹配，`replace_all`）：

- `apps/web/src/app/page.tsx`（`hover:bg-soft` / `bg-soft` / `bg-chip` / `bg-surface`：18 / 2 / 3 / 7）
- `apps/web/src/app/plugins/page.tsx`（`hover:bg-chip-hover` / `bg-soft` / `bg-chip` / `bg-surface`：3 / 1 / 1 / 1）
- `apps/web/src/app/preferences/page.tsx`（`bg-chip` / `hover:bg-soft` / `bg-surface`：1 / 1 / 1）
- `apps/web/src/components/AccountSettings.tsx`（`hover:bg-soft` / `bg-surface`：1 / 3）
- `apps/web/src/components/AppShell.tsx`（`hover:bg-soft` 9 / `hover:bg-chip-hover` 1）
- `apps/web/src/components/KnowledgeHub.tsx`（`hover:bg-chip-hover` 1）
- `apps/web/src/components/LawLibraryView.tsx`（`bg-soft` 1）
- `apps/web/src/components/ModelUsageSettings.tsx`（`bg-chip` 1）
- `apps/web/src/components/TopBar.tsx`（`hover:bg-soft` / `bg-soft`：1 / 1）

明确保留：

- `components/TooltipHint.tsx` 的 `bg-white/15` 与 `components/LawLibraryView.tsx` 的 `hover:bg-white/15`（半透明高光，不是实色浅面）。
- `preferences/page.tsx` 的主题预览块（`bg-[#1c1c1c]` / `bg-[#ffffff]` / `bg-[#ededec]` / `bg-[#252525]`）。
- `AppShell.tsx` 深色提示条 `bg-[#1f1f1f]`、`AccountSettings.tsx` `bg-[#05070a]`、`page.tsx` 的橙色确认按钮/滑块/骨架/滚动条蓝色等语义与控件色。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/src/app/globals.css` + 9 个前端 TSX（仅 className 字符串） |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无（Tailwind 构建时按源码扫描生成工具类） |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无 |
| 视觉 | 轻微 | 两处非等价映射：浅色 `bg-[#f5f5f4]`→`bg-chip`（`#eceae6`）、深色裸 `bg-white`→`bg-surface`（`#282828`→`#242424`）；其余浅/深值完全一致 |

## 4. 兼容性与迁移

- 无数据库或接口迁移；`@theme inline` 的 `--color-*` 会随 Tailwind 编译生成 `bg-soft` / `bg-chip` / `hover:bg-chip-hover` 等工具类，已通过 Tailwind 4.3.5 实际编译验证。
- 深色主题切换仍由 `html[data-theme="dark"]` 上的 CSS 变量完成，不依赖 `data-accent` 等其它属性；新 token 与既有 `--surface` / `--accent-weak` 并列，互不覆盖。
- 采用 `<html data-theme="dark">` 切换的现有逻辑不变；首帧由 `BOOT_SCRIPT` 写入的主题属性照常生效。
- 回滚：反向替换上述 6 类 className 并恢复 `globals.css` 的清单块与变量（见 §6）。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 旧类残留扫描 | Python 正则扫描 `apps/web/src/**/*.{tsx,ts,css}`：`(hover:)?bg-[#f1f0ed|eceae6|f5f5f4|e9e8e5|e2e0db|f3f2ef]`、裸 `bg-white`、`hover:bg-white` | **0 处**；`globals.css` 中旧转义规则行 **0 行** |
| 新 token 类计数 | 同扫描统计 `(hover:)?bg-(soft|chip-hover|chip)` | `hover:bg-soft` 28、`bg-soft` 5、`bg-chip` 6、`hover:bg-chip-hover` 5，与旧类逐项可对账（`bg-chip` 含原 `bg-[#f5f5f4]` 1 处） |
| 半透明背景保留 | 扫描 `bg-white/` | 仍为 2 处（`TooltipHint.tsx:20`、`LawLibraryView.tsx:1933`），未被误替换 |
| Tailwind 实际编译 | `postcss` + `@tailwindcss/postcss`（Tailwind 4.3.5）编译 `globals.css`，检查生成的工具类与变量 | **9/9 通过**：`.bg-soft` / `.bg-chip` / `.hover\:bg-soft:hover` / `.hover\:bg-chip-hover:hover` 分别输出 `var(--soft)` / `var(--chip)` / `var(--soft)` / `var(--chip-hover)`；`:root` 与 `html[data-theme="dark"]` 的 `--soft` / `--chip` / `--chip-hover` 值正确；编译结果不含旧转义规则；输出 114,129 bytes |
| 类型检查 | `apps/web` 下 `npx tsc --noEmit` | 退出码 0 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.15、head 0101） |

未覆盖：未启动真实前后端在浏览器里对受影响的 9 个页面逐一截图比对深浅色视觉（仅做了源码扫描 + Tailwind 编译 + 类型检查）；未运行 `next build`（仓库约定避免重型构建）。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/src/app/globals.css apps/web/src/app/page.tsx apps/web/src/app/plugins/page.tsx apps/web/src/app/preferences/page.tsx apps/web/src/components/AccountSettings.tsx apps/web/src/components/AppShell.tsx apps/web/src/components/KnowledgeHub.tsx apps/web/src/components/LawLibraryView.tsx apps/web/src/components/ModelUsageSettings.tsx apps/web/src/components/TopBar.tsx`（或反向替换 6 类 className 并恢复清单块）。
2. 版本与记录：四处版本号回退到 `0.407.14`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，并重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤（未改模型、迁移或接口）。

## 7. 遗留与下一步

- 审核余量（本批后）：medium 约 11 / low 约 10。
- 下一批候选：medium #45（`.app-drag-region` 的 `no-drag` 豁免列表不完整，缺 `label` / `summary` / `[role="tab"]` / `audio[controls]` 等可交互元素，需逐项确认）；medium #49（`.assistant-markdown a` 链接色与下划线；当前代码已有 CR-20261227-004 的下划线修复，需先复核是否已覆盖或仍需加强）。
- 本批未纳入的旧清单外浅色仍在深色主题下按原值显示：`ModelUsageSettings.tsx` 的 `bg-[#f4f3f0]`（分段控件容器）与 `hover:bg-[#fff1ee]`（危险按钮 hover）、`AppBackgroundSettings.tsx` 的 `bg-[#f7f6f4]`（选中卡）、`page.tsx` 的 `hover:bg-[#f7f6f4]`（产出预览工具条 hover）、`AccountSettings.tsx` 的 `bg-[#e9e7e3]`（头像裁剪圆底）、`KnowledgeHub.tsx` 的 `bg-[#d9dee5]`（开关关闭轨）。其中 hover 类在深色下可能仍会闪亮，建议后续单独评估是否纳入 `--soft` / `--chip` 或新增语义 token。
- P1-B 仍余：站外通知投递、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **用 token 取代转义清单，而不是继续维护清单**：清单一词两头改、容易漏；token 把深浅色差异收在主题变量层，组件只写语义类名，新增元素不会再静默漏兜。
2. **保留 `--chip-hover` 独立变量**：浅色下 `--chip` 与 `--chip-hover` 同为 `#eceae6`，但深色下分别是 `#282828` 与 `#333333`（旧清单的 hover 规则刻意更亮一档），合并会让 hover 反馈在深色下消失。
3. **`-soft` / `-chip` 命名**：沿用项目中性面的语感（soft=选中/浮层底色，chip=徽标/控件底色），与语义色 `--accent-weak`、`--surface` 并列，不引入具象品牌名。
4. **裸 `bg-white` 改用 `bg-surface`**：浅色下完全等价，深色下由 `#282828` 收口到既有 `--surface`（`#242424`），不再需要专门为 `bg-white` 保留特例；半透明白（`bg-white/15`）保持不动。
5. **`#f5f5f4` 并入 `bg-chip`**：旧清单把它与 `#eceae6` 同归 `#282828` 深色组；浅色从 `#f5f5f4` 变为 `#eceae6` 仅 1 处代码块背景，视觉差异极微，不值得为单处再增一个 token。
6. **不新增源码守卫测试**：任何「禁止 `bg-[#...]`」的扫描都需要维护例外白名单（主题预览、深色提示、语义色、滑块等），会重新制造本 CR 要消除的双向维护；改为在 `@theme inline` 的 token 注释里写明约定，并在 CR 留痕。
