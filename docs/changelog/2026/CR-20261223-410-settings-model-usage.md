# CR-20261223-410 · ChatGPT 风格账号/个性化设置页 + 定制隐私政策/使用条款 + 模型与用量（当前模型 / 接入自定义模型 / 用量可视化）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-410 |
| 项目版本 | v0.314.0 → v0.315.0 |
| 变更类型 | feat（设置中心重构 / 法律文本 / 模型接入 / 用量仪表盘） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 后端） |
| 关联里程碑 | M1 内测 · 设置中心与模型接入 |
| 关联 CR | CR-384/397（设置中心 / 个性化 / 更多设置）、CR-406（账号菜单个性化）、CR-407（额度 / 快捷键）、CR-409（上下文菜单与额度） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户附 ChatGPT 账户设置/已归档聊天设置截图、第三方模型提供商/自定义模型 API 切换截图，提出：

1. 账号设置与个性化页面设计复刻截图的 ChatGPT 设置风格；
2. 根据本产品情况定制隐私政策与使用条款，按 **一、（一）、1、（1）** 的标题格式书写，并对关键内容**加粗**提醒；
3. 账号设置下面增加「模型与用量」：模型可查看当前模型情况，也可以接入别家模型；
4. 用量可查看订阅剩余额度、账号剩余金额、API 使用情况等（可视化曲线或柱状图），按开发需求做到最好。

## 2. 变更内容

### 2.1 设置中心 ChatGPT 风格重构（`AccountSettings.tsx`、`AppShell.tsx`）

- `AccountSettings` 页面外壳重构：不再使用原「账号设置」大标题 + 带边框卡片；改为 **左侧设置导航 + 右侧内容**：
  - 左侧 `设置` + 搜索设置输入框（按 label / 描述过滤）+ 分组（账号 / 偏好与能力 / 法律与隐私）；激活项为淡蓝底、蓝色描边（对齐截图 3 的 blue outline 选中态）；窄屏横向滚动；
  - 右侧大标题（`text-[28px]`，modal 24px）+ 描述（来自 `TAB_DESCRIPTIONS`）+ 内容区（`max-w-[820px]`）；页面模式使用全幅白色背景 + 最大 1180px 内容列，窗口 900px 下使用 `min-[880px]:` 断点保持侧栏布局（避免 lg 1024 触发不到）；
  - modal 模式：移除外层重复的「账号设置」标题与旧说明，只保留右上关闭按钮；尺寸从 880×680 → **1040×760（max-h 92vh）**，视觉由内部 tab 的页面标题承担。
- tab 名称调整：`基本资料`→**账号**；新增 **模型与用量**（位于个性化之后）；`ACCOUNT_TABS` 仍包含登录与安全 / 助手偏好 / 个性化 / 更多设置 / 隐私政策 / 使用条款。账号菜单（`AccountMenu`）在账号设置 / 个性化之后新增 **模型与用量**，打开账号设置 modal 并定位到 models tab（`accountInitialTab` 联合增加 `"models"`）。
- 基本资料（账号）页面按截图 1/2 重做：
  - 顶部头像行（右侧头像 + 更换头像）；
  - 「详细信息」小节 + 编辑切换；默认展示值/说明的行式布局（姓名、电子邮箱、绑定手机号、绑定微信、账号角色），每行右侧值 + pencil 图标（`aria-label=编辑{字段}`）；点击编辑或任一 pencil 进入整表单编辑态（沿用原 `saveProfile`），保存成功后自动收起；
  - 原「账号名称/绑定邮箱/手机号/微信」表单保留在编辑态，字段校验 / 头像裁剪 / 错误提示不动。
- 个性化 tab 去掉外层卡片：改用 `divide-y border-y` 的分隔行（主题、强调色、字号、链接打开方式、工具注入防护、PersonalizeSettings 文档配色、开机动画）；打开文案由页面标题描述承担，保存中提示仅在保存时显示；控件状态与 GET/PUT ui-preferences 逻辑不变。
- 文字/字号按 ChatGPT 设置页：大标题、描述副标题、行标题 15px + 说明 12px、右侧值 muted 14px、分隔线 `border-line`。

### 2.2 定制隐私政策与使用条款（新增 `components/LegalDocuments.tsx`）

