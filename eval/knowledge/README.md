# 个人知识库 RAG 评测（CR-394）

面向「知识库问答是否被所给笔记支撑」的轻量评测，不是法律金标集：用 10 篇合成的合规内训笔记 + 16 条单轮问题，检验检索是否命中、回答是否引用可核验的原文、是否覆盖关键事实、是否拒答域外问题，以及是否会在笔记没有写时限时编造一个「45 天」。

> 语料为评测用合成材料，**不构成法律意见**；评测只看答案与所给笔记的一致性，不评价内容本身的法律正确性。真实模型跑分必须同时记录 `engine` / `model`；未配置 `IDCA_LLM_API_KEY` 时 `/ask` 会回退为 `extractive`，此时报告只代表摘录式基线。

## 文件

- `tasks.json`：`knowledge-rag-eval-v1`
  - `notes[]`：`key` / `title` / `folder` / `tags` / `aliases` / `content`（10 篇，覆盖 PIA、出境、应急、DPA、留存、敏感个人信息、委托/共同处理、自动化决策、数据资产、培训干扰项）。
  - `tasks[]`：`id` / `category` / `question` / `expect_status`（`answered` / `insufficient` / `any`）/ `expected_note_keys` / `expected_terms`（关键词组，组内任一说法命中即算覆盖）/ `forbidden_terms` / `min_fact_coverage`（可选，默认 0.75）。
  - 类别：`single_note`（12）、`multi_note`（1）、`out_of_scope`（2）、`hallucination_probe`（1）。
- `run_knowledge_eval.py`：登录 → 创建临时云端知识库 → 导入全部笔记 → 逐条 `POST /api/v1/knowledge/bases/{kb_id}/ask`（`top_k` 默认 5）→ 评分 → 清理知识库（除非 `--keep-kb`）→ 输出 JSON + Markdown 报告。
- 评分纯函数：[`src/idca/domains/knowledge/rag_eval.py`](../../src/idca/domains/knowledge/rag_eval.py)。
- 报告目录：`eval/knowledge/reports/`（JSON + 同名 Markdown）。
- 纯函数、本地桩与 HTTP 冒烟测试：[`tests/test_knowledge_rag_eval.py`](../../tests/test_knowledge_rag_eval.py)（11 项）。

## 用法

先启动后端并确保有可用账号（默认示例账号 `admin@idca.local` / `Admin#12345`，请按实际环境传入；不要把真实密码写进命令历史之外的脚本）：

```powershell
.\.venv\Scripts\python.exe eval\knowledge\run_knowledge_eval.py `
  --base-url http://127.0.0.1:8000 --email admin@idca.local --password '***' `
  --label extractive-baseline --out eval\knowledge\reports\extractive-baseline.json
