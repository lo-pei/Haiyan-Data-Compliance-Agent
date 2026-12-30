# CR-20261230-013 · P1-B 第二阶段：法规更新复查提示（去重、负责人动作与撤回审计）

## 元信息

| CR 编号 | CR-20261230-013 |
| --- | --- |
| 项目版本 | v0.390.0 → v0.391.0 |
| 变更类型 | feat（复查提示模型与迁移 0097、生成/列表/动作接口、更新弃用/回滚自动撤回、法规页生成与工作台收件箱；无前端构建变更） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成 / 真实迁移与浏览器验证；协作者 notice-backend、notice-ui-law、notice-ui-inbox） |
| 关联 CR | CR-20261230-010（法规更新影响历史工作只读清单）、CR-20261230-012（工作台继续处理入口）、产品建议书 P1-B、计划 Phase 3 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

在 CR-20261230-010 的只读影响清单基础上，补齐**精确复查提示**的租户内闭环：

- 法规维护者可在法规更新单的“受影响历史工作”面板中，按当前租户的精确影响结果**生成/刷新复查提示**；同一更新单 + 同一项目（审查）只保留一条，重复生成不重复创建。
- 提示列出命中的规则摘要、关联整改任务与负责人；工作台新增“法规变更复查提示”收件箱，具备权限的成员可执行：**安排复查 / 无需处理（必须说明理由）/ 稍后提醒（未来时间）**。动作只标记提示本身，不修改原审查、finding、整改任务或更新单。
- 更新单真正被弃用或回滚时，跨租户撤回所有未处理（open / snoozed）提示并留审计；已处理终态保留历史。
- 本轮仍只做**精确引用快照匹配**；不包含关键词“可能相关”折叠、站外邮件/Webhook 通知、任务或审查状态联动、审批预览规则清单与提示清单的严格同源重构。

## 1. 实现

### 数据库与模型

- 新增 `LawImpactNotice`（`src/idca/platform/models.py`）及迁移 [`0097_law_impact_notices.py`](../../../alembic/versions/0097_law_impact_notices.py)，`down_revision=0096_revision_confirmations`；迁移 head 变为 **0097**。
- 表 `law_impact_notices` 关键字段：`tenant_id`、`update_id`（CASCADE FK）、`review_id`（CASCADE FK）、`law_code`、`document_filename`、`finding_ids` JSON、`task_ids` JSON、`rule_summaries` JSON（`{rule_id, rule_name, article}`）、`assignee_emails` JSON、`status`（open / review_scheduled / no_action / snoozed / withdrawn）、`note`、`acted_by`、`acted_at`、`remind_at`、`created_by`、`created_at`、`updated_at`。
- 唯一约束 `uq_law_impact_notices_update_review (tenant_id, update_id, review_id)` 完成去重；索引覆盖租户/状态与租户/更新单。
- 更新单留存清理 `purge_corpus_updates` 同步显式删除对应提示，兼容未开启外键的 SQLite，避免孤儿行。
- 同步更新 `tests/test_report_snapshots.py`、`tests/test_review_citations.py`、`tests/test_revision_checks.py` 的迁移 head/链断言到 0097（保留 0093–0096 链路与往返测试）。

### 后端接口

新增领域模块 `src/idca/domains/law/impact_notices.py`，路由加入 `src/idca/api/routers/law.py`，schema 加入 `src/idca/api/schemas.py`。

1. `POST /api/v1/law/updates/{update_id}/impact-notices`
   - 权限 `law:write + review:read + workflow:read + workflow:write`；更新不存在 404，已 `discarded` / `rolled_back` → 409。
   - 复用 `impact.build_impact`，为每个受影响审查合并生成一条提示：finding id、规则摘要、关联任务、`assignee_emails`（任务负责人去重）与审查文件名。
   - 重复生成：`open` / `snoozed` 仅在派生字段变化时刷新（保留状态/备注/动作信息）；无变化计 `unchanged`；`review_scheduled` / `no_action` / `withdrawn` 不重开、计 `skipped`；新建计 `created`。返回 `{update_id, created, refreshed, unchanged, skipped, notices}`。
   - 当前租户有新建或刷新时写审计 `law_impact_notices_generated`（不写备注或文件正文）；全为已存在/跳过时不写审计。
