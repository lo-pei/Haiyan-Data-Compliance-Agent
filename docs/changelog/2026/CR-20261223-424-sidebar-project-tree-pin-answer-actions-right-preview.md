# CR-20261223-424 · 侧栏项目树/筛选移除/置顶可见化 + 回答动作精简 + 右侧产出预览

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-424 |
| 项目版本 | v0.324.0 → v0.325.0 |
| 变更类型 | feat/fix（侧栏项目/置顶交互、回答操作区、右侧预览） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联 CR | CR-419/422/423（侧栏、最近、项目对话树） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. 删选项目删掉；
2. 项目大目录不可折叠/展开；项目下的具体项目增加展开关闭按钮；具体项目内可以开启不同对话；鼠标悬停不用展示具体对话内容；
3. 置顶功能没有做；
4. 用量不用加背景色；
5. 有帮助、没有帮助按钮删除；
6. 每次产出的内容可以在右侧有一个预览页面，点击具体产出如 pdf、html 等可在右侧查看；右侧有收缩展开按钮、全局预览按钮。

## 2. 侧栏项目区

- 移除「筛选项目」按钮与筛选输入框；同时移除 `projectFilterOpen`/`projectQuery` 及筛选状态。项目区现在只有「新建项目」+ 按钮。
- 「项目」大目录不可折叠：
  - 移除标题按钮、chevron 与 `projectOpen` 状态；`#sidebar-projects` 始终渲染；
  - 无项目时显示「没有项目」。
- 每个具体项目新增展开/关闭按钮：
  - 行首 chevron 按钮，`aria-expanded` 同步；默认展开，折叠状态存入 `idca.collapsedProjects.v1`；
  - 展开时子对话缩进显示在项目下；折叠时隐藏子对话；
  - 点击项目名仍开启该项目的**新对话**；点击项目内子对话载入历史并保留项目上下文，支持同一项目内多个对话（子行由 `renderSessionRow` 统一承载）。
- 移除会话悬停预览：
  - 删除 `sessionPreview` 状态、定时器、fetch 缓存、`scheduleSessionPreview`/`clearSessionPreview`、`getAssistantSession` 预览请求及全局 tooltip；
  - 不再因鼠标悬停加载或展示对话正文；保留 `title` 原生标题。
- 最近只保留纯聊天（沿用 CR-423 的过滤），项目会话只在项目节点下。
- CDP 实测：
  - 页面无「筛选项目」按钮；「项目」标题不是按钮；
  - 临时项目会话出现项目下，相对时间显示「2分钟」；
  - 点击项目展开按钮 → 子会话隐藏且 `aria-expanded=false`；再点恢复；
  - 鼠标悬停项目会话 650ms 无预览 tooltip；临时项目会话已清理。

## 3. 置顶

- 之前置顶入口仅右键菜单且行内无任何状态，用户无法确认是否生效；现增强为显式可操作：
  - 项目行、会话行（最近 + 项目子对话）右侧增加 pin 按钮：悬停/聚焦显示；已置顶常显实心 pin；`aria-pressed` 反映状态；点击即切换 `togglePinned`；
  - 已置顶项目/会话仍由 `orderWithPins` 排在最前（项目区与最近/项目子列表）；
  - 原有右键「置顶/取消置顶」保留；
  - 现有用户已置顶的两条最近会话现在显示 pin 图标，位置在最近列表最前。
- CDP 实测：临时项目会话 pin 按钮 `置顶 … → 取消置顶 …`，`aria-pressed=true`，取消后恢复。

## 4. 回答操作区

- 删除「有帮助 / 没有帮助」按钮及 `feedback` state；保留复制、分享、用量、实际耗时、时间。
- 用量由灰色胶囊改为无背景纯文本（保留圆柱图标与 tooltip），即「用量 1.9K tok」不再有 `bg-[#f1f2f4]`/圆角底。

## 5. 右侧产出预览

### 5.1 前端

