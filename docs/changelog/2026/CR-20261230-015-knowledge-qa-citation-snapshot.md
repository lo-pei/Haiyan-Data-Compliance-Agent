# CR-20261230-015 · P0-3：本地知识库问答历史、引用快照与当前笔记对比

## 元信息

| CR 编号 | CR-20261230-015 |
| --- | --- |
| 项目版本 | v0.392.0 → v0.393.0 |
| 变更类型 | feat（本地知识库问答自动持久化、引用快照与当前笔记对比、历史查看/删除；迁移 0098） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成 / 真实迁移与浏览器验证；协作者 kb-qa-backend、kb-qa-ui） |
| 关联 CR | CR-20261230-011（法规问答引用快照）、CR-20261230-014（备份恢复演练）、产品建议书 P0-3、计划 Phase 2 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

补齐 P0-3 中的**知识库问答引用快照**。此前本地知识库问答（本机检索 + 原文摘录）每次回答后即丢弃，用户无法回看问答时依据，也无法判断引用的笔记之后是否被修改。本 CR 为**本地知识库问答**建立最小完整闭环：

- 每次成功问答（含依据不足/无引用）自动保存问题、回答、引擎信息与**问答时引用快照**；
- 用户可按当前知识库查看最近问答，点击历史查看保存的回答与引用，并与当前笔记逐项对比；
- 用户可删除自己的问答记录，不删除原始笔记；
- 明确区分 **问答时快照** 与 **当前笔记**：快照中的标题、目录、标题层级、原句与正文指纹始终保持问答时的值；当前笔记只用于对比，不冒充旧依据。

**范围边界**：仅覆盖本地优先知识库工作区（`/api/v1/knowledge/workspace`，本机检索/原文摘录，不调用模型）；不包含云端知识库旧接口、助手会话或 LLM 生成问答的历史快照，也不包含问答记录导出、自动留存清理或提示词级审计。

## 1. 实现

### 数据模型与迁移 0098

- 新增 `KnowledgeQaRecord`（`src/idca/platform/models.py`），表 `knowledge_qa_records`：
  `id, tenant_id, user_id, base_id, base_name, question, answer, status, engine, model, prompt_version, degraded_reason, top_k, retrieved_count, citations(JSON), created_at`。
  索引覆盖 (`tenant_id`,`user_id`,`created_at`) 与 (`tenant_id`,`user_id`,`base_id`,`created_at`)；不建 local base 外键（总知识库不是 DB 记录；base 删除后历史仍可读取并报告 `base_missing`）。
- 迁移 `alembic/versions/0098_knowledge_qa_records.py`：`down_revision=0097_law_impact_notices`，downgrade 删表；SQLite/PostgreSQL 兼容。迁移 head 推进到 **0098_knowledge_qa_records**。
- 同步更新迁移 head/链断言：`tests/test_knowledge_qa_history.py`（新增）、`test_law_impact_notices.py`、`test_report_snapshots.py`、`test_review_citations.py`、`test_revision_checks.py`、`test_backup_restore_drill.py`；保留 0093–0097 链路与往返测试，并加入 0097→0098。`tests/test_backup_restore_drill.py` 中旧 head 断言更新到 0098；`scripts/backup_restore_drill.py` 的预期 head/特征表同步推进到 0098（lead 处理，见下）。

### 问答保存与快照

- `POST /api/v1/knowledge/workspace/bases/{base_id}/ask` 仍先执行原 `local_store.ask_base`，返回前由 `local_store.save_qa_record` 自动保存并回填 `record_id`（`KnowledgeAskRead` 新增 `record_id`）。answered / insufficient / 无引用均保存；base 不存在时原 404 不保存。
- 保存字段包括问题、回答、status、engine、model、prompt_version、degraded_reason、top_k、retrieved_count、base_id、base_name；引用快照逐条保存 `index,note_id,note_title,folder,heading,quote,score,chunk_index`，并根据同一 base 当前扫描到的笔记补充 `note_sha256`（正文 UTF-8 的 SHA-256）与 `note_char_count`。
- 现有审计 `knowledge_question_answered` 增加 `record_id`；不新增含问题/回答原文的审计。读取历史/详情不写审计。

### 历史、对比与删除接口

新接口全部在 `/api/v1/knowledge/workspace` 下，`CurrentUser` 且严格按 `tenant_id + user_id` 只允许访问本人记录；他人/跨租户/不存在一律 404。

