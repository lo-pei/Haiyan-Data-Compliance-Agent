# CR-20261223-422 · Agent 命名海晏 + 1M 上下文上限 + 最近对话排序与点击恢复

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-422 |
| 项目版本 | v0.322.0 → v0.323.0 |
| 变更类型 | feat/fix（Agent 身份 / 上下文窗口 / 最近对话可见性与恢复） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联 CR | CR-369（会话恢复）、CR-417/421（最近目录与回答 UI） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. Agent 起名为「海晏」，以海晏身份与用户交互。
2. 上下文按所调用模型的上下文最大数。
3. 新对话没有出现在「最近」下；点击最近下的对话也无法查看历史。

## 2. Agent 身份：海晏

- `assistant/runtime.py` 系统提示改为：
  - `你是海晏，IDCA 智能数据合规助手。始终以海晏的身份与用户交流。`
  - 原有工具边界/只读/不编造法条等约束保留。
- LLM fallback 回复标题 `合规助手答复` → `海晏答复`。
- 前端消息头 `IDCA 合规助手` → `海晏`；分享/默认标题 `IDCA 合规助手` → `海晏`。
- 测试 `test_assistant_runtime` 的 fallback 标题断言同步更新；`test_assistant_subagents` 仍验证子 agent 使用独立系统提示（不再等于主系统提示）。
- 说明：历史会话中已保存的旧回复正文/标题不会改写；新运行及后续交互使用「海晏」身份。

## 3. 上下文按模型最大数

- 参考 DeepSeek 官方 Models & Pricing：当前 `deepseek-flash`（DeepSeek-V4.1-Flash-1214）与 `deepseek-v4-pro`（DeepSeek-V4-Pro-0813）的 **CONTEXT LENGTH 均为 1M tokens**。
- 后端配置 `assistant_context_window_tokens` 默认 `128_000` → `1_000_000`；`options_payload` 的 fallback 同步为 `1_000_000`；`.env.example` 同步为 `1000000`。
- 前端上下文窗口 fallback 改为 `1_000_000`；上下文百分比在 <1% 时显示小数（<0.1% 显示 `<0.1`），避免 1M 窗口下小用量永远显示 0%。
- 为真正放开上下文预算，`contracts.py`：
  - `MAX_HISTORY_MESSAGES` 30 → 1000；
  - `MAX_MESSAGE_CHARS` 4000 → 200_000；
  - `MAX_TOTAL_CHARS` 16000 → 1_000_000。
  - 仍保留边界校验，只是把上限提升到与 1M 模型上下文相称的量级。
- 前端发送前预估的上下文历史字符上限也由 12k → 1M。
- 验证：`GET /assistant/options` 返回 `context_window_tokens=1000000`；现有会话（约 3.8K usage）上下文环显示 `0.2%`。

## 4. 「最近」新对话与历史恢复

### 4.1 为什么新对话没出现在最近

- 排查：新对话文件其实已经写入 `recent/<时间>-<标题>/`（现场目录已存在最新会话文件夹）；问题在前端「最近」排序：
  - `orderedSessions` 按 `created_at` **升序**后 `slice(0,5)`，即取最旧的 5 条；新会话被排到后面，超过 5 条后不可见（截图正好显示旧的两条「你好」+ 三条旧「数据合规助手功能介绍」）。
- 修复：改为按 `updated_at || created_at` **降序**（新/刚更新的排最前）；`slice(0,5)` 保留。CDP 实测最近列表最新「数据合规助手功能介绍」（18:15 会话）排第一，随后才是旧会话。

### 4.2 点击最近条目无法查看历史

- 原实现只在 ChatPage 首次挂载时读取 `window.location.search`；在同一路由点击侧栏 `<Link href="/?session=...">` 时若未重新挂载，`?session=` 变化不会触发新的恢复逻辑。
- 新增 `SESSION_SELECTED_EVENT`（`chatLifecycle.ts`）与 `requestOpenSession(id)`：
  - 侧栏最近/归档会话 Link `onClick` 时派发；
  - ChatPage 监听事件，调用共享 `restoreSession(id)`：请求 `GET /assistant/sessions/{id}`、设置 session/messages/项目、重置序号并关闭临时浮层；
  - 同时通过 initial effect 保留 `?session=` 直接访问恢复能力。
- CDP 实测：从 `/` 点击最近会话 1 → URL `/?session=smxzz82qe5orm`，自动显示历史消息（4 条）；再点击最近会话 2 → URL `/?session=smxzqke85y66x`，历史切换成功（无需刷新）。新对话由服务端保存并在完成后经 `idca:sessions-updated` 刷新侧栏，结合降序排序显示在最近最上方。

## 5. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `page.tsx`（系统提示无关；海晏标题/消息头、上下文 1M/百分比、会话点击恢复）、`AppShell.tsx`（最近排序、点击派发）、`chatLifecycle.ts`（session 事件） |
| 后端 | 是 | `runtime.py` 系统提示与 fallback 标题；`config.py` 上下文默认值；`preferences.py` options fallback；`contracts.py` 历史/单条/总量上限 |
| 桌面壳 / 数据库 schema | 否 | 无 |
| 配置 | 是 | `.env.example` 上下文示例值 1000000；本机 `.env` 未设置该变量，按新默认生效 |
| 测试 | 是 | `test_assistant_streaming` 将上下文断言提升为 1_000_000；`test_assistant_runtime` 断言新 fallback 标题；其余回归 |

## 6. 验证

- `npx tsc --noEmit`：通过。
- 后端定向：`test_assistant_runtime.py`、`test_assistant_v2.py`、`test_assistant_subagents.py`、`test_assistant_streaming.py`、`test_assistant_project_folders.py`、`test_assistant_conversation_titles.py`、`test_assistant_prefs.py`、`test_assistant_usage.py`、`test_assistant_skills.py` → **54 passed**。
- CDP：
  - `GET /assistant/options` context_window_tokens=1000000；
  - 上下文环显示 `0.2%`（小用量不再取整到 0%）；
  - 最近列表最新会话在最前；连续点击两个最近会话均加载对应历史（4 条消息）且 URL 更新。
- 说明：现场已存在 4 个 `recent/2026...-数据合规助手功能介绍` 文件夹（含最新 18:15:09），证明写入链路正常；本轮只修显示排序和点击恢复。

## 7. 遗留

- 历史 30 条/16k 上限提升后，长对话请求体可能显著增大；目前没有自动压缩阈值，用户仍可手动「压缩上下文」。需注意 DeepSeek 输入价格与请求耗时随上下文增长。
- 模型上下文目前统一按 DeepSeek 当前 1M 处理；若以后接入不同上下文上限的模型，需要按模型目录配置独立 context window。
- 既有旧回复的身份文本为历史内容，不会回改。
- 海量历史（1M chars）加载/保存性能与请求超时需在真实长对话压测后再调（本次未做全量测试）。
