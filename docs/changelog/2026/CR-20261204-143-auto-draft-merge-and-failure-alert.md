# CR-20261204-143 · 自动建单的跨来源合并与失败告警

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-143 |
| 项目版本 | v0.105.0 → v0.106.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源监听） |
| 关联里程碑 | M2 试点准备（法规来源监听可持续运营） |
| 关联 CR | CR-20261204-134（自动建单）、CR-20261204-139 / 140（退避抖动）、CR-20261204-142（多副本巡检错峰） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

`IDCA_LAW_WATCH_AUTO_DRAFT` 开启后，来源内容变化会按最新抓取自动生成 `pending`
更新单（CR-134）。两个问题在实际使用中暴露出来：

1. **同一法规挂多个来源时草稿互相覆盖**：监管部门、人大、地方政府等站点常同时
   监听同一部法规（`(law_code, url)` 唯一），每个来源各建一张待审单。人工合单要在
   几张单之间来回对照，且后建的单应用时会与先应用的修订互相覆盖。
2. **建单失败静默丢失**：自动建单的异常被 `except` 吞掉只留一条应用日志；而一次内容
   变化只触发一次建单尝试（指纹已推进，下一轮不再判变化），失败即意味着这次变化永远
   没有草稿，管理端不会知道。

因此本 CR 补上：同法规下未动过会签的自动草稿**跨来源合并**成一张待审单；建单失败时
按既有告警通道推一次 `law_source_draft_failed`，提示人工补建。

## 2. 变更内容

- `domains/law/watch.py`：
  - `maybe_draft_corpus_update` 的自动建单 payload 新增 `auto_draft: true` 标记与
    `watch_sources` 来源清单（来源 ID、URL、内容指纹），作为合并识别依据；
  - 新增 `_pending_auto_draft`：同法规下最新一张 `pending`、payload 带 `auto_draft`
    标记、且会签行全部仍是 `pending`（无任何通过/驳回动作）的更新单；
  - 新增 `_merge_pending_auto_draft`：把本来源的条文并入上述草稿后再调
    `updates.preview_update` 用最新条文表重算 `diff` 与 `affected_rules`，来源仍记录
    本次去重签名并指向合并后的更新单；审计 `law_source_draft_merged`（新增条号数、
    替换条号数、冲突条号、变化条号）。合并语义：
    - 条号相同、正文一致：跳过；
    - 草稿里还是现行原文（没被别的来源改过）：换用本来源的修订；
    - 本来源页还是现行原文（尚未同步修订）：保留草稿里已有的修订；
    - 两边都是各自的修订且不一致：保留先到版本，冲突条号写进更新单备注供人工核对，
      不静默覆盖；
    - 人工提交的更新单（无 `auto_draft` 标记）永不参与合并；已有会签动作的草稿不再
      改内容，后续来源按新单处理；
  - 合并或建单出现异常时调用新增的 `notify_draft_failure`：按法规告警通道
    （`IDCA_LAW_WATCH_ALERT_WEBHOOK_URL` / SMTP 收件人）各发一次
    `law_source_draft_failed`，并各落一条 `alert_deliveries` 投递记录（失败可被
    `scripts/retry_alert_deliveries.py` 重投）；未配置通道时静默，来源状态与巡检不受影响。
- `domains/law/alerts.py`：新增 `EVENT_DRAFT_FAILED` 与
  `build_draft_failure_payload`（来源信息、内容指纹、变化条号、截断 500 字符的错误
  摘要，不含正文）。
- 测试：`tests/test_law_watch.py` 新增 3 项（跨来源合并、冲突保留先到版本、人工单
  不参与合并）；`tests/test_law_watch_alerts.py` 新增 2 项（失败载荷构造、建单失败
  告警与投递记录）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/watch.py`、`domains/law/alerts.py` |
| 前端页面 | 否 | 合并结果即普通的待审更新单，`/law` 页面无需改动 |
| 接口 API | 否 | 无接口变化 |
| 数据模型/迁移 | 否 | 标记存在既有 `payload` JSON 里，无新迁移 |
| 配置/环境变量 | 否 | 复用 `IDCA_LAW_WATCH_AUTO_DRAFT` 与既有告警通道配置 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 开启自动建单的部署无需调整 |
| 权限/安全 | 否 | 告警载荷只带来源与错误摘要，不记正文 |

## 4. 兼容性与迁移

- 纯增量：未开启自动建单时行为不变；开启后第一次变化仍按原逻辑建单，只是 payload
  多了两个键（`normalize_corpus` 忽略未知顶层键，应用不受影响）；
- 本 CR 之前已存在的待审自动草稿没有 `auto_draft` 标记，不参与合并（后续来源按新单
  处理），不影响其正常应用/弃用；
- 告警复用既有通道与投递记录，未配置 Webhook/SMTP 时静默（与抓取失败告警一致）；
- 无数据库变更，升级/回滚都不需要数据操作。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**451 passed + 6 skipped**（新增 5 条）；
- `tests/test_law_watch.py tests/test_law_watch_alerts.py tests/test_law_watch_segments.py tests/test_watch_stagger.py`：**41 passed**；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无新迁移）；
- 前端无变更，未跑 typecheck。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_auto_draft_merges_pending_update_across_sources` | 两个来源的变化并入同一张待审草稿：两边修订都在、diff 重算、来源清单含两个来源、备注记录合并、同法规只有一张待审单 |
| `test_auto_draft_merge_conflict_keeps_first_text` | 两个来源对同一条号给出不同修订：保留先到版本，冲突条号写进备注 |
| `test_auto_draft_does_not_merge_into_human_update` | 人工更新单不参与合并：自动建单另起一张，人工单内容原样保留 |
| `test_build_draft_failure_payload_contains_error_summary` | 失败载荷事件名、来源信息、变化条号正确，错误摘要截断到 500 字符 |
| `test_auto_draft_failure_alerts_and_records_delivery` | 建单抛异常时推 `law_source_draft_failed` 并落 `sent` 投递记录；来源状态与 `draft_update_id` 不受影响 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API；
2. 已生成的合并草稿是普通待审单，可照常应用或弃用，无需数据修复；
3. 已发出的 `law_source_draft_failed` 投递记录保留即可（仅历史信息）；
4. 无需数据库操作。

## 7. 遗留与下一步

- 逐字 diff 仍未做（需要存储口径设计与迁移），合并只能按条号先到先得，不能按版本
  时间选择「更新的来源」；
- 合并只在建单时发生一次：草稿建好后来源再变化会走新签名、并入同一张未会签草稿，
  但若草稿已有会签动作则新建单，会签人需自行对照旧单；
- 建单失败不自动重试（指纹已推进），需人工补建或等来源再次变化；
- 失败告警按事件推送、不跨阈值去重：同一来源连续多次变化各自失败才会各推一次
  （一次内容变化只建单一次，实际不会刷屏）。

## 8. 决策记录

- **用 payload 标记而不是新列**：`auto_draft` 与 `watch_sources` 存 JSON，避免为合并
  加迁移；人工单天然没有标记，隔离规则简单可靠；
- **只并入未动过会签的草稿**：已有通过/驳回动作的单据再改内容会让会签人面对无声
  变化的版本，宁可新建单；
- **条号冲突保留先到版本**：自动化不做「谁更新」的推断，冲突交人工在备注里可见；
- **失败告警复用抓取失败通道**：运维只需配置一套通道，投递记录与重投脚本一并复用；
- **不自动重试建单**：自动建单本身是辅助手段，失败后人工补建更可控，也避免与
  「一次变化只建一单」的去重语义冲突。