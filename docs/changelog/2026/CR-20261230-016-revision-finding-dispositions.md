# CR-20261230-016 · P1-A 第三阶段：修订稿复查逐项人工处置与报告同步

## 元信息

| CR 编号 | CR-20261230-016 |
| --- | --- |
| 项目版本 | v0.393.0 → v0.394.0 |
| 变更类型 | feat（修订稿复查逐项人工处置模型/迁移 0099、接口、整单确认锁定、报告三格式同步与面板） |
| 日期 | 2026-12-30 |
| 责任人 | A（真实迁移/浏览器/报告验证与交付；协作者 p1a-disposition-backend、p1a-disposition-ui） |
| 关联 CR | CR-20261230-008（修订稿复查第一阶段）、CR-20261230-009（整单人工确认与报告同步）、CR-20261230-015、计划 Phase 3 P1-A |
| Git commit | 见包含此文件的提交 |

## 目标与范围

P1-A 在已有“逐项线索 + 整单人工确认”基础上，增加**逐项人工处置**：

- 每个原审查旧问题可单独记录人工结论（确认已整改 / 仍需处理 / 材料不足，无法确认），可附可选备注；同一问题可更新或清除处置。
- 逐项处置与既有整单确认**并存但相互约束**：整单确认前可逐项处置；整单确认后逐项处置只读锁定；整单确认不要求所有问题都已逐项处置。
- 已整单确认且当前 ready 的复查进入报告；若存在逐项处置，报告追加汇总与逐项结论、备注、处置人/时间；无逐项处置的已确认复查报告输出保持与旧版一致。
- **仍不自动更改整改任务状态、验收字段、原 finding 决策、原审查或新审查状态**；逐项处置与整单确认都只记录复查结论。

**范围边界**：不含整改任务状态/验收联动、确认撤回/更正、逐项处置导出单独报表、10 对脱敏修订稿试点与双复核/错误匹配统计。新问题（新增问题）不逐项处置；整单确认仍是一次性的既有语义。

## 1. 实现

### 数据模型与迁移 0099

- 新增 `RevisionFindingDisposition`（`src/idca/platform/models.py`），表 `revision_finding_dispositions`：
  `id, tenant_id, revision_check_id（FK revision_checks CASCADE）, finding_id, decision, note, decided_by, decided_at, created_at, updated_at`。
  唯一约束 `uq_revision_finding_dispositions_check_finding (revision_check_id, finding_id)`；索引 `tenant_id/revision_check_id`。
- 迁移 `alembic/versions/0099_revision_finding_dispositions.py`：`down_revision=0098_knowledge_qa_records`；downgrade 删表；SQLite/PostgreSQL 兼容。head 推进到 **0099_revision_finding_dispositions**。
- 更新全部测试 head/链断言（grep 0098）：`test_revision_checks.py`、`test_revision_reports.py`、`test_revision_dispositions.py`（新）、`test_knowledge_qa_history.py`、`test_law_impact_notices.py`、`test_report_snapshots.py`、`test_review_citations.py`、`test_backup_restore_drill.py`；保留 0093–0098 链并加入 0099。`scripts/backup_restore_drill.py` 同步推进到 0099 / `revision_finding_dispositions`（见下）。

### 读模型与接口

- `src/idca/api/schemas.py`：
  - 新增 `RevisionDispositionUpdate`：`decision` 为 `resolved / still_open / insufficient`；`note` 可选，去首尾空白后 ≤1000 字。
  - 新增 `RevisionDispositionRead`：`finding_id, decision, decision_label, note, decided_by, decided_at`。
  - 新增 `RevisionDispositionSummary`：`total, resolved, still_open, insufficient, undisposed`。
  - `RevisionCheckRead` 新增 `dispositions` 与 `disposition_summary`；既有字段和 `confirmation` 不变。
- 新接口（`src/idca/api/routers/remediation.py`，权限 `RevisionCheckWriteUser` = review:write+workflow:write）：
  - `PUT /api/v1/remediation/revision-checks/{check_id}/dispositions/{finding_id}`：仅当新审查派生状态为 ready 且**整单尚未确认**时可写；`finding_id` 必须属于该 check 的原审查旧问题，否则 404；pending/failed 或已确认 → 409（已确认提示“该修订稿复查已人工确认，逐项处置不可修改”）。同一条目 upsert（可改结论/备注/人员/时间），审计 `revision_finding_disposition_saved` 仅记 check/finding/decision/has_note/note_chars/created 等元数据，**不含备注原文**；返回最新 `RevisionCheckRead`。
  - `DELETE` 同路径：同样校验 ready 且未确认；删除存在项时写 `revision_finding_disposition_removed`（仅 check/finding/previous_decision）；不存在时幂等成功且不写审计；返回最新 `RevisionCheckRead`。
  - 不修改整单 `confirmation`、检查状态/关联、原/新审查 finding、整改任务或验收字段。读取/列表不写审计。
