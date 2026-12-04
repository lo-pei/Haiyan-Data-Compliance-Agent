# CR-20261204-173 · 法规更新回滚走会签

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-173 |
| 项目版本 | v0.132.0 → v0.133.0 |
| 变更类型 | feat（法规更新回滚登记为会签申请，达阈值自动执行，含迁移 0054） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 法规更新流水线 |
| 关联 CR | CR-20261204-110（法规更新会签与回滚）、CR-20261204-172（租户级会签人自动带出）、CR-20261204-150（删除条文引用检查） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规更新单的应用已要求会签（CR-110：会签人 ≤10、通过人数阈值、未达阈值不可应用），但**回滚仍是单步即时操作**：任一 `law:write` 用户调用 `POST /law/updates/{id}/rollback` 即恢复快照、删除本次新增条文，没有任何制衡。回滚与应用在影响面上对称（都直接改写全租户共享的法规语料），只对应用设会签、对回滚不设，留下「重做难、撤销易」的治理缺口。

STATE §7「回滚也需 `law:write` 且不再走会签」与 §8 第 5 条「回滚走会签」即指此项，是本流水线除审批组成员管理与结构化 diff 外最后的功能遗留之一。

本 CR 的语义：

- **配置了会签人的更新单**（创建时 `approvers` 非空）：`POST /rollback` 不再立即执行，而是登记**回滚申请**（`rollback_requested_at` 置值、逐人会签行 pending，响应 `pending=true`），由**同一批会签人、同一阈值**会签；
- 通过累计达到阈值时**先重新校验前置条件**（更新单仍 applied、无更晚应用、快照仍在），通过则立即执行回滚（`status → rolled_back`），否则本次通过不落库、申请保持待定；
- 任一驳回即取消本次申请（更新单保持 applied，理由追加到备注），之后可重新申请（上一轮会签行重置为 pending）；
- 任何人可撤回申请（新增 `POST /rollback/cancel`）；
- **未配置会签人的更新单保持立即回滚**（向后兼容，单人流程不被强制两步）。

## 2. 变更内容

### 2.1 数据（迁移 0054）

- `law_corpus_updates` 新增 `rollback_requested_by`（`String(255)`，NOT NULL，server_default `""`）与 `rollback_requested_at`（`DateTime(timezone=True)`，nullable）：后者非空表示「已应用 + 回滚申请待会签」，不新增 status，保持 `applied = 条文生效中` 的不变量；
- 新表 `law_corpus_rollback_approvals`：`id`（36 位 UUID 主键）、`update_id`（FK `law_corpus_updates.id`，CASCADE，索引）、`approver_email`（`String(255)`）、`decision`（pending/approved/rejected，默认 pending）、`note`（Text）、`decided_at`（nullable）、`created_at`；唯一约束 `uq_law_corpus_rollback_approvals_update_approver (update_id, approver_email)`；
- 迁移 `0054_law_rollback_approvals`（down_revision `0053_law_approvers_by_code`）：upgrade 加两列并建表建索引，downgrade 反向。

### 2.2 服务层（`domains/law/updates.py`）

- 新增 `list_rollback_approvals`、`_rollback_approved_count`、`rollback_approvals_map`（结构镜像既有会签三个函数，查询 `law_corpus_rollback_approvals`）；
- 把原 `rollback_update` 的前置校验抽为 `_ensure_rollback_ready`（状态必须 applied、不存在更晚应用的更新单、`snapshot` 非空），返回快照；`rollback_update` 保留原公共 API（立即执行），首行改用该助手；
- `request_rollback(session, item, actor_email) -> (result, executed)`：
  - 未配置会签人 → 直接调 `rollback_update`，返回「已执行」；
  - 已有待定申请 → `ValueError("该更新单已有回滚申请待会签，不能重复申请")`；
  - 先 `_ensure_rollback_ready` 复检，再为每个会签人补建 pending 行（已存在则把上一轮结论重置为 pending、清空意见与时间——重新申请开启新一轮）；
  - 写 `rollback_requested_by/at` 并提交，返回「已登记」；
- `decide_rollback(session, item, action, actor_email, note) -> (item, result | None)`：
  - 仅 applied 且存在待会签申请可处理（否则「该更新单没有待会签的回滚申请」）；邮箱归一化后必须在名单内（否则 `NotUpdateApproverError("仅会签人可执行该操作")`）；重复通过 422「您已通过该回滚申请，请等待其他会签人」；
  - 驳回：置 rejected、清 `rollback_requested_at`、备注与 note 追加「回滚会签驳回：…」，申请结束；
  - 通过：**先计数后改行**（SQLAlchemy autoflush 会把未提交的行修改刷入事务，先改行再计数会把本次票算进去）；`approved + 1 >= threshold`（阈值取 `max(1, min(approval_threshold, 会签人数))`）时先 `_ensure_rollback_ready`，校验失败即抛、本次通过不落库；通过则写 approved 行后调 `rollback_update` 执行，再清 `rollback_requested_at`；
