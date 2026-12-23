# CR-20261223-411 · 移除侧栏垃圾图标 + 导入 7 个 Codex 技能到自带技能库 + 技能页搜索/关键词/一键全开/上传 SKILL.md

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-411 |
| 项目版本 | v0.315.0 → v0.316.0 |
| 变更类型 | feat/fix（技能库扩充、插件/技能页面交互、上传技能文件、侧栏清理） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联里程碑 | M1 内测 · 插件与技能 |
| 关联 CR | CR-382（技能库 / 自定义技能 / 云端与本机）、CR-377（MCP 连接器 / 凭据仅服务端）、CR-405（侧栏右键菜单） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户本轮提出：

1. 侧栏项目/会话行的 hover 垃圾（删除）图标可以删掉；右键菜单已有「永久删除」。
2. 将 `D:\BBB\agent\Codex\data\skills\.system` 下的 7 个技能包全部纳入本项目自带技能库，并统一存放：
   - `skill-installer`
   - `create-statusline`
   - `imagegen`
   - `match-settings-to-the-task`
   - `openai-docs`
   - `review-agent`
   - `skill-creator`
   - 另一个路径 `D:\BBB\agent\Codex\data\skills/` 下仅存在 `.system`（无其它技能）已检查。
3. 连接外部数据源（MCP 连接器）与技能；**凭据只配置在服务端，不保存在浏览器**（保持既有 MCP 行为）。
4. 删除技能/插件页的多段说明字样：
   - 「已启用 X 个技能 · 启用后 AI 会根据任务自动选择」
   - 「支持内置与自定义技能，可在对话中自动匹配」
   - 「MCP 连接器仅支持服务端声明的服务器；未配置的连接器不会在网络中自动发现。插件能力与平台设置和账号中的助手偏好配合使用。」
   - 「启用后的技能会在每次对话时按任务与触发词自动匹配；没有匹配到技能时按普通助手回答。内置技能默认停用，可随时启停；自定义技能可以选择上传云端（跨设备、参与自动匹配）或只保存在本机浏览器。」
5. 将技能相关操作移动到「技能」下面；给技能增加按关键词筛选 + 搜索栏；增加一键全开/关按钮；「添加技能」按钮点击后需要用户上传技能文件（不是从空白表单创建）。

## 2. 变更内容

### 2.1 侧栏垃圾图标

- `AppShell.tsx`：删除项目行和最近会话行右侧的 hover 红色垃圾桶按钮（`requestDelete("project"/"session")` 对应 `<TrashIcon />`），移除不再使用的 `TrashIcon` 函数。
- 删除入口仍保留在右键菜单「永久删除」；确认弹窗 / 清理逻辑不变。

### 2.2 自带技能库导入（统一存放）

- 新增目录 `src/idca/domains/assistant/builtin_skills/`（随 Python 包）：
  - `skill-installer/`（8 文件）
  - `create-statusline/`（4 文件）
  - `imagegen/`（12 文件，含 scripts/assets/references/LICENSE）
  - `match-settings-to-the-task/`（2 文件）
  - `openai-docs/`（17 文件）
  - `review-agent/`（2 文件）
  - `skill-creator/`（9 文件）
  - 全部从用户给定来源 **原样复制**（包括 SKILL.md、agents/openai.yaml、scripts、assets、references、LICENSE）；7 个技能包总计 54 个文件。
  - 统一 `manifest.json`：folder/id/key/name/description/triggers；键与显示名分别为 `skill_installer`「技能安装器（skill-installer）」、`create_statusline`「状态栏生成器（create-statusline）」、`imagegen`「图像生成（imagegen）」、`match_settings`「任务设置匹配（match-settings-to-the-task）」、`openai_docs`「OpenAI 文档与 Codex 知识（openai-docs）」、`review_agent`「审查 Agent（review-agent）」、`skill_creator`「技能创建器（skill-creator）」。
