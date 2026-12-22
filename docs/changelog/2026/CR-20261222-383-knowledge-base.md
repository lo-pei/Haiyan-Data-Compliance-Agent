# CR-20261222-383 · 文档库下新增个人知识库：账号云端 / 本地文件夹双模式、双向链接与 RAG 问答

> **后续变更（CR-397，2026-12-22）**：本地模式已由浏览器 File System Access 文件夹改为**本地优先的服务端文件存储**（安装根 `knowledge/<租户>/<用户>/`）+ 一个总知识库 / 多个分知识库 + 每分知识库「同步云端」开关。本 CR 中「浏览器本地文件夹 / 本地不写服务端审计 / 不调用云端模型」等是 CR-383 交付时的初版口径，现以 [知识库本地优先重构](../知识库本地优先重构-20261222.md) 与 CR-397 为准；旧云端 API、CR-387 助手工具与 CR-394 评测仍保留。

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-383 |
| 项目版本 | v0.300.0 → v0.301.0 |
| 变更类型 | feat（全栈：个人知识库；账号级云端 4 表 + 16 个接口 + RAG；前端 `/knowledge` 与本地文件夹适配） |
| 日期 | 2026-12-22 |
| 责任人 | A（全栈） |
| 关联里程碑 | M1 内测 · 文档库体验改进 |
| 关联 CR | 用户需求：在文档库下面增加一个知识库，用户可自行添加内容，规范参考 Wiki / RAG / Obsidian 与 GitHub 开源项目；可选择随账号转移（云端，登录即可浏览该账号内容）或不随账号转移（存在本地文件夹）。CR-364（文档库 `/library`）；CR-377 / CR-382（并行会话，迁移编号让位 0083） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

文档库（CR-364）只聚合「已经产生的」对话、审查报告与导出文件，用户不能沉淀自己的合规笔记、法规解读与项目经验，也不能基于这些内容检索问答。本次在侧栏「文档库」正下方新增「知识库」入口（`/knowledge`），提供：

1. **自行添加与组织内容**：新建 / 编辑 / 删除 Markdown 笔记，支持文件夹、标签、别名、Markdown 实时预览、导入 `.md / .markdown / .txt`（可整文件夹导入 Obsidian 风格目录）、导出单篇 `.md`；已有本地 Markdown / Obsidian 文件夹可直接作为知识库打开。
2. **Wiki 骨架**：`[[标题]]`、`[[标题|别名]]`、`[[标题#章节]]` 双向链接、别名链接、反向链接、标题大纲、全文搜索（标题 / 标签 / 正文）、云端历史版本（每篇最多 50 条，可预览与恢复）；改名自动改写其他笔记中指向旧标题的双链（别名链接保持有效）。
3. **Obsidian 语法与本地心智**：vault = 文件夹；笔记 = 标准 Markdown + YAML frontmatter（`tags` / `aliases`，未知属性原样保留）；`[[wikilink]]`、标签、反链、关系图谱；本地模式直接读写用户选择的文件夹中的 `.md`，不造私有格式。
4. **RAG 问答**：标题感知分块（约 500 字目标 / 75 字重叠，单块 ≤800 字）→ 中文 bigram + 英文词 IDF 加权检索 → 可选模型作答 → **逐条引用核验**（`ref` 在命中范围内、`quote` 是片段连续原文）→ 无命中 / 模型未启用 / 失败 / 引用不可核验 / 回答出现无来源 `[n]` 时**明确回退为原文摘录**，不伪造结论。云端与本地模式都有问答；本地模式仅在本机检索与摘录，不调用云端模型、不上传内容。
5. **两种存储模式（创建知识库时选定）**：
   - **随账号转移（云端）**：数据落库，按 `tenant_id + user_id` 隔离；只要登录同一账号，换设备 / 浏览器仍可浏览与编辑。管理动作写审计（只记 ID、计数、版本等元数据，不记正文 / 问题原文）。
   - **不随账号转移（本地文件夹）**：通过浏览器 File System Access API 直接读写用户选择的本地文件夹；目录句柄只存当前浏览器 IndexedDB，本地登记按登录用户隔离显示；内容不经过任何网络接口、不写服务端审计。浏览器不支持或拒绝授权时停在原地并说明，**绝不静默改为上传**。