- `cancel_rollback(session, item)`：清 `rollback_requested_at`（无申请 422），更新单保持 applied。

### 2.3 接口（`api/routers/law.py` + `api/schemas.py`）

- `LawCorpusUpdateRead` 新增 `rollback_requested_by` / `rollback_requested_at` / `rollback_approvals`；`LawCorpusRollbackRead` 新增 `pending`；列表端点用 `rollback_approvals_map` 批量取行（避免 N+1），`_update_read` 支持透传；
- `POST /law/updates/{id}/rollback` 改调 `request_rollback`：已执行写 `law_corpus_update_rolled_back`（detail 带 `via=direct`），登记写 `law_corpus_update_rollback_requested`（detail 带会签人数与阈值）；响应 `pending` 区分两种结果；
- 新增 `POST /law/updates/{id}/rollback/approve`（载荷 `LawCorpusDecision`）：`NotUpdateApproverError → 403`、`ValueError → 422`；写 `law_corpus_update_rollback_approved` / `law_corpus_update_rollback_rejected`；本次触发执行时再写 `law_corpus_update_rolled_back`（detail 带 `via=countersign`）；响应 `pending = rollback_requested_at 仍非空`；
- 新增 `POST /law/updates/{id}/rollback/cancel`：写 `law_corpus_update_rollback_cancelled`，返回更新单读模型。

### 2.4 前端（`apps/web`）

- `lib/types.ts`：`LawCorpusUpdate` 增 `rollback_requested_by/at` 与 `rollback_approvals`；`LawCorpusRollbackResult` 增 `pending`；
- `lib/api.ts`：新增 `decideLawCorpusRollback(updateId, action, note)` 与 `cancelLawCorpusRollback(updateId)`；
- `app/law/page.tsx`：已应用更新单区块按状态分流——有待会签申请时显示「回滚会签 x/y」、逐人结论、申请人与时间；当前用户是 pending 会签人时显示「通过回滚会签 / 驳回回滚」（驳回必填理由）；任何人可「撤回申请」；无申请时按是否配置会签人显示「申请回滚（需会签）」或原「回滚到此单应用前」；申请/执行/撤回后刷新更新单、法规与检索。

### 2.5 测试

- 新增 `tests/test_law_rollback_approval.py` 9 用例：无会签人立即回滚；申请进入会签（逐人 pending、重复申请 422）；累计达阈值执行（中途通过不执行、重复通过 422、邮箱大小写归一化、执行后清申请、`result.restored/corpus_version`）；驳回取消申请、备注追加、可重新申请且旧行重置；无申请 422 与非会签人拦截；撤回（二次撤回 422）；申请期间更晚更新单生效 → 达阈值通过报「更晚」且本次不落库、申请保留；快照缺失时申请即 422；接口全链路（admin 申请 200 `pending=true` → admin 非会签人通过 403 → 列表含回滚字段 → 撤回 200 清空）；
- `tests/test_law_updates.py` 的 `test_corpus_update_countersign_and_rollback_api` 改写为两步流程：`POST /rollback` 断言 `pending=true`、status 仍 applied、会签行 pending；`POST /rollback/approve` 后断言 `pending=false`、status rolled_back、`result.corpus_version` 回到应用前版本。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | `POST /law/updates/{id}/rollback` 对配置会签人的更新单语义变化（登记申请，`pending=true`）；新增 `/rollback/approve` 与 `/rollback/cancel`；更新单读模型增回滚申请与回滚会签字段 |
| 数据 | 迁移 0054：`law_corpus_updates` 两列 + 新表 `law_corpus_rollback_approvals` |
| 配置 | 无新增环境变量（沿用更新单自身的 `approvers` / `approval_threshold`） |
| 前端 | `/law` 已应用更新单的回滚区块（会签进度、通过/驳回、撤回） |
| 权限 | 沿用 `law:write`；通过/驳回限回滚会签人（非名单 403） |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- **未配置会签人的更新单行为完全不变**：`POST /rollback` 仍立即执行，响应仅多一个默认 `false` 的 `pending` 字段；
- 配置了会签人的更新单：既有客户端调用 `POST /rollback` 会从「立即回滚」变为「登记申请（`pending=true`）」，这是本 CR 的预期语义变化，调用方需按 `pending` 分支处理；
- 升级前已应用的更新单不自动产生回滚申请；迁移为纯增量，downgrade 删表删列（待会签申请随之丢失，更新单保持 applied）；
- `rollback_update` 服务层公共 API 签名与行为不变（仍立即执行），既有服务层调用方（测试与脚本）无需改动；
- 审计事件为新增类型，既有审计查询与筛选不受影响（审计页不新增筛选项，按事件名可查）。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_law_rollback_approval.py tests/test_law_updates.py`：29 passed（本 CR 新增 9 例）。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head`（0054）后 `alembic check`：无漂移（No new upgrade operations detected）。