- `RevisionCheckService.read` 实时装配 `dispositions`（按原问题顺序仅列已保存项）与 `disposition_summary`（total 为旧问题数、undisposed 为未处置数）；`confirm` 语义保持不变，确认前已有逐项处置仍可确认并原样返回，确认后 PUT/DELETE 均 409。

### 报告同步

- `src/idca/domains/reviews/revision_report.py`：仅已确认且当前 ready 的复查进入报告；若该复查存在逐项处置：
  - 在复查信息中追加“逐项处置摘要：已逐项处置 X/总项（确认已整改 a、仍需处理 b、材料不足 c；未逐项处置 d）”；
  - 在每个旧问题下追加“人工处置：标签；处置说明：备注或（未填写）；处置人；处置时间（UTC）”；未处置旧问题标注“人工处置：未逐项处置”；
  - 覆盖 Markdown/DOCX/PDF 三格式；没有逐项处置的已确认复查，三格式输出与既有版本一致；未确认或非 ready 的逐项处置不进入报告。
- 真实入库的报告冻结/版本机制不受影响；此 CR 未新建报告快照表，已冻结旧报告字节不变。

### 前端

- `apps/web/src/lib/types.ts`：新增 `RevisionDispositionDecision`（复用整单确认枚举）、`RevisionFindingDisposition`、`RevisionDispositionSummary`；`RevisionCheck` 增加 `dispositions` 与 `disposition_summary`。
- `apps/web/src/lib/api.ts`：新增 `saveRevisionDisposition(checkId, findingId, decision, note)`（PUT）与 `clearRevisionDisposition(checkId, findingId)`（DELETE），复用 `request<RevisionCheck>`。
- `apps/web/src/components/RevisionCheckPanel.tsx`：
  - 每个旧问题追加“逐项人工处置”区；新问题不显示处置控件。
  - 仅 `check.status === "ready"` 且 `check.confirmation === null` 时可编辑：三选一（原生 fieldset/radio，标签与后端一致）、可选备注（≤1000 字，去首尾空白）、保存/更新处置；已保存项显示结论/备注/处置人/时间并可清除；未选结论时保存按钮禁用；重复保存为 upsert。
  - 每条独立忙碌、成功、错误状态；逐项保存/清除请求串行排队，按 check.id 切换/卸载作废陈旧响应；返回的最新 `RevisionCheck` 只更新目标状态，不丢失其他行草稿或整单确认表单；删除行在途时不自动刷新丢失状态。 
  - 整单确认后（或非 ready 时）替换为只读处置结果，展示结论、备注或“未填写”、处置人、时间；未处置项显示只读说明。 
  - “原问题逐项比较”标题下展示 `revision-disposition-summary`：已逐项处置 X/total、确认已整改/仍需处理/材料不足/未处置数量。 
  - 保留既有整单确认、上传修订稿/复查创建、轮询、错误/空态与原有 data-testid；整单确认仍不要求逐项处置全部完成；确认说明补充“逐项处置与整单确认只记录结论，不自动更改任务状态或验收”；存在未保存逐项草稿时显示 `revision-disposition-unsaved-warning` 并提示确认不会自动保存，确认成功后仍提示草稿未写入。 
  - 新增建议 data-testid：`revision-disposition-form`、`-decision`、`-decision-resolved/still_open/insufficient`、`-note`、`-save`、`-clear`、`-saved`、`-readonly`、`-summary`、`-unsaved-warning`。 
  - 较新检查/确认在另一标签页发生导致本页逐项写入 409 时显示服务端原因并保留输入；不会自动重新拉取整单确认。 

## 2. 验证

### 自动化