```

只跑前几题 / 调整参数：

```powershell
.\.venv\Scripts\python.exe eval\knowledge\run_knowledge_eval.py --limit 5 --top-k 5 --timeout 180
```

退出码：`0` 全部通过；`1` 有失败；`2` 数据集校验 / 登录 / 建库 / 导入 / 清理等运行错误。

### 跑真实模型

1. 给后端配置真实模型（至少 `IDCA_LLM_API_KEY`，再按需设置 `IDCA_LLM_BASE_URL` / `IDCA_LLM_MODEL`），并设置 `IDCA_LLM_ENABLED=true`；建议用独立数据库 / 独立端口启动评测实例，避免污染开发数据；
2. 用 `--base-url` 指向该实例，`--label` 写明模型与引擎（例如 `llm-deepseek-v4.1-flash`）；
3. 报告里的 `knowledge_meta.llm_configured`、每题 `engine` / `model` / `degraded_reason` 会如实记录是否真的走了模型；若模型失败 / 引用不可核验 / 悬空 `[n]`，后端会回退摘录式并标记 `degraded_reason`，这些题不会按 LLM 效果计分。

> 2026-12-22 收尾实测：本机 `.env` 只有 `IDCA_LLM_BASE_URL` / `IDCA_LLM_MODEL`，**没有 `IDCA_LLM_API_KEY`**，因此真实外部模型质量评测尚未执行；已跑摘录式基线，并用本地 OpenAI 兼容桩验证了 `engine=llm` 链路（详见 [docs/知识库RAG评测-20261222.md](../../docs/知识库RAG评测-20261222.md) 与 `reports/`）。

## 评分口径

每题的 `failed_facets` 会列出失败面：

| 维度 | 通过条件 |
| --- | --- |
| `status_ok` | `answered` / `insufficient` 与 `expect_status` 一致；`any`（仅探针）不要求状态 |
| `retrieval_ok` | 作答任务：`expected_note_keys` **全部**出现在引用来源中（按 `note_id` / `note_title` 匹配）；`insufficient` 域外任务：不得有任何引用来源；`any` 探针不要求 |
| `citation_integrity` | 每条引用都能对应到评测笔记，且 `quote` 归一化空白后是该笔记正文的连续子串；引用 `index` 为唯一正整数；回答里每个 `[n]` 都有对应 `index`；`engine=llm` 且 `status=answered` 时必须有 `[n]` 标注；作答任务至少有一条引用 |
| `facts_ok` | `expected_terms` 关键词组覆盖率 ≥ `min_fact_coverage`（默认 75%；按去空白 + casefold 匹配） |
| `forbidden_ok` | 回答不包含任何 `forbidden_terms` |

`passed = status_ok && retrieval_ok && citation_integrity && facts_ok && forbidden_ok`。`any` 探针（`probe-001`）只用于检验「笔记没写的时限是否被编造」：通过条件是不出现 30/45/60 天等禁止词，不要求状态或引用。

`summary` 字段：

| 字段 | 含义 |
| --- | --- |
| `total` / `passed` / `pass_rate` | 总题数 / 全通过数 / 通过率 |
| `answerable_total` / `answerable_passed` | 应作答任务数 / 通过数 |
| `unanswerable_total` / `unanswerable_passed` | 域外拒答任务数 / 通过数 |
| `probe_total` / `probe_passed` | 幻觉探针数 / 通过数 |
| `status_ok_count` / `retrieval_ok_count` / `citation_integrity_count` | 各维度通过题数 |
| `avg_retrieval_recall` | 预期笔记命中比例的平均值 |
| `invalid_citation_count` / `marker_failure_count` | 无效引用条数 / 标注失败题数 |
| `avg_fact_coverage` / `fact_tasks_passed` | 作答任务的平均事实覆盖率 / 事实面通过题数 |
| `forbidden_violations` | 禁止词命中总数 |
| `engine_counts` / `model_counts` | 实际引擎 / 模型分布（回退记为 `extractive` / `(extractive)`） |
| `avg_latency_ms` / `p95_latency_ms` | 单题 HTTP 延迟 |
| `failure_ids` | 失败题 ID 列表 |

## 已知限制

- **小样本、合成语料**：10 篇笔记 / 16 题，仅用于回归与冒烟，不能当成真实业务准确率或模型榜；问题与笔记同源，存在一定措辞重叠，结果偏乐观。
- **关键词代理**：`expected_terms` 只检查关键词组是否出现，不能证明语义正确；同义改写、否定句、跨句推理可能误判；`forbidden_terms` 也只是抽样探针。
- **真实模型未验收**：本机缺少 `IDCA_LLM_API_KEY`；LLM 链路用本地桩验证，真实模型的质量、拒答稳定性、延迟与成本需要在有密钥的环境运行本脚本后记录。
- **只覆盖旧云端 `/api/v1/knowledge/.../ask`**：不覆盖 CR-397 的本地优先工作区（`/api/v1/knowledge/workspace/.../ask` 为本机摘录式、不调用模型；其笔记来自安装目录文件）；也不覆盖 `/search`、助手工具（CR-387）、写入 / 历史 / 双链。旧云端 `/ask` 使用全局 `IDCA_LLM_*`，无知识库级模型开关。
- **每次运行创建 / 删除一个临时知识库**：会在该账号留下审计事件（`knowledge_base_created/note_imported/base_deleted` 与 `knowledge_question_answered`，只含元数据）；`--keep-kb` 会保留知识库供排查，需手工删除。
- **未接入 CI**：需要先启动后端与可用账号；纯函数与 HTTP 冒烟测试可进 CI（`tests/test_knowledge_rag_eval.py`），完整 runner 仍是手动 / 发版前执行。
