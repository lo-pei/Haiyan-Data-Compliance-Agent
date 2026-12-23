# CR-20261223-421 · 侧栏导航浮层收缩/白底 + 选择项目精简 + Agent 回答无卡片/折叠过程/用量耗时/产出查看

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-421 |
| 项目版本 | v0.321.3 → v0.322.0 |
| 变更类型 | feat/fix（对话页信息层级与回答操作区） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联 CR | CR-369/371（对话消息与 usage）、CR-418/420（模型菜单）、CR-417（项目/最近目录） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. 侧边「对话位置导航」的浮层太大，且希望白色底色。
2. 「选择项目」按钮不需要悬停提示，也不需要右侧下拉三角；菜单里第一项下面那句说明要缩短并保持一行。
3. 使用 Agent 时：
   - 回答保持在一定宽度范围内即可，不需要白色底板/卡片凸显；
   - 执行过程默认全部折叠，只有用户点击「思考过程 / 调用工具 / 技能」等才展开；不展示程序命令/工具名/原始入参等技术细节；
   - 任务前预估 token 用量与耗时；
   - 回答完成后提供复制、点赞/点踩、分享等操作，显示 token 用量、实际耗时、时间；
   - 不显示“修改了多少 md/word 文件”，直接展示本次产出文件/成果，点击可在 Agent 内查看或调用系统默认应用打开。

## 2. 侧栏导航浮层（截图 1）

- `page.tsx` 对话位置导航 hover 浮层：
  - 宽度 `w-[360px]` → `w-[220px]`；最大高度 `340px` → `220px`；
  - 容器 `bg-surface` → `bg-white`、padding `p-2` → `p-1.5`；
  - 列表项 `gap-3 px-3 py-2` → `gap-2 px-2 py-1.5`，文本 `15px` → `12px`；
  - 当前项背景 `#f1f0ed`（灰）→ 白色；非当前 hover 用很浅的 `#f7f7f6`；
  - 右侧位置刻度宽度 `w-5/w-2.5` → `w-3.5/w-2`。
- CDP 实测：浮层 220×77px，`background rgb(255,255,255)`，当前项 `rgb(255,255,255)`，文字 12px。

## 3. 选择项目按钮与菜单（截图 2/3）

- 移除按钮上的 `TooltipHint`（选择本地文件夹或新建项目）和右侧下拉三角 SVG；保留左侧文件夹图标。
- 菜单第一项说明缩短为 **「直接使用该文件夹，不移动位置」**（`whitespace-nowrap`）；第二项说明也加 `nowrap`。
- CDP 实测：按钮 `title` 不存在、仅 1 个 SVG（文件夹图标）；菜单两行说明均 `height=16px`（单行）且 `scrollWidth=clientWidth=237` 不溢出。

## 4. Agent 回答呈现

### 4.1 去掉回答卡片

- 助手消息外层由 `max-w-[620px] rounded-card border bg-surface px-4 py-3 shadow-card` 改为 `max-w-[620px]`（无背景、无边框、无阴影、无 padding 底板），保留 620px 最大宽度。
- 回答正文颜色从 muted 调整为 `text-ink`；用户问题气泡、回复标题、动作链接不变。

### 4.2 过程默认折叠，用户点击才展开

- 新增 `AssistantProcess` 组件：
  - 把 trace 分成 `思考过程`、`调用工具`、`技能`（识别「已根据任务自动选择技能」的思考步骤）三组；
  - 默认没有任何组展开（`useState(null)`）；每组是带 chevron 的圆角小按钮，点击后展开/收起，一组展开时其他组折叠；
  - 展开思考/技能：显示步骤文本（`whitespace-pre-wrap`，限高滚动）；
  - 展开调用工具：只显示 **友好标题（如“查看合规工作区概览”）+ 状态（进行中/已完成/未完成）**；**不再显示 `step.name` 工具标识、`step.input` 原始命令/参数、`step.summary` 技术返回内容**，避免法律用户看到程序命令行。
- CDP 实测：新回答默认 chips `aria-expanded=false`（思考过程 2 次、调用工具 1 次）；点击「调用工具」后展开显示“查看合规工作区概览 / 已完成”，回答文本中不包含 `workspace_overview` 等工具名或原始 JSON。

### 4.3 任务前预估

- 发送时新增占位消息 `estimate: {tokens, seconds}`，由 `estimateRunMetrics(text, previousMessages)` 估算（当前输入 + 历史字符 + 系统开销；tokens≈chars×0.78，time≈2+tokens/160，范围 3–90s）；消息头在流式期间显示：
  - `正在执行 · 预计约 725 tokens · 约 7 秒`
- 该值是前端估算，不宣称精确；完成后用服务端实际 usage/duration 替换展示。

### 4.4 完成后的操作区

- 新 `AssistantMessageFooter`：仅在非流式且非 error 时显示。
- 包含（与截图 4 对应）：
  - **复制回答**（clipboard API + `execCommand` 回退，按钮短暂变 ✓）；
  - **有帮助 / 没有帮助**（本地 toggle；尚不持久化到服务端）；
  - **分享**（`navigator.share` 可用时调用；否则复制当前对话链接，提示“链接已复制”）；
  - **用量 pill**：圆柱图标 + `用量 3.8K tok`，tooltip 展示输入/输出拆分（总 token 来自 `message.usage.total_tokens` 或 prompt+completion；无 usage 时隐藏）；
  - **实际耗时**：来自 `result.duration_ms`，格式如 `实际耗时 3.2 秒`；
  - **时间**：`createdAt` 的本地 HH:mm（如 14:04）。