规范参考与取舍见 [知识库设计参考-20261222.md](../知识库设计参考-20261222.md)：Wiki 取页面树 / 修订 / 搜索 / 权限与审计，不取多人实时协同；Obsidian 取 vault、Markdown + frontmatter、双链 / 别名 / 反链 / 图谱，不取块级双链、嵌入与插件；RAG 取分块、引用核验与失败显式回退，不引入向量库 / 重排；开源项目只借协议与产品思路（Outline、Wiki.js、SiYuan、Logseq、Foam、Quartz、Khoj、Onyx、RAGFlow 等），不引入重型依赖。**500 字 / 15% 重叠、bigram+IDF、Top-K 等是 IDCA 自定参数，不冒充外部标准。**

## 2. 变更内容

### 2.1 后端（`src/idca`、`alembic`、`tests`）

- **迁移 `0083_knowledge_base.py`**（`down_revision = "0082_assistant_skills"`；并行会话已占用 `0082_assistant_skills`，本迁移让位顺延）新建 4 表：
  - `knowledge_bases`：`tenant_id` / `user_id` / `name` / `description` / 时间戳；`(tenant_id, user_id, name)` 唯一；`(tenant_id, user_id, updated_at)` 索引；每用户最多 50 个。
  - `knowledge_notes`：`kb_id` 外键、`title` / `folder` / `content` / `tags` JSON / `aliases` JSON / `extra_frontmatter` / `version` / 时间戳；`(kb_id, title)` 唯一；`(kb_id, folder)` 索引；每库最多 500 篇、总正文 ≤2,000,000 字、单篇 ≤200,000 字。
  - `knowledge_note_revisions`：更新 / 恢复前保存旧版本快照（标题、目录、正文、标签、别名、extra frontmatter、版本、`saved_by`、`saved_at`）；每篇最多保留最近 50 条。
  - `knowledge_chunks`：保存笔记时按 Markdown 标题分节重建检索分块（`heading`、`content`、`char_start` / `char_end`、`chunk_index`）；删除 / 更新 / 恢复时同步重建或清理。
- **`domains/knowledge/`**：`contracts.py`（请求 / 响应模型与规范化校验）、`markdown.py`（标题感知分块、wikilink 扫描 / 改写、反链上下文、bigram / IDF 检索、摘录与 snippet）、`rag.py`（引用映射、摘录式回退、无命中拒答、`[n]` 标注提取）、`service.py`（账号级 KB / 笔记 / 修订 / 导入 / 链接解析 / 别名反链 / 改名级联改写 / 搜索 / 检索 / 审计 detail 组装）。
- **`llm/knowledge_rag.py` + `llm/prompts/knowledge_rag_v1.md`**：`KnowledgeRagChannel` 只依据编号片段作答；严格 JSON；`ref` 越界、`quote` 非对应片段连续原文、重复 / 空引用一律丢弃；回答正文中的每个纯数字 `[n]` 标注都必须有已核验引用，否则判为不可核验并由路由回退摘录式（无标注同样回退）；保留模型原始 `ref` 作为 `index`，部分引用无效时仍与正文标注对齐。
- **`api/routers/knowledge.py`**：`/api/v1/knowledge` 共 16 个端点（全部 `CurrentUser`，任意登录角色可用；跨账号 / 跨租户 / 未知 ID 统一 404）：
  - `GET /meta`；`GET/POST /bases`；`PATCH/DELETE /bases/{kb_id}`；
  - `GET/POST /bases/{kb_id}/notes`；`GET/PUT/DELETE /bases/{kb_id}/notes/{note_id}`；`POST /bases/{kb_id}/notes/import`；
  - `GET /bases/{kb_id}/notes/{note_id}/revisions`、`GET .../revisions/{revision_id}`、`POST .../revisions/{revision_id}/restore`；
  - `GET /bases/{kb_id}/search`、`POST /bases/{kb_id}/ask`。
  - `PUT` 支持 `expected_version` 乐观并发：版本不一致返回 409（新增 `KnowledgeConflictError` code 1012，提示刷新后重试）。
  - `import` 一次 1–100 篇，逐条校验；非法 / 重名（含批内重复）记 `skipped`，不中断；`overwrite=true` 时覆盖同名并生成新版本。
  - 审计事件：`knowledge_base_created/updated/deleted`、`knowledge_note_created/updated/deleted/imported/restored`、`knowledge_question_answered`；detail 只含 ID、长度、计数、版本、布尔、`note_id` 列表等，不含正文、问题原文或引用片段。
