# CR-20261223-415 · 修复 Next 开发浮层 Issue（水合不匹配）+ 模型选择器配置态（DeepSeek 双模型/厂商目录/配置入口）+ 侧边栏项目折叠子对话与预览

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-415 |
| 项目版本 | v0.318.0 → v0.319.0 |
| 变更类型 | fix/feat（水合修复 / 模型选择器 / 侧栏项目与会话结构） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联里程碑 | M1 内测 · 对话体验 / 模型选择 / 侧栏 |
| 关联 CR | CR-369/371（模型规划器/目录）、CR-413（窗口按钮 SSR 标记初版）、CR-414（DeepSeek Agent 启用）、CR-405/411（侧栏/项目） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户附截图提出：

1. 左下角出现红色 `1 Issue` 开发浮层——问是什么 Issue；
2. 模型选择器要直接显示配置好后的形态供测试，包括截图中的模型：DeepSeek-V4.1-Flash(1214) / DeepSeek-V4-Pro / GLM-5.4(NEW) / GLM-5.3 / GLM-5.3-Flash / K3.1 Pro / K3.2 Flash / MiniMax-M4 / Qwen4-Max / MiniMax-M4-Highspeed / Kimi-K3；删除「可选模型由服务端配置；自定义模型需由管理员在服务端配置 IDCA_LLM_*，不再在浏览器保存 API Key。」这段提示；最底部增加「配置自定义模型」；
3. 侧边栏按 DeepSeek 的设计风格；
4. 「全部」按钮没用，删掉；保证聊天（最近）目录和项目目录下的子目录各自独立。

## 2. Issue 诊断与修复（hydration mismatch）

- **原因**：CR-413 让 preload 在 DOMContentLoaded 时给 `<html>` 写入 `data-idca-electron="true"`。SSR HTML 中 `<html>` 没有该属性，但浏览器在 React 水合前被 preload 加了属性，React 报 `A tree hydrated but some attributes of the server rendered HTML didn't match the client properties`（栈指向 `<html>` 的 `- data-idca-electron="true"`），Next Dev Overlay 显示 `1 Issue`。Electron 生产包无 Overlay，但水合错误同样存在。
- **修复**：
  - `desktop/main.cjs`：`createWindow` 改为 async，在 `win.loadURL(APP_URL)` 之前通过 `win.webContents.session.cookies.set({url: APP_URL, name:"idca_electron", value:"1", path:"/", httpOnly:true, sameSite:"lax"})` 设置 Electron 标记 cookie（失败不影响加载）。
  - `apps/web/src/app/layout.tsx`：RootLayout 改为 async，读取 `next/headers` 的 `cookies()`，有 `idca_electron=1` 时在服务端渲染 `<html data-idca-electron="true">`。SSR 与客户端水合输入一致，普通浏览器无该 cookie 时不输出属性。
  - `desktop/preload.cjs`：删除 DOMContentLoaded 写 `<html>` data 属性的代码，仅保留 contextBridge。
  - `DesktopWindowControls.tsx` / `TopBar.tsx` 保留 bridge 检测时的幂等 marker 写入（只在水合之后 effects 里作为 cookie 设置失败的兜底），不会再触发 SSR 水合不一致。
- **验证**：新启动 Electron 后 `document.documentElement.dataset.idcaElectron="true"`；`Runtime.consoleAPICalled` 捕获的 hydration 错误 0 条；Next portral issues button 隐藏（rect 0×0），截图无红色 Issue；Electron 中按钮 `.electron-window-controls` 仍首屏 `display:flex`。

## 3. 模型选择器（`page.tsx`、`preferences.py`、`config.py`、`llm/__init__.py`、`runtime.py`）

### 3.1 服务端多模型（共用同一 LLM 端点）

- `Settings` 新增 `llm_extra_models: str = ""`（逗号分隔；复用 `llm_base_url` / `llm_api_key`）；`.env.example` 补充 `IDCA_LLM_EXTRA_MODELS=`。
- `preferences.py`：
  - 新增 `server_model_ids(settings)`（主模型 `llm_model` + 额外模型去重）；
  - `SERVER_MODEL_LABELS`：`deepseek-flash`/`deepseek-chat` → `DeepSeek-V4.1-Flash`，`deepseek-v4-pro` → `DeepSeek-V4-Pro`；`SERVER_MODEL_DESCRIPTIONS` 对应描述；
  - `model_catalog` 现在输出 auto / local / 所有服务端模型；`resolve_model_selection` 支持任意额外模型 id；`available_model_ids` 自然包含；
  - `llm_ready` 等逻辑不变。