2. `GET /api/v1/law/impact-notices?update_id=&scope=active|all&limit=20&offset=0`
   - 登录用户可调用；内部仅当超级管理员或同时具备 `law:read + review:read + workflow:read` 时返回数据，否则 200 空列表（不返回 403、不泄露）；始终按当前租户过滤；有读权限且 `update_id` 不存在 → 404。
   - `scope=active`：`open` 或已到提醒时间的 `snoozed`（`remind_at IS NULL OR remind_at <= now(UTC)`）；`scope=all` 含全部状态。返回 `{items, total}`，分页前总数；时间统一 UTC aware，排序 `created_at desc, id desc`。
3. `POST /api/v1/law/impact-notices/{notice_id}/action`
   - 权限 `law:read + review:read + workflow:write`；当前租户外/不存在 404；更新单已弃用/回滚、提示已撤回或终态（`review_scheduled` / `no_action`）→ 409。
   - 动作：`schedule_review`（备注可选，终态“已安排复查”）、`no_action`（去除空白后备注必填，否则 422，终态“无需处理”）、`snooze`（`remind_at` 必须晚于当前 UTC，否则 422，状态“稍后提醒”）。三种动作均写 `acted_by / acted_at / updated_at`，一次性处理，不修改原审查/结论/整改任务/更新单。
   - 写审计 `law_impact_notice_action`：只记元数据（notice/update/review/action/status/has_note/note_chars/remind_at），不写备注原文。

### 更新撤回/弃用联动

- 在更新单真正变为 `discarded` / `rolled_back` 的所有应用路径调用同一撤回 helper：
  - 会签驳回导致弃用（`approval_rejected`）；
  - 直接弃用（`discarded`）；
  - 直接回滚执行成功（`rolled_back`）；
  - 回滚会签达到阈值并执行成功（`countersign_rolled_back`）。
- 将**所有租户**中该更新单的 `open` / `snoozed` 提示改为 `withdrawn`，清空 `remind_at`、记录处理人/时间；终态 `review_scheduled` / `no_action` 保持不动；按受影响租户逐一写 `law_impact_notices_withdrawn` 审计（`update_id` / `law_code` / `reason` / `count`）；无提示的租户不写。
- 待会签回滚申请、取消回滚申请、首票未达阈值、会签通过等不触发撤回。
- 边界：撤回钩子位于 HTTP 路由层；绕过路由直接调用 `updates.py` 服务函数（脚本/后台服务）不会自动撤回（已记录为后续边界）。

### 前端

- `apps/web/src/lib/types.ts` / `api.ts`：新增 `LawImpactNotice*` 类型与 helper：`listLawImpactNotices`、`generateLawImpactNotices`、`actLawImpactNotice`。
- 法规页（`apps/web/src/app/law/page.tsx`）：
  - 既有 `LawUpdateImpactPanel` 增加 `canWrite` 属性；展开时分别加载影响清单和本更新单的全部提示（`scope=all`，各自错误隔离、防陈旧响应）。
  - 仅 `canWrite` 且更新单 `pending/applied` 且有精确受影响审查时显示“生成复查提示”；无影响项目、已弃用/回滚分别给出准确说明；重复生成展示“新建/更新/已存在/已处理跳过”反馈。
  - 新增提示状态列表：状态标签、法规/版本、审查链接、规则摘要、负责人（空则“未指定负责人”）、处理人/时间、提醒时间、备注；不在法规页提供动作按钮，提示到工作台处理；原“只读 · 不创建通知或待办”文案改为准确说明。
- 工作台收件箱（新 `apps/web/src/components/LawImpactNoticeInbox.tsx`，挂载于 `/new` 与 `/workbench` 的继续处理面板之后）：
  - 自动加载 `scope=active` 提示；无提示且无错误整组收起；加载安静；组内错误与重试；防陈旧响应；`aria-busy`/状态播报。
  - 展示状态、规则摘要、审查链接、负责人、关联整改任务数；超过显示条数时提示总数。
  - 每条提示独立处理：三种动作单选、备注/理由/未来提醒时间；无需处理理由空白时客户端禁用提交；稍后提醒转 ISO 且校验未来时间；提交中禁用防重复；成功后刷新 active 列表并显示状态提示，失败在条目内保留输入并显示服务端消息。
- 页面接入仅增加 `/new`、`/workbench` 的 import 与渲染各一处；不改变原“继续处理”逻辑。