- **`platform/models.py` / `errors.py` / `api/main.py`**：追加 4 个 ORM 模型、`KnowledgeConflictError`、挂载路由；`alembic check` 零漂移。
- **别名双链对齐**：`_link_targets` 同时映射标题与别名（标题优先，别名不覆盖任何笔记标题）；出链 `[[别名]]` 正确解析 `target_id`；反链检测标题或任一等价别名；标题改名只改写指向旧标题的链接，别名链接保持有效。

### 2.2 前端（`apps/web`）

- **入口与导航**：`AppShell.tsx` 新增 `knowledge` 图标、侧栏「知识库」行（紧跟「文档库」下方）与移动端菜单项；`DocLibrary.tsx` 标题栏新增「知识库」入口；新增独立页面 `/knowledge`（`app/knowledge/page.tsx`，`AppShell active="knowledge"`）。
- **`components/KnowledgeWorkspace.tsx`**：知识库工作区，包含：
  - 知识库空间列表（云端 / 本地徽标、笔记数、本地「需授权」状态与授权入口）、新建 / 重命名 / 删除（本地仅移除登记，明确不删本地文件）、空态双模式引导卡。
  - 搜索（260ms 防抖，云端走 API、本地在本机扫描）、标签筛选、按文件夹折叠的笔记树、全文搜索结果（标题 / 路径 / 摘要）。
  - 笔记阅读视图：标题、目录、标签、别名、更新时间、字数、Markdown 渲染、大纲跳转、反向链接卡片、存储说明；操作：编辑、下载 `.md`（含 frontmatter）、历史（仅云端）、删除。
  - Markdown 编辑器：标题 / 文件夹（datalist）/ 标签 / 别名、工具栏（加粗 / 斜体 / 标题 / 列表 / 引用 / 行内代码 / 双链 / 链接）、编辑 + 实时预览双栏、字数与未保存提示、`Ctrl/⌘+S` 保存、未保存离开二次确认、409 冲突提示、本地标题 / 文件夹变更即重命名 / 移动文件。
  - 历史版本面板：列表、预览、恢复（恢复前确认并说明当前版本先入历史）；恢复后刷新笔记与链接。
  - 导入弹窗：选择多个 Markdown 文件或整个文件夹（如 Obsidian 库）；保留 frontmatter 标签 / 别名与相对目录；同名默认跳过，可选覆盖；显示导入 / 跳过计数与原因；一次最多 100 篇、单文件 ≤1 MB。
  - RAG 问答面板：问题输入、示例问题、加载 / 错误 / 空态、回答卡片（引擎标签、模型名、降级原因）、可点击 `[n]` 标注与引用来源列表（点击回到来源笔记 / 章节）；本地模式显式提示不调用云端模型、不上传。
  - 关系图谱：纯 SVG 节点 / 有向边、选中高亮邻居、点击打开笔记；确定性力导向布局，最多展示 100 个节点。