### 5.4 全量回归

全量 `pytest -q`：584 passed + 6 skipped（193.87s；本 CR 新增 9 例，改写 1 例；跳过项为需外部数据库的既有 RLS/PG/MySQL 用例）。

## 6. 回滚方案

- 代码回滚：还原 `domains/law/updates.py`、`api/schemas.py`、`api/routers/law.py`、`platform/models.py` 与前端三处文件即可；两个新端点为纯新增，删除不影响既有接口；
- 数据回滚：`alembic downgrade 0053_law_approvers_by_code` 删除新表与两列（待会签的回滚申请丢失，更新单保持 applied，可重新发起）；
- 审计不可删，`law_corpus_update_rollback_*` 记录保留。

## 7. 遗留与下一步

- **审批组成员管理**与**结构化款/项 diff 与并排视图**仍为遗留（STATE §8 第 5 条剩余两项）；
- 回滚申请与会签决策不发通知（与更新单会签同一限制，无邮件/Webhook 催办）；
- 回滚申请无独立列表页：只在更新单行内展示，跨单找「待我会签」需逐单翻看；
- 申请期间若无会签人通过、也无驳回，申请会一直待定，只能靠撤回或重新申请收场；
- **并发竞态**：阈值最后一票若两人同时提交且都只看到 `approved = N-1`，可能两人都通过但无人触发执行，申请滞留待撤回重发（无行锁/乐观锁；单进程 SQLite 不受影响，PG 多副本部署需后续补锁）；
- 会签人名单在申请后被修改（重建单不可改，但代码路径未来可能开放）时，未命中名单的行会返回「会签人名单已变更，请刷新后重试」；
- 更新单全租户共享：回滚申请的会签人取自该单创建时的名单，不按租户二次校验。

## 8. 决策记录

1. **复用同一批会签人、同一阈值**：回滚是「反向的应用」，把应用会签当作基线最自然；不引入第二套名单/阈值，避免「应用严、回滚宽」的不对称配置。
2. **用 `applied + rollback_requested_at != None` 表达待会签**，不新增 status：`applied` 仍是「条文生效中」的唯一真值，所有按 status 的查询、统计与页面分支不必改动；申请是附加状态而非替代状态。
3. **达阈值先重校验、后落库**：申请可能在会签期间失效（同法规有更晚更新单应用、快照被清理），最后一票必须按当前状态复检；校验失败本次通过不落库、申请保持待定——宁可让申请滞留，也不执行一个已不安全的回滚。
4. **驳回即取消本次申请**（而非保留 pending 继续凑票）：任一驳回代表明确不同意，与更新单会签「驳回即弃用」口径一致；可重新申请，重新申请把上一轮会签行重置为 pending，历史决策仍可由 `decided_at`/`note` 与审计追溯。
5. **无会签人保持立即回滚**：向后兼容，也让单人流程不被强制两步；「是否需要会签」由建单时的 `approvers` 决定，本 CR 不改变建单语义（CR-172 的自动带出照常生效，带出后回滚同样走会签）。
6. **撤回端点对 `law:write` 全开**：申请只是「提议」，撤回成本低、由审计留痕（`law_corpus_update_rollback_cancelled`）；驳回则限会签人，两者刻意不对称。
7. **独立表而不是复用 `law_corpus_update_approvals`**：应用会签与回滚会签的决策对象不同（针对更新单 vs 针对回滚申请），复用会让「驳回 = 弃用更新单」的既有语义纠缠；独立表也让列表读模型分别装配。
8. **计数先于行修改**：SQLAlchemy autoflush 会在查询前把未提交的行修改刷入事务，先改行再计数会把本次票算进去导致提前执行；`decide_rollback` 内计数必须在任何 approval 行修改之前完成。