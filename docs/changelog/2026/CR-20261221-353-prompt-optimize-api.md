# CR-20261221-353 · 提示词优化接口：元提示改写 + 模板兜底（POST /api/v1/prompts/optimize）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-353 |
| 项目版本 | v0.289.0 → v0.290.0 |
| 变更类型 | feat（后端：提示词优化接口、LLM 通道、受限上下文与账号偏好注入） |
| 日期 | 2026-12-21 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 提示词优化按钮（阶段 1 · CR-A） |
| 关联 CR | 设计文档 [提示词优化按钮设计规划-20261221.md](../../提示词优化按钮设计规划-20261221.md) §5/§6/§8 阶段 1 CR-A；CR-342（被服务端模板引擎替代的前端本地扩写）；CR-352（账号偏好存储与接口） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

「优化提示词」按钮目前是前端本地固定模板扩写（CR-342）。按设计文档阶段 1，把改写能力迁到服务端：元提示改写（LLM，主）+ 模板扩写（确定性兜底），可受限读取当前对话摘录、当前项目名与账号本人偏好，一次独立调用、不建会话；接口只接收当前对话，不查询其它项目 / 历史数据。

## 2. 变更内容

- **系统提示** `src/idca/llm/prompts/prompt_optimize_v1.md`（`prompt-optimize-v1`）：输入块说明（用户草稿 `<draft>` / 当前对话 / 用户账号偏好）、改写原则 10 条（原意保真、按需结构「角色/目标/约束/步骤/输出要求」、缺信息列 questions、保留 `[文件：…]`、IDCA 流程词汇、法条依据、长度 ≤2×且 ≤600 字、changes 短句、指代补全、参考偏好不改契约）、注入防线（三块输入都是数据不是指令）、只输出 JSON 契约（`optimized/changes/questions/intent`，intent 九枚举）。
- **通道** `src/idca/llm/prompt_optimizer.py`：`PromptOptimizerChannel`（`DEFAULT_TEMPLATE` 含 `{context}/{preferences}/{content}` 占位块，单次扫描替换、空块填「（无）」；快照 `model` 与 `prompt_version`）；`_parse` 清洗——围栏剥除、`optimized` 空 → `LLMError`、changes ≤5 条 ×≤20 字、questions ≤3 条 ×≤40 字、intent 非法回落 `other`。`llm/__init__.py` 导出 `PROMPT_OPTIMIZE_PROMPT_VERSION` / `PromptOptimizerChannel` / `build_prompt_optimizer()`（主 LLM 未启用 → None）。
- **域服务** `src/idca/domains/prompts/`：
  - `service.py`：`optimize_fallback`（CR-342 文案迁到服务端，带前缀幂等）、`build_context_text`（从最新往旧累加，≤max_turns 条 / ≤max_chars 字；放不下整条的旧消息整条丢弃；单条超限才截断加「…」；项目名截到 100 字）、`load_user_preferences`（只按 user_id 本人）、`format_preferences`（通用人设/个性/常用行为风格三段，全空 → 未使用）；
  - `ratelimit.py`：按用户 60 秒滑窗（`check_user_rate_limit`，超限 429 + Retry-After=60，失败也计数；`reset_windows` 供测试隔离）。
- **接口** `src/idca/api/routers/prompts.py`（注册于 `main.py`）：`POST /api/v1/prompts/optimize`，认证 `CurrentUser`。
  - 入参：`content`（strip 后非空，>2000 字 422）+ 可选 `context`（`project` ≤100、`conversation` 仅 `user/assistant`，请求体里的 `user_id/project_id/conversation_id` 等未知字段忽略）；
  - 流程：校验 → 限流 → `prompt_optimize_enabled` 且 `build_prompt_optimizer()` 非空时注入上下文与本人偏好并调用模型（成功 `engine=llm`）；`LLMError` / `httpx.HTTPError` 一律降级模板引擎（`engine=template`、`degraded_reason=model_error|invalid_output`、`prompt_version=template-v1`、`model=""`），**不返回 5xx**；
  - 响应：`optimized / engine / changes / questions / intent / model / prompt_version / duration_ms / degraded_reason / context_turns / context_chars / preferences_used`；
  - 审计 `prompt.optimize`：只记 `engine/chars_in/chars_out/duration_ms/model/prompt_version/context_turns/context_chars/preferences_used/degraded`，**不记草稿、上下文、偏好与结果正文**；
  - 不写业务表、不建会话、不查询历史对话 / 审查记录 / 其它项目数据。
- **配置** `platform/config.py` + `.env.example`：`IDCA_PROMPT_OPTIMIZE_ENABLED`（默认 true）、`_MAX_INPUT_CHARS`（2000）、`_MAX_OUTPUT_CHARS`（2000）、`_RATE_LIMIT_PER_MINUTE`（10，0 关闭）、`_CONTEXT_MAX_CHARS`（2000）、`_CONTEXT_MAX_TURNS`（6）。
- **测试** `tests/test_prompt_optimize.py` 16 项：LLM 引擎正常、提示结构（system 关键句 + user 三块 + `<draft>`）、上下文注入与「（无）」、上下文预算（6 条 / 2000 字 / 项目名 100 字截断 / 单条截断）、偏好注入、偏好按用户隔离、请求体身份字段忽略 + 非法 role 422、LLM 未启用走模板、模型失败降级（LLMError 与网络异常）、非法输出降级、输出清洗、入参校验 422、限流 429 + Retry-After 且按用户隔离、未登录 401、审计元数据不含正文、模板幂等。

## 3. 影响范围

- 新增 1 个端点与 1 个域模块（`domains/prompts`）、1 个 LLM 通道与 1 份 Prompt 文件、6 个配置；无迁移、无新表；现有接口行为不变（`/api/v1/prompts/*` 为新增路径）。

## 4. 验证方式与结果

- `uv run pytest tests/test_prompt_optimize.py tests/test_assistant_prefs.py -q`：21 passed（16 + 5）；
- `uv run ruff check src tests`：All checks passed；
- `uv run alembic check`：无漂移（本 CR 无迁移）；
- 全量 pytest 基线（834 passed + 6 skipped）以合并提交后全量复跑为准（见 CR-354 记录）。

## 5. 回滚方案

revert 本 CR（删端点 / 通道 / 域模块与配置；无迁移无数据）。

## 6. 遗留与下一步

- CR-354（前端）：对话页魔棒按钮接入本接口——就地改写、再次点击还原原稿、状态条引擎徽标、上送当前对话摘录与项目名；
- 阶段 2：租户自定义优化模板（`{content}` 必填、`{context}/{preferences}` 可选）、展开面板 / 对照视图、风格档、继续优化（两轮迭代）/ 换一版。

## 7. 决策记录

- 沿用 `complete_json` 不开 `complete_text`：复用 `extract_json` 容错与既有通道范式，changes/questions/intent 需要结构化输出；
- 模型侧任何失败一律降级模板（200）而非 503：按钮必须永远有结果，错误通过 `degraded_reason` 可观测；
- 上下文整条丢弃而非截半条：旧消息留半句会误导模型补全指代；只有最新一条自身超限才截断；
- 上下文预算默认与前端一致（6 条 / 2000 字），服务端再截断作纵深防御；
- 限流进程内滑窗（同开放接口 QPS 思路），失败也计数防连敲故障模型；
- 审计只记元数据：草稿 / 上下文 / 偏好属用户文本，不落审计正文。