- `llm/__init__.py`：`build_llm_client(model: str | None = None)` 支持覆盖模型名；无参数调用保持原行为。
- `runtime.py`：`_select_engine` 用 `server_model_ids` 校验；`selected` 为 auto/主模型时仍调用无参 `build_llm_client()`（保持既有测试 mock 兼容），额外模型时调用 `build_llm_client(selected)`；自定义模型分支不变。
- `.env`（本机 gitignored）：`IDCA_LLM_MODEL=deepseek-flash`、`IDCA_LLM_EXTRA_MODELS=deepseek-v4-pro`、`IDCA_LLM_ENABLED=true`、`IDCA_ASSISTANT_LLM_ENABLED=true`、`IDCA_ASSISTANT_LLM_STREAM_ENABLED=true`，Key 仅服务端。当前管理员偏好 `model_id=deepseek-flash`（通过 PUT /assistant/preferences 设置）。
- 实测 DeepSeek API `/v1/models` 返回 `deepseek-flash`、`deepseek-v4-pro`；两者均能通过本项目客户端完成流式调用；`deepseek-v4-pro` 会返回 `reasoning_content`，`OpenAICompatClient` 已按 reasoning 事件处理并在最终 message 输出文本（实测 result=OK）；不需要时仍使用默认 deepseek-flash。

### 3.2 前端模型选择器（ChatPage）

- `VENDOR_MODEL_CATALOG` 更新为截图中的 11 个模型并保留顺序/展示：
  1. DeepSeek-V4.1-Flash（badge 1214）
  2. DeepSeek-V4-Pro
  3. GLM-5.4（badge NEW）
  4. GLM-5.3
  5. GLM-5.3-Flash
  6. K3.1 Pro
  7. K3.2 Flash
  8. MiniMax-M4
  9. Qwen4-Max
  10. MiniMax-M4-Highspeed
  11. Kimi-K3
  - 目录条目带 family/description/badge；`withVendorModelCatalog` 不再简单 map 后追加，而是：按目录顺序输出；服务端有的条目标记 available 并复用服务端 reason；无服务端配置的条目显示 `未配置 · 可在「配置自定义模型」中接入`；服务端其它模型（custom models 等）追加到目录后；auto/local 仅作为服务端兜底项放在后位。
  - 模型按钮当前显示当前模型名；当偏好为 `deepseek-flash` 时显示 `DeepSeek-V4.1-Flash`。
  - 展开列表：`role=listbox aria-label="选择模型"`，width 320px、每项显示名称 + badge + `未配置` 小标签 + 描述；选中的项带 ✓；列表 320ms 滚动区 max-h-80；删除原底部说明文字；最底部分隔线 + 铅笔图标 **配置自定义模型** 按钮（`aria-label="配置自定义模型"`）。
  - 行为：点击可用模型 → `chooseModel` 调 PUT preferences 并关闭；点击未配置厂商项 → 不选择，关闭菜单并触发打开账号设置 modal 的「模型与用量」tab（`settingsLifecycle.ts` 新事件 `idca:open-model-settings`，AppShell 监听后 `setAccountInitialTab("models")` + `setAccountModalOpen(true)`）。
  - 当存在命名模型时 picker 隐藏 auto/local；如果当前偏好仍是 auto/local 或没有命名模型可用则保留展示以便降级。
- **可用性说明**：当前环境仅配置了 DeepSeek Key，因此只有 DeepSeek-V4.1-Flash / DeepSeek-V4-Pro 真正可用；其余 9 个厂商模型按截图陈列但显示「未配置」，点击会进入自定义模型配置，配置对应服务商 Key/Endpoint 后才会出现在可用目录（不会伪造可用或把其它厂商请求发到 DeepSeek）。
- `AssistantModelOption` 类型新增可选 `badge?: string`。
- 已验证：按钮当前名 `DeepSeek-V4.1-Flash`；菜单 11 项按截图顺序展示并带 badge/未配置/描述；原底部提示已不在 DOM；`配置自定义模型` 按钮存在且点击打开 `账号设置 → 模型与用量`（selected tab=模型与用量，含「接入其他模型」）。
- 当前管理员偏好已由 PUT 设为 deepseek-flash，已用 API 跑通真实 LLM 对话；另用 `deepseek-v4-pro` 也跑通一次（已验证后恢复 deepseek-flash）。

