# CR-20261223-423 · 海晏身份 + 1M 上下文 + 项目内对话树/最近仅纯聊天 + 最近点击恢复

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-423 |
| 项目版本 | v0.323.0 → v0.324.0 |
| 变更类型 | feat/fix（Agent 身份 / 上下文 / 项目与最近会话结构） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联 CR | CR-369（会话恢复）、CR-417/421（最近目录、回答 UI） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. Agent 起名「海晏」，以海晏身份交互。
2. 上下文按调用模型的最大上下文数。
3. 项目下开展的对话未出现在项目中、不能继续打开；要求项目区展示各项目下的对话，最近只展示单纯的聊天。

## 2. 海晏身份

- `assistant/runtime.py` 系统提示开头改为：
  - `你是海晏，IDCA 智能数据合规助手。始终以海晏的身份与用户交流。`
  - 只读工具、不编造、外部数据不可信等安全约束保持不变。
- LLM 兜底回复标题 `合规助手答复` → `海晏答复`。
- 前端消息头 `IDCA 合规助手` → `海晏`；分享默认标题同步为海晏。
- 测试：`test_assistant_runtime` 兜底标题断言改为「海晏答复」；子 agent 测试仍验证系统提示差异。
- 历史已保存的旧回答正文/旧标题不回写；新回复使用海晏身份。

## 3. 上下文 1M

- 参考 DeepSeek 官方 Models & Pricing（2026-12）：`deepseek-flash` / `deepseek-v4-pro` 的 CONTEXT LENGTH 均为 1M tokens。
- `assistant_context_window_tokens` 默认 128,000 → 1,000,000。
- `options_payload` fallback、前端 fallback 同步 1,000,000；上下文环 <1% 时显示一位小数（<0.1% 显示 `<0.1`）。
- 历史/单条/总字符预算：`MAX_HISTORY_MESSAGES` 30→1000、`MAX_MESSAGE_CHARS` 4000→200000、`MAX_TOTAL_CHARS` 16000→1000000；前端发送前估算的历史字符上限也提高到 1M。
- `.env.example` 上下文示例值改为 `1000000`。
- 实测 `/assistant/options` 返回 `context_window_tokens=1000000`；上下文环对小用量显示 `0.2%`。

## 4. 项目区对话树、最近只留纯聊天

- `AppShell` 的会话排序恢复/修正：
  - 最近列表按 `updated_at || created_at` **降序**取前 5 条（此前升序取最旧 5 条，导致新对话被挤掉）；
  - 项目下会话从 `orderedSessions` 按 `sessionProjectKey` 分组；每个项目节点下显示子对话（同款渲染：未读点、相对时间、拖拽、右键、hover 预览、点击恢复历史）；
  - `最近` 过滤：仅显示 `project` 为空（或已不属于当前有效项目）的单纯聊天；项目下会话只出现在项目节点下。
- 相对时间显示（9分钟 / 18小时 / 1个月）：
  - 新增 `formatRelativeTime`，最近与项目子会话行右侧显示相对时间；
  - `sessions.list_sessions` / `session_detail` 的时间戳统一 `_as_utc`，修复 SQLite naive datetime 被浏览器按本地时区解析导致新会话显示成「8小时」的问题；
  - `run_to_messages` 的 `createdAt` 也按 UTC 输出。
- 会话点击恢复：
  - 新增 `SESSION_SELECTED_EVENT` / `requestOpenSession`；侧栏最近、归档会话 `onClick` 触发；
  - ChatPage 监听并用共享 `restoreSession` 加载 `GET /assistant/sessions/{id}`，替换消息、session、projectName，清理临时浮层；保留首屏 `?session=` 恢复路径。
- 项目节点操作保持：点击项目名开启该项目的新对话（`selectProject`）；项目子对话点击后载入历史并保留其 project 上下文（composer 项目显示对应项目），后续消息继续写入该项目。
- 实测：
  - 最近列表修复前为两条「你好」+ 三条旧「功能介绍」；修复后 4 条最新「功能介绍」在前、旧「你好」在后；
  - 项目「打断阿文」下显示两个项目会话（其中测试用新建 1 条，已清理），点击子会话后 URL/消息/项目名均正确；
  - 最近列表不再出现这两个项目会话；
  - CDP 连续点击最近两条会话均恢复消息（4 条）。

## 5. 验证

- `npx tsc --noEmit`：通过。
- 后端定向：`test_assistant_runtime.py`、`test_assistant_v2.py`、`test_assistant_subagents.py`、`test_assistant_streaming.py`、`test_assistant_project_folders.py`、`test_assistant_conversation_titles.py`、`test_assistant_prefs.py`、`test_assistant_usage.py`、`test_assistant_skills.py` → **54 passed**。
- CDP：
  - `context_window_tokens=1000000`、上下文环 `0.2%`；
  - 最近列表最新会话在首位；点击最近/项目会话均恢复历史；
  - 项目「打断阿文」下能看到其会话，最近只显示纯聊天。
- 测试产生的 `asst_c9b15773a9b64550` 项目会话及 `answer-run_ff363d7aef3f4010.md`/`conversation-asst_...md`/对应日志与 MEMORY 段已清理，保留用户原有「年后」项目会话。

## 6. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `page.tsx`（海晏标题、1M 上下文 fallback/百分比、会话事件恢复、时间显示）、`AppShell.tsx`（项目子会话树、最近过滤/降序、相对时间、会话点击事件）、`chatLifecycle.ts` |
| 后端 | 是 | `runtime.py` 身份提示/标题；`config.py`/`preferences.py` 1M；`contracts.py` 历史预算；`sessions.py` UTC 时间与列表字段 |
| 桌面壳 / DB schema | 否 | 无 |
| 配置 | 是 | `.env.example` 上下文 1000000；`.env` 未覆盖时使用新默认 |
| 测试 | 是 | 兜底标题断言、1M 上下文断言；其它定向回归 |

## 7. 遗留

- 1M 上限放开后，长对话请求体/延迟会增大；没有自动压缩阈值，仍依赖手动压缩上下文。
- 模型上下文目前统一按 DeepSeek 1M 处理，未来多模型不同上下文需按模型配置。
- 历史旧回复中的身份文字保持原样（历史内容不回写）。