- `src/idca/domains/assistant/skills.py`：
  - 新增 `_skill_markdown_body`：读取 SKILL.md，去掉 YAML frontmatter（包括 UTF-8 BOM）保留完整正文；
  - 新增 lru_cache `_load_imported_skills()`：按 manifest 读取 7 个目录的 SKILL.md，构造 id (`builtin-*`) / key / name / description / prompt / triggers；缺文件或非法目录静默跳过（不会影响原有 5 个内置技能）；
  - 在原 5 个 `BUILTIN_SKILLS` 元组后追加 `_load_imported_skills()` → 当前 **12 个内置技能**；`_BUILTIN_BY_ID` / `_BUILTIN_BY_KEY` 自动包含；沿用默认停用、用户级启停覆盖；
  - 已检查尺寸：12 个内置 prompt 长度分别约 42/35/33/42/32 + 技能上传 3008/5864/18548/757/2396/2387/15105 字符（大 prompt 仅在启用时注入运行时）。
- `tests/test_assistant_skills.py`：内置技能数量断言 5→12，并新增断言 7 个导入 key 均在列表中。
- 目前这 7 个技能的原说明依赖 Codex 专属工具/脚本环境（例如 imagegen 的内置 image_gen 工具、match-settings 的 codex_settings 工具、skill-installer 的安装脚本）；纳入本库表示正文与资源已进入项目技能仓库，实际调用时按本系统运行时（模型规划器 + 工具集）执行，不保证 Codex 专有工具在本系统可用。

### 2.3 插件/技能页面 UI（`apps/web/src/app/plugins/page.tsx`）

- **删除说明文字**：
  - 删除技能 tab 的「已启用 N 个技能 · 启用后 AI 会根据任务自动选择」状态行（`enabledSkillCount` state 派生移除）；插件 tab 的「已启用 N 个连接器」保留。
  - 删除「支持内置与自定义技能，可在对话中自动匹配」右侧说明。
  - 删除技能区底部长说明段落。
  - 删除底部「MCP 连接器仅支持服务端声明的服务器；未配置的连接器不会在网络中自动发现。插件能力与平台设置和账号中的助手偏好配合使用。」及平台设置链接。
- **操作移到「技能」下面**：
  - 顶部全局 header：切换到 skills tab 时不再显示「添加技能」按钮与搜索框（仅 plugins tab 显示「添加 MCP」+「搜索插件」）。
  - 技能区 `<h2>技能</h2>` 下新增工具栏（在卡片网格上方），包含：技能搜索框（name/key/description/triggers，带清空 ×，`aria-label=搜索技能`）、关键词下拉（`aria-label=按关键词筛选技能`，选项 = 全部关键词 + allSkills 所有 triggers 去重排序；共约 81 个）、一键全开/关按钮、**添加技能**按钮（黑色 pill）。
  - 切换 tab 时重置 query 和关键词筛选（`switchTab`）；搜索清空/筛选后空态文案保留「没有匹配的技能」。
- **一键全开/关**：
  - 新 state `bulkSkillBusy`、`skillKeyword`；`allSkillsEnabled = allSkills.length>0 && allSkills.every(enabled)`。
  - `setAllSkillsEnabled(enabled)`：遍历 allSkills（内置或 cloud 技能用 `updateAssistantSkill(id,{enabled})`；local 技能改内存 + localStorage），跳过无需改的项；批量完成后 pageNotice「已全部启用技能 / 已全部停用技能」，如有项目失败 `error` 提示数；按钮文字由 `全部启用` / `全部停用` 随状态切换，处理中显示「处理中…」并禁用；bulk 期间禁用技能开关。
