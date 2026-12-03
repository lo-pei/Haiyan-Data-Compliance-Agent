# CR-20261203-085 · 复核决策历史与审查页时间线

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-085 |
| 项目版本 | v0.52.0 → v0.53.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261202-053（批量复核，留下「复核只保留最后一次结论」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

复核结论此前只落在 `findings.status / decision_note / decided_by / decided_at` 四个字段上：同一风险项被再次采纳或驳回时，上一次的意见与操作者被直接覆盖。批量复核更进一步——一次操作会把所选风险项的原意见全部盖掉，且无任何记录说明「谁在什么时候改成了什么」。

对合规场景这是可追溯性缺口：客户复盘「这条风险为什么最终被驳回」时，只剩下最后一句意见。本条新增独立的复核历史表，每次决策追加一行，并补读取接口与审查页时间线。

## 2. 变更内容

**2.1 数据模型与迁移（0023）**

[models.py](../../../src/idca/platform/models.py) 新增 `FindingDecision`：

| 字段 | 说明 |
| --- | --- |
| `tenant_id` / `review_id` / `finding_id` | 租户与定位；`review_id` 外键级联删除，`finding_id` **不设外键**（重跑会重建风险项） |
| `rule_id` / `rule_name` | 规则快照，风险项被重建后历史仍可读 |
| `decision` / `note` | 本次结论与意见 |
| `actor_id` / `actor_email` | 操作者快照（用户改名或停用不影响历史） |
| `created_at` | 决策时间，显式写入微秒级时间 |

[migration 0023](../../../alembic/versions/0023_finding_decisions.py)：建表 + 三个索引（tenant/review/finding），`down_revision = 0022_source_alert_ack`。

**2.2 服务层**

[service.py](../../../src/idca/domains/reviews/service.py)：

- `decide` / `decide_many` 新增 `user_email` 参数，在更新 `Finding` 当前状态的同时各追加一行 `FindingDecision`；
- 单条决策显式写 `created_at=now`：SQLite 服务端默认值只到秒，同秒两次决策排序不稳定（联调时实际复现）；
- 新增 `list_decisions(tenant_id, review_id, limit, offset)`：先校验审查归属，再按 `created_at desc, id desc` 分页。

**2.3 接口**

- `POST /api/v1/findings/{id}/decisions` 与 `POST /api/v1/reviews/{id}/decisions` 透传操作者邮箱；
- 新增 `GET /api/v1/reviews/{id}/decisions`（`review:read`），返回 `{items,total,limit,offset}`，默认 50 条、上限 200。

**2.4 前端**

[reviews/[id]/page.tsx](../../../apps/web/src/app/reviews/[id]/page.tsx)：底部新增「复核记录」区块，展示时间、规则、结论、意见、操作者；宽屏用表格、`sm` 以下切换为卡片列表（首版表格在 390 宽把规则列挤成每行两个字，已改）；采纳/驳回与批量复核成功后自动刷新。

**2.5 归档与留存**

- [archive.py](../../../src/idca/domains/reviews/archive.py)：归档记录新增 `decisions`，复核轨迹随审查一起留档；
- [retention.py](../../../src/idca/domains/reviews/retention.py)：清理时显式删除 `finding_decisions`，与风险项/证据同序。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`domains/reviews/{service,archive,retention}.py`、`api/{schemas,routers/findings,routers/reviews}.py`、`apps/web` |
| 接口 API | 是 | 新增 GET 复核历史；两个决策接口行为不变（多写一行历史） |
| 数据模型/迁移 | 是 | 新表 `finding_decisions`，迁移 0023；本机 `var/idca.db` 已升级 |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移即可 |
| 权限/安全 | 是 | 历史按租户隔离，读取需 `review:read`；操作者邮箱属个人信息，随审查留存策略清理 |

## 4. 兼容性与迁移

- 迁移只新增表，不回填历史：升级前已发生的复核没有历史行，`Finding` 字段仍是当前状态（首次决策后即开始累积）；
- 决策接口响应不变，前端老版本不受影响；
- 重跑审查会删除旧风险项与证据，但历史行保留（`finding_id` 无外键），按 `rule_id` 快照仍可读；
- 审查留存清理时会一并删除历史；需要长期留存的用归档文件（含 `decisions`）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**234 passed + 6 skipped**（基线 228 + 5 项决策历史 + 1 项归档含历史）；
- `ruff check src tests alembic scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic upgrade head` + `alembic check`：升级到 0023，无漂移。

**5.2 新增用例**

| 用例 | 断言 |
| --- | --- |
| `test_single_decision_appends_history` | 连续两次决策后历史 2 条、倒序、意见与操作者正确、规则快照正确 |
| `test_batch_decision_appends_one_row_per_finding` | 批量 2 条风险项各写一行，意见一致 |
| `test_decisions_are_tenant_scoped` | 跨租户读取 404、跨租户决策 404 |
| `test_unknown_review_returns_404` | 不存在的审查 404 |
| `test_history_survives_finding_rebuild` | 直接重跑审查重建风险项后，历史仍在且 `finding_id` 保持原值 |
| `test_archive_contains_decision_history` | 归档文件含 `decisions`，删除时历史行一并清理 |

**5.3 浏览器实测（临时实例 8011 + 前端 3100，独立库）**

- 造 1 次采纳 + 1 次驳回后，审查页「复核记录」显示 2 条、最新在前、规则/结论/意见/操作者齐全；
- 1440 / 1280 / 1024 / 768 / 390 五档 `scrollWidth` 均未超 `clientWidth`；
- 首版在 390 宽表格挤压（规则每行两字），改为 `sm` 以下卡片列表后复测正常；
- 控制台仅登录前 `/auth/me` 401（既有行为）。

## 6. 回滚方案

1. 代码层：`git revert <本 CR 提交>`，接口与页面恢复；
2. 数据层：`alembic downgrade 0022_source_alert_ack` 删除 `finding_decisions`（历史不可恢复，建议先导出）；
3. `Finding` 上的当前状态不受影响，回滚后复核功能照常。

## 7. 遗留与下一步

- 页面只展示最近 20 条，无分页、按风险项筛选与「恢复到此版本」；
- 升级前的决策没有历史；如需补齐只能从审计 `finding_decided` 事件反推（缺 `rule_name` 快照）；
- 批量复核的意见是同一句，无法逐条备注；
- 历史随审查留存清理删除，长期留存依赖归档文件与冷备。

## 8. 决策记录

- **独立表而不是给 `findings` 加版本号**：风险项会被重跑重建，历史必须与风险项解耦；独立表还能按审查整体导出与归档；
- **`finding_id` 不设外键**：外键会把历史随风险项删除，恰好丢掉要追溯的内容；用 `rule_id/rule_name` 快照保证可读；
- **操作者存邮箱快照**：复核人可能被停用或改名，历史要回答「当时是谁」，不能靠 join 当前用户表；
- **显式写 `created_at`**：SQLite 服务端默认值精度只到秒，同秒两次决策按 id 兜底会乱序（联调实测），改由应用写入微秒时间；
- **窄屏改卡片列表**：表格在 390 宽挤压到不可读，改为 `sm` 以下卡片、以上表格，避免横向滚动。
