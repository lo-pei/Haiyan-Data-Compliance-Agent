# CR-20261220-337 · 对话输入框复刻 Codex（去焦点黑框 + 选择项目文件夹）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261220-337 |
| 项目版本 | v0.286.2 → v0.286.3 |
| 变更类型 | fix（前端体验：输入框样式与项目选择） |
| 日期 | 2026-12-20 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-336（开始窗口极简化）；用户反馈：输入框聚焦出黑框、布局难看、缺 Codex 的「选择本地文件夹开展项目」按钮，要求完全复刻 Codex |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-336 的输入框是把 textarea + 外部圆形按钮直排；聚焦时全局 `:focus-visible`（未分层）盖过 Tailwind `outline-none`，出现矩形黑框；也缺少 Codex 输入框底部的项目选择按钮。

## 2. 变更内容

- **去焦点黑框**：textarea 加内联 `outline: none`（内联样式优先级高于全局 `:focus-visible`），聚焦不再出现矩形框；外框用 `focus-within:border-ink/25` 做柔和聚焦态。
- **复刻 Codex 输入框布局**：大圆角白框（`rounded-[26px]` + `border-line` + `shadow-card`）——上部 textarea（`rows=2`，可增高），底部工具条：左「选择项目文件夹」胶囊按钮（文件夹图标）、右圆形 ↑ 发送键（禁用时浅灰底）。
- **选择本地文件夹**：优先 `window.showDirectoryPicker({mode:"read"})`（Chrome/Edge，仅取文件夹名，不读不传任何文件）；不支持时回退 `<input type=file webkitdirectory>` 取顶层目录名。选中后按钮显示文件夹名（`title` 注明「仅记录文件夹名，不上传任何文件」）。

## 3. 影响范围

仅 `apps/web/src/app/page.tsx`；无接口/数据变化。回滚 revert。

## 4. 验证方式与结果

- `npx tsc --noEmit` 通过；
- 实机：聚焦 textarea 计算 `outline-style: none`；按钮为「选择项目文件夹」与「↑」；
- 后端未改动（813 passed + 6 skipped）。

## 5. 回滚方案

revert 本 CR。

## 6. 遗留与下一步

- 所选文件夹仅作项目名上下文展示，暂不把文件夹内容接入后续流程（文档上传仍走 `/workbench`）；
- 浏览器沙箱拿不到本地绝对路径，只能拿到目录名；
- 模型选择器（Codex 有）本产品不适用（意图路由是确定性规则），未画。

## 7. 决策记录

- **内联 outline:none 而非改全局 `:focus-visible`**：全局焦点环是键盘可达性的规范（DESIGN §7），只对对话输入框单点豁免；`focus-within` 边框变化保留可见聚焦反馈。
- **showDirectoryPicker + webkitdirectory 回退**：前者体验最像 Codex，后者保证任何环境都能选目录。