- **添加上传技能**：
  - 替换原手动技能表单弹窗为**上传技能文件**弹窗（aria-label 仍「添加技能」）：
    - 点击上传区或文件选择 input：`accept=".md,.markdown,.txt,text/markdown,text/plain"`，≤512KB；
    - 新增 `parseSkillMarkdown(raw,fileName)`：解析 YAML frontmatter 的 `name` / `description`（支持 `>`/`|` 折叠多行）/ `triggers`（内联 `[a,b]`、逗号/顿号分隔或下列 `- item` 列表）；无 frontmatter 用文件名作默认名称、正文首个非空非标题行作默认描述；未知字段忽略；description 截断 500，triggers 去重最多 24；正文去 frontmatter；
    - 文件读入后填入 skillForm：技能名称（可编辑，≤120）、触发词（可编辑，逗号/换行分隔）、描述（可编辑，≤500）、技能正文 textarea（可编辑，显示字符数 / 50000）；不选文件不显示提交表单；读取中禁止提交；
    - 保留「上传云端 / 只保存本机」与「保存后立即启用」checkbox、原 `submitSkill` 保存逻辑、错误提示（空正文、扩展名不支持、>512KB、>50000 字符、读文件失败）；
    - 上传成功后自动填入技能列表并关闭弹窗；错误时保留弹窗；
    - 空态文案改为「还没有技能，点击「添加技能」上传技能文件」。
- **凭据仅服务端**：MCP 服务器添加弹窗的 Bearer Token 仍只作为一次请求体传到服务端，由服务端加密存储；前端不写 localStorage / cookie，也不回显；本轮未改变 MCP 连接器逻辑与列表/开关/添加/移除能力。
- 后端自定义技能上限：`AssistantSkillCreate.prompt` 与 `AssistantSkillUpdate.prompt` 的 max_length 8,000 → **50,000** 字符（支持上传完整 SKILL.md；DB 字段本身是 Text）；`description` 500、triggers 24 不变。
- 其它：无 DB 迁移；MCP 与技能表结构不变；新增 `useRef` 仅用于技能文件 input。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `AppShell.tsx` 去两个 hover 垃圾桶按钮 + 移除 TrashIcon；`app/plugins/page.tsx` 大量技能工具栏/上传解析/批量开关/删说明 |
| 后端代码 | 是 | `skills.py` 增加 manifest+SKILL.md 加载、12 个内置；`assistant.py` 自定义技能 prompt 上限 50k；新增 `builtin_skills/` 资产文件（54 files，约 340KB） |
| 数据库迁移 | 否 | 无表结构变化；`assistant_skills` 既复用于内置启停覆盖（导入技能首次启用才建行） |
| API | 否 | 无新路由；既有 skills 列表/更新返回枚举扩大（新增 7 个内置技能），custom skill payload 上限放大 |
| 凭据/安全 | 是（保持） | MCP Bearer Token 仅请求体 → 服务端加密存储；未落浏览器存储、不回显；导入技能文件纯文本，无执行；manifest 路径做 folder 简单校验 |
| 部署 | 是 | 打包需包含 `builtin_skills/**` 非-Python 资源（hatch packages 包含 src/idca 下文件；若正式构建缺资源需 `artifacts` 调整） |

## 4. 兼容性与迁移

- 现有技能启停状态按 key/id 保留；新增 7 个内置技能初看无 row → `enabled=false`（默认停用），用户可在新工具栏「全部启用」。
- **本机测试账号** 在执行一键全开测试后恢复为测试前状态（测试读取初始 enabled 全部为 true；如用户在测试期间有操作请以实际状态为准）。测试创建的临时云端技能已删除；localStorage 原始值恢复。
- 原手动创建技能入口被文件上传替换；后端仍支持直接 API 创建。上传格式为非官方自定义扩展（与 Codex SKILL.md 兼容）；仅支持单文件文本，不解析 zip / 附带 scripts；如要导入带资源包需后续扩展。
- 原内置 5 skill 的 prompt/triggers 未变；7 个新 skill 用 manifest 的 name/desc/triggers 与 SKILL.md 正文；大型 prompt 可能增加上下文消耗。
- `TrashIcon` 仅被侧栏两个按钮使用，删除后无编译引用；永久删除已通过右键菜单可达。
- UI 中曾出现的说明文案已全部删除；若有集成测试引用这些文本需更新。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过。
- 后端 `tests/test_assistant_skills.py`：**4 passed**（更新了内置数量断言 12 + 7 keys）。
- Python 导入检查：`len(BUILTIN_SKILLS)==12`；新增 keys/prompt 长度正常（skill_installer 3008, create_statusline 5864, imagegen 18548, match_settings 757, openai_docs 2396, review_agent 2387, skill_creator 15105）。
- 重启后端后 CDP：
  - `GET /api/v1/assistant/skills` → 200，12 条 builtin=12，新增 7 key 均在；skill tab 显示「技能 12」；
  - `/plugins` 技能 tab：`input[aria-label="搜索技能"]` 存在，placeholder「搜索技能名称、描述或触发词」；`select[aria-label="按关键词筛选技能"]` 存在 81 个选项；工具栏按钮 `全部启用`（测试前）＋`添加技能`；被要求删除的 4 段说明文本在 DOM 中均不存在；侧栏 `aside button[aria-label^="删除项目/删除对话"]` 数量 0。
  - **上传技能链路**：用 CDP 构造 `SKILL.md`（frontmatter name/description/triggers + 正文），填入 input[type=file] change → 弹窗显示「已读取：SKILL.md」，输入字段解析为「临时上传测试技能 / 临时上传链路验证 / 临时上传测试、上传链路验证」；点「保存并上传云端」→ GET skills 出现该技能 enabled=true，弹窗关闭；随后 DELETE 清理（200）。
  - **一键全开/关链路**：点击批量按钮依次更新，实测全启后 12 项均 enabled，随后全停后 enabled 列表为空；恢复初始状态（`restoredMatches=true`，localStorage 原值 `[]` 恢复）。