- `GET /qa-records?base_id=&limit=20&offset=0`：返回本人记录摘要 `{items,total}`，`limit` 1..50、`offset≥0`，按 `created_at desc, id desc`；不校验 base 是否仍存在。摘要含 `id,base_id,base_name,question,status,engine,model,prompt_version,degraded_reason,retrieved_count,top_k,citation_count,created_at`。
- `GET /qa-records/{record_id}`：返回保存的回答与引用快照，并**实时**对比当前笔记（只读，不修改记录/笔记、不写审计）：
  - 当前 base 记录/目录不可用 → 每条引用 `status=base_missing`、`current.available=false`、`quote_present=null`，changes=[]；
  - base 存在但按 `note_id` 找不到笔记（本地笔记 id 由 base + 相对路径派生；正文修改保持 id，重命名/移动会改变 id）→ `note_missing`；
  - 找到当前笔记 → `current` 填当前标题、目录、正文指纹、字数与 `quote_present = quote.strip() in current.content`；比较快照与当前值的 `content/title/folder/heading/quote`（固定顺序），生成 `changes` 与 `status=same|changed`；`current.heading` 优先取当前正文重新分块后仍包含原句的分块标题，避免前面章节增删造成块序号漂移误报；`status=same` 须 changes 为空且原句仍可核对；
  - 摘要之外返回 `citation_count, changed_count, missing_count, comparison_status(same|changed|no_citations), comparison_message`；无引用时明确为 `no_citations`。
  - **快照字段始终保持问答时值**；当前笔记只放在 `current` 中，不能覆盖保存的标题/目录/标题层级/原句/指纹。
- `DELETE /qa-records/{record_id}`：仅本人硬删除；返回 `{deleted: true, record_id}`；审计 `knowledge_qa_record_deleted` 仅含 `record_id/base_id/citation_count`，不含问题或回答原文；删除后列表 total 减少、再取 404。

### 前端

- `apps/web/src/lib/knowledge.ts`：`KnowledgeAskResult.record_id?` 与问答记录/快照对比类型（`KnowledgeQaRecordSummary`, `KnowledgeQaRecordDetail`, `KnowledgeQaCitation`, `KnowledgeQaCitationCurrent`, comparison/citation status 等）。
- `apps/web/src/lib/knowledgeWorkspaceApi.ts`：新增 `listWorkspaceQaRecords`、`getWorkspaceQaRecord`、`deleteWorkspaceQaRecord`，复用既有 `apiRequest`。
- `apps/web/src/components/KnowledgeHub.tsx`（AskPanel）：保留原有本机检索、`ask-result`/`ask-citation`、引用跳转与错误/空态；新增“最近问答 / 问答引用快照”区域（`KnowledgeQaHistoryPanel.tsx`、`KnowledgeQaSnapshotPanel.tsx`）：
  - 按当前 base 加载最近 20 条；成功问答后乐观插入并自动选中，再用服务端列表校准；切换 base/离开问答 tab 时清空旧历史与选择；
  - 最近问答卡片显示问题摘要、客户端格式时间、状态、引用条数与当前选中标记；点击历史加载保存的问题、回答、引擎/提示版本/降级信息与引用快照对比；刷新页面后仍可选择历史查看；
  - 快照区域展示“与当前笔记一致 / 笔记有变化或缺失 / 本次问答未产生引用”、变化/缺失计数与说明、重新核对按钮；逐条展示快照标题/目录/标题层级/原句/指纹与字数，以及当前对比状态、changes 中文标签、当前是否仍能逐字找到原句（`quote_present`）、当前标题/目录/指纹或缺失原因；`note_missing`/`base_missing`/未知状态均不得显示为通过；
  - 行内两步删除（删除→确认删除/取消），成功后更新列表并清空对应快照；说明“删除记录不会删除原始笔记”；记录与引用快照保存在当前账号；
  - 加载/错误/重试/防陈旧响应均在历史/快照区域内部处理，不阻塞问答正文；时间在客户端挂载后格式化，避免 SSR 水合差异。

### 其它修正

- `scripts/backup_restore_drill.py`：预期 head 更新为 `0098_knowledge_qa_records`、升级特征表改为 `knowledge_qa_records`，关键表/说明同步；迁移 0098 后重新校验（见下）。
- `tests/test_knowledge_api.py`：一处既有摘要键集合断言补充 `publish_date`、`effective_date`，与 `KnowledgeNoteSummary` 现有字段对齐（由协作者发现，lead 修复）。

## 2. 验证

### 自动化

