# CR-20270101-003 · 本地知识库问答记录：导出 Markdown / JSON 与留存清理脚本

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20270101-003 |
| 项目版本 | v0.408.0 → v0.409.0 |
| 变更类型 | feat（新增能力：单条问答记录导出 Markdown/JSON、过期记录留存清理脚本；向后兼容） |
| 日期 | 2027-01-01 |
| 责任人 | A（本地知识库维护） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261230-015（本地知识库问答记录落库、引用快照、历史列表/详情对比/删除）、CR-20270101-002（同批次前置）、交接计划《IDCA-剩余工作详细计划书-20261230.md》§4.5.3「本地知识库问答的后续小项」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

本地优先知识库的问答记录（CR-20261230-015）已经保存了提问、回答与引用快照（标题、目录、标题层级、原句、正文指纹与字数），并提供最近 20 条列表、实时对比详情与单条删除。交接计划 §4.5.3 指出仍缺两个实际使用与管理上的能力：

1. **历史导出**：用户无法把某条保存的回答连同引用快照带走或留档（如交给合规复核、附到线下材料）；前端也没有下载入口。
2. **留存清理**：`knowledge_qa_records` 只增不减，长期运行会持续膨胀，且记录中含有提问/回答文本与引用原文，需要可按保留期清理的运维手段。

本批落地「单条导出 Markdown / JSON + 留存清理脚本」。**范围边界（本批不做）**：

- 不做 UI「全部历史 / 已删除库历史」入口、分页控件、批量「删除全部」（仍留在交接计划 §4.5.3 待续）。
- 不做自动调度（不新增进程内 worker 或定时器）：仅提供脚本与默认 180 天保留期，由运维通过 cron / 计划任务调用。
- 不做「删除前归档 + 加密 + 投递」：与法规问答的归档式清理不同，本批按 `created_at` 直接硬删除并逐租户写审计（如需归档另立 CR）。
- 不导出当前笔记的实时对比结果（导出以「保存时的快照」为准，与详情页的实时对比职责分离）。
- 不覆盖旧云端知识库、助手会话与 LLM 生成式问答的引用快照。

## 2. 变更内容

### 2.1 领域层：`src/idca/domains/knowledge/local_store.py`

- 新增常量 `_QA_STATUS_LABELS = {"answered": "已回答", "insufficient": "依据不足"}`。
- 新增 `_qa_snapshot_item(raw)`：把存储的引用快照归一成固定 10 字段（`index` / `note_id` / `note_title` / `folder` / `heading` / `quote` / `score` / `chunk_index` / `note_sha256` / `note_char_count`），只读保存值，**不读取当前笔记**。
- 新增 `_qa_export_payload(row)`：导出载荷固定 14 字段（`id` / `base_id` / `base_name` / `question` / `answer` / `status` / `engine` / `model` / `prompt_version` / `degraded_reason` / `top_k` / `retrieved_count` / `created_at`（UTC ISO-8601）/ `citations`）。
- 新增 `_qa_export_markdown(payload)`：输出「# 知识库问答记录」及元信息（记录编号、知识库、提问时间、状态、检索方式/模型/Prompt 版本、条数上限/召回/引用条数、降级原因）、「## 问题」「## 回答」「## 引用快照（问答时保存，不随当前笔记变化）」；逐条引用给出目录、标题层级、原句、相关度/分块序号/笔记字数与 SHA-256 指纹；无引用时写明「本次问答没有保存引用快照。」；末尾声明「以上内容来自保存时的问答记录与引用快照；不包含当前笔记的实时对比结果。」
- 新增 `export_qa_record(session, *, user, record_id, fmt="md") -> (content, media_type, detail)`：
  - 通过 `_require_qa_record` 按 `tenant_id + user_id` 限定本人记录，不存在 / 非本人 / 跨租户抛 `NotFoundError`（路由统一 404）；
  - `fmt == "json"` 输出 `json.dumps(payload, ensure_ascii=False, indent=2) + "\n"`（`application/json; charset=utf-8`），否则 Markdown（`text/markdown; charset=utf-8`）；
  - 返回的审计 `detail` 仅含 `record_id / base_id / status / format / citation_count`，**不含问题、回答与引用原文**。

### 2.2 接口：`src/idca/api/routers/knowledge_workspace.py`

- 新增 `GET /api/v1/knowledge/workspace/qa-records/{record_id}/export`：
  - 仅要求登录（`CurrentUser`），跨账号 / 跨租户 / 不存在 404，未认证 401；
  - 查询参数 `format: Literal["md", "json"] = "md"`，非法值 422；
  - 响应为附件：`Content-Disposition: attachment; filename*=UTF-8''...`，文件名 `知识库问答-<记录 id 前 8 位>.<md|json>`（URL 编码）；
  - 导出成功写审计 `knowledge_qa_record_exported`（只记元数据，不含正文）；导出不修改任何数据、不写本地文件。

