# CR-20270101-001 · P1-B：复查提示动作按负责人限制

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20270101-001 |
| 项目版本 | v0.407.23 → v0.407.24 |
| 变更类型 | fix（权限边界收紧，补齐 P1-B 遗留项「Action 按负责人限制」） |
| 日期 | 2027-01-01 |
| 责任人 | A（法规影响闭环维护） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261230-013（复查提示与负责人动作实现，当时明确「未强制要求操作者属于 assignee」）、CR-20261231-024（记录 P1-B 余项）、CR-20261231-025/026（同批次前置改动） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

P1-B 的规定是「**负责人**可『安排复查 / 无需处理并说明理由 / 稍后提醒』」，但 CR-20261230-013 落地时只做了权限校验：任何同时具备 `law:read + review:read + workflow:write` 的成员都能处理复查提示（CR-013 §7 已把「未强制要求操作者属于 assignee」列为遗留）。结果是没有任何整改任务负责人的人也能替负责人结掉提示（标记「无需处理」即终态、一次性、不可重开），与「负责人决定」的流程设计不一致。

工作台收件箱同样不区分查看者与他人：非负责人看到的处理表单与负责人完全一样，填完提交才失败。

## 2. 变更内容

### 2.1 服务层：`src/idca/domains/law/impact_notices.py`

- 新增两个纯函数：
  - `notice_assignees(notice)`：提示的负责人邮箱列表（去首尾空白、跳过空值，保持存储顺序）。
  - `is_notice_assignee(notice, email)`：操作者邮箱是否属于负责人（大小写与首尾空白不敏感）。
- `act_on_notice(...)` 新增参数 `actor_is_superuser: bool = False`，在状态冲突（409）检查之后、动作/入参校验（422）之前加负责人限制：
  - `assignee_emails` 非空 且 非超级管理员 且 操作者不是负责人 → `ForbiddenError`（403，code 1005，文案「仅复查提示的负责人可处理该提示」）。
  - `assignee_emails` 为空（无关联整改任务或任务未填负责人）→ 保持原行为：具备三项权限的成员可处理。
  - 超级管理员与既有 `require()` 的放行口径一致，不受负责人限制。
- 模块与函数 docstring 同步说明动作限制。

### 2.2 路由：`src/idca/api/routers/law.py`

`POST /law/impact-notices/{notice_id}/action` 把 `user.is_superuser` 传给 `act_on_notice`，并在 docstring 写明「指定负责人时仅负责人或超级管理员可执行，其余 403；未指定负责人时由具备权限的成员处理」。接口路径、请求体、响应结构均不变。

### 2.3 前端：`apps/web/src/components/LawImpactNoticeInbox.tsx`

- `NoticeCard` 用 `getUser()` 取当前账号的 `email` 与 `is_superuser`，与后端同一规则计算 `canAct`：`assignee_emails` 为空，或当前账号是超级管理员，或邮箱大小写不敏感命中负责人列表。
- `canAct === false` 时不渲染「处理这条提示」表单，改为静态说明：「仅负责人可处理本提示；当前账号可查看内容，处理结论需由负责人提交。」避免非负责人填写完整表单后才被 403 拒绝；后端仍是强制校验点。

### 2.4 测试：`tests/test_law_impact_notices.py`

- 新增 `test_action_restricted_to_assignees_with_superuser_and_empty_fallback`：
  - 提示负责人为 `["Owner@idca.local", " owner2@idca.local "]` 时，有权限的 `reviewer@idca.local` 动作 → **403**、提示状态/操作人/备注不变、不写动作审计；
  - 邮箱 `owner2@idca.local` 的自建角色账号（带三项权限）动作 → **200**，证明负责人匹配大小写与首尾空白不敏感；
  - 超级管理员（`is_superuser=True`，无角色）对另一条带负责人的提示动作 → **200**；
  - 负责人为空的提示，`reviewer@idca.local` 动作 → **200**（未指定负责人回退为有权限成员处理）。
- 修正两处复用既有行为的用例数据，使其操作者即负责人：
  - `test_generate_idempotent_refresh_and_terminal_skip`：四个任务的 `owner_email` 改为 `reviewer@idca.local`（原本由 reviewer 执行 snooze / schedule_review / no_action；刷新时新增的 `owner-new@idca.local` 仍用于验证负责人字段刷新）；
  - `test_action_schedule_no_action_audit_and_no_side_effects`：`n_sched` 的任务负责人与 `assignee_emails` 改为 `reviewer@idca.local`，断言随之更新。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/domains/law/impact_notices.py`、`src/idca/api/routers/law.py`、`apps/web/src/components/LawImpactNoticeInbox.tsx` |
| 接口 API | 是（仅行为） | 路径/请求/响应结构不变；带负责人的提示被非负责人动作时由 200 变为 403 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes`；不改表结构，`assignee_emails` 仍按关联整改任务 `owner_email` 派生刷新 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是 | 收紧动作权限：负责人限制在服务层生效（CLI/后台/HTTP 同口径）；超级管理员放行；未指定负责人时回退为原有权限校验 |
| 审计 | 否 | 事件名与字段不变；被 403 拒绝的请求不写审计（与权限不足一致） |