- **`components/knowledge/KnowledgeMarkdown.tsx`**：无第三方依赖、无 raw HTML 的安全 Markdown 渲染器；标题（h3 起，避免跳级）、段落、软换行、列表 / 任务列表、引用（引用内标题不占大纲序号）、代码块 / 行内代码、表格、分隔线、粗体 / 斜体 / 删除线 / 链接 / 外部图片；`[[双链]]`（含别名 / 章节，未解析为虚线样式并可点击新建）、标题锚点 `heading-N`。
- **`components/knowledge/KnowledgeAskPanel.tsx`**：RAG 交互与回答排版（编号摘录 / 引用块 / 可点击引用标注）、引用跳转、本地隐私边界说明。
- **`components/knowledge/KnowledgeGraph.tsx`**：图谱 SVG 渲染与键盘可达节点。
- **`lib/knowledge.ts`**：共享类型 + 纯函数：标题 / 目录校验、frontmatter 解析 / 合成、Markdown 导入解析、wikilink 扫描 / 解析 / 改写、反链、纯文本 / 摘要 / 大纲、标题感知分块、本地检索 / 摘录问答、图谱布局（均无网络 / DOM 依赖，可 Node 运行）。
- **`lib/knowledgeLocal.ts`**：本地知识库适配层：IndexedDB（`idca-knowledge-local` / `vaults`）存目录句柄与登记，`showDirectoryPicker` 选择文件夹，扫描 `.md/.markdown`（忽略 `.` 开头目录与 `node_modules`，深度 ≤8、≤1000 篇、单文件 ≤1 MB），读写 frontmatter、重命名 / 移动、改写双链、导入、搜索、本机摘录问答、权限查询 / 请求 / 重新绑定；本地登记按用户隔离；所有文件错误包装为 `LocalKnowledgeError`（`cancelled` 静默处理）；不发起任何网络请求。
- **`lib/knowledgeApi.ts` + `api.ts`**：云端 16 个接口的 TypeScript 封装；`api.ts` 仅额外导出通用 `request` 为 `apiRequest`（复用 Cookie 与 401 自动刷新），不改既有函数。
- **`app/audit/page.tsx`**：新增 9 个知识库审计事件筛选项与颜色。
- **验收脚本**：`apps/web/scripts/test-knowledge-lib.mjs`（纯库 + 本地适配层自测，Node 24 + 项目内 typescript 转译 + fake 句柄 / fake IndexedDB）、`apps/web/scripts/knowledge-e2e.mjs`（真实页面 + 真实 API + Headless Chrome；本地模式用 OPFS 真实 `FileSystemDirectoryHandle` 替换系统目录选择器）。

### 2.3 文档

- 新增 [知识库设计参考-20261222.md](../知识库设计参考-20261222.md)（Wiki / RAG / Obsidian / 开源项目调研、采纳与不采纳、数据模型、RAG 流程、本地隐私边界、验收清单、49 个已核实来源）。
- 本 CR、变更索引、`STATE.md`、`README.md` 与版本号同步更新。

## 3. 影响范围

- 后端：`src/idca/domains/knowledge/`、`src/idca/llm/knowledge_rag.py`、`src/idca/llm/prompts/knowledge_rag_v1.md`、`src/idca/api/routers/knowledge.py`、`src/idca/platform/models.py`、`src/idca/platform/errors.py`、`src/idca/api/main.py`、`alembic/versions/0083_knowledge_base.py`、`tests/test_knowledge_api.py`。
- 前端：`apps/web/src/app/knowledge/page.tsx`、`components/KnowledgeWorkspace.tsx`、`components/knowledge/*`、`lib/knowledge.ts`、`lib/knowledgeLocal.ts`、`lib/knowledgeApi.ts`、`lib/api.ts`（仅导出请求器）、`components/AppShell.tsx`、`components/DocLibrary.tsx`、`app/audit/page.tsx`、`scripts/test-knowledge-lib.mjs`、`scripts/knowledge-e2e.mjs`。
- 迁移：`0083_knowledge_base`（依赖 `0082_assistant_skills`）；不影响既有表；本地模式不产生服务端数据。
- 配置：无新增环境变量、无新增权限码、无新增第三方依赖。RAG 模型复用既有 `IDCA_LLM_ENABLED / IDCA_LLM_*`（默认关闭 → 云端摘录式回退）。

## 4. 验证方式与结果