### 2.3 留存清理：`src/idca/domains/knowledge/qa_retention.py`、`scripts/purge_knowledge_qa_records.py`

- 新增 `qa_retention.py`：
  - `PURGE_DEFAULT_DAYS = 180`、`PURGE_ACTOR = "ops-script"`、`KnowledgeQaPurgeReport(deleted, tenants)`；
  - `purge_qa_records(session, *, days=PURGE_DEFAULT_DAYS, dry_run=False, now=None)`：`days <= 0` 抛 `ValueError("保留天数必须大于 0")`；按 `created_at < now - days` 先按租户统计命中条数；`dry_run` 直接返回（不删除、不写审计）；实际删除用 `delete(...).execution_options(synchronize_session=False)` + `commit()`，随后按租户写审计 `knowledge_qa_records_purged`（`actor_email="ops-script"`，`detail={"retention_days": days, "deleted": count}`，不含问答原文）。
- 新增 `scripts/purge_knowledge_qa_records.py`：
  - argparse `--days`（默认 180）、`--dry-run`（只统计不删除）；
  - 先 `require_schema()` 校验库结构，再调用 `purge_qa_records`；打印预演命中或实际删除条数（含分租户条数）；
  - `SchemaNotReadyError` / `ValueError` 打印 `[错误] ...` 到 stderr 并以退出码 2 结束；脚本不自动调度，需外部计划任务触发。

### 2.4 前端：`apps/web/src/lib/api.ts`、`knowledgeWorkspaceApi.ts`、`components/KnowledgeQaSnapshotPanel.tsx`

- `api.ts`：把既有 `downloadFile(path, filename, errorMessage)` 加 `export` 供其它模块复用（行为不变：`credentials: "include"`、401 时 `refreshSession()` 重试一次、blob + `<a download>` 触发下载）。
- `knowledgeWorkspaceApi.ts`：新增 `downloadWorkspaceQaRecordExport(recordId, format = "md")`，调用 `GET /qa-records/{id}/export?format=md|json`，下载文件名 `知识库问答-<前 8 位>.<md|json>`，错误文案「导出问答记录失败」。
- `KnowledgeQaSnapshotPanel.tsx`：
  - 新增 `exporting`（`"" | "md" | "json"`）与 `exportError` 状态，`exportRecord(format)` 防重入并捕获错误为可读文案；切换记录 / 知识库时重置；
  - 详情加载成功后（与「删除」同一操作区）新增「导出 Markdown」「导出 JSON」按钮（`data-testid="qa-snapshot-export-md/json"`，导出/删除/核对中禁用，`aria-busy` 标示导出中，文案「导出中…」）；
  - 导出失败在标题栏下方显示 `role="alert"`「导出失败：…」，不阻塞面板其它操作。

### 2.5 测试：`tests/test_knowledge_qa_history.py`

- 新增 `test_export_record_markdown_json_and_audit`：
  - Markdown：200、`text/markdown`、`attachment; ... filename*=UTF-8''...md`、含标题/元信息/问题/回答/引用标题与原句/目录/指纹/末尾「不包含当前笔记的实时对比结果」，不含实时对比文案；
  - JSON：200、`application/json`、`attachment ... .json`、14 个顶层字段与引用 10 字段集合、值与原记录一致（含 `created_at` UTC 带时区、`note_sha256`、`score` 浮点）；
  - 两次导出各写一条 `knowledge_qa_record_exported` 审计，`detail` 只含 5 个元数据字段（另允许 `trace_id`），序列化后不含问题 / 回答 / 引文原文；
  - 他人 / 跨租户 / 不存在 404、未认证 401、`format=pdf` 422，且都不新增导出审计；
  - 无引用记录导出：Markdown 说明「本次问答没有保存引用快照。」，JSON `status=insufficient` 且 `citations=[]`；
  - 删除分知识库后仍可导出原记录快照。
- 新增 `test_purge_qa_records_dry_run_retention_and_audit`：
  - 跨 `TENANT_A`（2 条过期 + 1 条近期）与 `TENANT_B`（1 条过期 + 1 条近期）插入记录（新增 `_seed_qa_record` 辅助函数，可显式指定租户 / 用户 / `created_at`）；
  - `dry_run=True` 返回 `deleted=3`、`tenants={A:2, B:1}`，记录仍在、不写审计；
  - 实际清理返回相同计数，过期记录删除、近期记录保留；按租户各写 1 条 `knowledge_qa_records_purged`（`actor_email="ops-script"`，`detail={"retention_days":180,"deleted":2|1}`，不含问答原文）；
  - 再次清理 0 命中且不重复写审计；`days=0/-1` 抛 `ValueError` 且不删数据。