## 4. 兼容性与迁移

- **行为变化**：对「指定了负责人（`assignee_emails` 非空）」的提示，非负责人（即使有 `law:read + review:read + workflow:write`）再动作会得到 403；此前是 200。未指定负责人的提示不受影响。
- **不破坏既有数据**：提示状态、备注、操作人不变；`assignee_emails` 的派生口径仍是关联整改任务 `owner_email`（去重保序、跳过空白），无迁移。
- **操作面**：工作台收件箱对非负责人隐藏处理表单；如果负责人邮箱没有对应账号，仍可由超级管理员处理（与权限放行口径一致）——列入 §7 关注项。
- **回滚**：`git checkout -- src/idca/domains/law/impact_notices.py src/idca/api/routers/law.py apps/web/src/components/LawImpactNoticeInbox.tsx tests/test_law_impact_notices.py`。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 本批定向测试（新增 + 修正 2 个用例） | `pytest tests/test_law_impact_notices.py -q -k "restricted or schedule_no_action or idempotent or action_permissions"` | **4 passed**（9.55s） |
| 复查提示整文件 | `pytest tests/test_law_impact_notices.py -q` | **18 passed**（29.33s，含 0097 迁移往返与离线 DDL） |
| 静态检查 | `ruff check src/idca/domains/law/impact_notices.py src/idca/api/routers/law.py tests/test_law_impact_notices.py` | All checks passed |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | exit 0 |
| 全量回归 | `pytest tests -q` | **1286 passed / 6 skipped，exit 0**（720.71s；较上批 1285 增加 1 条新增用例） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 通过（版本 0.407.24、head 0101） |

未覆盖：真实浏览器点击验证（非负责人隐藏表单、负责人仍可提交）未做，仅做类型检查；`test_generate_idempotent_refresh_and_terminal_skip` 中任务负责人改为 reviewer 后，负责人去重/排序的断言仍由 `test_generate_merges_per_review_and_matches_impact` 覆盖（未删减）。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/law/impact_notices.py src/idca/api/routers/law.py apps/web/src/components/LawImpactNoticeInbox.tsx tests/test_law_impact_notices.py`。
2. 版本与记录：四处版本号回退到 `0.407.23`，删除本 CR 与 `docs/changelog/2027/` 目录（若为空），回退变更索引行、`STATE.md`、计划书对应段落，重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤（无迁移、无数据变更）。

## 7. 遗留与下一步

- **P1-B 余项**：站外通知投递（需产品确认渠道、收件人与隐私边界）、大租户限流（收件箱与影响面板的频控阈值未定）。
- **负责人邮箱无账号的场景**：`owner_email` 是自由文本，若负责人邮箱在租户内没有账号，普通成员不能处理该提示，只能由超级管理员兜底；后续可在提示上展示「负责人无对应账号」提示或允许管理员转派。
- **列表可见性**：提示目前仍在租户内共享可见（与之前一致），本批只限制「处理」不限制「查看」；若产品要求收件箱只展示本人负责的提示，需另行确认。
- **P1-A 余项**：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏稿试点。
- 真实 PostgreSQL 与 RLS 扩表仍待环境（见 CR-20261231-025 §7）。

## 8. 决策记录

1. **限制在服务层而非仅在路由**：`act_on_notice` 是提示动作的唯一写入口，把校验放服务层可保证 HTTP 之外的调用方（脚本/测试/后续 CLI）同一口径；路由只补传 `user.is_superuser`。
2. **超级管理员放行**：与 `deps.require()` 的既有 `if user.is_superuser: return user` 一致，避免测试与运维场景被新规则卡住；普通租户成员（含租户管理员角色）不放行，保证「按负责人限制」是真的。
3. **未指定负责人回退为权限校验，而不是禁止所有人**：没有关联整改任务或任务未填负责人时若也拒绝，提示会无人能清（`owner_email` 可空）；延续 CR-013 已记录的口径「未指派任务/审查的提示仍可由有权限成员处理」。测试 `test_action_snooze_...` 等既有空负责人场景也因此不需要改造。
4. **409 先于 403**：更新单已弃用/回滚、提示已终态/已撤回时先返回状态冲突，保持既有端到端错误语义（如 `test_discard_withdraws_notices_across_tenants_and_audits` 断言已撤回提示动作返回 409）；403 只在提示仍可处理时触发。
5. **前端按同一规则隐藏表单，而不是等 403 再提示**：非负责人看到可填写的表单却在提交时被拒是糟糕的体验；前端只是体验层，后端仍强制校验，二者共用「负责人非空时仅负责人/超级管理员」这一条规则。
6. **不加 `can_act` 响应字段**：现有测试对提示载荷字段集合有精确断言，且前端本地即可用 `getUser()` 与 `assignee_emails` 判定，避免一次只为 UI 的契约扩张；如以后多端需要，可再加。