- 实时运行时 `createdAt` 在结果返回时更新；恢复会话时由后端 `run_to_messages` 提供 `durationMs` 与 `createdAt`（naive UTC 时间按 UTC 处理，避免显示成 06:04）。

### 4.5 本次产出与打开

- 后端 `project_folders`：
  - 每次有回答文本的运行在所属项目/最近对话文件夹写 `answer-<run-id>.md`（内容为本次回答），返回 artifact `{name,title,path,content}`；
  - `append_project_run` / `append_conversation_run` 返回该 artifact；
  - 项目/最近 README 增加 answer 文件说明。
- `run_service`：
  - `_persist_run` 返回 artifacts；在 `run.reply` 中通过 `attach_run_artifacts` 持久化 `artifacts`，会话恢复时仍在；
  - **result SSE 事件改为持久化/落盘之后再发**（此前先发 result 再为最近目录生成标题/写文件），因此 `result.artifacts` 可随结果一起到达，result 仍是 SSE 最后一帧，不新增尾部事件、不改变既有测试的契约。
  - `sessions.run_to_messages` 新增 `durationMs`、`createdAt` 与 `artifacts`；`session_detail` 的 messages 类型同步。
- 前端：
  - `AssistantArtifact` 类型、`Message.artifacts`；
  - 回答底部显示「本次产出」：文件卡片 (`回答文档.md`) + 外开小按钮；点击卡片打开 **Agent 内查看** 弹窗（`artifactPreview`，展示 `content`、路径），弹窗里可点「用默认应用打开」；
  - Electron `desktop/main.cjs` 新增 `idca:open-path` IPC（允许 md/txt/pdf/doc/docx/xlsx/pptx/png/jpg/jpeg/webp/gif/svg，调用 `shell.openPath`）；`desktop/preload.cjs` 暴露 `idcaDesktop.openPath`，`programLifecycle.ts` 类型补充。
- CDP 实测（真实 DeepSeek 对话）：
  - 发送后立即看到 `正在执行 / 预计约 725 tokens · 约 7 秒`；
  - 完成后回答外层无背景/边框/阴影，chips 默认折叠；点击后显示工具友好标题无工具名；
  - 回答底部显示 `回答文档.md`、`用量 3.8K tok`、`实际耗时 3.2 秒`、`14:04` 与复制/点赞/点踩/分享按钮；
  - 点击产出卡片打开 Agent 内模态，显示标题、路径、正文与「用默认应用打开」；
  - 刷新会话后 footer 与产出卡片仍在（artifact 已持久化到 run.reply）。
  - 测试产生的 session/最近目录已清理（保留原有用户会话/目录）。

## 5. 验证

- `npx tsc --noEmit`：通过。
- 后端定向：`test_assistant_project_folders.py`、`test_assistant_runtime.py`、`test_assistant_v2.py`、`test_assistant_conversation_titles.py`、`test_assistant_streaming.py`、`test_assistant_skills.py`、`test_assistant_prefs.py`、`test_assistant_usage.py` → **49 passed**。
- 新增测试断言：项目/最近 append 返回 artifact 且答案为 md 文件；既有 SSE 断言仍通过（result 仍为最后一帧）。
- CDP UI 验证见 4.5。
- 清理：临时会话 `smxzq94thg93o` 与 `recent/20261223-140403-查询工作区文档数量` 已删除；临时 `var/local-project-test` 已在 CR-417 清理。

## 6. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `page.tsx`：导航浮层、项目按钮/菜单、AssistantProcess/Footer/Artifact 模态、消息类型、发送预估、SSE 处理；`api.ts` 类型；`programLifecycle.ts` bridge 类型 |
| 后端 | 是 | `project_folders.py` 写 answer artifact；`run_service.py` 返回/持久化 artifacts 并延后 result 至持久化后发送；`sessions.py` attach artifacts、恢复 duration/createdAt/artifacts |
| 桌面壳 | 是 | `main.cjs` `idca:open-path`；`preload.cjs` `openPath` |
| 数据库 schema | 否 | 复用 `assistant_runs.reply` JSON 字段存 artifacts；无迁移 |
| 配置 | 否 | 无新环境变量 |
| 安全 | 注意 | 项目/最近文件夹中的 `answer-<run>.md` 包含回答正文；`openPath` 仅允许文档/图片扩展名，拒绝可执行文件 |

## 7. 遗留

- 点赞/点踩目前仅本地 UI toggle，未持久化到服务端；分享在无 Web Share API 的 Electron 中回退为复制链接。
- token/耗时预估是前端字符启发式，不是服务端计费估算；完成任务后再显示实际 usage/duration。
- 产物为每次回答的 Markdown 文档；若后续接入真实文件生成工具，当前 artifacts 通道可直接扩展。
- 未做全量后端测试（定向 49 passed）。

## 8. 决策记录

- **去除回答卡片**：按用户要求仅保留文本与 620px 最大宽度，流程信息/操作以轻量控件承载。
- **过程折叠 + 去技术化**：传统 trace 仅变换为中文友好分组；隐藏工具标识与 raw input/summary，保护非技术用户理解成本。
- **预估 + 实际两阶段**：发送时立即展示估算；完成后用权威 usage/duration 覆盖，避免把估算当事实。
- **artifact 随 result 返回**：把 result 的 yield 推迟到 `_persist_run` 之后，确保 result 同时携带 artifacts 且仍为最后一帧，兼容既有 SSE 契约和测试。
- **默认应用打开走 Electron IPC 白名单**：避免暴露任意命令执行/任意文件打开风险。
