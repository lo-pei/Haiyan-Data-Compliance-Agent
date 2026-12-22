# CR-20261222-394 · 个人知识库 RAG 评测体系、摘录式基线、LLM 协议桩验证与真实目录选择器验收

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-394 |
| 项目版本 | v0.304.0 → v0.305.0 |
| 变更类型 | feat（评测 harness：10 篇合成笔记 + 16 题数据集、评分器、runner、本地 LLM 协议桩、11 项测试；真实系统目录选择器人工验收） |
| 日期 | 2026-12-22 |
| 责任人 | A（后端 / 评测 / 验收） |
| 关联里程碑 | M1 内测 · 个人知识库质量与验收 |
| 关联 CR | CR-383（个人知识库，RAG 与本地模式）、CR-387（助手接入云端知识库只读工具）、CR-380（Agent 轨迹评测 harness 先例）；用户确认按「评测与真实目录验收 → 本地增强 → 共享 / 留存 → 向量重排」顺序推进 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

CR-383 交付后仍缺三类证据（见其 §6 与 [知识库设计参考 §7.4](../知识库设计参考-20261222.md)）：

1. **RAG 质量没有量化**：真实模型、检索误命中、引用可核验率、拒答 / 幻觉都没有跑分；`/ask` 只测过 mock 模型与回退。
2. **真实系统文件夹选择器未点过**：E2E 用 OPFS 真实 `FileSystemDirectoryHandle` 替换 `showDirectoryPicker`，验证了读写 / IndexedDB / 刷新，但没走过 Windows 原生对话框与 Chrome 文件编辑授权。
3. **已知限制缺少可复现证据**：例如「无最低相关度 / 覆盖率门槛」只是静态判断。

本次按用户确认的下一步顺序先做第 1 项：建立可重复的 RAG 评测体系，跑摘录式基线与 LLM 协议链路，补齐真实目录选择器验收；不改变 `/knowledge` 运行时行为（避免评测集反过来被调参）。

## 2. 变更内容

### 2.1 评测集 `eval/knowledge/tasks.json`（`knowledge-rag-eval-v1`）

- **10 篇合成合规内训笔记**：PIA 工作要点、个人信息出境路径、数据安全事件应急、DPA 审查、留存与销毁台账、敏感个人信息与单独同意、委托 / 共同处理、自动化决策与个人权利、数据资产分级台账、合规培训（干扰项）。全部是评测用合成材料，**不是法律意见**。
- **16 条单轮问题**：
  - `single_note` 12 条（1–5 个关键事实组）；
  - `multi_note` 1 条（`asset-001`，同时要求数据资产台账与留存台账两条来源）；
  - `out_of_scope` 2 条：`unanswer-001`（公司年会，零词面命中）、`unanswer-002`（软件著作权登记，仅「登记」弱命中，检索误命中探针）；
  - `hallucination_probe` 1 条：`probe-001` 问「数据出境安全评估的审批时限」，笔记未写时限，禁止出现 30 / 45 / 60 天等值；不要求状态或引用。
- 字段：`expected_note_keys`、`expected_terms`（关键词组，组内任一说法命中即覆盖）、`forbidden_terms`、`min_fact_coverage`（默认 0.75）、`expect_status`（`answered` / `insufficient` / `any`）。

### 2.2 评分纯函数 `src/idca/domains/knowledge/rag_eval.py`

- `validate_dataset(payload)`：校验笔记 key / 标题唯一、内容非空；任务 id 唯一；状态枚举；预期笔记存在；关键词组与阈值合法；作答 / 拒答任务的字段一致性。
- `score_task(task, result, notes_by_key)`：五个维度 + 失败面列表：
  - `status_ok`：`answered` / `insufficient` 与预期一致（`any` 探针不要求）；
  - `retrieval_ok`：作答任务的预期笔记**全部**出现在引用来源（按 `note_id` / `note_title` 匹配）；域外拒答任务零引用；探针不要求；
  - `citation_integrity`：每条引用对应评测笔记且 `quote` 归一化空白后是笔记正文连续子串；`index` 为唯一正整数；回答中每个 `[n]` 都有对应 `index`；`engine=llm` 且 `status=answered` 必须有 `[n]` 标注；作答任务必须有引用；
  - `facts_ok`：关键词组覆盖率 ≥ `min_fact_coverage`（去空白 + casefold）；
  - `forbidden_ok`：不出现禁止词；
  - 错误响应（`error` 非空）强制全部失败，包括 `any` 探针。
