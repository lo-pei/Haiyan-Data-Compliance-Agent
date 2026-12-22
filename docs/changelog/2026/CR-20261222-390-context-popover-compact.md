# CR-20261222-390 · 上下文用量浮层：移除今日助手页脚 + 整体 0.8 等比例缩放

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-390 |
| 项目版本 | v0.303.2 → v0.303.3 |
| 变更类型 | fix（对话页上下文用量浮层的紧凑化；UI only） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 对话页体验 |
| 关联 CR | CR-386（上下文弹层 340px 重排 / 字号 / 滚动条）、CR-375/376（用量账本与「今日助手」页脚）、CR-384（个人设置中心 / 主题） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户截图反馈（上下文已用 12% 浮层）：底部「今日助手：N 次运行 · N tokens · 今日 token 不限额」一行**删除**；同时浮层整体太大，要求**等比例缩放**。

CR-386 为修复标题 / 数字换行把浮层从 256px 调到 340px，并叠加了之后的全局字号上调（xs=15 / sm=17），使浮层在对话页底栏上方显得过大。今日助手页脚是 CR-375/376 的附加信息，占用高度且不是上下文窗口的组成部分。

## 2. 变更内容（`apps/web/src/app/page.tsx`）

- 删除上下文浮层底部的「今日助手」页脚块（runs / total_tokens / quota 剩余 / token 不限额文案）。
- 清理页面中只被该页脚使用的状态与请求：
  - `assistantUsage` / `setAssistantUsage`、`AssistantUsageSummary` 类型导入、`getAssistantUsage` 导入；
  - 运行偏好初始加载后的 usage 拉取、`finally` 中每次运行结束后的 usage 刷新。
  - 后端 `GET /api/v1/assistant/usage` 与用量账本保持不变（仍是配额 / 其他消费方可用的接口）；`AssistantUsage` 类型仍用于会话消息的 `usage` 字段。
- 浮层整体 CSS `zoom: 0.8`（基准 340px → 视觉约 272px；字号、间距、色条、列表、内边距随 zoom 等比例缩小），仍保持 `w-[340px] max-w-[calc(100vw-2rem)]` 的响应式约束。
- 上下文浮层的横向偏移钳制计算改为按缩放后的视觉宽度 `340 * 0.8` 预留右边距（避免浮层贴近 / 溢出窗口右缘）；`zoom` 与 `left` 同在一个 style 对象上。
- 相关注释更新为 CR-390。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 仅 `apps/web/src/app/page.tsx`（上下文浮层 UI、移除页面内 usage 拉取） |
| 接口 API | 否 | `GET /api/v1/assistant/usage` 保留；只是不再由对话页在加载 / 运行后主动拉取用于浮层页脚 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无变化 |
| 其他前端页面 | 否 | AppShell 等不受影响；usage 接口仍可由其它消费者调用 |

## 4. 兼容性与迁移

- 无迁移 / 无接口变化。UI 文案调整：浮层不再显示「今日助手 / token 不限额」；总 token 用量 / 配额仍可经 `GET /api/v1/assistant/usage` 查询。
- `zoom` 在 Chromium / Edge / Firefox 126+ / Safari 均可用；不影响 `prefers-color-scheme` 深色主题与 4 个强调色（CR-384）。
- 窄视口下 `max-w-[calc(100vw-2rem)]` 仍在（zoom 后的实际宽度可能更保守，但不会溢出）。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过。
- 检索确认 `page.tsx` 中已无 `assistantUsage` / `AssistantUsageSummary` / `getAssistantUsage` 引用（仅保留会话消息 `usage?: AssistantUsage`）。
- 本次为纯前端样式 / 局部状态清理，不改后端；最近一轮全量回归 `python -m pytest -q` 为 **927 passed, 6 skipped**（CR-387 收尾，本次未重跑后端全量）。
- 未做浏览器逐像素截图验收（按用户截图对比目测应约 0.8 倍）；`zoom` 对弹层的精确高度需浏览器确认。

## 6. 回滚方案

`git revert <本次提交>`，或在 `apps/web/src/app/page.tsx` 中：

1. 把 `style={{ left: contextPanelOffset, zoom: 0.8 }}` 改回 `style={{ left: contextPanelOffset }}`，偏移钳制里的 `340 * 0.8` 改回 `340`；
2. 恢复底部的 `assistantUsage ? ... 今日助手 ... : null` 页脚，重新引入 `getAssistantUsage` / `AssistantUsageSummary` 与 `assistantUsage` 状态及两处拉取（初始加载 / `finally` 运行结束）。

## 7. 遗留与下一步

- 今日助手用量信息不再在对话页浮层展示；如仍需要在别处快速查看，可后续放到独立的用量 / 计费入口（不占上下文浮层）。
- `zoom` 是整体缩放而非重新排版的响应式字号；用户若觉得还需更小或更大，可调整 `0.8` 系数。
- 未做浏览器自动化截图 / E2E 的像素对比；无前端单元测试覆盖 `page.tsx`（现有 tsc 验证）。
- 上下文浮层依然是估算值 / 服务端 usage 混合（保留原逻辑，未改）。

## 8. 决策记录

- **删除页脚而非保留 toggle**：用户明确要求删除；上下文浮层聚焦「窗口已用」本身，减少高度。
- **用 CSS `zoom: 0.8` 做等比例缩放**：改动最小，字号 / 间距 / 色条一起缩放；同步修正偏移以匹配视觉宽度，避免 340px 计算造成右缘贴边。没有改全局字体（全局字号是 CR-386 的整体规范）。
- **不删除后端 usage 查询**：账单数据与其它消费者可能需要，只移除对话页为页脚做的拉取。