- 新增 `tests/test_revision_dispositions.py` **12 项**：迁移 head 0099/0098→0099、SQLite 往返与 PostgreSQL 离线 DDL；403/401、check/finding 404、pending/failed 409、ready 成功；upsert（decision/note/by/at）；空白备注允许、1000 边界与 1001 拒绝；审计不含备注原文；不改 confirmation/任务/finding/新审查；confirm 前可有逐项处置且仍可确认；confirm 后 PUT/DELETE 409 且提示锁定；DELETE 幂等/审计；只读不写审计；dispositions 顺序与 summary；跨租户隔离；三格式报告摘要与逐项处置；未确认/失败不进入报告；无处置的既有报告输出与旧版逐字节/逐文本一致。
- 协作者结果：新测试 12 passed；`test_revision_dispositions.py + test_revision_checks.py(19) + test_revision_reports.py(6)` 合并 **37 passed**；6 个迁移 head 相关文件（knowledge_qa_history、law_impact_notices、report_snapshots、review_citations、revision_checks、backup_restore_drill）**83 passed**。
- Lead 回归：`test_revision_dispositions.py`、`test_revision_checks.py`、`test_revision_reports.py`、`test_report_snapshots.py`、`test_backup_restore_drill.py`、`test_health.py` 共 **62 passed**；`npx tsc --noEmit`、`py_compile`、`ruff check`、`check_changelog.py --mode all` 通过。 
- 既有整单确认/报告回归全部保留；`RevisionCheckRead` 仅新增字段，`confirm` 请求与响应确认字段未改变。 

### 真实迁移与样本

- 迁移前备份 `var/backups/idca-before-revision-dispositions-migration-20261230T195028.db`（head 0098）；真实库执行 `alembic upgrade head` 至 **0099_revision_finding_dispositions**（`revision_finding_dispositions` 空表），随后备份 `var/backups/idca-before-revision-dispositions-uitest-20261230T195028.db`。测试后恢复该迁移后备份，保留 0099、测试数据清除。
- 真实数据（通过 API）：
  - 原审查 `27476d9d-6eff-48f2-a4cc-52622297927e`（《eval-t10-10-20261224231438.txt》，15 条旧问题）；采纳 finding `0b1660d5-…`（CN-PIPL-17-001，未告知处理目的、方式与信息种类）并创建整改任务 `878e7a80-378d-4468-9ad3-442afc69886d`（owner 当前管理员，open）。
  - 上传真实修订稿 `逐项处置演练-修订稿.txt`（文档 `8d4f236d…`），创建新审查 `543a1fbf-2c3c-4b46-b028-635d74ea5ff2`（completed，14 finding）；通过真实接口创建修订稿复查 `dde83de2-2080-4c8a-9b69-23feced48473`，status=ready；比较摘要：原问题 15（仍需处理 12、未再次命中 3、规则不可用 0）、新增问题 2；旧问题顺序含任务对应问题。 
- 真实 Chrome（Headless，登录态，1464×940）打开 `/remediation?task=878e7a80-…`：
  1. 修订稿复查面板显示 15 个逐项人工处置表单；“逐项处置汇总”初始为已逐项处置 0/15（未处置 15），并有“未保存草稿不会随整单确认自动保存”的说明。 
  2. 对问题 1（任务对应，CN-PIPL-17-001，复查线索“未再次命中”）选择“确认已整改”并填写备注“已补充处理目的、方式与信息种类告知（逐项验证）”，保存 → 汇总 1/15（确认已整改 1，未处置 14）；对问题 2（CN-PIPL-39-001，仍需处理）选择“仍需处理”且不填备注，保存 → 2/15（确认已整改 1、仍需处理 1、未处置 13）。 
  3. 对问题 3（CN-PIPL-44-001）选择“材料不足，无法确认”并填写备注“材料不足：未提供可核验的撤回同意途径说明”，保存 → 3/15；再点击“清除处置” → 回到 2/15（确认已整改 1、仍需处理 1、材料不足 0，未处置 13）；API 返回该复查 dispositions 仅 2 条，处置人/UTC 时间正确。 
  4. 通过原有整单确认表单选择“仍需处理”并填写意见“逐项复核完成，仍需处理 1 项；整体确认不自动结案（验证）。”并保存 → 页面 15 个旧问题全部切换为“逐项人工处置（只读）”，可编辑表单数量变为 0；已保存的两条结论/备注/人员/时间原样展示，整单确认记录显示“仍需处理”。 
  5. 对同一复查中第二条处置再次 PUT 返回 **409**，消息“该修订稿复查已人工确认，逐项处置不可修改”；读取确认字段完整。`tasks/878e7a80…` 状态仍为 **open**，原 finding `0b1660d5…` 仍为 **accepted**，新审查仍为 **completed**。 
  6. 从真实 `/api/v1/reviews/27476d9d…/report` 下载 Markdown、DOCX（executive）、PDF（audit）三格式报告（真实大小约 23,133 / 41,362 / 79,602 字节）：三者均包含“修订稿复查”章节、逐项处置摘要（已逐项处置 2/15 项：确认已整改 1、仍需处理 1、材料不足 0、未逐项处置 13）以及两条人工处置（含备注/处置人/UTC 时间）；未处置的 13 条标注“人工处置：未逐项处置”。 
