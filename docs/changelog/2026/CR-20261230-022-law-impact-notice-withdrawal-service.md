# CR-20261230-022 · P1-B：法规更新提示撤回下沉服务层（CLI/后台路径一致）

## 元信息

| CR 编号 | CR-20261230-022 |
| --- | --- |
| 项目版本 | v0.399.0 → v0.400.0 |
| 变更类型 | fix / refactor（法规更新单终态迁移时，复查提示撤回从 HTTP 路由下沉到 update service；无迁移、无 API/UI 结构变化） |
| 日期 | 2026-12-30 |
| 责任人 | A（复核、版本/文档与回归；协作者 law-withdraw-service） |
| 关联 CR | CR-20261230-013（精确复查提示闭环）、CR-20261230-010（法规更新影响只读清单），交接计划 P1-B §4.2.3「撤回钩子只在 HTTP 路由层」 |
| Git commit | 见包含此文件的提交 |

## 问题与目标

既有 P1-B 精确复查提示在更新单被**真正弃用或回滚**时，跨租户把 open/snoozed 提示改为 withdrawn 并逐租户审计；但此前只在 `api/routers/law.py` 的四个 HTTP 路由里显式调用 `withdraw_update_notices`。服务函数 `discard_update / decide_approval / request_rollback / decide_rollback / rollback_update` 本身不撤回，导致：

- `scripts/diff_law_corpus.py` 的 CLI `_discard` 直接调用 `update_service.discard_update`（不经过 HTTP）时，未处理提示不会撤回、也不会写撤回审计；
- 未来后台任务/定时任务直接调用服务函数也会有同样不一致；路由层重复承担业务联动职责。

本 CR 把撤回与审计统一放到 update service 的终态迁移提交之后，使所有调用方（HTTP、CLI、后台）行为一致，同时保持 HTTP 语义、返回值和事件计数不变。

**范围边界**：不改数据库模型/迁移（head 仍 0099）、不改 API 响应结构/状态码/权限、不改前端、不改脚本逻辑（脚本无需改即自动获得撤回）。不处理“可能相关”折叠、站外通知、规则清单与提示同源、大租户分页/限流、条号之一/之二解析、Action 权限限制或任务级深链等 P1-B 剩余项。

## 实现

### 服务层（`src/idca/domains/law/updates.py`）

- 新增 `_withdraw_notices_after_terminal(session, item, *, reason, actor_email="", actor_id="", context=None)`：在更新单终态提交并 refresh 之后调用 `notice_service.withdraw_update_notices`；使用函数内局部导入 `impact_notices` 避免循环（`impact_notices → impact → updates`）。`updates.py` 顶层只新增 `AuditContext` 导入，不破坏模块加载。
- 服务层统一接手点：
  - `decide_approval`：仅在 `action == "reject"` 且更新单实际变为 `discarded` 时撤回，reason `REASON_APPROVAL_REJECTED`；通过/其他分支不触发。
  - `rollback_update`：唯一的回滚撤回点；默认 `REASON_ROLLED_BACK`，可由调用方传入 `reason`。`request_rollback`（无会签人立即执行）与 `decide_rollback`（达到阈值后执行）都委托它并传入各自 reason（`REASON_ROLLED_BACK` / `REASON_COUNTERSIGN_ROLLED_BACK`），自身不再重复撤回；仅申请回滚待会签、驳回、取消、未达阈值、前置校验失败均不触达撤回。
  - `discard_update`：终态 `discarded` 提交后撤回，reason `REASON_DISCARDED`。
  - `decide_rollback` 把 `rollback_requested_at=None` 提前到调用 `rollback_update` 前，使待会签申请清空与 rolled_back 状态在同一事务提交（最终语义与原实现等价；撤回仍在该提交之后）。
- 五个服务函数增加可选 keyword 参数 `actor_id` / `context`（`discard_update` 另加 `actor_email`，`rollback_update` 可传 `reason`），旧签名调用保持兼容；HTTP 路由传入操作者与请求审计上下文，CLI/后台不传时使用既有默认（撤回操作人 `system`、actor_email 为空、无 trace_id）。
- 撤回幂等：`withdraw_update_notices` 只处理 open/snoozed，终态（review_scheduled/no_action）与已撤回不变，重复调用返回 0 且不写审计；撤回审计 detail 仅包含 update_id/law_code/reason/count（带请求 context 时按既有机制追加 trace_id 等），不写备注或更新单说明原文。

