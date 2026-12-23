# CR-20261223-414 · 启用服务端 DeepSeek Agent（新对话 + 工具调用）+ 修复「新对话」同路由旧会话残留

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-414 |
| 项目版本 | v0.317.1 → v0.318.0 |
| 变更类型 | feat/fix（Agent 模型启用 / 新对话重置） |
| 日期 | 2026-12-23 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测 · 对话助手 / Agent 基本能力 |
| 关联 CR | CR-355/359（对话页 / 快捷操作）、CR-369/371（服务端会话 / 流式运行 / 工具循环）、CR-383/410（模型目录 / 自定义模型） |
| Git commit | 见包含此文件的提交 |

## 1. 需求

用户提供 DeepSeek API Key，希望立即使用「新对话」功能并跑通 Agent 基本能力（真实模型对话 + 只读工具调用）。

## 2. 服务端配置（`.env`，本机 gitignored，不写入仓库/CR/日志）

- 将本地 `.env`（原为 dashscope/deepseek-v4.1-flash 的临时语义测试配置）改为 DeepSeek 官方 OpenAI 兼容端点：
  - `IDCA_LLM_ENABLED=true`
  - `IDCA_ASSISTANT_LLM_ENABLED=true`
  - `IDCA_ASSISTANT_LLM_STREAM_ENABLED=true`
  - `IDCA_LLM_BASE_URL=https://api.deepseek.com/v1`
  - `IDCA_LLM_MODEL=deepseek-chat`
  - `IDCA_LLM_API_KEY=<用户提供的 DeepSeek Key；仅保存在本地 .env，长度 35，未写入本 CR / 未提交>`
- 保留原 bootstrap 管理员登录配置。
- `get_settings()` 验证：`llm_enabled=True`、`assistant_llm_enabled=True`、`base_url=https://api.deepseek.com/v1`、`model=deepseek-chat`、`has_key=True`。
- 本机 DSH Shell 继承的 `NO_PROXY` 含带方括号 IPv6 条目 `[::1]`，httpx 0.28 构造客户端时会抛 `httpx.InvalidURL: Invalid port: ':1]'` 导致模型调用失败并回落本地流程。本机使用 `var/start_backend_local.py`（`var/` 下本地辅助，不进入业务代码）在启动 uvicorn 前把 NO_PROXY 各条目去掉方括号，再启动后端；后端当前按此清理后的环境运行并正常调用 DeepSeek。普通 Windows 桌面启动环境不受该临时调试环境影响。

## 3. 新对话重置修复（`chatLifecycle.ts`、`AppShell.tsx`、`TopBar.tsx`、`page.tsx`）

### 问题

用户已打开某个会话 `/?session=<id>` 或停留在对话页时，点击侧栏「新对话」：Next.js 同路由跳转到 `/` 不会重新挂载 ChatPage；`useEffect([], [])` 的会话恢复从不重跑，旧 `messages` / `sessionId` 留在状态里。实测点击后 URL 变成 `/`，但旧消息仍显示（欢迎语不出现）。

### 修复

- 新增 `apps/web/src/lib/chatLifecycle.ts`：
  - `NEW_CHAT_EVENT = "idca:new-chat"`、`requestNewChat()` 派发 window 事件。
- `AppShell.tsx`：
  - `SideRow` 支持可选 `onClick` 并传给 `<Link>`；
  - 侧栏「新对话」传 `onClick={requestNewChat}`；
  - 移动端菜单「新对话」同样 `onClick={requestNewChat}`。
  - 从其它页面点击：事件无人监听无副作用，Link 正常导航到 `/` 并挂载空白 ChatPage。
- `TopBar.tsx`：
  - 文菜单「新建对话」与 Ctrl+N 的 `newChat()` 不再 `window.location.assign("/")`（整页刷新会重新触发开屏），改为 `requestNewChat()` + 必要时 `router.push("/")`（同 SPA 导航）。
- `page.tsx`（ChatPage）：
  - 新增监听 `NEW_CHAT_EVENT` 的 `useEffect`：`abortRef.current?.abort()` 停止正在进行的 SSE；清空 `messages` / `sessionId` / `seq` / `input` / `projectName`；清空优化、快捷菜单、上下文弹层、权限/模型弹层、输入框展开等局部状态；若 URL 带 query 则 `history.replaceState(null, "", "/")` 清除 `?session=`。
  - 实例验证：打开 `/?session=<临时会话>` → 点击侧栏「新对话」→ URL 为 `/`、旧消息消失、欢迎页「今天我们要创造什么？」出现；侧栏最近列表中的历史条目仍保留（这是历史列表，不属于当前会话内容）。

## 4. Agent 基本能力验证（真实 DeepSeek，非 Mock）