- 以 `LegalNode { title, body[], children[] }` 数据树 + `LegalTree` 渲染器替代原 AccountSettings 内嵌的旧 legal JSX（旧 privacySection / termsSection 定义已删除）。
- 两篇文档均按 **一、 → （一） → 1. → （1）** 四级标题构建；`richText` 把 `**关键内容**` 渲染为 `font-semibold text-ink`（已检查 privacy 29 个 strong，terms 同样有大量加粗）。
- **隐私政策**（更新/生效 2026-12-23）十章，结合本产品具体功能：私有化单租户/SaaS 多租户、账号资料、文档原文/切片/证据/审查报告、对话与工具轨迹、token 用量、开放 API 用量、审计流水、**localStorage 界面偏好**、**自定义模型 API Key 加密存储/不回显**、MCP 连接器、工具内容注入防护、模型供应商共享/跨境提醒、保存期限与删除备份例外、个人权利、未成年人、自动化/AI 边界、政策更新与支持邮箱。
- **使用条款**（更新/生效 2026-12-23）十章：协议接受/更新、服务与内测/EXP 边界、模型与自定义连接、开放 API、账号与禁止行为（未授权个人信息/商业秘密/国家秘密、越权/限流/提示词攻击等）、用户内容与生成结果知识产权、**不构成法律意见/必须人工复核**、第三方模型/MCP、费用/额度/超额、服务中断与终止、**责任限制/间接损失免责/用户赔偿**、法律适用与争议、补充协议与联系方式。加入本产品实际的额度、每日 token 配额、提示词优化额度、API Key 限流与自定义模型说明。
- 两篇末尾均保留「定制化示例文本，不构成正式法律意见，对外使用前请法务审核」提示。

### 2.3 模型与用量（新增 `components/ModelUsageSettings.tsx`）

- 子页签 `模型` / `用量`（浅灰底胶囊切换，对齐截图 4 的切换样式）。
- **模型**：
  - 「当前模型」：显示当前 preferences.model_id 对应目录项名/提供方/可用状态/描述；不可用显示原因；目录缺失时提示会回落自动/本地；
  - 「可选模型」：列 `/assistant/options` 的 model catalog（auto/local/服务端配置 + 用户自定义），不可用项显示 reason 且按钮禁用；可用项「设为当前」→ 复用 `updateAssistantPreferences`（保留 permission_mode / mcp_connectors）；
  - 「接入其他模型」：厂商预设（DeepSeek / 通义千问 / Kimi · Moonshot / OpenAI / 智谱 GLM，均 OpenAI 兼容）自动填 Base URL / 模型标识 / 名称；可手填；字段名称 / 模型标识 / Base URL / API Key（可选）；「保存并接入」调用新 API；已接入列表显示 name/model/base_url/has_key（不显示明文 Key）、当前标记、「设为当前」、删除（确认提示，若在用它则后端自动回落 auto）；提示仅支持 OpenAI Chat Completions 兼容、HTTPS 公网地址。
  - 接入后刷新 `/assistant/options` 与 preferences；模型选择切换成功提示；失败仅在区域显示错误。
- **用量**：
  - 5 张指标卡：**订阅剩余额度**（`AssistantUsageSummary.quota_tokens/remaining_tokens`，配额为 0 显示不限 / 未设上限；带剩余百分比进度条蓝/橙/红）、**今日已用**（total tokens + prompt/completion + runs）、**账号余额**（当前工作区未接入在线计费，显示「未开通」并说明按额度计量、不产生模型费用）、**提示词优化额度（今日）**（getMyQuota：剩余/每日配额/已用）、**API 调用（今日）**（listApiKeys 生效 Key 的 usage_today 合计、Keys 数、每日总额度）。
  - **助手 Token 用量近 7 天**：SVG 折线 + 面积图（网格线、数据点 title 提示、日期轴、峰值），数据来自新 GET `/api/v1/assistant/usage-history?days=7`；**开放 API 调用近 7 天**：柱状图，聚合生效 API Keys 的 `getApiKeyUsageHistory(key.id, 7)`（无 Key 显示空态）。
  - API Key 使用情况表：名称+key_prefix、今日调用、每日额度（0→不限）、限速 QPS；无权限/无 Key 有空态说明；
  - 底部说明 UTC 日重置与余额/订阅计费现状。

### 2.4 后端：新的用量历史与自定义模型接入

