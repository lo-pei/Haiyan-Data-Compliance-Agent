# CR-20261230-009 · P1-A 第二阶段：人工确认修订稿复查并写入审查报告

## 元信息

| CR 编号 | CR-20261230-009 |
| --- | --- |
| 项目版本 | v0.386.0 → v0.387.0 |
| 变更类型 | feat（修订稿复查人工确认、确认状态与审计、报告三格式三模板纳入已确认复查、前端确认表单） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成/生产迁移/真实浏览器验证；协作者 revision-confirm-backend、revision-confirm-ui） |
| 关联 CR | CR-20261230-008（修订稿复查第一阶段，v0.386.0）、产品建议书三 P1-A、产品与功能完善计划 Phase 3 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

CR-20261230-008 已能上传修订稿并生成逐项比较清单，但人工判断尚未留痕、报告中也看不到复查结果。本 CR 增加**整体人工确认**：复查完成后由有权限的人选择结论、填写必填意见并一次性保存；确认结果随后进入审查报告（Markdown/DOCX/PDF × 三种模板），新冻结的报告也包含。确认只写确认记录与报告，**不自动提交复验、验收、结案或修改整改任务状态、验收字段、原 finding 决策**。

> 仍是第一阶段式的整单确认：不是逐条原问题的人工处置，不是自动状态流转，也不包含规则变化/文档修改归因与 10 对脱敏稿试点验收。

## 1. 实现

### 数据模型与迁移

- `RevisionCheck` 新增确认列（`src/idca/platform/models.py`）：`confirmed_decision`（resolved / still_open / insufficient / 空）、`confirmed_note`、`confirmed_by`、`confirmed_at`。既有行默认未确认。
- Alembic `0096_revision_confirmations`（`down_revision=0095_revision_checks`）增加四列；downgrade 删除四列（保留 revision_checks 关联、唯一约束、索引、外键与 0095 结构）。SQLite 实际 upgrade/downgrade 往返通过；PostgreSQL 仅离线 DDL 渲染。
- 现有迁移 head 断言更新为 0096（`test_report_snapshots.py`、`test_review_citations.py`、`test_revision_checks.py`）；真实库已升到 **`0096_revision_confirmations (head)`**。

### 确认接口与服务

- 新增 `POST /api/v1/remediation/revision-checks/{check_id}/confirm`，权限需同时具备 `review:write` + `workflow:write`（`RevisionCheckWriteUser`），租户隔离，成功 200 返回更新后的 `RevisionCheckRead`。
- 请求 `{decision: "resolved"|"still_open"|"insufficient", note: str}`；`note` trim 后必须非空且 ≤2000 字（否则 422），`decision` 非法/缺失 422；未知/跨租户 404；未认证 401；权限不足 403。
- 仅派生状态为 `ready` 的复查可确认；`pending` 或 `new_review_failed` 返回 409 可读错误。已确认的复查再次确认返回 409，不覆盖原值（一次性、不可编辑）。
- 写入 `confirmed_decision/confirmed_note/confirmed_by=user.email/confirmed_at=UTC now`；只更新确认列，不修改整改任务、验收字段、原 finding 决策/意见/决策历史、整改事件、新审查或复查关联。
- 审计 `revision_check_confirmed` 仅记 `revision_check_id/task_id/original_review_id/new_review_id/decision` 等元数据，**不含 note 正文**；重复确认不新增审计。
- `RevisionCheckRead` 新增 `confirmation: {decision, decision_label, note, confirmed_by, confirmed_at} | null`（未确认为 null）；标签固定：`resolved=确认已整改`、`still_open=仍需处理`、`insufficient=材料不足，无法确认`。`confirmed_at` 与 `created_at` 一样把 SQLite naive 时间转 UTC。
- 并发保护：确认使用条件 UPDATE（`confirmed_decision == ""`）并按受影响行数判断，避免并发覆盖；未做真实多连接压力测试。

### 审查报告纳入已确认复查

- 新增 `src/idca/domains/reviews/revision_report.py`：`confirmed_checks_for_report` 查询**当前被报告的原审查**下、已人工确认、新审查当前仍为 `ready`、且租户/任务/原审查一致的复查；按确认时间正序。未确认、pending、failed 不进入报告。
- `report_render.render_report` 将收集结果传给 `build_markdown/build_docx/build_pdf`；三个构建函数增加可选 `revision_checks` 参数，旧调用保持兼容。没有已确认复查时输出逻辑不变、既有报告内容保持原样。
- 有确认复查时，在「整改跟踪」与说明/追溯章节之间追加 **“修订稿复查（人工确认）”** 章节，并顺延后续章节序号（Markdown 的 `四/五/六`、Word/PDF 同样处理）。内容包含：
  - 修订稿审查文件名、原/新规则集版本（及版本变化警告，如有）；
  - 人工确认结论、完整意见、确认人、确认时间（UTC 可读）、摘要；
  - 按原顺序的原问题清单：规则名/编号/严重度、是否本任务对应问题、复查线索（仍需处理/未再次命中/旧规则不可用）、原证据、matched 新稿证据（无则注明）；
  - 新增问题及其新稿证据；
  - 免责声明。