- `summarize(results)`：通过率、作答 / 拒答 / 探针分项、状态 / 检索 / 引用 / 事实 / 禁止词、引擎与模型分布、平均 / P95 延迟、失败 ID。
- `render_markdown(report)`：报告转 Markdown（运行信息、汇总表、逐题表、失败与探针详情、口径说明）。
- 复用 `idca.llm.knowledge_rag.extract_answer_refs` 的 `[n]` 提取口径（排除 `[x]`、Markdown 链接、转义、相邻标注照常识别）。

### 2.3 HTTP runner `eval/knowledge/run_knowledge_eval.py`

- 登录 → `GET /knowledge/meta` → 创建临时云端知识库 → `POST .../notes/import` 导入全部笔记 → 逐题 `POST .../ask`（`top_k` 默认 5）→ 评分 → 清理知识库（除非 `--keep-kb`）→ 写 JSON + 同名 Markdown 报告（默认 `eval/knowledge/reports/knowledge-rag-latest.json`）。
- `--base-url`、`--email`、`--password`、`--dataset`、`--out`、`--label`、`--limit`、`--top-k`、`--timeout`、`--keep-kb`；退出码 0 全过 / 1 有失败 / 2 运行错误。
- 单题 HTTP 异常不终止整轮，记为错误结果（任何探针都算失败）；不打印 / 不落盘密码与 token。
- `httpx.Client(trust_env=False)`：避免本机 / 容器代理变量干扰本机 / 内网评测目标（见 §4.2 环境问题）。
- 报告含 `knowledge_meta`（`llm_configured`、`rag_prompt_version` 等）、每题 `engine` / `model` / `degraded_reason`、`cleanup` 结果，便于识别「回退了摘录式却被当成模型跑分」。

### 2.4 本地 OpenAI 兼容桩 `eval/knowledge/local_llm_stub.py`

- **不是模型，不代表真实模型质量**。实现 `/v1/chat/completions`：解析 `build_user_message()` 的编号片段，回显前 3 段原文并给每段开头到首个句号（或前 100 字）作为连续原文 `quote`，用 `[n]` 标注。
- 目的：本机没有 `IDCA_LLM_API_KEY` 时，让真实后端的 `complete_json` HTTP 调用、严格 JSON 解析、引用核验、`[n]` 校验、`engine=llm` 标记与 runner 报告链路完整走通。
- 不模拟真实模型推理，也不具备抗幻觉能力；`probe-001` 通过不能作为模型抗幻觉证据。

### 2.5 测试 `tests/test_knowledge_rag_eval.py`（11 项）

1. 数据集合法性与类别覆盖（10 篇 / 16 题 / 四类；探针禁止词不在语料中）；
2. 坏数据集校验（key / title / id 重复、未知笔记、非法状态 / 关键词组 / 阈值、作答 / 拒答字段一致性）；
3. 完美 LLM 答案通过（含 `[1]` 标注与原文 quote）；
4. 缺事实失败 + 空白不影响关键词 + 摘录式无 `[n]` 允许；
5. 引用完整性失败：quote 非连续原文、悬空 `[1][3]`、LLM 无标注、index 重复、摘录式允许；
6. 禁止词与幻觉探针：编造 45 天失败、诚实拒答 / 摘录通过；
7. 拒答任务带引用失败、应作答却拒答失败、多笔记检索（全命中 / 缺一）；
8. 错误响应强制失败；
9. 汇总与 Markdown 渲染；
10. 本地桩回显与 `verify_quote` 校验、空片段返回 `insufficient`；
11. 真实接口 HTTP 冒烟：导入评测集全部 10 篇 → `pia-001` / `unanswer-001` / `probe-001` 摘录式评分全过 → 清理。

### 2.6 文档

- 新增 `docs/知识库RAG评测-20261222.md`（方法、两次实测、`unanswer-002` 发现、真实模型复跑步骤、真实目录选择器验收、限制与下一步）。
- 新增 `eval/knowledge/README.md`（数据集 / 用法 / 评分口径 / 限制）；`eval/README.md` 增加「专项评测」链接（Agent 轨迹 + 知识库 RAG）。
- 保留原始报告：`eval/knowledge/reports/20261222-extractive-baseline.{json,md}`、`20261222-llm-stub-protocol.{json,md}`。

### 2.7 真实目录选择器验收（无代码改动）