- 更新模块 docstring，并同步 `test_knowledge_qa_history.py` 中迁移 head 描述为 0102。

### 2.6 文档与版本

- 四处版本号 `0.408.0` → `0.409.0`：`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`、`README.md` 徽章；`docs/data-manifest.json` 与 `docs/data-snapshot.md` 重新生成（head 仍 `0102_revision_check_amendments`）。
- 新建本 CR；`docs/changelog/README.md` §6 末尾追加索引行；重写 `docs/changelog/STATE.md`（版本、§2 新增行、§3 接口清单补导出行、§4/§7/§8 补遗留与下一步；顺带把 §1 迁移行从 `0101` 同步为 `0102`，并把第 571 行残留模板占位符 `{{FULL_SUITE_SHORT}}` 改为「当批未记录」）。
- `docs/产品与功能完善计划-20261229.md`：当前阶段版本、版本链、Phase 2 状态与执行记录补本批；顺带把第 285 行残留模板占位符 `{{FULL_SUITE_ITEM}}` 改为「当批未记录」，并把 Phase 2 剩余项补上「全部历史入口 / 分页控件 / 删除全部」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/knowledge/local_store.py`、新增 `domains/knowledge/qa_retention.py`、`api/routers/knowledge_workspace.py`、新增 `scripts/purge_knowledge_qa_records.py`、前端 `api.ts` / `knowledgeWorkspaceApi.ts` / `KnowledgeQaSnapshotPanel.tsx` |
| 接口 API | 是（只增） | 新增 `GET /api/v1/knowledge/workspace/qa-records/{record_id}/export?format=md 或 json`（附件响应）；既有接口与响应结构不变 |
| 数据模型/迁移 | 否 | 不新增表/列/索引，无迁移；head 保持 `0102_revision_check_amendments` |
| 配置/环境变量 | 否 | 无新增配置；清理保留天数由脚本 `--days` 指定（默认 180） |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是（沿用登录身份） | 导出仅本人可见（`tenant_id + user_id` 双重限定，跨账号/跨租户 404）；附件下载沿用 httpOnly Cookie / Bearer 鉴权与 401 刷新；审计不记问答原文 |
| 审计 | 是（新增 2 个事件） | 导出 `knowledge_qa_record_exported`（record_id / base_id / status / format / citation_count）；清理 `knowledge_qa_records_purged`（按租户一条，retention_days / deleted，actor_email=ops-script） |

## 4. 兼容性与迁移

- **数据库**：无迁移，已有库无需升级；`knowledge_qa_records` 表结构与既有数据不变。
- **API**：纯新增端点，不改既有问答记录列表/详情/删除与问答接口；导出只读，不修改任何数据。
- **前端**：快照面板新增导出按钮与错误条；未加载到详情前不渲染，不改变既有重新核对/删除流程。
- **清理脚本**：默认 `--dry-run` 之外不会自动执行；实际执行按 `created_at` 硬删除过期记录且**不可恢复**，首次在生产使用前建议先备份数据库并用 `--dry-run` 核对命中条数。
- **回滚**：无需数据库回滚（无迁移）；代码回滚后已导出的文件不受影响，已写入的 `knowledge_qa_record_exported` / `knowledge_qa_records_purged` 审计行可保留（只读流水，不影响功能）；被清理脚本删除的问答记录不可通过代码回滚恢复（需数据库备份）。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新增导出/清理用例 | `pytest tests/test_knowledge_qa_history.py -k "export or purge" -q` | **2 passed**（25.63s） |
| 问答记录整文件回归 | `pytest tests/test_knowledge_qa_history.py -q` | **15 passed**（155.05s，含既有 13 条 + 新增 2 条） |
| 静态检查 | `ruff check`（`local_store.py` / `qa_retention.py` / `knowledge_workspace.py` / `purge_knowledge_qa_records.py` / `test_knowledge_qa_history.py`） | All checks passed |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | exit 0 |
| 清理脚本预演 | `python scripts/purge_knowledge_qa_records.py --dry-run`（本机开发库） | 保留 180 天，命中 0 条（dry-run 不删除） |
| 清理脚本参数校验 | `python scripts/purge_knowledge_qa_records.py --days 0 --dry-run` | `[错误] 保留天数必须大于 0`，退出码 2 |
| 全量回归 | `pytest tests -q` | **1292 passed / 6 skipped**，exit 0（2001.41s；较上批 1290 增加 2 条新增用例） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 通过；**28/28 项通过**（版本 0.409.0、head `0102_revision_check_amendments`） |

未覆盖：真实浏览器点击验收（导出按钮、下载文件名与失败提示）未做，仅做类型检查与后端集成测试；PostgreSQL 实库未跑（本批无迁移与 PG 专属语法）；脚本未接入自动调度。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/knowledge/local_store.py src/idca/api/routers/knowledge_workspace.py apps/web/src/lib/api.ts apps/web/src/lib/knowledgeWorkspaceApi.ts apps/web/src/components/KnowledgeQaSnapshotPanel.tsx tests/test_knowledge_qa_history.py`，并删除新增文件 `src/idca/domains/knowledge/qa_retention.py`、`scripts/purge_knowledge_qa_records.py`。
2. 数据库：无迁移，无需 `alembic downgrade`（head 仍 `0102_revision_check_amendments`）；若已运行过清理脚本，被删除的过期记录需从清理前的数据库备份恢复（`var/backups/` 或运维备份），审计流水可保留。
3. 版本与记录：四处版本号回退到 `0.408.0`（`pyproject.toml` / `src/idca/__init__.py` / `uv.lock` / `README.md` 徽章），删除本 CR 文件，回退变更索引行、`STATE.md` 与 `docs/产品与功能完善计划-20261229.md` 对应段落，重跑 `scripts/build_data_manifest.py --generate`。