- 点击「本次产出」文件卡片不再弹居中模态，而是打开右侧预览面板：
  - `artifactPreview`（当前文件）、`artifactPanelCollapsed`、`artifactGlobalPreview` 三个状态；
  - 宽屏（lg+）为左右分栏：聊天列 `flex-1` + 预览列 `340px`（xl `420px`）；窄屏预览列固定覆盖在右侧；收起后聊天恢复 760px 居中，右侧保留悬浮展开按钮组；
  - 面板结构：标题/文件名 + 路径、收起按钮、**全局预览**按钮、关闭按钮；正文预览区；底部「用默认应用打开」；
  - 折叠时显示悬浮按钮：展开预览、全局预览、关闭预览；
  - 全局预览按钮打开全屏预览覆盖层（`aria-label="全局预览产出文件"`），含「收起全局预览」「用默认应用打开」「关闭产出预览」；
  - 保留原有产出卡片外开按钮（默认应用）与收藏。
- 预览类型支持（新增 `ArtifactPreviewBody`）：
  - Markdown/文本：展示 `artifact.content`；
  - HTML：有 content 用 `srcDoc` iframe（`sandbox=""`）；否则走后端文件 URL iframe；
  - PDF：iframe 加载后端文件 URL；
  - 图片（png/jpg/jpeg/webp/gif/svg）：`<img>` 加载后端文件 URL；
  - 其他：有 content 文本展示，否则提示用默认应用打开。
- 新增 `assistantArtifactFileUrl(path)`（`api.ts`）用于预览请求。

### 5.2 后端

- 新增 `is_allowed_artifact_path`（`project_folders.py`）：
  - 仅允许当前用户本地项目注册目录、托管项目目录、最近对话目录内的已存在文件；
  - 本地注册校验 tenant/user；托管项目/最近目录逐级校验 `.idca-project.json` / `.idca-conversation.json` 归属；
  - 拒绝任意外部路径。
- 新增 `GET /api/v1/assistant/artifacts/file?path=…`：通过归属校验后返回 `FileResponse`（inline，无 attachment header），供右侧 iframe/img 读取。
- 实测：
  - 自己产出 md → `200`、`text/markdown; charset=utf-8`；`C:\Windows\win.ini` → `404`；
  - 打开最近会话产出：右栏 420×645，聊天列宽 590；全局预览弹窗可开/可收起；收起右栏后 root 宽 760、左侧聊天铺满；无横向溢出。

## 6. 验证

- `npx tsc --noEmit`：通过。
- 后端定向：`test_assistant_project_folders.py`（新增 artifact 路径归属断言：本人允许、跨租户/外部文件拒绝）、`test_assistant_runtime.py`、`test_assistant_v2.py`、`test_assistant_subagents.py`、`test_assistant_streaming.py`、`test_assistant_conversation_titles.py`、`test_assistant_prefs.py`、`test_assistant_usage.py`、`test_assistant_skills.py` → **54 passed**。
- CDP 验证汇总：筛选按钮不存在；项目标题非按钮；项目子会话展开/折叠、相对时间、置顶按钮、无悬停预览；回答操作区无赞踩、用量无底色；右侧预览/全局预览/收起展开/文件接口与越权拒绝。
- 清理：临时项目会话 `asst_1b4d2b317d394ba8` 及其 answer/conversation/log/MEMORY 测试记录已删除；保留 4 个最近会话及用户置顶状态（未改动其两条已置顶会话）。

## 7. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `AppShell.tsx` 项目区、pin 按钮/图标、移除 hover 预览；`page.tsx` 回答操作区、右侧预览/全局预览；`api.ts` 文件 URL helper |
| 后端 | 是 | `project_folders.is_allowed_artifact_path`；`routers/assistant.py` `/artifacts/file`；无 DB schema 变更 |
| 权限 | 注意 | 预览接口按登录用户 + 项目/最近目录归属校验，外部路径 404；HTML 预览 iframe 加 sandbox（`srcDoc`） |
| 配置 / 桌面壳 | 否 | 无 |

## 8. 遗留

- 现有产出类型主要是 `answer-*.md`；PDF/HTML/图片渲染路径已接入，但尚未由运行器生成这类 artifact 做端到端真实预览验证（接口与组件就绪）。
- 右侧预览为按需打开；未自动在每次运行完成后弹出（避免打断阅读），点击产出卡片或后续可加设置项。
- 置顶状态存 localStorage；跨设备不共享（沿用既有设计）。