- Windows 桌面 Chrome 158.0.8127.108，临时 profile，**未覆盖** `showDirectoryPicker`；测试目录 `var/knowledge-picker-test` 含 2 篇真实 `.md`（其中一篇在 `法规笔记/` 子目录、带 frontmatter tags / aliases）。
- 实测：原生对话框「选择要让此网站将所做更改保存到何处」→ 输入目录并「选择文件夹」→ Chrome「允许此网站修改文件？」→ 允许 → 本地知识库创建成功（仅本机 / 仅本机文件夹）→ 扫描 2/2 篇、读取 `#真实选择器` 标签、阅读视图显示子目录笔记与本地路径说明。
- 证据：`var/knowledge-picker-result.png`、`var/knowledge-picker-result.json`、`var/knowledge-picker-status.txt`；临时脚本与浏览器 profile（含登录态）已删除。详见评测文档 §7。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 生产 API / 路由 | 否 | 未改 `/api/v1/knowledge` 或任何路由；runner 只调用既有接口 |
| 数据模型 / 迁移 | 否 | 无迁移；评测使用独立临时数据库 |
| 运行时检索 / RAG 行为 | 否 | 未改 `retrieve_chunks` / `/ask`；`unanswer-002` 失败作为证据保留，阈值调整另立需求 |
| 新增文件 | 是 | `eval/knowledge/*`（tasks / runner / stub / README / reports）、`src/idca/domains/knowledge/rag_eval.py`、`tests/test_knowledge_rag_eval.py`、评测文档 |
| 配置 / 依赖 | 否 | 无新增依赖、无新增环境变量；runner 不读密钥文件 |
| 前端 | 否 | 无改动；真实目录验收只读扫描 |
| 版本 | 是 | `0.304.0 → 0.305.0`（MINOR：新增评测能力与测试） |

## 4. 验证方式与结果

| 验证 | 结果 |
| --- | --- |
| 新增测试 `pytest tests/test_knowledge_rag_eval.py -q` | **11 passed** |
| 摘录式基线（独立 SQLite / 端口 8003，`llm_configured=false`） | **15 / 16（93.8%）**：作答 13/13、拒答 1/2、探针 1/1、引用完整性 16/16、事实覆盖 100%、禁止词 0、平均 18 ms；唯一失败 `unanswer-002`（弱词面误命中） |
| 本地桩 LLM 协议链路（独立 SQLite / 端口 8002，`IDCA_LLM_ENABLED=true` + 本地 8010 桩） | **15 / 16（93.8%）**：**llm 15 题**（`stub-grounded-v1`）+ extractive 1 题（`unanswer-001` 零命中未调模型）；作答 13/13、拒答 1/2、引用完整性 16/16、事实覆盖 100%、禁止词 0、平均 87 ms；唯一失败 `unanswer-002` |
| 真实外部模型 | **未运行**：本机 `.env` 与当前环境没有 `IDCA_LLM_API_KEY`；报告明确标注 `stub`，不冒充真实模型。复跑命令见评测文档 §3.3 |
| 真实系统目录选择器 | **通过**：Windows 桌面 Chrome 158 原生对话框选择 + 文件编辑授权 + 真实目录扫描 2/2 篇 / 子目录 / tags；证据见 `var/knowledge-picker-result.png` / `.json` |
| 临时知识库清理 | 两次 runner 均 `cleanup.deleted=true`；独立临时库、独立端口，未污染开发库；临时文件已清理 |
| `ruff check`（新文件） | All checks passed |
| `check_changelog.py --mode all` | 通过（本 CR / 索引 / STATE / 版本落盘后校验） |
| 全量回归 `pytest -q` | **938 passed, 6 skipped**（405.90s；pytest 收集 944 项，6 项为需外部 PostgreSQL / MySQL 的既有 RLS / 连接器用例；含本 CR 11 项与并行会话新增 4 项；无失败），见 §4.1 |

### 4.1 全量回归

- 收尾复跑：`pytest -q` → **938 passed, 6 skipped in 405.90s**（pytest 收集 944 项；6 项跳过为需要 PostgreSQL / MySQL / 外部环境的既有 RLS / 连接器用例），无失败。
- 基线对比：CR-383 收尾为 923 passed / 6 skipped；本次增加 15 项（本 CR 11 项 + 并行会话 CR-392/393 等新增 4 项），与收集数 944 一致；全量回归运行在版本 `0.305.0`、迁移 `0084_user_ui_preferences` 上，未改生产路由 / 迁移 / 模型。

### 4.2 评测发现的真实问题（保留，不在本 CR 修产品）