- 新增 `tests/test_knowledge_qa_history.py` **13 项**：ask 自动保存/record_id/answered+insufficient+无引用；快照字段与指纹；列表/分页/排序/base 过滤/仅本人/租户隔离；详情 same/changed（正文修改、标题修改、heading 漂移）/note_missing/base_missing/no_citations；快照不被当前笔记覆盖；不改业务表/不写审计；删除本人/他人 404/审计无原文/再取 404；迁移 head 0098 与 0097→0098 升级/降级；PG 离线 DDL。
- 协作者结果：新测试 13 passed；新测试 + `test_knowledge_workspace.py` 27 passed；5 个迁移链测试文件 **70 passed**。既有 knowledge 回归中 1 项因摘要键缺 `publish_date/effective_date` 失败，lead 修复测试后重跑通过。
- Lead 回归：`tests/test_knowledge_qa_history.py`、`test_knowledge_workspace.py`、`test_knowledge_api.py`、`test_assistant_knowledge_tools.py`、`test_knowledge_rag_eval.py`、`test_backup_restore_drill.py`、`test_health.py` 共 **76 passed**；迁移链 5 文件（law impact notices、report snapshots、review citations、revision checks、backup drill）lead 复跑 **70 passed**；`npx tsc --noEmit`、`py_compile`、`ruff check` 通过；`check_changelog.py --mode all` 通过。
- `scripts/backup_restore_drill.py` 的 head 断言测试已更新到 0098；`tests/test_backup_restore_drill.py` 随上述 76 项通过。

### 真实迁移与样本

- 备份：**迁移前** `var/backups/idca-before-knowledge-qa-migration-20261230T192151.db`（head 0097）；真实库执行 `alembic upgrade head` 到 **0098_knowledge_qa_records**（新表 0 条），再备份 **迁移后/测试前** `var/backups/idca-before-knowledge-qa-uitest-20261230T192151.db`。测试后恢复后者，迁移保留、测试数据清除。
- 真实临时本地知识库：通过真实 API 在当前账号下创建 `问答快照演练-1865c3`（base `1dfdc166-7b0b-49ff-9c50-7d22dee58e96`，sync_enabled=false），创建两篇真实 Markdown 笔记《跨境数据评估要点》《个人信息保护影响评估》。测试后该目录已移出并删除，数据库恢复后 `knowledge_local_bases` 回到 12。
- 真实浏览器（Headless Chrome，登录态，1464×940）：
  1. 打开 `/knowledge` → 选择临时知识库 → “问答” tab → 输入“数据出境安全评估应当重点核查哪些内容？” → 本机摘录回答，命中 3 段；记录自动保存，页面“最近问答”出现该条，“问答引用快照”显示 **与当前笔记一致**，3 条快照标题/目录/标题层级/原句/指纹均显示（note 1 两条、note 2 一条）；无控制台错误。
  2. 通过真实 API 修改《跨境数据评估要点》正文（追加“补充说明”段落，note_id 保持不变）→ 点击“重新核对”：总体 **笔记有变化或缺失**，2 条引用变化/0 条缺失，`changes=["content"]`、`quote_present=true`；快照指纹 `8b3e935b`/110 字保持不变，当前指纹 `689d8bde`/143 字，快照原句仍完整显示；未变化的 note 2 引用仍为“与当前笔记一致”。
  3. 再提问“火星殖民舱的氧气循环方案是什么？”→ 回答为“未找到足够依据”，仍生成记录并返回 record_id；快照区域显示 **本次问答未产生引用**，历史记录共 2 条。
  4. 对无引用记录在页面执行“删除 → 确认删除”：历史降到 1 条，快照清空；API 记录只剩 3 引用那条，原始笔记仍为 2 篇（删除记录不删笔记）。接口/浏览器审计记录包含 `knowledge_qa_record_deleted`。
  5. 刷新 `/knowledge#all` 后仍选同一知识库；“最近问答”只显示本轮记录；点击历史条目重新加载保存的问答与引用快照（笔记修改后的 changed 状态保留），证明刷新/历史恢复不依赖内存。
  6. 通过真实 API 删除 note 1 → 重新核对：2 条引用变为 **当前找不到该笔记**，`missing_count=2`，note 2 仍为一致；保存的快照标题/目录/标题层级/原句和指纹仍是问答时的值，未被当前状态覆盖。
  7. 将临时知识库目录移到隔离位置（模拟目录不可用，DB 记录仍在）→ 重新核对：全部 3 条引用状态为 **当前知识库不可用**（`base_missing`），总体缺失 3 条；快照内容仍可读。测试后该移动目录已删除。