- `src/idca/platform/models.py` 新增 ORM `AssistantCustomModel`（表 `assistant_custom_models`：id、tenant_id、user_id、name、base_url、model、api_key_encrypted、enabled、created_at、updated_at；唯一 (tenant,user,name) + 索引）。仅本人可见 / 可用。
- 迁移 `alembic/versions/0086_assistant_custom_models.py`（down_revision 0085_knowledge_local_hub）；已在本机运行 `alembic upgrade head`。
- 新 `src/idca/domains/assistant/custom_models.py`：
  - `validate_custom_model_fields`：名称 1–80、模型 1–160、Key ≤500；Base URL 必须 https + host、不带 userinfo/query/fragment；`assert_public_model_base_url` 用既有 `ensure_public_url` 做 SSRF 公网解析校验；
  - `encrypt_secret`（既有助手加密工具）保存 API Key、`decrypt_secret` 运行时解密；公开视图不回显 Key（has_key 布尔）；
  - `custom_model_option` / `custom_model_public` / list/create/delete/`custom_model_runtime` / `custom_model_ids_for_user`；模型 id `custom:<row_id>`；
  - `runtime_ready` 标记（`assistant_llm_enabled` 为 false 时 unavailable + reason）。
- `assistant.py` 路由：
  - `GET /api/v1/assistant/custom-models`（list 本人）；
  - `POST /api/v1/assistant/custom-models`（校验 + SSRF + 唯一名 + 加密保存 + 审计 `assistant_custom_model_created`）；
  - `DELETE /api/v1/assistant/custom-models/{model_id}`（本人删除；若当前选中该模型则保存偏好回 auto；审计 `assistant_custom_model_deleted`）；
  - `GET /api/v1/assistant/options` 追加本人 enabled 自定义模型；PUT /assistant/preferences 的校验通过 `extra_model_ids` 接受本人自定义模型 id（`preferences.validate_preferences_payload` 新参数）；
  - 新 `GET /api/v1/assistant/usage-history?days=7`（1–90 天，UTC，含今日，缺失补 0，返回 day/runs/tool_calls/compressions/prompt_tokens/completion_tokens/total_tokens）。
- `src/idca/domains/assistant/usage.py` 新增 `usage_history`；
- `run_service.py`：prepare_run 时若 preference.model_id 为 `custom:<id>` → `custom_model_runtime` 取当前用户配置并解密；取不到则回落 auto；PreparedRun 增 `custom_model` 字段并传给 RunContext；
- `runtime.py`：RunContext 增 `custom_model`；`_select_engine(model_id, settings, custom_model)` 支持用户自定义 OpenAI 兼容客户端（base_url/key/model/timeout），仍要求 `assistant_llm_enabled`（全局开关为安全闸门）；否则退回原逻辑。
- 前端 `lib/api.ts` 新增类型/函数：`AssistantUsagePoint`、`getAssistantUsageHistory`、`AssistantCustomModel`、`listAssistantCustomModels`、`createAssistantCustomModel`、`deleteAssistantCustomModel`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `AccountSettings.tsx` 外壳 / 账号 / 个性化 / 新 models tab；新增 `ModelUsageSettings.tsx`、`LegalDocuments.tsx`；`AppShell.tsx` 账号菜单与 modal 尺寸/header；`lib/api.ts` |
| 后端 | 是 | 新表 + 迁移 0086；新 custom_models 域；assistant router 5 个路由（2 个 GET / 1 POST / 1 DELETE / usage-history）；preferences 校验扩展；runtime/run_service 支持自定义模型 |
| 数据库迁移 | 是 | 0086_assistant_custom_models（仅 create table/index；可在 alembic downgrade 中删除） |
| 数据模型 | 是 | AssistantCustomModel；无改动既有表字段 |
| API | 是 | 新增上述 4 个 custom-models 路由 + usage-history；既有 options/preferences 返回兼容（models 可能多了 custom 项；校验支持 extra id） |
| 安全/权限 | 是 | 自定义 model 按 tenant+user 隔离；URL 仅 HTTPS 公网并做 SSRF 解析校验；API Key 加密存储不回显、审计不含 Key；全局 `assistant_llm_enabled` 仍为闸门；原有接口权限不变 |
| 计费/额度 | 否（展示层） | 订阅额度 / token 配额 / 提示词优化额度 / API Key 用量取自现有真实接口；**没有新增在线付费、余额或充值系统**，账号余额 UI 明确显示未开通 |
| 配置 | 否 | 未新增环境变量（复用 llm_timeout_seconds 等） |

## 4. 兼容性与迁移