- 实时报告与报告冻结共用 `render_report`：确认前已冻结的报告字节不变；确认后重新导出的实时报告和新建冻结版本都包含该章节。报告测试覆盖 Markdown/DOCX/PDF × standard/executive/audit 九种组合。

### 前端

- `apps/web/src/lib/types.ts` 增加 `RevisionConfirmationDecision`、`RevisionCheckConfirmation`，`RevisionCheck.confirmation: ... | null`；`api.ts` 增加 `confirmRevisionCheck(checkId, decision, note)`（POST `/api/v1/remediation/revision-checks/{id}/confirm`）。
- `RevisionCheckPanel.tsx` 在 `ready` 且比较结果存在时显示“人工确认”区块：
  - 未确认：三选项结论 select（初始为空且必选）+ 必填意见 textarea（≤2000 字、字数提示）+ “保存人工确认”按钮；未选择/空意见时禁用并给可读原因；请求中防连点并禁止新上传；403/409/网络错误只在面板内显示；成功后用返回的 check 更新。
  - 已确认：只读显示结论标签、完整意见、确认人、确认时间，不提供任何编辑/再次确认按钮。
  - 明确说明：“人工确认仅记录复查结论并写入之后的审查报告；不会自动提交复验、验收或更改整改任务状态，任务状态仍通过现有流程人工操作。”
  - 不调用任何整改状态流转/验收/结案/PATCH 接口；旧版本下载/复查流程/无关任务来源逻辑保留。

## 2. 验证

### 自动检查

- Lead 运行 13 个相关测试文件：`test_revision_checks.py`、`test_revision_reports.py`、`test_report_snapshots.py`、`test_review_citations.py`、`test_report.py`、`test_report_pdf.py`、`test_report_templates.py`、`test_report_word_layout.py`、`test_report_cover.py`、`test_report_settings.py`、`test_remediation.py`、`test_review_remediation.py`、`test_reviews.py` → **125 passed, 3 warnings**（Alembic 既有 `path_separator` 提示）。
- 测试覆盖：confirm 权限/租户/仅 ready/一次性/409/422/三种 decision/标签/审计不含 note、不改变任务与 finding；迁移 0096 head/链路/往返；未确认复查不进入报告且报告输出不变；九种格式×模板组合包含确认结论/意见/确认人/时间/原问题与前后证据/新增问题/免责声明；确认前冻结快照字节不变，确认后新快照包含。
- `npx tsc --noEmit` → **exit 0**；`py_compile` 通过；`check_changelog --mode all` 通过。
- 协作者报告：`test_revision_checks.py` 19 项、`test_revision_reports.py` 6 项（含三格式×三模板、2000 字意见全文不截断）；ruff 对改动文件通过。

### 真实迁移与浏览器确认→报告验证

- 迁移前备份：`var/backups/idca-before-revision-confirm-20261230T134037.db`；真实 `var/idca.db` 从 0095 升到 **0096_revision_confirmations**；迁移后、测试前备份：`var/backups/idca-before-revision-confirm-uitest-20261230T134043.db`。
- 真实场景沿用 CR-008 的原审查 `27476d9d-6eff-48f2-a4cc-52622297927e` 与修订稿（572 字；原 finding `CN-PIPL-24-001` 采纳并转整改任务 `64418fb6-5905-43b7-a77f-b703d5a31472`，`open`）。
- Headless Chrome 真实登录态流程：
  1. 在整改任务详情上传修订稿；新审查完成（`c608a38f-a1d4-4d08-9748-329b5f2f0566`）后，复查比较结果仍为：原问题 15、仍需处理 12、未再次命中 3、旧规则不可用 0、新增问题 2（`CN-PIPL-29-001`、`CN-PIPL-30-001`）；比较完成前“人工确认”表单隐藏。
  2. 人工确认区初始按钮禁用、提示必须选择结论并填写意见；选择“仍需处理”，填写意见“修订稿仍有 12 项仍需处理并新增 2 项敏感个人信息问题，继续整改后再复查。”后按钮启用。
  3. 点击保存后界面出现“已确认 · 只读，不可再次编辑或提交”；显示结论“仍需处理”、完整意见、确认人 `lopei20020126@gmail.com`、确认时间本地 `2026/12/30 13:41:30`（API `confirmed_at=2026-12-30T05:41:30.190504Z`）；无 `role=alert` 错误。
  4. API 复查记录 `status=ready`，`confirmation.decision=still_open`、label=“仍需处理”、note 与输入一致；数据库 `revision_checks` 的确认列均已写入；审计 `revision_check_created` 1 条、`revision_check_confirmed` 1 条（不含 note）。
  5. **只读性**：确认后整改任务仍为 `open`，`verified_by`、`verification_note` 保持空；原 finding 仍为 `accepted`、复核意见仍为“同意整改-修订稿确认验证”；未产生任何整改事件/验收结果。
  6. 实时 `GET /reviews/{id}/report?format=md&template=standard` → 200，Markdown 含“修订稿复查（人工确认）”、确认结论“仍需处理”、完整意见、确认人、修订稿文件名、**原问题与前后证据**、`CN-PIPL-29-001/30-001` 新增问题、本任务对应标记与免责声明。
  7. 确认后通过 API 新建 Markdown 冻结报告（版本 v1，sha256 `74366dd02546…`，22244 bytes）并下载，内容含同一复查章节、意见与确认人；证明冻结链路与实时报告同源。测试产生的报告快照随恢复清除。
