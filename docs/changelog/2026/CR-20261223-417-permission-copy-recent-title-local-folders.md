# CR-20261223-417 · 权限说明压成一行 + 模型菜单收窄/细滚动条 + 最近对话自动命名文件夹 + 本地文件夹项目

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-417 |
| 项目版本 | v0.320.0 → v0.321.0 |
| 变更类型 | fix/feat（权限文案 / 模型菜单 / 最近对话本地目录 / 本地文件夹项目） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联里程碑 | M1 内测 · 模型选择 / 对话与项目本地存储 |
| 关联 CR | CR-416（项目托管文件夹 / 测试别名）、CR-415（模型菜单）、CR-369（权限档位） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. 权限浮层「工作区内修改 / 完全权限 / 自动审查」下面的解释还是太长，应收成和「仅可查看」一样的一行说明。
2. 新对话未选择本地文件夹作为项目时，默认为对话，放到最近目录的子目录下，命名规则同项目文件夹；对话名称由 Agent 总结命名。选择项目按钮要能直接「不选择本地文件夹就创建项目」，这类项目由 Agent 存放在程序托管项目目录；如果用户选择了本地文件夹，不能改变它在电脑中的位置（参考 Claude/Codex：记忆和产出文件直接存到该文件夹内）。
3. 模型选择弹窗宽度太长，侧边滚动条组件也太宽。

## 2. 权限浮层文案（一行）

- 后端 `PERMISSION_MODES[].description` 与前端 `APPROVAL_OPTIONS[].desc` 同步压短：
  - 仅可查看：`只能读取与分析内容，不做任何修改`
  - 工作区内修改：`预留写入项目工作区的工具（暂未提供）`
  - 完全权限：`当前无写工具，不会解锁额外能力`
  - 自动审查：`读工具自动放行；写工具需人工批准`
- `effect` 较长说明仍保留在选项 `title` tooltip；浮层正文只显示一行 description。CDP 实测四个选项的 description 高度均为 16px（单行）。

## 3. 模型菜单宽度与滚动条

- `page.tsx` 模型选择弹层的 `w-[320px]` 改为 `w-60`（240px）；`max-w-[calc(100vw-1rem)]` 保留。
- 新增 `.model-menu-scroll` 样式：4px 宽的 WebKit 滚动条、无滚动条按钮、圆角细滑块。
  - 因为全局 `html` 设置了 `scrollbar-color` / `scrollbar-width`，会在 Chromium 中压过 `::-webkit-scrollbar` 宽度；弹层显式设置 `scrollbar-width: auto; scrollbar-color: auto;` 后恢复自定义 4px 滚动条。
  - 实测：菜单宽度 240px；滚动条宽度 4px（修改前 16px）；仍可见 11 个模型与底部「配置自定义模型」。

## 4. 最近对话（无项目）自动命名与本地目录

- 新配置：
  - `Settings.recent_root: Path = Path("./recent")`；`.env` / `.env.example` 的 `IDCA_RECENT_ROOT=./recent`；`.gitignore` 增加 `recent/`。
  - `Settings.assistant_auto_title_enabled: bool = True`；`.env` 设 `true`，测试 `conftest.py` 设 `false` 并隔离 `IDCA_PROJECTS_ROOT` / `IDCA_RECENT_ROOT` 到临时目录。
- `project_folders.py` 新增对话文件夹：
  - 路径：单机版 `recent/<YYYYMMDD-HHmmss>-<AI 概括标题>/`；多租户再加 `<tenant>/<user>/`。
  - 目录内直接保存：`.idca-conversation.json`、`README.md`、`assistant.log`、`conversation.md`、`MEMORY.md`，不再建更小目录。
  - 按 `session_id + tenant + user` 读元数据查找已有目录；同一对话后续运行继续追加，不重复建目录。
  - 新运行也会向项目的 `MEMORY.md` 追加用户/助手摘要（项目文件夹同样获得该文件）。