- DB/接口证据（测试中）：`knowledge_qa_records` 中 record `6705aaa0-06de-47a2-9887-278b34eb8e8d` 为 answered、engine=local-extractive、retrieved_count=3、citations 长度 3；审计有 `knowledge_question_answered`×2、`knowledge_qa_record_deleted`×1、knowledge_note_created/updated/deleted/base_created 各相应计数。
- 测试后：关闭 Chrome、删除 `var/_ui-token.txt`、恢复迁移后备份、删除临时 base 目录；页面/数据库未保留测试问答记录或临时知识库。最终真实库：docs 12 / reviews 12 / findings 190 / tasks 2 / updates 0 / notices 0 / knowledge_qa_records 0 / knowledge_local_bases 12 / knowledge_notes 675；head 0098。

### 备份演练脚本同步

- CR-20261230-014 的 `scripts/backup_restore_drill.py` 内置升级特征检查已随 0098 更新为 `0098_knowledge_qa_records` / `knowledge_qa_records`（旧 0096→0097 演练记录 `docs/备份恢复演练记录-20261230.md` 仍为历史运行记录，不修改）；`tests/test_backup_restore_drill.py` 的 head 断言更新并通过。
- 按新 head 用同一 0096 夹具 + 真实 knowledge/storage 复跑恢复演练（报告写入临时目录，未覆盖历史记录）：**PASS**；升级 0096→**0098**、恢复后再升级到 0098；新增表 `knowledge_qa_records`、`law_impact_notices`；报告快照 3/3、法规原件 449/449、文档关联 12/12、知识库摘要与 5 条旧引用 5/5 不变；2 项既有缺口警告；备份 9.06 s/升级 7.52 s/恢复 8.00 s/核对 0.66 s/总计 **26.35 s**。

## 3. 回滚

- 代码/前端：还原 `src/idca/domains/knowledge/` 的问答保存/对比函数、`knowledge_workspace.py` 新增接口、`KnowledgeHub.tsx` 与知识库 API/类型。
- 数据库：迁移 0098 可 `alembic downgrade 0097_law_impact_notices` 删除 `knowledge_qa_records` 表；测试后真实库保留 0098 且表为空，不影响已有 12 本地知识库、675 云端知识笔记等。
- 文档/版本：还原本 CR 对应的计划、STATE、索引、README 与版本文件；本次未单独 git commit/push。
- 测试数据：临时知识库目录、QA 记录、问答审计与相关笔记修改均已清理/恢复；不涉及生产业务数据。

## 4. 边界与下一步

- **未覆盖范围**：云端知识库旧接口、助手会话、LLM 生成式问答的引用快照；`KnowledgeHub` 之外的统一历史页；导出问答历史为 Markdown/JSON；自动留存清理/归档；问答记录修改（仅支持删除）；真实 PostgreSQL、多浏览器与屏幕阅读器验证。
- **快照内容边界**：保存引用标题/目录/标题层级/原句、正文指纹与字数、问答回答等，不保存每篇笔记完整正文；对比以问答时 `note_id` 加当前扫描为准。笔记重命名/移动会改变本地 note_id，因此显示“当前找不到该笔记”，不会自动跟随或猜测；标题/目录/标题层级变化或原句不再逐字出现时如实显示 changed/changes（`quote` 等）。不能据此判断当时引用的语义是否仍然正确，需人工核对当前笔记。
- **UI/历史边界**：最近问答列表按当前选中知识库加载；base 被删除后记录仍在数据库且 API 可按 base_id/全部查询，但当前页面的历史区域只展示已选 base 的最新 20 条，没有“已删除知识库”的历史入口；测试中的 `base_missing` 通过目录不可用但 base 记录仍在的方式验证。记录超过 20 条只提示总数，未做分页控件。
- **数据/隐私**：问答记录与引用快照保存在账号 SQLite 数据库，按 tenant+user 隔离；删除为硬删除，不保留回收站；无自动过期/留存策略。删除记录不修改/删除原始笔记，修改/删除笔记也不自动改写历史快照。
- **测试数据**：真实浏览器样本仅覆盖本地工作区路径、临时 base 与两篇测试笔记；未对真实用户的已有知识库问答（此前未持久化，故无历史数据可迁移）做回放。
- **下一步**：用更新后的备份恢复演练脚本对新 head 0098 做一次复跑留档；继续 P0-2b 生成式/附件跨刷新持久化、P1-A 逐项人工处置与状态联动、P1-B 关键词“可能相关”/站外通知、Phase 4 检索范围/按日查看与 Phase 5 其余项；按需补充问答历史导出、留存与云端/助手问答快照。