## 4. 侧边栏（`AppShell.tsx`）

### 4.1 删除「全部」+ 最近/项目子目录独立

- 删除 `activeProject` 过滤最近对话时显示的「全部」按钮与旧的过滤逻辑。
- 项目不再是“筛选最近”的过滤器；`activeProject` 改为**展开的项目名称**（仅一个项目展开；仍保存 sidebarMemory 兼容）。
- `visibleRecentSessions` 只保留「没有归属到当前有效项目的会话」（含空 project、或 project 已被隐藏/归档而成为孤儿的会话），`slice(0,5)` 保持；项目下的子会话不再同时出现在最近。
- 新增 `projectSessionGroups`（按 sessionProjectKey 分组）；每个项目行：
  - 展开/收起 chevron（aria-expanded / aria-controls），点击切换展开；
  - 展开后子列表 `id=sidebar-project-<encodeURIComponent(name)>` 缩进 + 左侧引导线；无子对话显示「无聊天」；
  - 子会话复用统一 `renderSessionRow(session)`（拖拽、置顶/右键、未读点、新 title 与链接行为与最近一致）。
- 项目重命名/归档/删除/新建仍沿用现存 state 清理；README/测试可关注 activeProject 语义变化。
- 实测（CDP）：创建临时会话 `project="打断阿文"`，`最近` 不包含该测试词，展开「打断阿文」后其子列表包含该测试词；之后删除临时会话。

### 4.2 DeepSeek 风格侧栏：会话 hover 预览

- `AppShell` 新增会话预览状态：`sessionPreview {id,title,excerpt,x,y}`、320ms 延迟计时器、请求序号防竞态、`previewCacheRef` 缓存。
- 会话行 `onMouseEnter` 调用 `scheduleSessionPreview`，`onMouseLeave` 清空；`onScroll` / 打开右键菜单 / unmount 清理 timer。
- 320ms 后调用 `getAssistantSession(id)`；摘要取最后一条 assistant 的非空文本（无则最后一条消息），压缩空白、截 180 字；取不到时显示「打开对话查看完整内容」。
- 预览卡片在根部 `position:fixed z-[60]`（不受侧栏 transform/overflow 裁切），位于会话行右侧：标题 13px + 3 行省略摘要，白底圆角卡片（对齐截图 9 的 DeepSeek hover 卡片）；`pointer-events-none`；x clamp 到视口内。
- 实测（CDP mouseover 最近「你好」）：`[role=tooltip][aria-label^="对话预览"]` 出现，内容「你好 / 好」；mouseout 后消失。

- 其他保持：项目/最近筛选按钮、新建项目、拖拽排序、置顶/未读/归档/右键、hover 垃圾桶已移除（CR-411）。

## 5. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `layout.tsx`（cookies SSR marker）、`page.tsx`（模型目录/选择器/底部配置入口）、`AppShell.tsx`（项目子对话/最近独立/预览）、`DesktopWindowControls.tsx`/`TopBar.tsx`（保留兜底 marker）、`chatLifecycle`/`settingsLifecycle` |
| 后端 | 是 | `platform/config.py` 新 `llm_extra_models`；`assistant/preferences.py` 多模型目录与标签；`llm/__init__.py` `build_llm_client(model)`；`assistant/runtime.py` 多模型选择 |
| 桌面壳 | 是 | `desktop/main.cjs` 设置 idca_electron cookie；`desktop/preload.cjs` 移除 preload DOM marker；`scripts/launch_desktop.ps1` 清理方括号 NO_PROXY（本机代理环境） |
| 数据库 / API schema | 否 | 无迁移；model id 值来自既有字符串；`/assistant/options` 的 models 数组因配置可多出额外模型 |
| 配置 | 是 | `.env`（gitignored）新增 `IDCA_LLM_EXTRA_MODELS=deepseek-v4-pro`，主模型 deepseek-flash；`.env.example` 同步说明 |
| 测试 | 是 | `tests/test_assistant_runtime.py` fixture 强制 local planner 隔离开发机 `.env` 的真实模型配置 |
| 安全 | 否 | Key 仅服务端；厂商未配置项不可发出请求；cookie `idca_electron` 仅作 UI 提示，不用于权限 |

## 6. 验证方式与结果