## 2. 测试与验证

### 自动化

- 新增 `tests/test_law_impact_notices.py` **17 项**：迁移 head 与链；生成权限/不存在/弃用拒绝；按审查合并与规则/任务/负责人；重复生成的 created/refreshed/unchanged/skipped；只刷新 open/snoozed、不重开终态；列表读权限返回空、租户隔离、active/all、snoozed 到期/未来/空、update_id 404、分页与 total；动作权限/404/跨租户、三种动作与备注/时间校验、终态/撤回后 409、审计不含备注原文、不改其他业务表；会签驳回、弃用、直接回滚、回滚会签执行四条撤回路径及跨租户提示/审计；非撤回路径不误撤。
- `tests/test_law_corpus_updates_purge.py` 新增 1 项提示清理覆盖（共 7 项）；`tests/test_law_impact_notices.py` 与 purge 合并 24 passed（协作者复跑）。
- Lead 最终回归：
  - 7 个文件（notice、影响清单、law updates、purge、schema guard、health、rollback approval）**80 passed**；
  - 3 个迁移链文件（report snapshots、review citations、revision checks）**45 passed**；
  - 共 10 个文件 **125 passed**；`npx tsc --noEmit` 通过；`py_compile`、`ruff check` 通过；`check_changelog.py --mode all` 通过（见最终收尾）。
- 新增/修改迁移链后，所有 head 断言为 `0097_law_impact_notices`。

### 真实数据与浏览器

- **迁移与备份**：测试前备份 `var/backups/idca-before-law-impact-notices-migration-20261230T150056.db`（head 0096），真实库执行 `alembic upgrade head` 成功，head **0097**，随后备份 `var/backups/idca-before-law-impact-notices-uitest-20261230T150056.db` 作为测试后恢复基线（表存在、提示 0 条）。
- **真实样本**（全部通过真实接口）：
  - 上传 `P1B-复查提示-隐私政策.txt`（文档 `0df87cbd…`）并创建审查 `4c87b5d1…`（14 finding，含带 `idca-review-citation-v1` 快照的 CN-PIPL-17-004）；采纳该 finding，创建负责人为当前管理员 `lopei20020126@gmail.com` 的整改任务 `623099f4…`（open）。
  - 再上传 `P1B-复查提示-隐私政策-补充稿.txt`（文档 `48184b4e…`）并创建审查 `8e93520f…`（含同一规则带快照 finding，无任务/负责人）。
  - 提交 PIPL 更新单 `c1dd8949…`：`2026.12.2 → 2026.12.30-notice-test`，只修改第十七条（`diff.updated`），`approvers=[]`，pending。`GET /impact` 返回 2 个受影响审查、2 条结论、1 个关联整改任务、1 个未关闭任务。
- **真实 Chrome（Headless，登录态，1464×940）**：
  1. `/law`：展开受影响历史工作面板 → 点击“生成复查提示” → 创建 2 条提示（“新建 2 · 更新 0 · 已存在 0 · 已处理跳过 0”），显示负责人（已采纳审查对应邮箱）与未指定负责人、规则摘要与版本；再次点击 → “复查提示已存在，未重复创建：新建 0 · 更新 0 · 已存在 2 · 已处理跳过 0”。无控制台错误。数据库/接口始终只有 2 条。
  2. `/new`：收件箱显示 2 条待处理。对审查 `4c87b5d1…` 对应提示选择“稍后提醒”，填写未来时间 `2027-01-02T10:00`（本地）与备注并确认：卡片即时移除，另一条保留；接口返回 `status=snoozed`、`remind_at=2027-01-02T02:00:00Z`、`acted_by` 正确，active 仅剩补充稿。
  3. 通过数据库将 snoozed 提示的 `remind_at` 调到过去以模拟时间流逝（仅测试时间推进，不是产品逻辑绕过）；刷新 `/new` 后提示重新出现并标为“稍后提醒（已到期）”，显示原备注与提醒时间。
  4. 对该提示选择“无需处理”：理由为空时“确认无需处理”按钮禁用；填写理由后按钮可用，提交成功，卡片移除；接口返回 `status=no_action`、备注、`acted_by=lopei20020126@gmail.com`、`acted_at` 为 UTC 时间。active 仅剩补充稿。
  5. 通过真实 `POST /updates/{id}/discard` 弃用更新单：`status=discarded`；补充稿提示变为 `withdrawn`，已处理提示保持 `no_action`；active 总数 0；对已撤回提示再动作返回 **409**；`review 4c87b5d1…` 仍 completed，整改任务 `623099f4…` 仍 open、负责人未变；审计新增 `law_impact_notices_generated` 1 次、`law_impact_notice_action` 2 次、`law_impact_notices_withdrawn` 1 次（reason=discarded，count=1）。
  6. 刷新 `/law` 展开面板：生成按钮已不存在，显示“更新单已弃用，不能再生成复查提示；已有提示保留可查看”；列表显示“已撤回”和“无需处理（含备注与处理人/时间）”。刷新 `/new`：收件箱标题不渲染（无 active 提示），继续处理面板仍正常；无控制台错误。
