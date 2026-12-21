# CR-20261221-354 · 对话页「优化提示词」接入服务端接口：就地改写、再点还原原稿

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-354 |
| 项目版本 | v0.290.0 → v0.290.1 |
| 变更类型 | feat（前端：对话页魔棒按钮接入 `POST /api/v1/prompts/optimize`，往返切换） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 提示词优化按钮（阶段 1 · CR-C，阶段 1 收尾） |
| 关联 CR | 设计文档 [提示词优化按钮设计规划-20261221.md](../../提示词优化按钮设计规划-20261221.md) §4/§7/§8 阶段 1 CR-C；CR-342（被替换的本地模板扩写）、CR-352（账号偏好）、CR-353（优化接口）；用户要求：点击优化输入框中的文本、优化后由用户自行决定是否发送、**再次点击按钮回到优化之前的提示词** |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-342 起「优化提示词」是前端本地固定模板扩写。CR-353 已提供 `POST /api/v1/prompts/optimize`（元提示改写 + 模板兜底）；本 CR 把对话页魔棒按钮接到后端，并按设计文档实现「就地改写 → 再次点击还原原稿」的往返切换，上送当前对话摘录与项目名。

## 2. 变更内容（`apps/web`）

- **`src/app/page.tsx`**
  - 删除本地模板扩写 `optimizePrompt()`（**空输入填示例任务保留**，不调模型）；新增 `handleOptimizeClick()` 与 `optimizeToggle {original, optimized}` / `optimizeStatus` / `optimizeResult` / `optimizeError` / `optimizeSeq` / `inputRef` 状态。
  - **往返切换**：状态 A（原稿）点击 → `optimizePrompt(content, context)` → 成功且结果 ≠ 原文时进入状态 B（输入框替换为 `optimized`）；**状态 B 再点击 → 还原为优化前原稿**（不调模型）；**状态 A′（原稿未变、有缓存）再点击 → 切回缓存的优化稿**（不调模型）；手动编辑（文本既非原稿也非优化稿）/ 发送 / 清空 → 清空缓存；结果与原文相同（如模板兜底遇已带前缀）不进入往返态；等待期间输入被改动则丢弃结果、不覆盖用户输入。
  - **上送上下文**：`buildOptimizeContext()` 只取当前页面 `messages` 的最近 6 条 / 2000 字（`assistant` 取 `reply.title + "\n" + reply.body`；从最新往前累加，单条超限截断加「…」）+ 所选项目名 `projectName`；**不送**侧栏「历史对话」（审查记录）、其它 localStorage 或其它页面数据。
  - **状态条**（仅状态 B 显示）：`已优化 · {引擎徽标} · 再点魔棒还原`（13px `text-ink-muted`、单行 `truncate`，尾部 TooltipHint「草稿与当前对话仅用于本次改写，不写入对话记录」）；引擎徽标：`llm` → `模型生成 · {model}`，模板兜底 → `模板扩写`，降级 → `模板扩写（模型暂不可用）`。
  - **按钮**：状态 B 激活态 `bg-accent-weak text-accent`，`aria-label`「还原优化前的提示词」/ `aria-pressed`；loading 禁用 + 旋转环 + 提示「优化中…」；失败行内 `text-danger`（`ApiError.message` 优先，否则「优化失败，请重试」），草稿保留。
  - 优化不自动发送：采用（状态 B）后是否发给 agent 仍由用户点发送 / 回车决定；`send()` 与 `routeIntent()` 行为不变；优化固定走服务端 `IDCA_LLM_*`，与前端模型选择器（本地偏好）解耦。
- **`src/lib/api.ts`**：新增 `optimizePrompt(content, context?)` → `POST /api/v1/prompts/optimize`。
- **`src/lib/types.ts`**：新增 `PromptOptimizeContext`、`PromptOptimizeResult`。

## 3. 影响范围

仅 `apps/web` 对话页（开始态与对话态共用的输入框）与 `lib` 类型 / API 封装；无后端、接口、迁移改动。

## 4. 验证方式与结果

- `npx tsc --noEmit`：通过；浏览器控制台无新增报错（仅登录前 401，属旧页面加载）；
- **实机**（本会话自起 api:8000 + web:3000；`.env` 未开启 `IDCA_LLM_ENABLED` → 模板引擎）：
  - 输入「帮我看看这个隐私政策合不合规」→ 点魔棒 → 输入框变为「请以合规专员的视角处理以下任务：…。要求：…」，状态条「已优化 · 模板扩写 · 再点魔棒还原」，`aria-label`「还原优化前的提示词」、`aria-pressed=true`；
  - **再次点击 → 恢复原稿**「帮我看看这个隐私政策合不合规」（Network 无新请求）；第三次点击 → 切回同一优化稿（无新请求）；
  - 手动编辑 → `aria-label` 回「优化提示词」、缓存清空；
  - 先发送一条消息再优化 → 捕获请求体 `{content, context:{project:"", conversation:[{role:"user",…},{role:"assistant", text:"<标题>\n<正文>"}]}}`，响应 200；
  - `/account`「助手偏好」区块加载 / 保存（「已保存」）/ 清空后 GET 返回三个空串；
  - 375 / 768 / 1440 视口：`scrollWidth - clientWidth = 0`（状态条不溢出）。
- **全量回归**（本 CR 提交前）：`uv run pytest -q` → **834 passed + 6 skipped**（329.5s；813 基线 + CR-352 的 5 项 + CR-353 的 16 项）；`uv run ruff check src tests` 通过；`alembic check` 无漂移。
- 说明：LLM 引擎（非模板）路径在本机以单测 fake 覆盖（CR-353）；真实模型调用需开启 `IDCA_LLM_ENABLED` 与 `IDCA_LLM_*` 后复测。

## 5. 回滚方案

revert 本 CR（恢复本地模板扩写）。

## 6. 遗留与下一步

- 提示词优化按钮阶段 1 完成：CR-352（账号偏好）→ CR-353（后端接口）→ CR-354（前端接入）；3 个提交均为本地提交，推送遵守「每天至多一次」，推送前先 `git fetch` 防撞号；
- 阶段 2 候选（见设计文档 §8）：租户自定义优化模板（`{content}` 必填、`{context}/{preferences}` 可选，迁移 0076）、原稿 / 优化稿对照与 `changes/questions` 展开面板、风格档（standard / concise / thorough）、继续优化（两轮迭代）/ 换一版、空输入 starter 菜单、快捷键 `Ctrl+Shift+O`、`intent` 流程提示；
- 阶段 3：反馈采集（采用 / 还原 / 编辑幅度）与离线评测（`eval/` 数据集 + promptfoo 可选 + held-out / 回归门禁）。

## 7. 决策记录

- 往返缓存由前端持有、第二 / 三次点击不调模型：零成本、结果确定；要重新改写，改动草稿后再点（阶段 2 加「换一版」）；
- 手动编辑即清缓存：不静默覆盖用户改动，新文本即新原稿；
- 结果与原文完全相同（模板幂等）不进入往返态，避免「点了没反应」的假激活；
- 只上送当前页面 `messages` 摘录与项目名，不送审查记录 / 历史数据（与 CR-353 服务端边界一致）；
- 失败不做前端模板降级：模板兜底已在服务端（CR-353），前端只呈现服务端结果或错误消息；
- 状态条用单行 `truncate` + 尾部透明说明 TooltipHint，避免长模型名在窄视口溢出。