# CR-20261222-385 · 插件页：MCP 自助接入、技能本机/云端双模式、内置启停与 AI 自动匹配，顶部去前进后退，滚动条稳定

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-385 |
| 项目版本 | v0.302.0 → v0.302.1 |
| 变更类型 | feat（MCP/技能自助接入、AI 自动选技能）+ fix（顶部箭头、只读字样、切 tab 滚动条跳动） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端 + 助手领域） |
| 关联里程碑 | M1 内测 · 插件与技能 |
| 关联 CR | CR-374（插件页初版）、CR-377（租户 MCP 注册表 CRUD/加密/测试）、CR-382/383/384（并行子 agent/知识库/设置中心，本提交一并带上其已完成工作）；用户反馈：`<>` 可删除；插件/技能切换右侧滚动条导致页面变动、删除只读字样；用户可自行添加 MCP（提供标准范式）、自行添加 skill 并选择是否上传云端；内置 skill 可启停、启用后 AI 按任务自动选择 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

### 1.1 顶部与滚动条 / 文案

- `TopBar.tsx`：删除顶栏的返回/前进两个箭头按钮（`<` `>`），顶栏只保留侧栏开关与 文件/编辑/视图/帮助；视图菜单中的返回/前进项保留（无箭头位置变化）。
- `AppShell.tsx`：`<main>` 增加 `[scrollbar-gutter:stable]`，滚动条槽位始终预留；实测 1440×900 下插件/技能两个 tab 的 main `clientWidth` 均为 1177（`width=1192`，稳定 15px gutter），不再出现切换时内容区宽度跳动。
- 插件页 `switchTab()` 切换时把 main 滚回顶部，避免长列表滚到中途切换后停在半空。
- 删除插件页所有可见「只读」字样：标题说明、已启用行、MCP 列标、8 个预设描述、未配置/默认说明、页脚、标准范式里的相关措辞；后端 `read_only` 安全约束不变（新增仍以 `read_only=true` 保存）。

### 1.2 MCP 自助接入（复用 CR-377 既有 `POST/PATCH/DELETE /assistant/mcp-servers`）

- 「添加」按钮在插件 tab 变为打开 **添加 MCP 服务器** 弹窗（`aria-label=添加 MCP 服务器`）：
  - 8 个预设连接器快捷 chip（选择后回填 connector/name/推荐权限）；可手填 `connector`、名称、Streamable HTTP 端点 URL、Bearer Token（密码框，只提交不显示）、最小权限码（8 个只读权限）、允许工具（逗号/换行分隔，空=全部）、超时（1–60s）、允许访问私有网络；
  - **标准接入范式**（可展开）：说明 Streamable HTTP MCP JSON-RPC `initialize → tools/list → tools/call`、Bearer Token 只在服务端加密不回显、仅暴露查询类工具，并给出完整字段 JSON 示例；
  - 保存调用 `createAssistantMcpServer`（固定 `read_only:true`），成功后刷新 options/preferences/skills 与 `listAssistantMcpServers`，新连接器立即出现在列表；提示点击「+」启用；
  - 通过 `connector` 映射 options 的 `t-<connector>` 与注册表行 id（不同），为租户级自定义服务器展示「移除」；确认后调用 `deleteAssistantMcpServer` 并刷新；
  - 自定义连接器无 logo 时显示首字母占位块，不出现破图；未配置显示「未配置」，已配置但服务端禁用显示后端 reason。
  - 无 `settings:write` 权限的账号点击添加时提示仅租户管理员可添加；普通用户仍可管理自己的技能。
- 注意：当前 dev 环境 `IDCA_ASSISTANT_MCP_ENABLED=false`，租户新增的服务器会被 options 标为 available=false（reason「服务端已禁用此 MCP 服务器」），需部署管理员开启该总开关后方可 + 启用。

### 1.3 技能：内置启停 + 自定义云端/本机双模式

- **后端**（新增 `domains/assistant/skills.py`、模型 `AssistantSkill`、迁移 `0082_assistant_skills.py`、API）：
  - 5 个内置技能（文档审查 / 法规检索与问答 / 影响评估（DPIA）/ 数据出境评估 / 产品合规审查）定义 prompts/triggers，默认停用；`assistant_skills` 保存用户 enabled 覆盖（builtin=True 行），内置不可改名/删除；
  - 自定义技能：`POST /api/v1/assistant/skills`（name/description/prompt/triggers/enabled）保存到云端（cloud=true）；`PATCH /api/v1/assistant/skills/{id}` 启停/更新；`DELETE` 删除；`GET` 返回内置 + 云端自定义；
  - 每个用户（tenant_id + user_id）隔离；`user_id+key` 唯一，key 由名称生成并去重；triggers 自动去重、最多 24 个。
- **前端**（`plugins/page.tsx` + `lib/api.ts`）：
  - 技能 tab 从 API 读取 5 个内置 + 云端自定义；显示启用状态、触发词、提示词摘要、「内置/云端/仅本机」徽标；内置与云端用 `role=switch` 调 PATCH；删除自定义（确认后 DELETE）；
  - 「添加技能」弹窗：名称、描述、提示词、触发词，**上传云端** 复选框（默认勾选）/ 保存后立即启用；不上传时写入 `localStorage["idca.localSkills.v1"]`（仅本机，不上传服务端、不参与 AI 自动匹配），卡片上可稍后「上传云端」→ POST 后移出本机；
  - 顶部/tab 计数、搜索、提示条更新：已启用技能数、自动选择说明；无匹配时引导创建。

