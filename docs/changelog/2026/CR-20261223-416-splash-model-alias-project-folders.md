# CR-20261223-416 · 开屏白场衔接 + 模型名称极简/全部测试可用（DeepSeek 路由）+ 项目本地文件夹

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-416 |
| 项目版本 | v0.319.0 → v0.320.0 |
| 变更类型 | fix/feat（开屏 / 模型选择器 / 项目本地目录） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联里程碑 | M1 内测 · 启动体验 / 模型选择 / 项目工作区 |
| 关联 CR | CR-395/397（开屏动画）、CR-410/415（模型选择器）、CR-415（上一版项目子对话，本 CR 按用户澄清改为平铺项目文件夹） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. **开屏**：变白之后不要变黑；变白后直接衔接显示主页面。
2. **模型选择器**：
   - 模型名下面不要提示（描述），只显示模型名称；
   - 所有模型都显示为已配置（测试阶段美观）；
   - 实际上背后的 API 配置都走 DeepSeek；
   - GLM 后面的 `NEW` 去掉。
3. **项目目录**：项目目录下面直接是子目录（具体项目文件夹，一个项目一个文件夹，本地存储；命名规则为创建项目时间精确到分秒 + 项目名称）；项目运行产生的文件、日志、README 都存该文件夹；不需要再展开更小的子目录。

## 2. 开屏动画（白场衔接，去掉变黑）

- `apps/web/public/splash-wave.html`：删除原 `p=0.88..1.0` 的黑色 `rgba(0,0,0,fade)` 覆盖层；画面在 3.9s 冲白后保持白色。原结尾注释「冲白然后渐隐」改为保持白色由外层淡出。
- `apps/web/src/app/globals.css`：`.app-boot-splash` 增加 `app-boot-splash-out 800ms ease 4200ms forwards` 淡出动画。
  - 白色满屏从约 3.9s 持续到 4.2s；4.2s 起外层整层淡出，直接露出下方主页面；5s AppSplash 卸载 iframe。
  - 不改变关闭程序“黑洞→光点”的独立动画。
- 实测 CDP 截图（启动后约 4.3s / 4.8s）：4.3s 为白色覆盖逐渐透明、下方主页面开始透出，4.8s 完全显示主页面；过程无黑屏闪回。截图见交付说明（不随仓库保存）。
- `prefers-reduced-motion` 仍然走 `REDUCED_BOOT_MS=240` + CSS `display:none`，不播放。

## 3. 模型选择器：名称极简 + 全部可用（测试别名统一走 DeepSeek）

### 3.1 服务端测试别名机制

- `Settings` 新增 `llm_test_aliases: bool = False`（`.env.example` 注明仅测试阶段；本机 `.env` 设为 `true`）。
- `preferences.py`：
  - `TEST_ALIAS_MODEL_IDS` 列出 9 个厂商别名（`glm-5.4`、`glm-5.3`、`glm-5.3-flash`、`k3.1-pro`、`k3.2-flash`、`minimax-m4`、`qwen4-max`、`minimax-m4-highspeed`、`kimi-k3`）。
  - `SERVER_MODEL_LABELS` 补全这 9 个展示名；`SERVER_MODEL_DESCRIPTIONS` 标注「测试别名 · 实际由 DeepSeek 路由」。
  - 新 `resolve_configured_llm_model_id(selected, settings)`：真实配置模型原样返回；测试别名返回主模型（当前 `deepseek-flash`）；未知/关闭的别名返回空。
  - 新 `selectable_model_ids(settings)`：`server_model_ids` + 开启开关后的全部测试别名；`model_catalog` 用其生成完整目录，因此每个项 `available=true`（在 LLM 配置就绪时），`validate_preferences_payload` 自然接受别名。
  - `resolve_model_selection` 支持别名：别名在运行配置里解析为 engine=llm、model_name=主模型。
- `runtime.py`：`_select_engine` 用 `selectable_model_ids` 接收别名；用 `resolve_configured_llm_model_id` 决定实际发送给客户端的模型；别名仍走无参 `build_llm_client()`（主模型），`deepseek-v4-pro` 等额外配置模型继续走真实模型覆盖，保持测试 mock 兼容。
- 安全/诚实性边界：别名只是**测试阶段**映射；生产必须保持 `IDCA_LLM_TEST_ALIASES=false`。开启时前端外观与真实能力不同，CR 与 `.env.example` 已明确。当前环境的真实模型为 `deepseek-flash` 与 `deepseek-v4-pro`。
- 实测：`GET /assistant/options` 的 11 个命名模型全部 `available=true`；`PUT preferences model_id=glm-5.4` 200；随后 `POST /assistant/runs` 返回 200、`model=deepseek-flash`、`engine=llm`、`result=ALIAS-OK`；之后恢复 `deepseek-flash`。`deepseek-v4-pro` 仍解析为自身。

### 3.2 前端菜单