- **测试后恢复**：停止后端、恢复迁移后/测试前备份、删除修订稿文档的 `var/storage` 目录、关闭 Chrome、删除 token、重启后端。恢复后核对：文档 12 / 审查 12 / finding 190 / 整改任务 2 / 修订稿复查 0 / 报告版本 0；原 finding 回到 `pending` 且意见为空；`revision_check_created/confirmed` 审计均为 0；迁移 head 仍为 `0096_revision_confirmations`。

## 3. 未完成边界 / 已知限制

- 人工确认是**整单一次性确认**，未提供逐条原问题的人工处置（例如逐项“已解决/材料不足/接受风险”并分别留痕）；确认后不可修改，若要再次判断需重新上传修订稿产生新的复查。
- 确认不改变整改任务状态/验收字段、不复验、不结案、不改原 finding 决策；任务状态仍由既有“提交复验/验收”等人工流程推进，本 CR 未自动联动。
- 仅纳入“当前仍为 ready”的已确认复查进入报告；若新审查之后状态变化导致非 ready，该确认复查会暂时从报告消失（确认记录保留）。确认前已冻结的报告字节不会因确认而改变（符合冻结语义）；需要把确认写入报告须重新导出或冻结新版本。
- 报告仍沿用已有原/新证据 quote，新稿证据可能含 `\r\n`，报告保留原文换行；报告体积随原问题/证据增长。全部 15 个原问题与 2 个新增问题的完整内容使 Markdown 报告由约 10KB 增加到约 22KB。
- 无逐项人工处置、无修订稿复查专用报告版本历史过滤、无确认撤回/更正；规则集变化原因归因、10 对脱敏稿试点验收、错误匹配统计与两位复核人交叉核对仍未完成。
- 真实迁移/E2E 仅在 SQLite；PostgreSQL 仅离线 DDL，未测真实 PG 并发/锁/RLS。权限缺失（403）、重复确认（409）和真实浏览器极端分支由后端测试覆盖；浏览器真实流程只验证了管理员成功路径。
- 前端不预知权限，无权限用户需点击保存后才看到 403 可读提示；另一标签页已确认时当前页面提交会得到 409 提示，但不会自动刷新为只读态。

## 4. 文件与回滚

- 后端：`src/idca/platform/models.py`、`alembic/versions/0096_revision_confirmations.py`（新）、`src/idca/domains/reviews/revision_checks.py`、`src/idca/domains/reviews/revision_report.py`（新）、`src/idca/domains/reviews/report.py`、`src/idca/domains/reviews/report_render.py`、`src/idca/api/routers/remediation.py`、`src/idca/api/schemas.py`。
- 前端：`apps/web/src/lib/types.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/components/RevisionCheckPanel.tsx`。
- 测试：`tests/test_revision_checks.py`、新增 `tests/test_revision_reports.py`；更新 `tests/test_report_snapshots.py`、`tests/test_review_citations.py` 的迁移 head。
- 文档/版本：本 CR、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`（版本徽章与合规流程说明）、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 回滚：还原代码与版本号；数据库可 `alembic downgrade 0095_revision_checks` 删除确认列（保留关联表），或回到 0094 删除复查关联表。测试产生的文档、审查、整改任务、复查、报告快照与审计已通过备份恢复清理；工作区有并行未提交改动，本次未单独 git 提交/推送。