- `npx tsc --noEmit`：通过。
- 后端定向回归：`test_assistant_prefs.py`、`test_assistant_runtime.py`、`test_assistant_usage.py`、`test_assistant_skills.py` 合并 **21 passed**（含修复 `build_llm_client` 无参 mock 兼容、`.env` 隔离 fixture）。
- 实测 LLM：
  - `deepseek-flash`：`POST /assistant/runs` → 200、model=deepseek-flash、engine=llm、result=OK；普通问答与 workspace_overview 工具调用此前（CR-414）已成功。
  - `deepseek-v4-pro`：临时把偏好切到该模型后 `POST /assistant/runs` → 200、model=deepseek-v4-pro、engine=llm、subtype=success、result=OK；之后恢复 deepseek-flash。
  - DeepSeek `/v1/models` 仅返回 deepseek-flash、deepseek-v4-pro；GLM/Kimi/MiniMax/Qwen 等不在该 Key 权限内。
- 水合/Issue：Electron 新启动后 hydration 错误 0，captureScreenshot 无红色 Issue；`data-idca-electron=true` 且 `.electron-window-controls` 可见（display flex）。
- 模型菜单：当前显示 DeepSeek-V4.1-Flash；CDP 检查 11 个选项、badge/未配置/描述、无旧底部提示、配置按钮 1 个；点击配置打开账号设置 selected=模型与用量；可用性仅 DeepSeek 两项。
- 侧栏：CDP 检查项目子项独立（临时 project session 出现在「打断阿文」子列表、最近无）；hover 预览卡片出现/消失 ok。
- 未做：全量后端测试；GLM/Kimi/MiniMax/Qwen 等厂商的真实调用（无其 API Key/Endpoint）；Next Issue overlay 在 Electron 生产包中本就不存在，验证基于 dev。

## 7. 遗留与下一步

- 除 DeepSeek 外的模型仅做了目录展示与引导配置，未接真实供应商；用户若要测试这些模型需在「配置自定义模型」中提供各自 Key/兼容 Base URL。也可在服务端扩展多 provider 配置（每个 provider 自己的 base_url/key），目前 `llm_extra_models` 仅复用同一端点。
- DeepSeek-V4-Pro 会输出 reasoning；前端是否将 reasoning 完整展示/折叠需按产品要求继续优化（本轮 runtime 能处理，result 正常）。
- 会话标题/预览从 `getAssistantSession` 实时拉取，首次 hover 320ms+网络延迟；大历史会话可能加载一次完整 session detail（缓存后面不再请求）。
- 项目子对话当前只展示服务端最近 30 条会话（沿用 list limit 30），更久对话需增加会话分页/按项目拉取。
- `.env` 中的 DeepSeek Key 为真实凭据；建议轮换并放入 Secret 管理。本机当前后端通过 `var/start_backend_local.py` 启动（清理 NO_PROXY）；正式启动脚本已添加同样清理，但已运行的旧进程需重启才生效。
- 原 vendor catalog 中的 Doubao/Hy 等旧模型被替换；如产品需要可加回。
- 未完成全量回归（只跑 21 个 assistant/skills 定向用例）。
- `1 Issue` 原因是水合不一致而非业务错误；在无 `.env` 的普通浏览器不出现。

## 8. 决策记录

- **水合修复用服务端 cookie 输出 data 属性**（而非 preload 改 DOM）：保证 SSR/客户端输入一致；preload 不再写 `<html>`，避免再触发 Next dev overlay。
- **多模型共用同一 OpenAI 兼容端点**：`llm_extra_models` 支持同一服务商下多个模型（DeepSeek-V4.1-Flash/V4-Pro），不新增 provider 表；其它厂商通过用户级自定义模型配置接入。
- **目录展示真实可用性**：截图中的所有模型均陈列；只有服务端已配置的 DeepSeek 模型可选，其余显示未配置且点击引导到配置页，不伪造可用。
- **移除底部说明文字 + 配置自定义模型入口**：用户可在模型菜单直接进入账号设置 models tab；配置弹窗沿用既有「模型与用量」。
- **最近与项目子目录独立**：项目行改为可展开文件夹，最近仅保留未归属有效项目的对话；移除无意义的「全部」筛选按钮。
- **侧栏按 DeepSeek 风格增加 hover 预览**：延迟加载最后 assistant 文本摘要，位置跟随行并在根部 fixed 防止裁剪。