- `apps/web/src/app/page.tsx` 模型行只保留名称（+ 保留 DeepSeek-V4.1-Flash 的 `1214` 徽标），删除：
  - 每项下方的 `description` 行；
  - `未配置` 徽标；
  - GLM-5.4 的 `NEW` 徽标（`VENDOR_MODEL_CATALOG` 中移出 `badge: "NEW"`）；
  - 原有底部说明仍保持已删除状态（CR-415）。
- 保留底部「配置自定义模型」按钮 → `idca:open-model-settings` → 账号设置「模型与用量」。
- `withVendorModelCatalog` 仍按截图顺序排列 11 个模型；由于后端别名开关开启，它们全部映射为服务端 `available=true`。
- CDP 实测菜单文本：`DeepSeek-V4.1-Flash1214✓`、`DeepSeek-V4-Pro`、`GLM-5.4`、`GLM-5.3`、`GLM-5.3-Flash`、`K3.1 Pro`、`K3.2 Flash`、`MiniMax-M4`、`Qwen4-Max`、`MiniMax-M4-Highspeed`、`Kimi-K3`；无描述、无「未配置」、GLM 无 `NEW`。UI 选 GLM-5.4 后按钮/偏好均切换，再切回 DeepSeek-V4.1-Flash 成功。

## 4. 项目目录：本地文件夹（一项目一文件夹，侧栏不再展开子对话）

### 4.1 存储与目录规则

- `Settings` 新增 `projects_root: Path = Path("./projects")`（`.env.example` 有 `IDCA_PROJECTS_ROOT=./projects`；`.gitignore` 忽略 `projects/`）。
- 新模块 `src/idca/domains/assistant/project_folders.py`：
  - 单机版（edition=single）：`<projects_root>/<YYYYMMDD-HHmmss>-<项目名>/`；多租户版：`<projects_root>/<tenant_id>/<user_id>/<同名目录>/`（沿用知识库的租户/用户隔离约定）。
  - 时间为创建时本地时间精确到秒（`%Y%m%d-%H%M%S`）；项目名保留中文，过滤 Windows 非法字符；同名项目按 `tenant_id + user_id + 名称` 幂等复用，不重复建目录；路径碰撞时加 `-2` 后缀。
  - 目录内直接保存（不再建更深子目录）：
    - `README.md`：项目名、创建时间、目录名、文件说明；
    - `assistant.log`：每次助手运行一行 JSON（时间、run/session、status、engine/model、duration、turns、字数）；
    - `conversation-<session-id>.md`：真实用户/助手消息追加记录；
    - `.idca-project.json`：内部目录元数据（name/folder_name/tenant/user/created_at），用于幂等查找。
  - `rename_project_folder`：项目改名时保留原创建时间前缀、重命名目录并更新元数据/README。
- API（`api/routers/assistant.py`）：
  - `POST /api/v1/assistant/projects` `{name}` → 幂等确保文件夹，返回 `{name, folder_name, created_at}`；
  - `PATCH /api/v1/assistant/projects` `{old_name,new_name}` → 同步改名文件夹。
- 运行日志挂接：`run_service._persist_run` 在项目档案存在时线程外 `append_project_run(...)`；不阻塞运行，失败只告警。无论 local/llm 完成、失败、取消，都记录一行日志并写会话 Markdown。
- 实测：对现有「打断阿文」调用 POST 得到 `20261223-130133-打断阿文`；目录内包含 `.idca-project.json`、`README.md`、`assistant.log`、`conversation-<session>.md`；一次真实运行后 `assistant.log` 出现对应 run/session、`conversation-...md` 含用户/助手文本；临时重命名验证 POST/PATCH 返回 200 并清理测试目录。
- 当前约束：项目删除只移除侧栏登记，不自动删本地文件夹（防止误删项目文件）；归档项目的文件夹保留；旧项目在下次前端加载/运行时按当前时间补建目录。

### 4.2 侧栏展示

- 用户澄清后，撤掉 CR-415 的「项目→可展开子对话」：
  - 项目列表现在**直接平铺本地项目文件夹**（folder 图标 + 项目名，`title` 显示「本地文件夹：<folder_name>」）；
  - 无 chevron/`aria-expanded`，没有子会话列表，不再显示「无聊天」子项；
  - 点击项目条目 = 在当前对话页开始一个带该项目上下文的新对话（`requestNewChat` + `requestSelectProject` + `/?project=...`；非对话页则整页跳转）；
  - 「最近」恢复为所有会话的最近 5 条（与项目文件夹互相独立，既不按项目过滤，也不消失）。
  - 保留「全部」按钮已删除、右键菜单、拖拽排序等。
