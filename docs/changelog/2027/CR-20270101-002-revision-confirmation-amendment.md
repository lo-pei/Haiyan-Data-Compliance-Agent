# CR-20270101-002 · P1-A：修订稿复查整单确认的追加式更正

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20270101-002 |
| 项目版本 | v0.407.24 → v0.408.0 |
| 变更类型 | feat（新增能力：整单确认追加式更正，向后兼容） |
| 日期 | 2027-01-01 |
| 责任人 | A（整改/复查闭环维护） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261230-009（整单人工确认一次性写入，不可覆盖）、CR-20261230-016（逐项人工处置与确认后锁定）、CR-20261231-024（记录 P1-A「确认更正/撤回」余项）、CR-20270101-001（同批次前置） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

修订稿复查的整单人工确认（CR-20261230-009）设计为「一次性写入且不可覆盖」：`revision_checks.confirmed_*` 写入后 `POST /confirm` 一律 409，逐项处置随之永久只读。实际使用中会出现「误选结论」或「新证据（补充材料、附件补齐）到达后需要改判/修改确认意见」的场景，当前只能新建一条复查或带着错误结论出报告——与产品要求的「人工确认后才更新报告」留出了无法修正的死角。P1-A 余项中的「确认更正/撤回」即指此项。

本批按交接计划 §4.1.2 的**推荐方案（append-only 更正）**落地：不改写历史确认，而是追加一条更正记录并同步当前有效确认。

**范围边界（本批不做）**：

- 不做「撤回确认回到未确认」（会重新开放逐项处置编辑、使已确认复查退出报告，属需产品确认的窗口/条件，见 §7）。
- 不做任务状态/验收联动（交接计划 §4.1.1 明确要求先获产品确认，保持「不自动结案」）。
- 不改冻结报告（历史快照字节不变，新导出使用最新有效确认）。

## 2. 变更内容

### 2.1 数据模型与迁移

- `src/idca/platform/models.py` 新增 `RevisionCheckAmendment`（表 `revision_check_amendments`）：
  - `id / tenant_id / revision_check_id`（外键 `revision_checks.id`，`ON DELETE CASCADE`）；
  - `previous_decision / previous_note`（更正前结论与意见，首次更正即原确认值）；
  - `decision / note`（更正后结论与意见，同一次更正写入 `revision_checks.confirmed_*`）；
  - `reason / amended_by / created_at`；
  - 索引：`tenant_id`、`revision_check_id`、复合 `(tenant_id, revision_check_id)`。
- 新增迁移 `alembic/versions/0102_revision_check_amendments.py`（`revision = "0102_revision_check_amendments"`，`down_revision = "0101_tenant_time_indexes"`）：`upgrade` 建表 + 3 个索引，`downgrade` 删索引与表。head `0101_tenant_time_indexes` → `0102_revision_check_amendments`。

### 2.2 服务层：`src/idca/domains/reviews/revision_checks.py`

- 新增常量：`AMEND_REASON_MAX = 500`、`AMEND_UNCONFIRMED_MESSAGE`、`AMEND_PENDING_MESSAGE`、`AMEND_FAILED_MESSAGE`、`AMEND_REASON_REQUIRED_MESSAGE`、`AMEND_REASON_TOO_LONG_MESSAGE`。
- 新增 `amendment_payload(row)`：单条更正的读模型（前后结论与标签、`previous_note`、新意见、理由、操作者、UTC 时间）。
- 新增 `RevisionCheckService.amend(...)`：
  - 入参校验：结论必须合法（否则 400 AppError）；新意见去空白必填且 ≤2000 字；更正理由去空白必填且 ≤500 字；
  - 状态校验顺序：记录不存在/跨租户 404 → 未人工确认 409（`AMEND_UNCONFIRMED_MESSAGE`）→ 新审查 pending 409（`AMEND_PENDING_MESSAGE`）/ 失败或非 ready 409（`AMEND_FAILED_MESSAGE`）；
  - 通过后追加一条 `RevisionCheckAmendment`（`previous_decision/previous_note` 取当前确认值），并把 `revision_checks.confirmed_decision/note/by/at` 更新为新值，同一事务提交。
- `read()` 载荷新增 `amendments`（按 `created_at asc, id asc` 正序的更正记录列表），其余字段不变。
- 允许「结论不变、只改确认意见」及「改回之前的结论」，每次都追加记录，不改写已有记录。