- 迁移只新增表，不修改旧表；已有账号设置 / assistant preferences / 会话等数据不变。
- 旧 `/preferences` 页面仍保留直接路由；AccountSettings 的「个性化」为同一 ui-preferences 接口的另一入口（重复 UI 仍存在，后续可收敛）。
- 自定义模型 id 格式 `custom:<uuid>`；偏好里保存旧自定义 id 但 row 被删 / 停用 / 解密失败，prepare_run 回落 auto；`assistant_llm_enabled=false` 时目录把 custom 标 unavailable（reason 提示服务端未启用）且不发起外部调用。选择 model 时的前端按钮也禁用。
- 旧的自定义模型不存在迁移；API Key 使用同一 assistant secret 加密工具（实际 AAD 文本 mcp-token，仅复用函数；安全语义无影响，建议后续统一命名）。
- 账号余额为静态「未开通」说明，非真实余额 API；不包含充值、退款、订阅套餐 DB 字段。
- 设置文字较长但存于前端 bundle；legal 文本为模板，正式对外需法务审核；没有改变任何服务端法律文本存储/接口。
- 模型目录增加 custom 项后，主对话页 `AssistantOptions` 的下拉可显示（只显示 available 项可点击）；可用性依赖服务端 `assistant_llm_enabled`。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过。
- 后端 `.\.venv\Scripts\python.exe -m pytest tests\test_assistant_prefs.py tests\test_assistant_usage.py tests\test_assistant_runtime.py tests\test_assistant_streaming.py -q`：**22 passed**（覆盖 assistant 偏好往返 / 租户隔离 / 用量统计 / runtime / streaming 等原有回归）。
- 后端 API via Electron CDP fetch（已登录 admin session）：
  - `GET /api/v1/assistant/usage-history?days=7` → 200，返回 7 个日期点（含补 0 与 2026-12-22 runs=5）；`GET /api/v1/assistant/custom-models` → 200 `[]`；`GET /api/v1/api-keys` → 200 1 个 Key。
  - `POST /api/v1/assistant/custom-models`（https://api.deepseek.com/v1 / deepseek-chat / 临时 Key）→ 200，创建 custom:be56…；`GET /assistant/options` 返回该 custom 项（available=false，reason=服务端未启用对话模型规划器 IDCA_ASSISTANT_LLM_ENABLED=false）；GET custom-models has_key=true 不回显 Key；DELETE → 200 deleted=true，临时数据删除。
- 前端 CDP 验证：
  - 账号菜单项 = 账号设置 / 个性化 / 模型与用量 / 退出登录；点击模型与用量打开 modal，tabs 8 项 = 账号 / 登录与安全 / 助手偏好 / 个性化 / 模型与用量 / 更多设置 / 隐私政策 / 使用条款，selected=模型与用量，有「搜索设置」输入；
  - 模型 tab 文本包含当前模型 / 可选模型 / 接入其他模型 / 预设 DeepSeek 等 / 保存并接入；用量 tab 含订阅剩余额度 / 今日已用 / 账号余额（未开通）/ 提示词优化额度（39 / 50）/ API 调用（今日）/ Token 折线图 / API 柱状图 / API Key 表；`svg[aria-label*="Token"]` 存在；
  - 隐私政策 tab 渲染四级编号文本（含 一、 （一） 1. （1）），strong 数量 29；页面 `path=/account`、`innerWidth=904` 截图确认侧栏导航垂直分组、激活态淡蓝描边、账号页面行式详情 / 编辑 / 铅笔图标、右侧值与分隔线。
  - 本机应用 `/account` 页面用 CDP Page.captureScreenshot 保存到临时目录截图人工查看（临时文件，不在仓库）。
- 未做/未验证：
  - **真实调用自定义模型**（当前环境 `IDCA_ASSISTANT_LLM_ENABLED=false`，模型规划器未启用）；仅验证了创建 / 列表 / options / 删除与运行时客户端构造路径导入，需要服务端开启该开关并配置真实 Key 才可端到端测试对话。
  - 自定义模型的 Anthropic / Gemini 原生协议不支持（仅 OpenAI Chat Completions 兼容协议；可接中转）。
  - 未跑全量后端回归；最近一次全量仍为 CR-387 收尾时的 **927 passed, 6 skipped**，本轮只跑了上述 22 个定向用例。
  - `python scripts/check_changelog.py --mode all` 待本轮收尾执行（文中上述其它验证均已实际执行）。

## 6. 回滚方案

`git revert <本次提交>`；若需保留代码回退数据库：`alembic downgrade 0085_knowledge_local_hub` 删除 assistant_custom_models 表（再恢复旧迁移/路由/模型）。手改：还原 AccountSettings 原 tabBar / 页面布局 / profileSection；删除 ModelUsageSettings.tsx、LegalDocuments.tsx、custom_models.py、迁移 0086；移除 assistant router 新增路由与 imports；还原 runtime/run_service/preferences/usage；还原 AppShell modal header、尺寸、accountInitialTab union 与 AccountMenu 项；还原 lib/api.ts 新函数。旧 `/preferences` 页未被删除，仅 UI 不作为主入口。