| 验证 | 结果 |
| --- | --- |
| 后端知识库专项 `pytest tests/test_knowledge_api.py -q` | **25 passed**（认证 / 任意登录角色、KB CRUD、跨账号 / 跨租户隔离、级联删除、笔记校验、双链与反链、**别名双链**、改名改写、历史快照 / 恢复 / 恢复时改名、导入跳过 / 覆盖、搜索、摘录式问答、模型引用核验与各类回退、悬空 `[n]` 标注回退、限额、全流程审计不泄露正文、分块 / 检索 / 引用纯函数） |
| 全量后端 `pytest -q` | **923 passed, 6 skipped**（8 分 02 秒；6 项跳过为 RLS / PostgreSQL / MySQL 需外部数据库用例），见 §4.1 |
| 前端类型 `npx tsc --noEmit` | 通过（0 错误） |
| 前端基础库 `node scripts/test-knowledge-lib.mjs` | **30/30 组通过**（frontmatter 往返、导入解析、wikilink / 别名 / 反链、分块、检索、问答、图谱；本地 fake FS + fake IndexedDB：账号隔离、权限、CRUD、重命名改写、移动、导入、只动登记不删文件、不调用 `fetch`、上限 / 深度） |
| 浏览器 E2E `node scripts/knowledge-e2e.mjs` | **48 项通过 / 0 失败 / 0 控制台错误**：真实登录 → 云端 KB 创建 → 新建 / 编辑 / 预览 / 保存 → 双链 / 别名 / 反链 → 搜索 → 改名后其他笔记链接自动改写 → 历史预览与恢复 → 摘录式问答与引用回跳 → 关系图谱 → 本地 KB（扫描已有 Obsidian 风格文件夹、写 `.md` 含 frontmatter / 别名、反链、本机问答且无云端知识库请求、刷新后登记与权限恢复、移除登记不删文件）→ 退出重登云端仍在 → 清理删除；1440 / 1280 / 1024 / 768 / 390 五档**无横向溢出** |
| 导入弹窗浏览器探针 | 通过：真实选择 `.md` 文件 → 弹窗显示导入计数 → 侧栏出现笔记 → 正文与 frontmatter 标签入库 → 清理成功；0 控制台错误 |
| 迁移 | 临时 SQLite：`alembic upgrade head` 通过、`alembic check` → `No new upgrade operations detected.`；当前迁移链 `0081 → 0082 → 0083_knowledge_base → 0084_user_ui_preferences`，单一 head（0084 为并行会话新增） |
| 静态检查 | `ruff check` 知识库后端文件：All checks passed |
| 截图 | `var/knowledge-e2e/`（本地运行产物，未提交）：空态、编辑器双栏、云端笔记、反链、搜索、RAG（云端 / 本地）、图谱、响应式等 |

### 4.1 全量回归

- 2026-12-22 收尾复跑（在迁移 0084 与全部并行会话代码落地后、后端 / 测试文件稳定时启动）：`pytest -q` → **923 passed, 6 skipped in 482.85s**，无失败；pytest 收集 929 项，6 项跳过为需要 PostgreSQL / MySQL 或外部环境的既有 RLS / 连接器用例。
- 说明：首次全量运行（20:56 启动）时并行会话在运行中途新增 `UserUiPreferences` 模型与迁移 0084，导致 `tests/test_sample_remask.py::test_cli_dry_run_on_migrated_db` 的夹具 `init_db`（旧模型集合）与子进程 CLI（新模型集合）短暂不一致而失败（914 passed / 1 failed / 6 skipped）；模型与迁移落地后复跑通过，与知识库实现无关。
- 最终在并行会话完成 CR-386（纯前端，版本 v0.302.2）后再次复跑 `npx tsc --noEmit`（通过）与浏览器 E2E（48/48、0 错误）；后端与测试文件自全量回归启动后未再变化。

## 5. 回滚方案

1. 回退本 CR 的前后端代码与文档变更（`git revert` 包含本 CR 的提交）。
2. 数据库回滚：`alembic downgrade 0082_assistant_skills`（`0083_knowledge_base.downgrade` 依次删除 `knowledge_chunks` / `knowledge_note_revisions` / `knowledge_notes` / `knowledge_bases` 及索引；**会永久删除云端知识库数据**，执行前备份）。
3. 本地模式无需回滚：用户本地文件夹中的 Markdown 文件从未被迁移或删除；移除本功能不会影响这些文件（可继续用 Obsidian / 任意编辑器打开）。浏览器 IndexedDB 中的本地登记可在浏览器站点数据中清除。

## 6. 遗留与下一步