- `conversation_titles.py`（新）：调用当前主 LLM，用不超过 12 个汉字概括首轮「用户问题 + 助手回答」，只取标题；超时 8s；失败返回空，调用方回退首条消息标题。`clean_conversation_title` 去引号/前后缀/换行并限制 20 字。
- `sessions.py` 新增 `update_generated_session_title`：仅当会话标题为空或仍等于首条消息推导标题（`derive_title`）时替换为 AI 概括标题；用户手动命名保留。
- `run_service._persist_run` 流程：
  1. 无项目时先查找最近对话文件夹；若尚无文件夹且本机 LLM/自动标题开启且本次 `engine=llm`，生成并写入 AI 对话标题（DB 标题同步更新）；
  2. 运行日志、会话记录与记忆：有项目 → 写项目目录；无项目 → 写「最近」对话目录。
  3. `MEMORY.md` 与 `conversation-*.md`/`conversation.md` 均直接落在对应文件夹根下。
- 实测（真实 DeepSeek 运行）：新对话「请用一句话解释个人信息保护法中的告知同意原则」生成标题 `告知同意原则一句话解释`，会话标题同步更新，并创建 `recent/20261223-132438-告知同意原则一句话解释/`，内含 `.idca-conversation.json`、`assistant.log`、`conversation.md`、`MEMORY.md`、`README.md`；测试后已清理目录与会话。

## 5. 项目文件夹：托管 vs 本地文件夹

### 5.1 后端

- `project_folders.py`：
  - 托管项目仍为 `projects/<YYYYMMDD-HHmmss>-<项目名>/`，元数据 `kind=managed`；新增 `MEMORY.md`。
  - 新 `ensure_local_project_folder(settings, tenant, user, name, folder_path)`：
    - 校验路径存在且为目录；**不移动、不重命名**文件夹；
    - 直接在该文件夹写 `.idca-project.json`（含 `kind=local`、真实 `path`）、已存在则保留的 `README.md`；若文件夹已有其他项目元数据/同名托管项目则拒绝；
    - 本地项目登记在 `<projects_root>/.idca-local-projects.json`（按 tenant/user/name 幂等）。
  - `ensure_project_folder` 先查本地注册表，确保后台补建不会给本地项目再建托管目录；运行日志（`append_project_run`）会识别本地文件夹并直接写入其中。
  - `rename_project_folder`：托管项目仍重命名目录；本地项目只更新元数据/注册表名称，**不改文件夹位置**（若 README 首行是旧项目名则同步该标题行）。
  - `project_folder_public` 新增 `kind` 与 `path`。
- API：`POST /api/v1/assistant/projects` 新增可选 `path` 字段；带 path 调用本地登记；`PATCH /assistant/projects` 对本地项目仅改名。响应新增 `kind` / `path`。
- 实测：`POST /projects {name:"本地项目测试", path:".../var/local-project-test"}` 返回 `kind=local` 与绝对 path，原文件夹位置未变，内含 `.idca-project.json`+`README.md`；测试后已清理。

### 5.2 桌面端选择本地文件夹与「不选文件夹创建项目」

- Electron：
  - `desktop/main.cjs` 增加 `idca:choose-folder` IPC（`dialog.showOpenDialog` 选目录，返回绝对路径或 null）。
  - `desktop/preload.cjs` 暴露 `idcaDesktop.chooseFolder`；`programLifecycle.ts` 类型补充。
- ChatPage「选择项目」按钮改为菜单（`aria-haspopup=menu`）：
  - **选择本地文件夹作为项目…**：Electron 取绝对路径 → `ensureAssistantProjectFolder(name, path)` → 设为当前 composer 项目 + 通知侧栏；说明「直接使用该文件夹，不移动位置；记忆与产出写入其中」。
  - **新建项目（不选择文件夹）**：触发 `idca:new-project` → 打开侧栏同一「新建项目」弹窗；确认后由 `createProject` 在程序托管目录创建文件夹并跳转 `/?project=...`。
  - 浏览器回退（无 Electron bridge）仍可用目录选择，但无法取本地绝对路径，会使用程序托管目录并在菜单中提示。
