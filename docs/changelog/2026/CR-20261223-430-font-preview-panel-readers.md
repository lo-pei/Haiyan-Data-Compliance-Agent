# CR-20261223-430 · 对话字号再收紧、右侧预览去底板、内置 MD/PDF/HTML 阅读与本机 Office 阅读器

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-430 |
| 项目版本 | v0.330.0 → v0.331.0 |
| 变更类型 | fix/feat（对话排版、右侧产物预览、本机阅读器） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端） |
| 关联 CR | CR-424（右侧预览）、CR-428（Markdown/字号） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. 对话字号还是太大；
2. 右侧预览不要底板，否则与左侧对话页隔离感太强；
3. 能否内置 Markdown 阅读形式，并让 docx、pdf、html 等直接使用本机自带的阅读器阅读？

## 2. 字号再次收紧

- 上一版在宽窗口（约 1380 CSS px）下 `xl` 会放大到 16px，仍偏大。
- 本轮整体下调 `FONT_SIZE_PX` 的视口比例与上限：
  - sm `clamp(11px, 0.82vw, 12px)`
  - md `clamp(12px, 0.88vw, 12.5px)`
  - lg `clamp(12px, 0.92vw, 13px)`
  - xl `clamp(12.5px, 0.95vw, 13.5px)`（当前账号偏好）
  - xxl `clamp(13px, 1vw, 14.5px)`
- 回答 Markdown 行高 `1.72 → 1.65`，段落间距 `0.55em → 0.5em`，在缩小字号的同时保持阅读密度。
- 实测（`Emulation` 1380×800、DPR=1）：
  - `--chat-font-size = clamp(12.5px, 0.95vw, 13.5px)`；
  - 回答段落 / 列表字号 **13.11px**（上一版 16px），行高 21.63px；
  - 右侧 Markdown 预览同为 13.11px。
- 窗口继续放大时最大 13.5px；切回默认档最大 12.5px，可在个性化中选择更小档。

## 3. 右侧预览去底板

- 宽屏（`lg` 及以上）下产物预览侧栏不再使用卡片底板：
  - 移除 `bg-white`、`border`、`rounded-card`、`shadow-card`；
  - 内容区由 `bg-[#fbfbfa]` 改为透明；
  - 头部与底部在宽屏去掉分隔线，只保留标题、操作按钮与轻量「产出预览 / 用本机阅读器打开」信息；
  - 移除侧栏内重复的文件绝对路径行（路径保留在标题 tooltip 与全屏预览中）。
- 窄屏（`<lg`）仍保留浮层卡片，避免覆盖对话时文字不可读。
- 实测（1380 宽）：侧栏 `background-color: rgba(0,0,0,0)`、`border-top-width: 0px`、`box-shadow: none`，内容区透明；截图确认右侧 Markdown 直接落在页面底色上，不再出现独立白色底板。

## 4. 内置阅读器与 Markdown 阅读

### 4.1 内置 Markdown 阅读

- 右侧预览与全屏预览中的 `.md / .markdown / .mdx` 产出不再以 `<pre>` 原样显示，改为复用 `KnowledgeMarkdown`：
  - 标题、段落、无序/有序列表、加粗、代码、引用、表格等按阅读排版展示；
  - 与对话回答共用 `assistant-markdown` 字号/行高；
  - 若产出仅含 `path` 没有 `content`，通过产物文件接口读取文本后再渲染。
- 实测现有 `回答文档.md`：`strong=6`、`li=6`，右侧直接呈现格式化回答，而非 Markdown 源码。

### 4.2 内置浏览器/PDF 阅读

- **HTML**：继续使用应用内 iframe 阅读：
  - 有 `content` 时用 `srcDoc` 沙箱渲染；
  - 只有本地文件时通过产物文件接口加载。
- **PDF**：使用 Electron/Chromium 内置 PDF 阅读器（iframe 指向产物文件接口）直接预览，去掉 iframe 边框与圆角，贴合无底板侧栏。
- **图片**：直接按比例显示。
- **文本/代码类内容**：保留等宽/预格式文本阅读。

### 4.3 本机 Office 阅读器

- 新增预览类型识别（按文件名/路径扩展名）：
  - Office/文档类：`doc`、`docx`、`xls`、`xlsx`、`ppt`、`pptx`、`rtf`、`odt`、`ods`、`odp`；
  - 其余未知本地文件同样走本机阅读器。
- Office 类型不放进 iframe，而是显示文件卡片：
  - 文件类型（如「DOCX 文档」）与说明；
  - 主按钮「用本机阅读器打开」→ 通过 Electron preload 的 `idcaDesktop.openPath` 调用系统默认应用（Word / WPS / Excel / PowerPoint 等）；
  - 显示本机文件路径。
- 所有「用默认应用打开」文案统一改为「用本机阅读器打开」；产物卡片上的快捷打开图标同样走本机阅读器。
- 实测临时产物：
  - HTML → `iframe[srcDoc]` 正常；
  - DOCX → 显示本地阅读卡片、「用本机阅读器打开」按钮与路径，未生成 iframe；
  - PDF → iframe 指向产物文件接口；
  - 测试完成后已恢复原会话 reply 并删除临时 HTML/DOCX/PDF 文件。

## 5. 验证

- `npx tsc --noEmit`：通过。
- CDP / 截图实测：
  - 1380×800 视口下回答字号 13.11px、行高 21.63px；
  - 右侧侧栏透明、无边框/阴影，Markdown 正常渲染（strong=6、li=6）；
  - HTML/DOCX/PDF 三种产物的预览分支符合预期；
  - 现有 `回答文档.md` 预览截图确认右侧不再有白色底板，与左侧页面融为一体。
- 数据清理：`assistant_runs.reply` 已从备份恢复；`preview-test.html/.pdf/.docx` 已删除；当前仅保留原「回答文档.md」产物。

## 6. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `apps/web/src/app/page.tsx`（ArtifactPreviewBody、本机阅读器卡片、右侧侧栏透明化、文案）、`apps/web/src/lib/uiPreferences.ts`（字号映射）、`apps/web/src/app/globals.css`（Markdown 行高/间距） |
| 后端 / DB | 否 | 复用现有产物文件接口与 `openPath` 桌面桥；测试用 DB 变更已恢复 |
| 配置 / 依赖 | 否 | 无新增依赖 |

## 7. 遗留

- 当前助手只自动生成 `.md` 回答产物；docx/pdf/html 预览分支已就绪，后续若接入这些类型的产出会直接生效。PDF 预览依赖 Electron 内置 PDF 阅读器，损坏/空 PDF 会显示其自身错误页。
- Markdown 预览与对话共用 `--chat-font-size`；若后续希望预览单独用更小字号，可再拆分变量。