- **RAG 增强**：当前为中文 bigram + IDF 的零依赖检索，无向量 / 混合检索、重排或覆盖率阈值（仅零命中拒答）；云端模型调用复用全局 `IDCA_LLM_*`，未提供知识库级独立模型开关或“纯摘录”模式；引用核验以连续原文子串为准，模型答案质量取决于所配模型。后续可评估 embedding、重排、最低相关度门槛与评测集（参考设计文档 §4.4 / §4.5）。
- **本地模式**：无历史版本（由文件夹所在文件系统 / Git 管理）；每次调用整库重扫（≤1000 篇，无缓存索引）；保存前会重扫并忽略 `expected_version`，不检测外部编辑器并发修改；本地标题改名时改写其他笔记若个别文件写入失败仅 `console.warn` 跳过（目标笔记已保存）；`created_at` 取文件 `mtime`；Windows 保留文件名 / 超长总路径未特判；不支持同名笔记的定向路径链接（按最短路径解析）。本地检索与云端分块 / 排序各自实现，结果大体一致但非逐位相同。
- **Obsidian 兼容边界**：支持标准 Markdown、frontmatter tags / aliases、标题级 `[[wikilink]]`、反链、图谱；不支持块级双链（`[[note#^block]]`）、`![[嵌入]]`、附件二进制同步、`.canvas`、插件 / 主题、Dataview 等查询语法；正文图片仅支持 http(s) 外链，本地相对图片不内嵌；`.txt` 仅导入时接受，不自动扫描。
- **协作与治理**：个人知识库，不支持多人共享 / 实时协同 / 评论；云端 4 张新表未加 PostgreSQL RLS（沿用既有 assistant 新表做法，服务层 `tenant_id + user_id` 双限定 + 越权 404 测试）；搜索与只读问答不写审计，仅写操作与问答写元数据审计；无知识库级留存清理脚本 / 归档；云本地之间不自动迁移（创建时选定模式，之后不可就地切换；可导出 `.md` / 导入另一模式）。
- **浏览器兼容**：本地文件夹模式依赖 File System Access API（桌面版 Chrome / Edge；Firefox / Safari 不支持，UI 禁用并说明），需要安全上下文；无头 E2E 无法点选真实系统目录选择器，使用真实 OPFS 句柄替代验证读写 / IndexedDB / 刷新链路；**真实系统选择器的桌面手工点选仍建议上线前补一次人工验收**。
- **后续候选**：知识库级共享与权限、块级双链 / 嵌入、本地冲突检测（mtime / hash）与本地历史、向量 / 混合检索与重排、导入 PDF / DOCX 并保留来源、知识库接入对话助手工具（当前助手不读取知识库）、留存与归档。

## 7. 决策记录

1. **多知识库而非单一库**：每个用户可同时拥有多个云端与本地知识库；存储模式在创建时选定并固定，避免云端 / 本地迁移时的数据边界歧义（本地 → 云端需显式导入，云端 → 本地可导出 `.md` / 导入）。
2. **云端按账号而非租户共享**：满足「只要登录账号，就可以浏览该账号下的内容」，同租户其他账号不可见；所有查询以 `tenant_id + user_id` 双限定并返回 404，不泄露存在性。
3. **本地登记按当前浏览器 + 账号隔离**：目录句柄与登记存 IndexedDB（`owner_user_id` 过滤）；换账号看不到本地登记，换浏览器 / 设备需重新选择文件夹；本地文件本身始终留在用户文件夹。
4. **本地模式不调用任何云端接口**：检索与摘录式问答由前端 `knowledge.ts` 在本机完成；不调用云端 LLM，也不把内容发到 `/knowledge/*`；UI 明示隐私边界。云端未启用模型时同样回退原文摘录，不返回 503。
5. **双向链接按标题 / 别名解析，标题优先**：同库标题唯一（大小写不敏感）；改名自动改写其他笔记中指向旧标题的链接并重建分块，别名链接不改写（别名仍指向该笔记）；后端与本地适配层采用同一语义，反链展示首处所在行摘要。
6. **RAG 引用治理沿用项目底线**：模型只能依据检索片段；`ref` + 连续原文 `quote` 双重核验；任何正文 `[n]` 无对应已核验引用即整段回退摘录式；摘录式回答明确标注「未调用模型生成结论」，无命中返回 `insufficient` 而非编造。引用 `index` 保留模型 `ref`，避免部分引用被丢弃后的错位。
7. **迁移编号顺延**：并行会话已创建 `0082_assistant_skills`，本功能迁移改名为 `0083_knowledge_base` 并接在其后，保证单一 head；CR 编号顺延为 383，版本 v0.300.0 → v0.301.0。
8. **参考但不照搬**：不引入向量库、全文搜索引擎、协同框架、Markdown 渲染第三方包或 zip 库；以零新增依赖实现满足当前个人知识库规模的能力（≤500 篇 / 库、≤1000 篇本地扫描、单篇 ≤200,000 字）；重型能力列为后续。
