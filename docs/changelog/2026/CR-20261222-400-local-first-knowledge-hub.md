# CR-20261222-400 · 知识库本地优先重构：一个总知识库 + 若干分知识库 + 按分库同步云端

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-400 |
| 项目版本 | v0.307.0 → v0.308.0 |
| 变更类型 | feat（产品模型重构：本地优先文件存储 + 总知识库 / 分知识库 + 云端同步 + 迁移 0085 + 新工作区前端） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 前端 / 验收） |
| 关联里程碑 | M1 内测 · 个人知识库本地优先 |
| 关联 CR | CR-383（初版个人知识库：云端 / 浏览器文件夹双模式）、CR-387（助手接入云端知识库）、CR-394（RAG 评测体系与真实选择器验收）、CR-395/397/398/399（并行会话，迁移 / 版本顺延） |
| 设计/契约 | [知识库本地优先重构](../知识库本地优先重构-20261222.md)（完整 API / 同步 / 迁移 / UI 规格） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与用户确认

用户对 CR-383 的知识库产品模型提出修正：

> **知识库默认是本地的，可以同步云端，只有一个知识库，但是总的知识库下面可以建立若干个分知识库，知识库默认本地的存放位置直接根据本软件安装位置确定。**

CR-383 当时是「多个顶级知识库，各自选择云端或浏览器文件夹（File System Access + IndexedDB）」；与用户期望不一致：默认云端、多顶级库、本地位置由用户选文件夹、离开浏览器不可见。

用户随后确认了三个关键口径（`ask_user_question` 回复）：

1. **每账号一个总知识库**，根目录 `<安装根>/knowledge/<租户>/<用户>/`（`IDCA_KNOWLEDGE_ROOT` 可覆盖）；其下每个分知识库对应一个子文件夹；
2. **每个分知识库一个「同步云端」开关，本地为源自动镜像**（默认关；关闭删除云端副本、本地保留；需要时可从云端恢复）；
3. **旧云端库迁移为已同步的分知识库；旧浏览器本地文件夹入口改为一次性导入**（移除旧登记，不删除任何本地文件）。

## 2. 变更内容

### 2.1 路径与文件模型（默认本地 = 安装目录下真实 `.md`）

- `config.py` 新增 `knowledge_root: Path = Path("./knowledge")`（环境变量 `IDCA_KNOWLEDGE_ROOT`；相对路径按启动 cwd 解析为绝对路径，即软件安装根）。`.env.example` 增加 `IDCA_KNOWLEDGE_ROOT=./knowledge`；`.gitignore` 忽略 `knowledge/`。
- 账号目录 `<root>/<tenant_id>/<user_id>/`；其下每个分知识库是真实子文件夹；笔记为 `<base_dir>/<folder>/<title>.md`（Obsidian 兼容；`tags` / `aliases` 等用 YAML frontmatter，未知字段保存到 `extra_frontmatter`）。`<account_dir>/.trash/` 存被删除分知识库的目录。
- 标题 = frontmatter `title`（仅当文件名因 Windows 保留名 / 隐藏名 / 尾部点 / 冲突而不同于标题时写入）否则文件名 stem；扫描忽略 `.` 开头路径、`node_modules`、`.trash`；只读 `.md/.markdown`；深度 ≤8、单库 ≤500 篇 / 2,000,000 字 / 单篇 ≤200,000 字；>1 MB 文件跳过；YAML 解析失败按无 frontmatter 正文处理。
- 写入临时文件 + `os.replace` 原子替换；路径做 `is_relative_to(account_dir)` 校验；改名重命名文件并改写其他笔记指向旧标题的 wikilink（保留 `#heading` / `|别名` / 代码区）；移动文件夹改路径；删除删文件并清理空目录。
- 本地笔记 id = `local:<base_id>:<base64url(rel_path_without_ext)>`；重命名 / 移动后变化（前端保存后用返回的新 id 选中）；`version=1`、`expected_version` 忽略；`created_at/updated_at` 取文件 mtime（UTC）。
- 本地 `links` / `backlinks` / 搜索 / 摘录问答复用既有 `markdown.py`、`rag.py`：`local-extractive`、`model=""`、`prompt_version="local-rag-v1"`、`degraded_reason="本地知识库仅在本机检索，不调用云端模型"`；无命中 `insufficient`；**不调用 `build_llm_client`**。