- 审计：`revision_finding_disposition_saved` 3 次（含后来被清除的第 3 条）、`revision_finding_disposition_removed` 1 次、`revision_check_confirmed` 1 次、`revision_check_created` 1 次；处置审计 detail 只含决策、是否有备注、备注字数等，不包含备注原文。 
- 测试后：删除修订稿存储目录、关闭 Chrome、删除 `var/_ui-token.txt`、恢复迁移后备份。最终真实库：docs 12 / reviews 12 / findings 190 / tasks 2 / revision_checks 0 / dispositions 0；head 0099。 

### 备份演练脚本同步

- `scripts/backup_restore_drill.py` 预期 head/特征表推进为 `0099_revision_finding_dispositions` / `revision_finding_dispositions`（`tests/test_backup_restore_drill.py` 的 head 断言已由协作者更新至 0099 并通过 8 项）；lead 按新 head 复跑完整演练（临时报告，不覆盖历史记录）：**PASS**，0096→0099 升级并恢复后再升级至 0099，总耗时 25.89 s；报告/法规原件/文档关联/知识库/5 条旧引用仍全部通过（既有 2 项缺口警告保留）。`docs/备份恢复演练记录-20261230.md` 仍保留为最初 0096→0097 的历史运行记录。 

## 3. 回滚

- 代码/前端：还原 `revision_checks.py`、`revision_report.py`、`remediation.py`、`schemas.py`、`models.py`、`RevisionCheckPanel.tsx`、`types.ts`、`api.ts`；迁移 0099 可 `alembic downgrade 0098_knowledge_qa_records` 删除 disposition 表；已确认记录与既有报告不受回滚测试数据影响。
- 文档/版本：还原本 CR、计划/STATE/索引/README 与版本文件；本次未单独 git commit/push。
- 真实测试数据：仅存在于恢复前备份，已清理；未修改现网任务/原 finding/用户数据的最终状态。 

## 4. 边界与下一步

- 逐项处置仅针对原审查旧问题；新增问题无逐项处置。每个旧问题至多一条处置，可更新/清除（整单确认前）；整单确认后不可修改/清除。 
- 逐项处置是可选的，不强制全部完成才能整单确认；未处置项在报告与界面明确显示“未逐项处置”，不会显示为已整改。整单结论与逐项汇总出现不一致（例如整单“确认已整改”但仍有逐项“仍需处理”）时系统不阻止，需人工核对。 
- **不自动更新整改任务状态/验收、原 finding 决策、原/新审查状态**；任务状态联动、确认撤回/更正、逐项处置导出与 10 对脱敏稿试点（双复核/错误匹配/耗时）仍未完成。 
- 报告只有在整单确认后才包含逐项处置；已冻结的旧报告保持原字节；存在逐项处置时新报告会读取最新已保存处置（因整单确认后锁定，故一致）；无逐项处置的已确认报告输出不变。 
- 并发：PUT/整单 confirm 的写入前检查加唯一约束，但未做数据库级行锁/并发压测；两个标签页同时确认时后写者返回 409（本页不会自动刷新确认状态）。 
- 未用真实 PostgreSQL 执行迁移（SQLite 往返 + PG 离线 DDL）；未验证 revision check 删除时的数据库级联运行时行为；PDF/DOCX 新行为由标准模板与真实三格式报告验证（DOCX/PDF 测试未逐一覆盖三种模板，Markdown 覆盖三模板）；10 对真实脱敏稿试点与双复核未做。 
- 下一步：P1-A 整改任务状态/验收受控联动、确认更正/撤回与 10 对脱敏试点；P1-B 关键词“可能相关”/站外通知；Phase 4 检索范围/按日/案例法条；Phase 5 剩余与知识库/开放接口引用快照；继续以变更日志与测试为交付依据。 