## 7. 遗留与下一步

- **交接计划 §4.5.3 其余小项未做**：`GET /knowledge/workspace/qa-records` 的「全部历史 / 已删除库历史」页面入口（当前 UI 仅当前 base）、分页控件（当前 20 条）、批量「删除全部」。
- **自动留存清理策略未接入调度**：本批只提供脚本（默认 180 天、`--dry-run`）；需由运维在部署环境配置 cron / 计划任务定期执行，或在后续 CR 中增加进程内 worker + 配置项（如 `IDCA_KNOWLEDGE_QA_RETENTION_DAYS`）。
- **清理不归档**：过期记录直接硬删除；如合规要求留存期后归档/加密投递，可复用 `reviews/archive.py` 归档链路另立 CR（参照 `scripts/purge_law_qa_records.py`）。
- **导出为单条**：暂无列表批量导出、导出格式无 PDF/DOCX；导出有意不包含当前笔记实时对比，如需「对比结果快照导出」另行设计。
- 真实浏览器点击验收未做（本批仅后端集成测试 + `npx tsc --noEmit`）；真实 PostgreSQL 未跑（无迁移变更）。
- 旧云端知识库、助手会话与 LLM 生成式问答的引用快照仍未覆盖（交接计划 §4.5.3 边界）。
- 记录同步修正：`STATE.md` 迁移行此前仍写 `0101`（CR-20270101-002 遗漏同步）、`STATE.md` 第 571 行与计划书第 285 行残留 `{{FULL_SUITE_SHORT}}` / `{{FULL_SUITE_ITEM}}` 模板占位符，本批已在文档同步时一并更正（历史 CR 文件按规则不可修改，保持原样）。

## 8. 决策记录

1. **导出只输出保存时快照，不读取当前笔记、不做实时对比**：导出用于留档/交付证据，内容必须与问答保存时一致；实时对比仅在详情页按需计算。Markdown 末尾与引用区标题都显式写明「问答时保存 / 不包含实时对比」，避免读者误解。
2. **审计只记元数据**：沿用问答/删除审计口径，导出写 `record_id / base_id / status / format / citation_count`，清理按租户写 `retention_days / deleted`，均不写问题、回答或引用原文，降低审计表成为文本副本的风险。
3. **清理逻辑放领域服务并按租户写审计**：与 `domains/law/qa_retention.py` 一致，脚本只做参数解析、库结构校验与结果打印；后续若接入定时 worker 可直接复用同一服务；`days <= 0` 直接抛 `ValueError` 防止误清空（与 `law/retention.py` 一致）。
4. **本批不做归档/加密/投递**：保持最小可用与低风险，直接按 `created_at` 硬删除并留审计；归档链路涉及密钥、清单、投递与外部存储，复用既有 `reviews/archive.py` 另立 CR 更清晰。
5. **导出走统一 `downloadFile`**：把 `api.ts` 既有私有下载助手导出复用，天然获得 401 刷新与凭据 Cookie 处理；文件名前后端一致（`知识库问答-<前 8 位>.<md|json>`）。
6. **`format` 用 `Literal["md","json"]` 校验**：非法值直接 422，默认 `md` 便于直接拼接链接下载；不在服务层重复做格式校验。
7. **测试直接构造 `KnowledgeQaRecord` 行**：留存清理用例需要精确控制租户、用户与 `created_at`，直接落库（`_seed_qa_record`）比通过 API 提问后再改时间更稳定，同时保留导出链路走完整 API 的端到端验证。