### 1.4 启用技能后的 AI 自动选择

- `run_service.prepare_run` 读取 `enabled_skills_for_runtime`（内置 enabled 行 + 云端自定义 enabled 行）并放入 `PreparedRun.skills` → `RunContext.skills`；`stream_assistant_run` 用最新用户消息与 triggers 命中数调用 `select_skill`，写入 `RunContext.selected_skill`。
- 本地规划器：命中后发一条 thinking「已根据任务自动选择技能「<名称>」。」；模型规划器：在 system prompt 追加已启用技能摘要与选中技能 prompt（截断 1200 字），并同样输出 thinking；没有命中/没有启用技能时行为与 CR-384 前完全一致（不影响既有默认流程与测试）。
- 实测：PATCH 启用 `builtin-doc-review` → 打开对话发「请帮我审查这份隐私政策」→ 页面事件流出现「已根据任务自动选择技能「文档审查」。」→ 结束后恢复停用。
- 说明：自动匹配是基于 triggers 的确定性预选（不是向量语义）；模型规划器会读取技能 prompt；本地确定性规划器只显示已选技能并沿用现有 intent/工具。自定义技能未填 triggers 时不会被自动选中。

## 2. 影响范围

后端：`platform/models.py`、`api/routers/assistant.py`、`domains/assistant/{skills,runtime,run_service}.py`、迁移 `0082_assistant_skills.py`（0083/0084 已在其后串接）、`tests/test_assistant_skills.py`。
前端：`app/plugins/page.tsx`、`lib/api.ts`、`components/AppShell.tsx`、`components/TopBar.tsx`。
本工作区同时包含并行完成的 CR-380/382/383/384（agent eval、子 agent 扩展、知识库、设置中心）改动，一并在本提交落库。

## 3. 验证方式与结果

- `npx tsc --noEmit`（全前端）通过；`ruff check src tests` 通过。
- 新增 `tests/test_assistant_skills.py` 4 项通过（内置启停/自定义 CRUD/校验/本地运行时自动选择）；与并行测试合跑 `test_assistant_skills + subagents + eval_harness + knowledge_api + user_ui_preferences` **44 passed**；更早与 runtime/v2/mcp_registry/hooks/usage 合跑 **36 passed**。
- Headless Chrome（1440×900，admin）：
  - 初始插件页 tab「插件 8 / 技能 5」、无「只读」、顶栏 `aria-label` 仅「收起侧边栏」等（无返回/前进箭头）；main width 1192、clientWidth 1177、`scrollbar-gutter=stable`，切到技能 tab 后 clientWidth 仍 1177；
  - 启停内置「文档审查」成功；添加云端技能（UI测试技能）成功并生成卡片；添加本机技能→仅本机→上传云端→云端→删除成功；
  - 添加 MCP 弹窗含标准范式；保存 `ui-test-mcp` 后列表出现自定义卡片（首字母占位、移除按钮），点击移除并确认后删除；测试数据已清理（dev DB 无残留自定义 skill/MCP）；
  - 启用内置后真实对话事件流自动出现选择技能 thinking（见 1.4），随后停用恢复。
- 未重跑全量 pytest（并行 session 正在跑；本轮另行跑过上述 44 项）。

## 4. 回滚方案

`git revert <本次提交>` 会影响包含并行 CR-380/382/383/384 的合并提交，需按文件回退；单独回退本 CR：删除 `skills.py`/迁移 0082/`test_assistant_skills.py`，撤销 models 中 `AssistantSkill`、router 中 skills 路由、`runtime.py`/`run_service.py` 中 skills 注入，还原 `plugins/page.tsx`、`api.ts` MCP/技能函数、`AppShell` gutters、`TopBar` 箭头；同步版本号/changelog。

## 5. 遗留与下一步

- MCP 自助管理仅对 `settings:write`（租户管理员）开放；普通用户不能新增租户共享服务器；若需要「每个用户自己的 MCP」需要独立建模。
- dev 环境 MCP 总开关默认关闭，新增服务器需管理员打开 `IDCA_ASSISTANT_MCP_ENABLED` 后才 available；此外 MCP 测试按钮已有后端 `/test` 但本页暂未放测试按钮（仅新增/移除/启停）。
- 本机技能（未上传）只保存浏览器 localStorage、不会自动匹配，也不会出现在聊天页快捷 Skill 菜单；聊天页快捷菜单仍是原有的静态 5 条提示词，未与启用状态联动。
- 技能暂未提供编辑界面（仅创建/启停/删除/上传）；内置技能 prompt/触发词为代码内置，不可在 UI 修改。
- 自动匹配为 triggers 关键词命中，非语义模型选择；未填触发词的技能只能手动在聊天页使用或被上传但不自动选中。
- 并行 CR-380/382/383/384 已完成工作随本提交一起落库，其各自的详细验证以其 CR 文档为准。

## 6. 决策记录

- 只读状态只在后端保持，界面文案按用户要求去掉「只读」；MCP 仍强制 read_only=true。
- MCP 新增不复制 CR-377 后端能力，直接复用现有租户注册表；以 connector 作为 options 与 DB 行的关联键，解决 options 的 `t-<connector>` 与 DB uuid 不一致。
- 技能启用状态采用「用户级覆盖行」而不是改 preferences JSON：内置定义在代码里、可随版本更新；自定义云端技能独立行；本机技能完全在浏览器。
- 自动选择采用确定性 triggers 预选 + 模型 system prompt 注入；未启用技能/未命中不改变默认行为，避免回归。