- 配置生效后 `/api/v1/assistant/options`：`models` 返回 `auto`、`local`、`deepseek-chat` 且 `deepseek-chat.available=true`。
- 直接通过后端 SSE `/api/v1/assistant/runs`（已登录浏览器 cookie）：
  1. 普通对话：`POST {"text":"你好，请用一句话介绍你能为合规工作提供哪些帮助。"}` → HTTP 200；SSE `system.model=deepseek-chat`、`provider=model-tool-loop`；`result.subtype=success`、`engine=llm`；返回中文能力介绍（法规检索、文档审查、出境/DPIA、工作区概览、云端知识库）。
  2. 工具调用：提示模型调用 `workspace_overview` → `result.engine=llm`、`toolCalls=[{"name":"workspace_overview","ok":true}]`；回答给出当前 2 份文档 / 2 条已完成审查及最近审查条目。证明 Agent 的模型规划 + 只读工具循环可用。
  3. 清理：两次测试会话均用 `DELETE /assistant/sessions/{id}` 删除，不残留测试记录。
- 前端 UI 端到端：在对话页用原生 value setter 填入「请只回复：UI测试成功」并点击 `button[aria-label="发送"]`；SSE 按钮切回发送、页面出现「UI测试成功」，URL 更新为 `/?session=...`；随后删除临时会话。证明前端流式消费真实 LLM 事件工作正常。
- DeepSeek 最小 HTTP 测试也返回 200（模型自报名 `deepseek-flash`，服务端配置 `deepseek-chat`；兼容别名/路由由供应商决定，调用与工具循环正常）。
- `npx tsc --noEmit`：通过（本 CR 代码修改后）。
- 未新增/修改后端测试文件；现有 22 个 assistant 定向回归和 4 个 skills 回归在本轮之前通过；本轮配置未改业务代码路径。

## 5. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 本地配置 | 是 | `.env`（gitignored）切换为 DeepSeek，开启 LLM + assistant LLM；不提交 |
| 后端代码 | 否（本轮） | 无需改 runtime；现成模型规划/tool calling 即可使用 |
| 前端代码 | 是 | 新增 chatLifecycle；SideRow/mobile/TopBar newChat 触发事件；ChatPage reset effect |
| API / 数据库 | 否 | 无 schema/API 变化；测试会话已删除 |
| 安全 | 是（key 管理） | Key 只在服务端 `.env`；不作为前端 env、不写 localStorage、不写入 CR/日志/聊天回复 |
| 新对话语义 | 是 | 侧栏 / 移动菜单 / TopBar 文件菜单 / Ctrl+N 均复用 reset；同路由不再残留会话；历史会话仍在最近列表 |
| 开屏动画 | 是（间接） | TopBar 新建对话改为 SPA 导航，不再触发整页刷新/开机浪花动画 |

## 6. 兼容性与迁移

- `.env` 是本地运行时配置，不影响仓库的 `.env.example` / 其它环境；部署时需由部署主体配置自己的模型 Key 与 endpoint。
- 之前用户的自定义模型/旧测试配置未保留；`deepseek-v4.1-flash` 不再作为服务端默认模型（被 deepseek-chat 替代）。如果某些部署依赖旧模型，可改回 `.env`。
- 当前 `.env` 的 Key 是真实凭证；不要提交/分享 `.env`，建议后续更换并使用 Secret 管理。
- 新对话事件只用于对话页，不影响登录/退出程序事件。
- 使用 `history.replaceState` 而非 `router.replace`；浏览器前进/后退历史中不会新增 `?session` 空记录，符合“开始新对话”的语义。

## 7. 遗留与下一步

- **本轮无后端代码变更**，主要是本地 `.env` 配置和前端新对话重置；配置变更不随版本发布自动生效，部署环境需同步设置。
- `var/start_backend_local.py` 是当前 DSH 环境用于清理 NO_PROXY 的本地启动辅助；正常桌面环境不依赖它。如希望把 NO_PROXY 清洗固化到正式启动脚本，可后续在 `scripts/launch_desktop.ps1` / 后端入口统一处理。
- 用户提供的 DeepSeek API Key 已写入 `.env`；建议轮换并检查额度/账单。不要在聊天中再次发送。
- 实际 DeepSeek 路由返回的 model 名是 `deepseek-flash`（尽管配置请求 `deepseek-chat`）；若产品界面要求显示实际上游模型名，可后续增加配置展示。
- 未跑全量后端回归（当时只验证 assistant 真实调用与相关已有测试）。
- 新对话的 UI header 若显示当前模型 `自动（服务端默认）`，实际由服务端 `deepseek-chat` 规划器执行 `auto` → 已验证 engine=llm、model deepseek-chat。

## 8. 决策记录

- **直接使用现有 OpenAICompatClient + assistant LLM 运行时**：无需改 agent 代码；开启 `IDCA_LLM_ENABLED` 与 `IDCA_ASSISTANT_LLM_ENABLED`，配置 DeepSeek endpoint/model/key 即可。
- **Key 只放服务端 .env**：用户明确提供，不写入前端 / 浏览器 / CR 文本；CR 仅记录 key 长度与非敏感配置。
- **新对话使用 window 事件 + SPA 路由**：解决 Next 同路由状态复用；避免 full reload 触发 5s 开屏动画；通过 `router.push("/")` + URL query 清理保证导航一致。
- **模型默认保持 auto**：`deepseek-chat` 在服务端可用时 auto 解析到该模型；用户无需手动切模型即可使用；如需固定在界面手动选择，可再设置偏好为 `deepseek-chat`。