- **清理与恢复**：从迁移后备份恢复；删除两个测试文档存储目录、关闭 Chrome、删除 `var/_ui-token.txt`。最终真实库：文档 12 / 审查 12 / finding 190 / 整改任务 2 / 法规更新单 0 / 复查提示 0；head 0097。测试准备阶段生成的两份文档、审查、任务、更新单及审计记录已随恢复移除。

## 3. 文件与回滚

- 后端：`src/idca/platform/models.py`、`alembic/versions/0097_law_impact_notices.py`、`src/idca/domains/law/impact_notices.py`、`src/idca/domains/law/retention.py`、`src/idca/api/routers/law.py`、`src/idca/api/schemas.py`、`src/idca/api/deps.py`。
- 测试：`tests/test_law_impact_notices.py`、`tests/test_law_corpus_updates_purge.py`、`tests/test_report_snapshots.py`、`tests/test_review_citations.py`、`tests/test_revision_checks.py`。
- 前端：`apps/web/src/lib/types.ts`、`api.ts`、`apps/web/src/app/law/page.tsx`、`apps/web/src/components/LawImpactNoticeInbox.tsx`、`apps/web/src/app/new/page.tsx`、`apps/web/src/app/workbench/page.tsx`。
- 文档/版本：本 CR、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 回滚：迁移 0097 可 `downgrade 0096` 删表；代码/文档按上述文件还原。真实库当前已升级到 0097、提示表为空；测试数据已清理。工作区有并行未提交改动，本次未单独 git commit/push。

## 4. 边界与后续

- **仅精确匹配**：提示只由更新单变更条号与审查时引用快照精确匹配产生；关键词/法规名称“可能相关”仍不纳入，也未在 UI 折叠展示，后续作为 P1-B 第三阶段。
- **站内提示**：“稍后提醒”只在到期后重新出现在工作台 active 列表，不发送邮件/站外通知，也没有后台定时推送；收件箱仅在挂载、重试和动作成功后加载，不做轮询。
- **责任人口径**：`assignee_emails` 仅展示关联整改任务负责人；提示在租户内共享，任何同时具备 `law:read + review:read + workflow:write` 的成员均可处理，未强制要求操作者属于 assignee。未指派任务/审查的提示仍可由有权限成员处理。
- **终态与重开**：安排复查、无需处理均为一次性终态，不提供重开/改判；已弃用或回滚的更新单不能重新生成；`snoozed` 可刷新但不可被生成重开为 open。
- **撤回覆盖**：四条 HTTP 状态变更路径已覆盖并有测试；绕过 HTTP 直接调用服务函数不会触发撤回。更新单留存清理已补显式删除提示；审查/文档删除依赖数据库 CASCADE 或既有清理逻辑，本轮未另加应用层清理。
- **规则清单关系**：影响清单、复查提示与只读预览共用同一更新单与同一精确引用快照匹配；审批侧 `affected_rules` 仍由规则显式引用计算，尚未把提示清单改为直接消费该结果；两者严格同源留待后续。
- **分页/规模**：法规页提示列表固定取前 50 条，收件箱取前 20 条并显示总数，无分页控件/轮询/大租户限流；跨租户撤回为全表按 update_id 查询，本轮未测量大租户性能。
- **验证环境**：SQLite 实际迁移、升级/降级与真实浏览器验证；PostgreSQL 仅离线 DDL/迁移测试，未做真实 PostgreSQL/多浏览器/屏幕阅读器验证；未包含“可能相关”关键词、邮件通知与 5 人试点指标。