- AppShell 新增事件：
  - `NEW_PROJECT_EVENT` 打开新建项目弹窗；
  - `PROJECT_REGISTERED_EVENT` 把本地选择的新项目加入 `storedProjects`、清除隐藏状态、设置当前项目高亮与文件夹 tooltip 路径。
- 侧栏「新建项目」弹窗文案区分「不选择本地文件夹 → Agent 程序托管目录」；项目 tooltip 对本地项目显示绝对路径（通过 API kind/path）。
- CDP 实测：选择项目菜单含两项且文案正确；点击「新建项目」打开新建项目弹窗；`window.idcaDesktop.chooseFolder` 为 function；菜单创建项目能力工作（弹窗出现/可取消）。

## 6. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `page.tsx`（权限文案、模型菜单宽度/滚动条、项目菜单/本地项目登记/新建项目事件）、`globals.css`、`AppShell.tsx`（事件/文件夹路径 tooltip/项目菜单联动）、`api.ts`、`chatLifecycle.ts`、`programLifecycle.ts` |
| 后端 | 是 | `project_folders.py`（本地项目注册、最近对话目录、记忆文件、改名保护）、`conversation_titles.py`、`run_service.py`、`sessions.py`、`api/routers/assistant.py`（projects POST/PATCH）、`config.py` |
| 桌面壳 | 是 | `main.cjs` folder IPC、`preload.cjs` chooseFolder |
| 数据库 | 否 | 项目/最近对话仍以本地目录+元数据 JSON 持久化；无迁移 |
| 配置 | 是 | `IDCA_RECENT_ROOT=./recent`、`IDCA_ASSISTANT_AUTO_TITLE_ENABLED=true`；`.gitignore` 加 `recent/`；测试 conftest 增加隔离 |
| 安全/隐私 | 注意 | 本地文件夹项目会写入隐藏元数据/README（若不存在）/日志/记忆；不移动用户文件夹；删除项目仍不自动删本地目录。对话自动标题会把首轮用户/助手文本发送给当前主 LLM（仅首轮、自动标题开启且 LLM 成功时） |
| 文档 | 是 | README 运行时数据/备份新增 `recent/`、本地文件夹项目说明；本 CR、STATE、README 索引 |
| 测试 | 是 | 新增 `test_assistant_project_folders.py` 本地项目/最近对话用例与 `test_assistant_conversation_titles.py`；conftest 隔离 |

## 7. 验证结果

- `npx tsc --noEmit`：通过。
- 后端定向：`test_assistant_project_folders.py`、`test_assistant_conversation_titles.py`、`test_assistant_v2.py`、`test_assistant_runtime.py`、`test_assistant_prefs.py`、`test_assistant_usage.py`、`test_assistant_skills.py` → **44 passed**。
- UI/CDP：
  - 权限四项 description 高度 16px（单行）；
  - 模型弹层宽 240px、滚动条 4px；
  - 项目菜单两项；新建项目弹窗可打开且含托管目录说明；
  - `chooseFolder` bridge 存在；
  - 真实对话自动标题、会话列表标题、最近对话文件夹名与文件已实测（测试数据已清理）。
- 真实 LLM：
  - `deepseek-flash` 正常返回；项目托管文件夹创建已于 CR-416 实测；本轮最近对话自动标题用真实 DeepSeek 生成。

## 8. 遗留与下一步

- 本地文件夹选择只支持 Electron（`chooseFolder` IPC）；普通浏览器无绝对路径，会回退程序托管目录并提示。若需浏览器支持，需用户文件夹句柄在前端持久化并使用 File System Access API 写入（后端日志无法直接访问句柄）。
- 对话自动标题只对「无项目」对话的首次运行生效，且依赖 LLM 成功；失败回退首条消息。后续若想重命名/重新概括已有对话，需要新增标题更新接口。
- 删除项目/对话不会自动删除本地文件夹（保护文件）；如需联动删除，需要明确确认流程。
- 本地文件夹项目仅同步项目名；源文件夹改名/移动不会自动发现。
- 自动标题额外调用一次 LLM，可能使首次回复 stream 结束略晚（最多 8s 超时）。
- 全量测试未运行（仅定向 44 项 + tsc + CDP）。