### 2.2 数据表与迁移

- 迁移 `alembic/versions/0085_knowledge_local_hub.py`（`0085_knowledge_local_hub`，down `0084_user_ui_preferences`）新建 `knowledge_local_bases`：`id`（新建 uuid；迁移旧云端库复用其 id；云端副本同 id）、`tenant_id/user_id`、`name(60)`、`description(200)`、`dir_name(120)`、`sync_enabled`（默认 false）、`last_synced_at`、`sync_error(500)`、`created_at/updated_at`；唯一约束 `(tenant_id,user_id,name)` / `(tenant_id,user_id,dir_name)` 与索引。`models.py` 追加 `KnowledgeLocalBase`。
- 新错误 `KnowledgeSyncError`（code 1013 / 502）用于手动同步 / 从云端恢复失败；参数 / 状态校验仍 422；跨账号 / 未知 id 404。
- 开发库 `var/idca.db` 升级到 `0085_knowledge_local_hub`；`alembic heads` 单 head；`alembic check` 无漂移。旧 `/api/v1/knowledge` 云端表 / 路由 / 测试保持不变。

### 2.3 后端领域与 API（15 个新端点）

- 新增 `src/idca/domains/knowledge/local_store.py`（本地文件 CRUD、frontmatter、链接、搜索/摘录、同步对账、pull、迁移、未登记目录登记、审计 detail）、`local_frontmatter.py`（frontmatter / 文件名纯函数）、`api/routers/knowledge_workspace.py`（prefix `/knowledge/workspace`，挂载 `/api/v1`）；`contracts.py` 追加 `LocalBaseCreate/Update/Read`、`LocalBaseListRead`、`LocalWorkspaceRead`、`WorkspaceMetaRead`、`LocalPullRead`。全部 `CurrentUser`，按 `tenant_id + user_id` 隔离。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/workspace/meta` | 根 / 账号绝对目录、`storage_mode="local-first"`、`root_configured`、22 个上限；ensure 工作区 |
| GET | `/workspace/bases` | 总知识库统计 + 分知识库列表（`LocalBaseRead`：id/name/description/dir_name/sync_enabled/last_synced_at/sync_error/note_count/char_count/created_at/updated_at）；ensure：迁移旧云端库 / 登记未登记目录 / 无分库时建「默认知识库」 |
| POST | `/workspace/bases` | `{name,description?,sync_enabled?=false}` 新建分知识库（建目录；可选立即同步）；审计 `knowledge_base_created` |
| PATCH | `/workspace/bases/{id}` | 改名（同步目录 / 云端副本名）、说明、`sync_enabled` 开关；审计 `knowledge_base_updated` |
| DELETE | `/workspace/bases/{id}` | 目录移入 `.trash/<dir_name>-<UTC>/`，删云端副本与本地行；审计 `knowledge_base_deleted` |
| POST | `/workspace/bases/{id}/sync` | 手动对账（要求已开启）；成功更新 `last_synced_at` 清 `sync_error`；失败 502/1013 并保留本地 |
| POST | `/workspace/bases/{id}/pull` | 从云端恢复：云端同名覆盖本地、补回缺失、本地独有保留；返回 `{base,created,overwritten,kept_local}` |
| GET/POST | `/workspace/bases/{id}/notes` | 笔记列表（`folder`/`tag` 过滤）/ 新建 `.md`；响应沿用 `KnowledgeNoteSummary` / `KnowledgeNoteDetail` |
| POST | `/workspace/bases/{id}/notes/import` | 1–100 篇导入，非法 / 重名（含批内）进 `skipped`，`overwrite=true` 覆盖；返回 `KnowledgeImportRead` |
| GET/PUT/DELETE | `/workspace/bases/{id}/notes/{note_id}` | 详情 / 更新（标题 / 目录 / 正文 / tags / aliases / extra；改名改写链接）/ 删除 |
| GET | `/workspace/bases/{id}/search?q=&limit=` | 标题 / 别名 / 标签 / 正文检索（`KnowledgeSearchRead`） |
| POST | `/workspace/bases/{id}/ask` | 本机检索 + 原文摘录（`engine="local-extractive"`；不调模型）；审计 `knowledge_question_answered` |

**同步对账（本地为源）**：开启同步 → 确保 `knowledge_bases` 同 id 行并全量镜像（按标题 casefold：缺则建、变更则更新 folder/content/tags/aliases/extra、云端多余删除，复用云端 `service.create_note/update_note/delete_note` 维护 chunks / revisions / 双链）；本地每次写 / 导入 / 改名 / 移动后若同步开启自动对账；同步失败不回滚本地文件，只写 `sync_error`；`PATCH sync_enabled=false` 删除云端副本（含 chunks/revisions/notes）并清 `last_synced_at`，本地保留；再次开启重建并全量镜像；`pull` 云端同名覆盖本地（含移动目录 / frontmatter）、补回缺失、保留本地独有。

**旧数据迁移**：每次 `ensure_workspace` 幂等迁移尚未登记的旧 `knowledge_bases`（同 id / 名称 / 说明，`sync_enabled=true`，按 title/folder/content/tags/aliases/extra 写 `.md`，保留原名不符时写 `title`；云端副本不变）；重名冲突时迁移库加 `-2`、跳过或保留未登记目录为独立本地库；不覆盖已有文件；自动迁移不写审计。

**审计**：复用既有 9 个 knowledge 事件，detail 只含元数据（`local:true`、`base_id`、`note_id`、长度 / 计数 / 布尔 / 字段名 / `sync_enabled` / `sync_error` / 链接改写数 / `citations` 仅 note id 等），不含正文、标题全文、问题原文；search / 只读不写审计。

### 2.4 前端新工作区

- 新增 `apps/web/src/lib/knowledgeWorkspaceApi.ts`（封装 workspace 15 个端点与类型）与 `apps/web/src/components/KnowledgeHub.tsx`（约 3800 行）；`app/knowledge/page.tsx` 改为渲染 `KnowledgeHub`。
- 界面：单「总知识库」头部（总库统计、本机目录 `<account_dir>`、新建分知识库、导入旧本地文件夹）；左栏分知识库列表（名称 / 笔记数 / 本地或已同步云端徽标 / `sync_error`）；主区分知识库工具栏：
  - 「同步云端」开关默认关；开启调用 PATCH；关闭二次确认「关闭后不再同步，并删除云端副本；本地文件保留」→ PATCH false；已开启显示「立即同步」「从云端恢复」（确认「云端同名笔记将覆盖本地；本地独有笔记保留」）、最近同步时间与失败重试；
  - 笔记（搜索 / 标签 / 文件夹树 / 阅读 / 编辑实时预览 / Ctrl+S / 未保存离开确认 / Markdown 导入 / 删除）、问知识库（`local-extractive` 本机摘录，标明不调用云端模型，引用可跳转）、关系图谱（复用 `KnowledgeGraph` / `buildKnowledgeGraph`）；
  - 新建 / 重命名 / 删除分知识库（删除确认说明移入 `.trash` 并删除云端副本）；五档响应式，无横向溢出。
- **旧本地文件夹一次性导入**：弹窗列出 `knowledgeLocal.listLocalBases(userId)` 旧登记（名称 / 笔记数 / 权限）；选中 → `ensureLocalPermission` → `listLocalNotes` + 逐篇 `getLocalNote` → 新建本地分知识库（默认 `旧本地-<原名>`，可编辑）→ 分批导入（每批 ≤100，不覆盖）→ 成功后 `deleteLocalBase` 移除旧登记（不删文件）；另可「选择其他旧文件夹」经 `pickLocalDirectory` 登记后走同一导入；失败保留旧登记。
- 旧 `apps/web/src/components/KnowledgeWorkspace.tsx`、`components/knowledge/KnowledgeAskPanel.tsx`、`lib/knowledgeApi.ts`、`scripts/knowledge-e2e.mjs` 已删除（旧浏览器文件夹主模式退役）；保留 `knowledge.ts` / `knowledgeLocal.ts`（旧本地导入与纯函数）与 `KnowledgeMarkdown` / `KnowledgeGraph`（复用）。旧云端 `/api/v1/knowledge` 仍保留（助手工具 CR-387、CR-394 评测、迁移兼容），但新页面不调用。

### 2.5 测试与文档

- 新增 `tests/test_knowledge_workspace.py` **12 项**（本地文件 / 目录 / 默认库 / 未登记目录 / 隐藏与 `.trash`、CRUD + frontmatter + 改名改链 + 移动 + 导入 + 搜索 + 摘录问答、同步全生命周期、pull、旧云端库迁移与冲突、跨账号 / 租户隔离、审计仅元数据、上限 / 外部超限）。
- 新 E2E `apps/web/scripts/knowledge-hub-e2e.mjs`：真实 API + 真实 Next 页面 + Headless Chrome + OPFS 伪造旧 IndexedDB 登记，**129 项**。
- 新增设计/契约文档 [知识库本地优先重构-20261222.md](../知识库本地优先重构-20261222.md)；`docs/知识库设计参考-20261222.md`、CR-383、`eval/knowledge/README.md` 增加「CR-400 已取代浏览器 FSA 本地模式」说明；README / STATE / 变更索引同步更新。

## 3. 影响范围

- 后端：新增 `domains/knowledge/local_store.py`（约 2700 行）、`local_frontmatter.py`、`api/routers/knowledge_workspace.py`、迁移 0085、`KnowledgeLocalBase`、`KnowledgeSyncError`、`knowledge_root` 配置、`main.py` 挂载、测试。旧 `/api/v1/knowledge` 路由 / 模型 / 测试不变（旧云端端点仍 16 个）。
- 前端：新 `KnowledgeHub` + `knowledgeWorkspaceApi` + 新页面；删除旧工作区 / 旧 AskPanel / 旧 knowledgeApi / 旧 E2E；保留 `knowledgeLocal.ts` 仅用于旧登记一次性导入；`AppShell` / `DocLibrary` 入口保持。
- 数据：新表 `knowledge_local_bases`；旧云端 `knowledge_bases` 同 id 作为同步副本；本地 `.md` 落在 `<安装根>/knowledge/<租户>/<用户>/`（默认 `./knowledge`，已 gitignore；**用户知识文件不入库**）。
- 配置：`IDCA_KNOWLEDGE_ROOT`（默认 `./knowledge`）；无新依赖（PyYAML 已在依赖中）。
- 版本：`0.307.0 → 0.308.0`（MINOR）。

## 4. 验证方式与结果

| 验证 | 结果 |
| --- | --- |
| 新增后端测试 `pytest tests/test_knowledge_workspace.py -q` | **12 passed**（约 33–39s） |
| 旧知识库测试 `tests/test_knowledge_api.py tests/test_knowledge_rag_eval.py` | **36 passed**（旧云端 16 端点 + CR-394 评测 harness 不变） |
| 全量 `pytest -q` | **950 passed, 6 skipped**（484.42s；pytest 收集 956 项，6 项为需外部 PostgreSQL / MySQL 的既有 RLS / 连接器用例；含本 CR 新增 12 项；无失败），见 §4.1 |
| 迁移 | 临时库 `upgrade head` → 0085 表存在；`downgrade 0084_user_ui_preferences` → 表删除；再 `upgrade head` → 0085；`alembic check` → No new upgrade operations detected；`alembic heads` → `0085_knowledge_local_hub (head)`；开发库已升级到 0085 |
| 前端 `npx tsc --noEmit` | 通过（删除旧文件后再次通过） |
| 真实端到端 E2E（新脚本） | **129 通过 / 0 失败 / 0 跳过 / 0 控制台错误 / 0 5xx**：真实 8000 + 默认 `knowledge/` 根（`var/knowledge-hub-e2e-final.log`、`var/knowledge-hub-e2e-final/`）；另在独立临时库 + 8001 的 API_UPSTREAM 跑也 **129/129**（`var/knowledge-hub-e2e/e2e-run.log`）；并行 CR-401 落地后（v0.308.1）再次对真实 8000 复跑 **129/129**（`var/knowledge-hub-e2e-final2.log`、`var/knowledge-hub-e2e-final2/`），清理后账号目录仅剩「默认知识库」+ 空 `.trash` |
| E2E 覆盖 | 登录 → 默认总库 / 默认分库 → 新建 / 重命名 / 删除分库 → `.md` 真实落盘与 frontmatter → 双链 / 改名改写 → 搜索 → 本机摘录问答（`local-extractive`、不调用模型）→ 图谱 → 开启同步（云端同 id 副本出现、内容一致）→ 编辑自动镜像 → 关闭同步确认 + 云端副本删除 + 本地保留 → Markdown 文件 / 文件夹导入 → 旧本地文件夹一次性导入（旧 IndexedDB 登记移除、OPFS 原文件保留、选择其他旧文件夹）→ 五档响应式 → 清理 |
| 静态检查 | `ruff check` 新增 / 修改文件通过；`check_changelog.py --mode all` 见收尾 |

### 4.1 全量回归

- root 收尾在最新代码上复跑：`pytest -q` → **950 passed, 6 skipped in 484.42s**（pytest 收集 956 项；6 项跳过为需要 PostgreSQL / MySQL / 外部环境的既有 RLS / 连接器用例），无失败。
- 后端实现者同期独立复跑亦为 **950 passed, 6 skipped**（603.22s）；两次结果一致。全量回归运行在迁移 `0085_knowledge_local_hub`、pytest 收集 956 项（较 CR-394 的 944 项增加本 CR 12 项）上。

### 4.2 说明与已知取舍

- **同步按标题 casefold 对账**：本地笔记改名 / 移动后，云端副本旧标题笔记被删除、新标题新建（云端 note id 变化，旧云端修订随旧 note 删除）；本地 `.md` 始终为源，云端副本只读镜像（新 UI 不提供云端编辑）。
- **同步失败不回滚本地**：本地写仍 200，只记 `sync_error`；`POST sync` 重试失败返回 502/1013；`PATCH sync_enabled=true` 首次镜像失败仍 200 + `sync_error`（可用「立即同步」重试）；UI 显示失败原因并重试。
- **默认根目录**：`IDCA_KNOWLEDGE_ROOT` 未设时为 `./knowledge`（cwd）。Docker 部署需把 `/app/knowledge` 挂持久卷，或用环境变量指向持久目录，否则容器重建会丢本地文件（这是本地优先模型的部署边界）。
- **旧浏览器本地文件夹**：仅通过前端一次性导入（读旧 IndexedDB 登记 / 选择旧文件夹），导入成功后移除旧登记、不删原文件；旧登记仍留依据（其他浏览器 / 用户）需自行选择文件夹导入一次。
- **本地问答固定摘录式**：不调用云端模型；旧云端 `/ask` 仍可配模型，但新工作区不调用旧云端 ask。助手工具（CR-387）只读云端副本，未开启同步的分知识库对助手不可见。
- **本地无历史版本**：已删除旧 UI 的「历史版本」；同步到云端后云端副本由 `service` 维护修订，但新 UI 不暴露云端历史；外部手工改文件后需点「立即同步」或「从云端恢复」对账；无文件系统监听 / 防抖 / 缓存索引（每次扫描文件）。本地问答 / 搜索仍为词法级，无向量 / 重排 / 阈值（CR-394 的 `unanswer-002` 发现仍适用；本地 workspace 问答未纳入该 harness）。
- **本地额外校验**：folder 不能以 `.` 开头或为 `node_modules`（扫描不可见）；`extra_frontmatter` 必须是 YAML 映射；外部目录深度 >6 / 段长 >60 的笔记可本地列出，但同步到云端会因云端 `normalize_folder` 校验失败记 `sync_error`，需移到合规目录后重试。
- **旧文件退役**：`KnowledgeWorkspace.tsx` / `KnowledgeAskPanel.tsx` / `knowledgeApi.ts` / `knowledge-e2e.mjs` 删除；旧 CR 文档中的历史路径描述保留作历史记录；新 E2E 取代旧 E2E。`eval/knowledge` 仍评测旧云端端点（不是 workspace 本地摘录问答）。

## 5. 回滚方案

1. 回退本 CR 代码 / 文档（恢复旧工作区文件与旧 E2E；版本回到 v0.307.0）。
2. 数据库：`alembic downgrade 0084_user_ui_preferences` 只删除 `knowledge_local_bases`；旧云端 `knowledge_bases` 副本与本地 `knowledge/` 下的 `.md` 文件都保留（不会被 downgrade 删除）。旧版 UI 可重新看到云端副本；本地 `.md` 可直接用 Obsidian / 编辑器打开，或用旧本地导入重新登记。
3. 本地文件 / 用户数据：**回滚不删除 `<安装根>/knowledge/` 下任何 `.md`**；`.trash/` 也保留；建议先备份该目录。同步副本删除操作（关闭开关）只影响云端表，不影响本地文件。

## 6. 遗留与下一步

- **真实目录写入人工验收**（CR-394 仅验证选择 / 授权 / 扫描读取）：可在新安装目录 `knowledge/` 手动新建 / 改名 / 查看文件；新版默认根路径无需选择器，降低风险，但上线前仍建议实际点一次。
- **本地历史 / 外部修改冲突检测 / 文件系统监听 / 缓存索引**：仍为后续（当前每次请求扫描文件 ≤500 篇；外部手改后点立即同步；本地无版本历史）。
- **Docker / 打包部署**：挂载 `IDCA_KNOWLEDGE_ROOT` 持久卷；Electron/软件版需确认安装根与 `knowledge/` 位置（CR-399 已开始 Electron 窗口壳；安装目录由桌面壳决定）。
- **云端同步增强**：按标题对账导致改名 / 移动时云端 note id 变化与修订丢失；可改为稳定同步映射保留云端 id / 历史；双向同步 / 冲突合并 / 离线队列未做；删除分知识库进 `.trash` 的自动清理策略未做。
- **RAG**：本地摘录式未纳入 CR-394 评测；阈值 / 向量 / 重排仍待；助手工具仅云端副本。
- **旧本地登记清理**：导入成功后自动移除当前用户旧登记；其他浏览器 / 其他账号旧登记需自行再次导入；旧 `knowledgeLocal` 保留只用于导入。

## 7. 决策记录

1. **本地 = 安装目录下服务端文件，而非浏览器文件夹**：用户要求「默认本地的存放位置直接根据本软件安装位置确定」；浏览器 FSA 必须用户选目录且无法访问安装根，因此改为后端本地文件系统（`<安装根>/knowledge/<租户>/<用户>/`）+ 本地 API；本地与云端都走本机服务，默认不上云。
2. **一个总知识库 = 账号目录；分知识库 = 子文件夹**：总知识库不落一条可删除记录，账号目录即总库；分知识库登记在 `knowledge_local_bases`，可新建 / 改名 / 删除 / 同步；笔记必须属于分知识库；首访无库自动建「默认知识库」；根下手放目录自动登记。
3. **每个分知识库独立同步开关，默认关；关闭即删云端副本**：符合「默认本地、可以同步云端」且避免关闭后云端残留旧副本；删除前 UI 二次确认并说明本地保留；`立即同步` / `从云端恢复` 为显式恢复手段；同步失败不回滚本地，只记 `sync_error`。
4. **旧云端库迁移为已同步分知识库**：同 id、同名称 / 说明、`sync_enabled=true`，云端副本保留；旧本地文件夹登记改为一次性导入（成功移除登记、不删原文件）；不保留旧浏览器文件系统主模式。
5. **旧云端 API 保留**：CR-387 助手工具、CR-394 评测、历史数据仍依赖旧 `/api/v1/knowledge`；新工作区使用新 `/api/v1/knowledge/workspace`，两套并存但新 UI 不调用旧端点；旧前端组件 / 旧 E2E 删除避免死代码与误跑。
6. **CR 编号顺延**：并行会话连续占用 CR-395–399（侧栏 / 启动 / 设置 / Electron 窗口等），本 CR 取下一个未占用编号 **400**；版本从并行会话的 `0.307.0` 升 MINOR 到 `0.308.0`；本 CR 的迁移 0085 接在并行 0084 后，单 head。
