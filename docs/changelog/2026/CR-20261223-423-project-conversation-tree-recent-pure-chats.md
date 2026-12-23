# CR-20261223-423 · 项目区内显示项目对话、最近只展示纯聊天 + 相对时间与时区修正

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-423 |
| 项目版本 | v0.323.0 → v0.324.0 |
| 变更类型 | fix/feat（侧栏项目/最近会话结构） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联 CR | CR-422（会话排序/点击恢复、海晏、1M 上下文）、CR-417（项目/最近） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. 为什么在项目下开展的对话不能继续在项目中打开？
2. 想要参考图那样的项目区（项目文件夹下面列出项目内会话）；
3. 最近只展示单纯的聊天对话。

## 2. 改动

### 2.1 项目区显示项目内对话

- `AppShell`：每个项目节点下追加从 `projectSessionGroups` 取出的会话列表，复用统一 `renderSessionRow`（点击恢复历史、未读点、拖拽、右键菜单、hover 预览一致）。
- 项目行为：
  - 点击项目名仍开启该项目的新对话（`selectProject`）；
  - 点击项目内子对话通过现有会话恢复链路加载历史；ChatPage 的 `restoreSession` 会把 `detail.project` 写回当前项目上下文，后续消息继续归属该项目；
  - 项目子对话按 `updated_at || created_at` 倒序（最新活跃在前）；侧栏数据来自服务端最近 30 条会话。
- 项目节点仍不显示项目名前图标（延续 CR-419 用户要求），但有项目内对话时显示缩进的子列表。

### 2.2 最近只显示纯聊天

- `visibleRecentSessions` 过滤掉归属当前有效项目的会话：`!key || !activeProjectSet.has(key)`，再取前 5 条；项目内会话只在项目区出现，不再同时混在最近。
- 本次保留孤儿会话（project 对应项目已不存在/隐藏）在最近出现，避免会话丢失。

### 2.3 相对时间

- 新增 `formatRelativeTime`（刚刚 / N分钟 / N小时 / N天 / N个月 / N年），显示在最近和项目子会话行右侧；未读点仍保留。
- 修复时间偏差：
  - 后端 `sessions.list_sessions`、`session_detail` 的 `created_at/updated_at` 用已有 `_as_utc` 输出带时区时间；
  - 此前 SQLite 读回 naive datetime，未带时区经 JSON 到浏览器被当成本地时间，导致刚创建的会话显示「8小时」；修复后应为「刚刚/分钟级」。
  - `run_to_messages` 的 `createdAt` 也按 UTC 输出（CR-422 已有）。

## 3. 验证

- `npx tsc --noEmit` 通过。
- CDP/UI 实测：
  - 项目「打断阿文」项目区下显示其子对话（包含既有「年后」会话；临时测试项目会话已清理），点击项目子对话后 URL/消息/项目名正确；
  - 最近列表只显示无项目对话（测试项目会话未出现在最近）；最近仍按最新活跃在前；
  - 最近/项目子会话均显示相对时间；时间修正后新建会话显示分钟级而非 8 小时（需重启后端加载 UTC 序列化修复）；
  - 临时项目会话 `asst_c9b15773a9b64550` 与其 answer/conversation/log/MEMORY 测试记录已清理，保留用户既有「年后」项目会话。
- 后端定向：`test_assistant_runtime.py`、`test_assistant_v2.py`、`test_assistant_subagents.py`、`test_assistant_streaming.py`、`test_assistant_project_folders.py`、`test_assistant_conversation_titles.py`、`test_assistant_prefs.py`、`test_assistant_usage.py`、`test_assistant_skills.py` → **54 passed**（CR-422 阶段最后一次全量定向结果；本轮仅侧栏/UTC 输出小改，最终批次随提交复跑）。

## 4. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `AppShell.tsx` 项目子会话、最近过滤、相对时间；`page.tsx` 仅会话恢复沿用 CR-422 已有逻辑 |
| 后端 | 是 | `sessions.py` list/detail 时间戳 UTC 输出；其余无变更 |
| 配置 / DB | 否 | 无 |

## 5. 遗留

- 项目节点点击会开始该项目新对话；项目内子对话点击打开历史。两者的视觉区分仅靠缩进子行与父行高亮，若用户希望额外折叠/展开按钮可再加。
- 时间标签在前端按本地浏览器时区换算；跨时区/系统时间错误会影响相对时间显示。
- 1M 上下文、海晏身份、最近点击恢复见 CR-422。