### 2.3 接口：`src/idca/api/schemas.py`、`src/idca/api/routers/remediation.py`

- 新增请求模型 `RevisionCheckAmend`（`decision` 枚举 + `note` + `reason`，validator 去空白、非空、note ≤ 2000 / reason ≤ 500）。
- 新增读模型 `RevisionCheckAmendmentRead`；`RevisionCheckRead` 增加 `amendments: list[RevisionCheckAmendmentRead] = []`（只增不改）。
- 新增 `POST /api/v1/remediation/revision-checks/{check_id}/amend`：
  - 权限与确认一致：`review:write + workflow:write`（`RevisionCheckWriteUser`）；跨租户/不存在 404；未认证 401。
  - 审计事件 `revision_check_amended`：记录 `revision_check_id / amendment_id / task_id / original_review_id / new_review_id / previous_decision / decision / has_note / note_chars / has_reason / reason_chars`，**不记录意见与理由原文**。

### 2.4 报告：`src/idca/domains/reviews/revision_report.py`

- 新增 `_amendment_list` / `_amendment_line`；`_info_lines` 在存在更正时追加：
  - `确认更正记录：共 N 次（原确认保留，以下按更正时间正序；此后以最新有效确认与更正记录为准）`
  - 逐条 `确认更正 #k：<UTC 时间> 由 <操作者> 将「<原结论>」更正为「<新结论>」；更正理由：<reason>；更正后确认意见：<note>`
- 人工确认结论/意见仍读当前有效确认（即最后一次更正后的值）；无更正时输出与改造前逐字节一致。Markdown / DOCX / PDF 三格式共用 `_info_lines`，同步生效。
- 冻结快照（`report_snapshots`）不受影响：已有快照字节不变；更正后新导出/新冻结版本才包含最新确认与更正记录。

### 2.5 前端：`apps/web/src/lib/types.ts`、`api.ts`、`apps/web/src/components/RevisionCheckPanel.tsx`

- 新增类型 `RevisionCheckAmendment`，`RevisionCheck.amendments?`；新增 `amendRevisionCheck(checkId, decision, note, reason)`。
- 已确认状态文案由「只读，不可再次编辑或提交」改为「原确认保留，可追加更正记录」。
- 已确认卡片内新增：
  - 「更正记录（N 次，追加保存，不改写原确认）」列表（时间、操作者、结论前后变化、理由、更正后意见）；
  - 折叠表单「更正确认结论或意见」：更正后结论（必选）、更正后的确认意见（必填 ≤2000）、更正理由（必填 ≤500）、提交按钮与禁用原因提示；成功展示 `AMEND_SAVED_NOTICE`，失败保留草稿并按 403/409/404 给出可读文案；提交期间阻止上传修订稿与并发确认（复用 `confirmBusyRef` / `confirmSeqRef`）。
- 逐项处置在确认后仍只读（`dispositionEditable` 仍为 `confirmation === null`），更正不重新开放编辑。

### 2.6 测试与文档

- `tests/test_revision_checks.py`：
  - 新增 `test_amend_appends_history_updates_effective_and_audits`：首次更正（改判 + 改意见 + 理由）→ 当前确认/标签/UTC 时间/`previous_*`/`amendments` 字段集合；详情回读一致；第二次更正改回、第三次只改意见均追加且正序；逐项处置仍 409 锁定；`revision_check_amended` 每次一条、仅元数据与字数、不含正文、`amendment_id` 对应。
  - 新增 `test_amend_validates_state_payload_permissions_and_tenant`：未确认 409、新审查 failed/running 409、note 空/超长、reason 空/超长、非法 decision、缺字段 422；缺 `workflow:write` 403、未认证 401、跨租户与不存在 404；失败请求不落更正、不改确认、不写审计。
  - 新增 `test_migration_0102_upgrade_downgrade_roundtrip`：0101 → 0102 建表与列/默认值/索引/外键校验，回退 0101 清理，再升级 head 成功。
  - 既有 `set(data)` / 字段集合断言补 `"amendments"`。