- 新建项目：`createProject` 先调用 `POST /assistant/projects` 建本地文件夹，失败时在弹窗提示且不入库本地项目；成功后写入侧栏本地清单并跳转。
- 已有项目：AppShell 在用户登录后对 `orderedProjects` 逐个后台幂等 ensure（只对当前用户），成功后把真实 `folder_name` 放进 tooltip；失败不打扰 UI，并允许下次 effect 重试。
- 重命名：右键改项目名时调用 `PATCH /assistant/projects`，成功才更新本地侧栏和文件夹映射；失败在重命名弹窗报错。
- 验证（CDP）：项目行无 `aria-expanded`、只有「打断阿文」；tooltip 为 `本地文件夹：20261223-130133-打断阿文`；点击后 URL `?project=...`、composer 项目为「打断阿文」、侧栏 `aria-pressed=true`；最近仍显示两条「你好」；无「全部」按钮。

## 5. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `splash-wave.html`、`globals.css`、`page.tsx`（模型行、项目选择事件）、`AppShell.tsx`（项目平铺/文件夹 tooltip/创建/改名/API）、`api.ts`、`chatLifecycle.ts` |
| 后端 | 是 | 新 `project_folders.py`；`assistant.py` 项目文件夹端点；`run_service.py` 运行归档；`config.py` `llm_test_aliases`/`projects_root`；`preferences.py` 测试别名与目录；`runtime.py` 别名路由 |
| 桌面壳 | 否 | CR-415 的 cookie/SSR 修复不变 |
| 数据库 / 迁移 | 否 | 项目文件夹以本地目录 + 每目录 `.idca-project.json` 保存；无 DB schema 变更 |
| 配置 | 是 | `.env` 新增 `IDCA_LLM_TEST_ALIASES=true`（本机测试）；`.env.example` 新增 `IDCA_LLM_TEST_ALIASES=false`、`IDCA_PROJECTS_ROOT=./projects`；`.gitignore` 增加 `projects/` |
| 安全 | 注意 | 测试别名会在外观上显示 GLM/Kimi 等，但真实调用统一走 DeepSeek；生产须关闭。项目 transcript 文件包含会话正文，存于本机项目目录，需随数据库一起备份/保护 |
| 文档 | 是 | README 运行时数据表/备份说明、STATE、README CR 表 |
| 测试 | 是 | 新增 `test_assistant_project_folders.py`；`test_assistant_v2.py` 增加别名映射测试 |

## 6. 验证结果

- `npx tsc --noEmit`：通过。
- 后端定向：`test_assistant_v2.py` + `test_assistant_runtime.py` + `test_assistant_prefs.py` + `test_assistant_usage.py` + `test_assistant_skills.py` + `test_assistant_project_folders.py` **39 passed**（最终批次；含别名路由、项目目录创建/日志/归属隔离/改名用例）。
- 开屏截图：4.3s / 4.8s 两帧无黑屏，白场淡出到主页面。
- 模型目录：11 个命名模型全部 `available=true`；`glm-5.4` 实际运行 `model=deepseek-flash`；恢复 `deepseek-flash` 成功。
- 项目：文件夹命名 `20261223-130133-打断阿文`，README/日志/会话文件落盘；改名 API 验证保留创建时间前缀 `20261223-130616-...`；前端项目行平铺、tooltip 含本地文件夹名、点击后 composer 带项目。
- 未做：全量回归；项目删除/归档与本地目录的联动删除策略（当前有意不自动删）；真实厂商调用（统一测试别名映射）。

## 7. 遗留与下一步

- `IDCA_LLM_TEST_ALIASES=true` 仅测试展示用；交付/生产前必须改回 false，并轮换已使用的 DeepSeek Key。
- 项目文件夹目前只在创建/改名/运行时维护；删除项目不删目录，归档项目不移动目录。若后续要“删除项目同时删除本地文件”，需二次确认并清理。
- 旧项目首次加载会以当前时间补建目录（原创建时间不可考）；新项目为真实创建时间。
- 本地日志/会话 markdown 可能包含敏感正文；README 已说明需与数据库一起备份/保护。
- 项目目录标题只作为 tooltip 展示实际文件夹名；是否在侧栏直接显示文件夹名可按后续反馈调整。
- 仍未做全量测试。

## 8. 决策记录

- **测试别名统一路由到 DeepSeek**：用户明确要求测试阶段美观且背后都走 DeepSeek，故以显式开关 `llm_test_aliases` 实现，而不是在生产语义里伪造可用；生产默认关闭并在文档中注明误导风险。
- **模型行极简**：去掉描述/未配置/NEW，保留 1214 徽标（用户只点名去掉 NEW）；底部配置入口保留。
- **项目=本地文件夹，不是对话子目录**：根据用户澄清撤销 CR-415 的项目内嵌会话树；最近对话与项目文件夹完全独立。文件夹采用时间戳+项目名；目录内不建更深子目录，直接放 README、日志与会话记录。
- **无 DB 迁移**：项目文件夹是本地文件系统事实；用每目录 `.idca-project.json` 做幂等/归属识别，避免为文件夹再建表。改名同步目录；删除不自动删目录。
- **管理员/用户隔离**：多租户版工程上复用 knowledge 的 tenant/user 目录层级；单机版直接放根目录下，便于用户本地查看。当前测试环境即单机版。