- 未做：全量后端测试（本轮只跑 skills 4 个用例）；带 assets/scripts 的 SKILL.md 上传不保留资源（仅正文）；未专门验证 MCP 凭据行为是否仍与 CR-377 一致（本轮未改该逻辑）。

## 6. 回滚方案

`git revert <本次提交>`；若仅回退技能库：删除 `src/idca/domains/assistant/builtin_skills/`、还原 `skills.py` 的 loader 与 `BUILTIN_SKILLS` 拼接、把测试数量断言还原 5；回退 plugins page 使用 git；还原 AppShell 两个垃圾桶按钮（如需要）并恢复 TrashIcon；把 assistant.py 技能 prompt max_length 改回 8000。

## 7. 遗留与下一步

- 导入技能中 `imagegen`、`match-settings-to-the-task`、`skill-installer` 等依赖 Codex 专有工具/脚本，不在本系统运行时能力内时应视为“提示词知识库”，实际效果有限；可在 UI 上加平台适用标记。
- 导入 skill 的正文未汉化；提示词/参考文件英文；后续可按需本地化 name/description/triggers。
- 上传技能目前仅支持单 Markdown 文件，不支持 zip / 资源文件 / 自动安装 skills 依赖。
- 一键全开 12 个内置+可能更多 custom 会发送较多请求（串行），耗时长者按钮「处理中…」；没有进度条与取消。
- 本机账号在测试中最终保留了全启用状态（测试恢复基线）；若希望默认只开启 3 个需用户手动启停。
- 原生技能列表包含大 prompt（imagegen 18.5K / skill-creator 15.1K），在模型规划器启用且自动匹配时可能占用上下文/增加延迟；需要后续做摘要瘦身或按需加载。
- 未再跑全量 tests；既有 `test_assistant_skills.py` 已更新并通过 4。

## 8. 决策记录

- **原样复制 7 个技能目录到包内 `builtin_skills/` + manifest**：既统一存放又保留 assets/scripts/references；通过 manifest 提供中文名称/描述/触发词，正文使用原始 SKILL.md（YAML frontmatter 去掉）。
- **内置技能默认停用**：沿用原 BUILTIN 行为，通过用户级 enabled 行启用；一键全开可批量打开。
- **上传入口替代原手动表单**：用户要求点击添加需上传文件；仍保留保存后字段可审阅编辑、云端/本机两个选项与启用选项。
- **只解析纯 Markdown**：避免引入 zip 库与新依赖；支持常见 Codex SKILL.md frontmatter。
- **服务端 prompt 上限 50k**：允许完整上传大型技能正文，同时仍设置上限防止滥用。
- **不写浏览器凭据**：MCP token 仍仅提交到服务端加密存储；技能无凭据。
- **删掉说明文案**：按用户要求，不在页面额外显示教程/告警文字；保留操作控件本身。