### HTTP 路由（`src/idca/api/routers/law.py`）

- 删除四处显式 `notice_service.withdraw_update_notices` 调用（会签驳回致 discarded、回滚执行、回滚会签通过后执行、弃用），由服务层统一处理，保证 API 路径每个受影响租户的撤回审计恰好一条、不重复。
- 路由向服务传入 `actor_email`（discard 新增）、`actor_id` 与 `context=audit_context(request)`；响应模型、状态码、权限依赖、主业务审计（如 `law_corpus_update_discarded` 等）与既有行为不变。

### CLI/脚本路径

- `scripts/diff_law_corpus.py::_discard` 无需修改：直接调用 `update_service.discard_update(session, item, note=...)` 现在会在终态提交后自动撤回提示并写逐租户审计（默认 `system` 操作人）；回归测试覆盖该实际调用方式。

### 失败与事务语义

- 撤回发生在终态提交之后。若撤回本身抛出数据库异常，异常向上传播（HTTP 500 / CLI 非零退出），更新单已为 discarded/rolled_back、提示可保持未撤回，需重试或人工处理；与此前 HTTP 路由在服务提交后调用时一致，不新增自动补偿/重试。
- `withdraw_update_notices` 会 commit；当前所有调用方都在主状态提交后进入撤回，不存在未提交的主状态丢失问题。未来若调用方在 session 携带无关未提交变更，应避免在撤回前混用（已在代码注释/CR 风险中记录）。

## 验证

- 新增 `tests/test_law_impact_withdrawal_service.py` **16 项**：服务层（不经 HTTP）弃用撤回含 actor/context；脚本 `_discard` 实际调用路径；`rollback_update` 直接调用；`request_rollback` 立即执行/仅申请；`decide_rollback` 批准/拒绝/取消/未达阈值/达阈值/前置校验失败；`decide_approval` 驳回/通过；幂等与重复调用不重复审计；四个 HTTP 路由 trace_id 与每租户恰好一条撤回审计、主审计一条；无提示不写审计；403 不撤回；跨三租户；终态保留、open/snoozed 撤回、remind_at 清空、原备注保留、不泄露备注。
- Lead 复跑新增 + `tests/test_law_impact_notices.py` + `tests/test_law_updates.py` + `tests/test_law_rollback_approval.py` + `tests/test_law_update_impact.py`：**85 passed, 1 warning in 51.14s**；`ruff check` 三个改动文件通过；`py_compile` 通过。
- 协作者额外回归 `tests/test_approval_groups.py` + `tests/test_settings_law_approvers.py` + `tests/test_law_structured_diff.py`：22 passed。
- 完整后端测试套件（v0.400.0 源码状态、后台运行）：{{FULL_SUITE_RESULT}}。
- 数据清单 v0.400.0 重新 `--generate/--check`（28/28）；`check_changelog.py --mode all` 通过；无迁移（head `0099_revision_finding_dispositions`）；真实库仅只读/未写入，未启停共享服务进行真实数据验证（本轮为服务层逻辑，HTTP 回归由测试覆盖）。

## 未覆盖风险与后续

1. 撤回失败（数据库异常）发生在终态提交之后，无自动重试或补偿任务；极端情况下更新单已终态而提示仍 open，需重试/人工处理（旧 HTTP 语义相同）。
2. `withdraw_update_notices` 会 commit；当前服务调用点都在主提交之后，若未来有调用方在 session 携带无关未提交变更，需重构为同事务/显式分段。
3. CLI/后台默认撤回操作人为 `system`、撤回审计 actor_email 为空、无请求 trace_id；如需具名运维账号/脚本标识可后续在 CLI 传入。
4. 仅 SQLite 测试库验证，未在真实 PostgreSQL 跑事务/并发双撤；重复撤回按逻辑幂等并有测试，但未做并发压测。
5. P1-B 剩余仍待产品/排期：关键词“可能相关”只读折叠、站外通知投递、规则清单与提示严格同源、大租户分页/限流、条号“之一/之二”解析、Action 按负责人限制、任务级深链；Phase 4、Phase 2 剩余、Phase 5 5 人试点/模块拆分同样待续。