- `tests/test_revision_reports.py`：新增 `test_amended_confirmation_in_report_and_frozen_snapshot_unchanged`：更正前冻结 md 快照（v1）；更正后 v1 字节不变且不含新意见/理由；实时报告三模板三格式为最新确认并追加「确认更正记录」行、不再输出原确认意见；更正后新冻结 v2 含最新内容且 v1 仍不变。
- 全部迁移 head 断言由 `0101_tenant_time_indexes` 推进到 `0102_revision_check_amendments`（7 个测试文件 + 恢复演练测试，链断言 `chain[:10]` → `chain[:11]` 并补一跳）。
- 文档：本 CR、`docs/changelog/README.md` §6、`docs/changelog/STATE.md`、`docs/产品与功能完善计划-20261229.md`、四处版本号（`0.407.24` → `0.408.0`）与 `docs/data-manifest.json` / `docs/data-snapshot.md`（head 0102）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 模型、迁移 0102、复查服务、schema、路由、报告渲染、前端复查面板与 API/类型 |
| 接口 API | 是（只增） | 新增 `POST /revision-checks/{id}/amend`；`RevisionCheckRead` 新增 `amendments` 字段；原字段与既有端点语义不变 |
| 数据模型/迁移 | 是 | 新增表 `revision_check_amendments`；迁移 0102；head `0102_revision_check_amendments`；`revision_checks` 表结构不变 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是（沿用既有权限码） | 更正与确认共用 `review:write + workflow:write`；租户隔离按 `tenant_id`；未新增超级管理员绕过以外的角色特例 |
| 审计 | 是（新增事件） | `revision_check_amended`：仅元数据与字数，不含意见/理由原文；被拒绝的请求不写审计 |

## 4. 兼容性与迁移

- **数据库**：新增迁移 0102 仅建一张新表与索引，不改既有表与数据；`downgrade` 删表后回到 0101 状态。已在本机真实开发库执行：先备份 `var/backups/idca-before-revision-amendments-20270101T115014.db`，再 `alembic upgrade head` 到 0102；`alembic check` 无漂移。
- **API**：`RevisionCheckRead` 只新增 `amendments` 字段（空列表），不删除、不改名既有字段；旧客户端忽略新字段即可。
- **报告**：无更正的复查报告输出与改造前逐字节一致（既有用例校验）；有更正时追加更正记录行并改用最新有效确认，三模板三格式同步。
- **冻结快照**：`report_snapshots` 存的是字节快照，更正不会回溯改写旧版本；需要留痕的新结论通过新冻结版本保存。
- **行为变化**：已确认的复查从「完全只读」变为「原确认只读、可追加更正记录」；逐项处置仍锁定；未确认/非 ready 的更正请求仍被 409 拒绝。
- 回滚：`alembic downgrade 0101_tenant_time_indexes`（或从 §6 备份恢复）后回退代码与版本号。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 更正服务/接口测试 | `pytest tests/test_revision_checks.py -q -k "amend or confirm"` | **6 passed**（含原 4 条确认用例 + 2 条新增更正用例） |
| 迁移与 head 测试 | `pytest tests/test_revision_checks.py -q -k "0102 or head or amend"` | **4 passed**（0102 往返、head 链、2 条更正） |
| 报告同步测试 | `pytest tests/test_revision_reports.py -q -k "amended"` | **1 passed**（三模板三格式 + 冻结快照不变） |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | exit 0 |
| 静态检查 | `ruff check`（改动的 Python 文件） | All checks passed（`models.py` 另有一条既有 E501 与本次无关） |
| 定向回归 | 8 个受影响的测试文件（`test_revision_checks` / `test_revision_reports` / `test_revision_dispositions` / `test_report_snapshots` / `test_review_citations` / `test_knowledge_qa_history` / `test_law_impact_notices` / `test_backup_restore_drill`） | **106 passed**（202.70s） |
| 迁移漂移 | `alembic check` | `No new upgrade operations detected.` |
| 全量回归 | `pytest tests -q` | **1290 passed / 6 skipped，exit 0**（674.43s；较上批 1286 增加 4 条新增用例） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 通过（版本 0.408.0、head 0102） |