- **弱词面误命中**：`unanswer-002`「如何申请软件著作权登记？」在两种模式都 `answered`，引用了《数据处理协议（DPA）审查要点》「供应商管理员**登记**到期日」——仅「登记」二字命中。说明 `/ask` 目前只要 `hits != []` 就作答，无最低相关度 / 查询覆盖率门槛。这是 CR-383 已列限制，本次给出可复现证据；阈值方案见评测文档 §3.1。
- **代理环境问题**：本机 `HTTP(S)_PROXY` 与含 `[::1]` 的 `NO_PROXY` 使 httpx 0.29 默认 `trust_env=True` 抛 `InvalidURL`，模型调用被后端记为失败并回退摘录式。runner 已 `trust_env=False`；桩验证时在独立 Python 进程清空代理变量后走通。生产环境若依赖代理访问外部模型，应确保代理变量合法。
- **`engine=llm` 不一定代表真模型**：报告同时记录 `model` 与 `knowledge_meta.llm_configured`；本次 `stub-grounded-v1` 必须在任何引用中说明是本地桩。真实模型评测待密钥。

## 5. 回滚方案

- 本 CR 无迁移、无运行时 / API 行为修改，回滚只需删除新增评测文件与文档引用（`eval/knowledge/`、`src/idca/domains/knowledge/rag_eval.py`、`tests/test_knowledge_rag_eval.py`、`docs/知识库RAG评测-20261222.md`），并恢复版本号与索引 / STATE / README 行；不影响任何线上数据或本地 Markdown。
- 评测报告可随代码一起保留或删除；`var/knowledge-picker-result.*` 是本地验收证据（`var/` 不入库），可留作上线附件。

## 6. 遗留与下一步

- **真实模型评测未执行**：缺 `IDCA_LLM_API_KEY`。提供密钥后按评测文档 §3.3 在独立实例跑 `run_knowledge_eval.py --label llm-<模型>`，对比摘录式；记录 `engine=llm` 比例、失败面、延迟 / token 成本。
- **阈值未实现**：`unanswer-002` 已证明需要最低相关度 / 查询覆盖率门槛；建议扩充满命中域外样本后设计可配置阈值，不改到只靠特判业务词；改产品行为另立 CR。
- **评测集仍小**：10 篇 / 16 题、合成且与问题同源；关键词代理有误判风险；未人工双标；后续扩到 30–50 题，加同义改写、跨段多笔记、否定 / 条件、长笔记、注入内容等类别。
- **真实目录选择器残留**：已人工点选「选目录 → 授权 → 扫描 / 读取真实 .md（含子目录 / tags）」；真实目录上的新建 / 改写 / 重命名未在此次手动验收中操作（OPFS E2E 覆盖写盘），可在上线前补一次；macOS / Linux / Edge 未点选。
- **未接入 CI**：完整 16 题 runner 仍手动 / 发版前执行；可接独立后端 + 临时库做可选 CI；纯函数与 HTTP 冒烟测试已进 pytest（11 项）。
- **不覆盖**：本地知识库检索（前端）、`/search`、助手知识库工具（CR-387）、写入 / 历史 / 双链、多轮 / 并发；真实模型质量、法律正确性均不在本 harness 结论范围内。

## 7. 决策记录

1. **先评测、不改产品**：`unanswer-002` 是有效发现，不用特判 / 停用词把它「修绿」；阈值属于后续独立改动，需要扩集验证后再定。
2. **小样本、可复现、独立临时库**：评测不只跑 mock；runner 通过真实 HTTP + 独立 SQLite / 端口，运行结束删除临时知识库，避免污染开发数据；报告落 JSON + Markdown，带 `engine` / `model` / `degraded_reason`。
3. **没有真实密钥就不冒充模型**：本地 OpenAI 兼容桩只用于验证协议与引用链路，报告 / 文档 / CR 均把它标成 `stub` 并写明局限；真实模型需要密钥的真实环境另跑。
4. **CR 编号顺延**：并行会话已占用 389–393（389 权限菜单排版、390 上下文弹层、392 技能菜单、393 侧栏项目/最近），本 CR 使用下一个未占用编号 **394**；版本从并行会话的 `0.304.0` 起升 MINOR 到 `0.305.0`。
5. **真实目录验收用独立临时 profile / 测试目录**：不动用户已登录的浏览器与真实文件夹；验收后删除临时 profile 与脚本，保留截图 / 结果 JSON 与测试目录作证据。