## 7. 遗留与下一步

- **订阅 / 余额 / 付费**：目前无订阅或余额数据模型、无在线支付/充值；用量页只能展示现有每日配额 + 提示词优化 + API Key 计量，「账号余额」显示未开通。要真正完整“订阅剩余额度 / 账户余额”需要新增计划、订单、支付/对账后端。
- **真实模型调用**：当前环境全局关闭 LLM 规划器；自定义接入 UI 可用并校验/保存成功，但 unavailable 状态不允许设为当前（服务端也会回退）；需管理员设置 `IDCA_ASSISTANT_LLM_ENABLED=true` 并确认服务器可访问外网 HTTPS 后才会真正调用。只支持 OpenAI 兼容协议。
- **自定义模型凭证安全**：复用 mcp-secrets 的 AES-GCM（AAD 命名为 mcp-token，建议后续统一）；未实现密钥轮换、连接测试（/models ping）、额度成本、按连接禁用/编辑（只有删除可重新添加）；没有审计选择自定义模型后的额外日志字段（偏好更新审计已有 model_id）。
- **用量历史**：助手历史只读 AssistantUsageDaily（按 UTC 日），今天（本地 0:xx）可能显示 UTC 前一日；没有独立 token 价格/费用。API history 需要 listApiKeys 权限（当前 admin 可用，无权限用户显示空态并给错误提示）。没有订阅/API Key 的跨任务全量费用报表。
- **设置页**：旧 `/preferences` 路由和 AccountSettings 个性化 tab 重复（接口相同）；旧 privacySection/termsSection 已从 AccountSettings 删除。设置搜索仅过滤左栏 tabs，不搜正文。Modal 与 page 两套都支持；移动端窄屏仍横向滚动设置 tabs。更多设置 tab 对非管理员仍显示但内容仅说明。
- **法律文本**：为产品定制模板，未经法务正式审核；主体信息、联系方式、管辖条款、处理者/受托方名单等需部署主体补充；不可当作正式对外法律文件直接发布。
- 未跑完整后端测试套件；未新增自动化测试文件覆盖新端点（只用了 CDP fetch 手工验证）；建议后续补 `test_assistant_custom_models.py`（隔离、SSRF 校验、Key 不回显、删除回落）与前端交互测试。
- 前端主对话模型下拉需刷新页面 / 重新拉取 options 才看到新接入模型；ModelUsageSettings 中接入后会刷新 options。

## 8. 决策记录

- **设置页采用 ChatGPT 简洁留白 + 左栏搜索/分组/淡蓝描边激活态**：页面模式全幅白底；为适配 900px 窗口用 `min-[880px]:` 自定义断点（延续 CR-404 的 880 桌面断点）。
- **账号基本信息采用「行式展示 + 编辑切换」**：保留原表单校验 / 保存逻辑；进入编辑态才显示全部 `<Input>`，与截图 pencil 行保持一致；同时保留手机号/微信/角色等本产品字段。
- **法律文档数据驱动四级渲染 + `**...**` 内部标记**：内容可维护、编号规范统一，加粗由组件统一成 strong；不依赖 Markdown 库。
- **模型接入用 OpenAI 兼容协议**：避免为每家厂商实现专有 SDK；Base URL 只需调整，能覆盖 DeepSeek/通义/Kimi/OpenAI/智谱及中继；仅 HTTPS 公网 + SSRF DNS 校验。
- **自定义模型 id `custom:<uuid>` + per-user 表**：与既有全局模型区分；options 追加；preferences 校验扩展；runtime 按 id 取配置解密。API Key 加密且不回显。
- **全局 assistant_llm_enabled 仍为总开关**：即使用户配置自定义模型也不绕过管理员关闭 LLM 的安全闸门；不可用时明确 reason。因当前环境关闭，无法实际调用。
- **用量页诚实呈现现有数据**：有真实数据的（token、提示词优化额度、API Key usage）用卡片+折线/柱状图；没有数据来源的「订阅套餐 / 账户余额」不编造数值，以未开通说明并提示需要接入计费系统。
- **放弃旧嵌入 legal JSX**：由 `LegalDocuments.tsx` 取代；旧 `/preferences` 暂留避免破坏直达链接。