未覆盖：真实浏览器点击验收（更正记录列表、折叠表单提交与禁用态）未做，仅做类型检查；PostgreSQL 在线迁移未做（仍由离线 `--sql` 覆盖，本批新增表无方言专属语法）。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/platform/models.py src/idca/domains/reviews/revision_checks.py src/idca/domains/reviews/revision_report.py src/idca/api/schemas.py src/idca/api/routers/remediation.py apps/web/src/lib/types.ts apps/web/src/lib/api.ts apps/web/src/components/RevisionCheckPanel.tsx tests/test_revision_checks.py tests/test_revision_reports.py tests/test_law_impact_notices.py tests/test_knowledge_qa_history.py tests/test_backup_restore_drill.py tests/test_report_snapshots.py tests/test_review_citations.py tests/test_revision_dispositions.py` 并删除 `alembic/versions/0102_revision_check_amendments.py`。
2. 数据库：`alembic downgrade 0101_tenant_time_indexes`（删 `revision_check_amendments` 表，回到 0101）；若需整库恢复，用备份 `var/backups/idca-before-revision-amendments-20270101T115014.db` 覆盖 `var/idca.db`。
3. 版本与记录：四处版本号回退到 `0.407.24`，删除本 CR，回退变更索引行、`STATE.md`、计划书对应段落，重跑 `scripts/build_data_manifest.py --generate`。
4. 无其他数据回滚步骤（`revision_checks` 既有列未被本次修改）。

## 7. 遗留与下一步

- **撤回确认（回到未确认）未做**：需要产品确认「是否允许撤回、撤回窗口/条件、撤回后逐项处置是否重新可编辑、已进入报告的确认如何处置」，本批只做了不改写历史的追加式更正；如产品需要撤回，建议另立 CR 采用「追加撤回事件 + 当前有效确认置空/可重确认」的 append-only 方式。
- **任务状态/验收联动仍未做**（交接计划 §4.1.1）：仍保持「不自动结案」，需产品确认是否新增显式「按复查结论提交复验」动作。
- **10 对脱敏稿试点与双复核**：需要业务方准备材料与两位复核人，非代码可完成。
- 真实浏览器验收：建议在真实页面验证「更正确认」折叠表单、记录展示与提交后状态刷新（本批未做）。
- 交接计划 §4.1.2 提到的「原确认人/管理员限制」：本批沿用确认同一组权限码（`review:write + workflow:write`），未另加「仅原确认人可更正」限制；如需更严格限制再另议。
- 真实 PostgreSQL 与 RLS 扩表仍待环境（见 CR-20261231-025 §7）。

## 8. 决策记录

1. **「追加更正」而不是就地覆盖**：每次更正新增一行 `revision_check_amendments` 并保留 `previous_decision/previous_note`，`revision_checks.confirmed_*` 仅表示「当前有效确认」。这样既满足「可改判」又保留完整可追溯历史（含更正理由），也符合审计不可篡改的惯例。
2. **当前有效确认放回 `revision_checks.confirmed_*`，而不是读时从更正表推导**：锁（逐项处置只读）、报告筛选、列表/详情的 `confirmation` 载荷都依赖 `confirmed_decision != ""` 与 `confirmed_*` 字段；更新当前值可保持这些读取路径不变、零重构，历史完整性由追加表保证。
3. **更正与确认共用同一组权限（`review:write + workflow:write`）**：现有权限模型只有权限码 + `is_superuser`，没有「原确认人」维度；沿用同一权限码最一致，也不会引入难以解释的「本人可改、他人不可改」。如需限制原确认人，属产品确认项（§7）。
4. **不做「撤回确认」**：撤回会把已确认复查退回未确认（逐项处置重新可编辑、报告不再纳入），窗口与后果需要产品确认；追加式更正已覆盖「误选/新证据改判」的主要诉求。
5. **报告按「最新有效确认 + 更正记录」输出**：冻结报告是字节快照、天然不变；实时/新冻结报告反映最新结论并附更正行，读者能同时看到当前结论与改判经过，而不必翻历史版本。
6. **更正允许相同结论只改意见/改回旧结论**：真实场景包括「结论不变但补充证据编号」「再次改判」；统一按追加记录处理，不做「无变化则拒绝」的额外规则，保持行为简单可预测。
7. **前端复用确认的防重入闸门与请求序号**：更正与确认共用 `confirmBusyRef` / `confirmSeqRef`，提交期间不允许并发确认或上传修订稿，切换复查记录时按既有机制丢弃陈旧响应。
