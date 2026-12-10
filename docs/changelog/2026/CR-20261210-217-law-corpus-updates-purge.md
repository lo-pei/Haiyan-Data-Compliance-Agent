# CR-20261210-217 · 法规语料更新单留存清理

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-217 |
| 项目版本 | v0.176.0 → v0.177.0 |
| 变更类型 | feat（运维：已终结的法规语料更新单按保留期清理，会签行级联删除） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 数据留存收口 |
| 关联 CR | CR-137（来源变化历史留存同模块）、CR-198（产品审查留存清理同一形态）；STATE §7「更新单与语料全租户共享、无留存清理」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

`law_corpus_updates` 保存每次语料提交的完整 payload、diff 与回滚快照，随时间单调增长且此前没有任何清理手段。已终结（applied / discarded / rolled_back）的单据在保留期后不再有日常价值，但**待审单据是待办、从未处理**，不能替人删除。本 CR 按「只删终结态」的口径补一个留存清理脚本，与来源变化历史清理（CR-137）同模块。

## 2. 变更内容

### 2.1 服务（`domains/law/retention.py` 追加）

- `purge_corpus_updates(session, days, dry_run, now)`：按 `created_at` 删除早于保留期且状态属于 `applied / discarded / rolled_back` 的更新单，返回删除（或 dry-run 命中）条数。
- **跳过仍被来源监听 `draft_update_id` 引用的更新单**：自动草稿建立后来源行会记住单据 id，直接删除会留下悬空引用。
- 会签（`law_corpus_update_approvals`）与回滚会签（`law_corpus_rollback_approvals`）行按依赖顺序显式删除，兼容未开启外键级联的 SQLite。
- `days <= 0` 抛 `ValueError`；`dry_run` 只统计。

### 2.2 脚本与配置

- `scripts/purge_law_corpus_updates.py`：`--days` 缺省取 `IDCA_LAW_UPDATE_RETENTION_DAYS`（新配置，默认 0 = 长期保留）、`--dry-run`；实际删除写审计 `law_corpus_updates_purged`（默认租户、ops-script、detail 含 days / deleted / scope）。
- 不自动调度，需部署侧 cron（与其余留存脚本一致）。

### 2.3 顺带修复（本 CR 回归中发现）

- `tests/test_product_reviews_api.py::test_product_reviewer_unavailable_and_requires_completed` 的首个断言 `status == "running"` 存在时序竞态（测试 worker 轮询 100ms，创建响应返回前审查可能已完成，整库回归时偶发失败、单跑必过）；该用例关注复核通道 503 语义，改为接受 `running / completed` 两种合法快照。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移（删除现有表的行） |
| 后端接口 | 无变化 |
| 前端 | 无变化 |
| 配置与运维 | 新增 `IDCA_LAW_UPDATE_RETENTION_DAYS`（默认 0 关闭）与新脚本 |
| 角色 | 不变 |

## 4. 兼容性与迁移

- 纯增量：默认 0（不清理），部署不配置即无行为变化；`--days` 显式开启后只影响终结态单据。

## 5. 验证方式与结果

### 5.1 测试（`tests/test_law_corpus_updates_purge.py`，6 项）

- 只删过期且终结（applied / discarded / rolled_back）的单据，pending 与近期待审/已应用单据保留；
- 被来源监听 `draft_update_id` 引用的过期已应用单据跳过；
- 会签与回滚会签行随更新单删除；
- dry-run 只统计；边界（精确落在截止时刻）不删；`days<=0` 拒绝。

```text
tests/test_law_corpus_updates_purge.py + test_law_source_changes_purge.py
→ 10 passed
```

### 5.2 脚本端到端（临时库）

```text
种子：过期 applied 1 张 + 过期 pending 1 张
--days 180 --dry-run：命中 1 张；实际运行：删除 1 张，pending 保留；
审计 law_corpus_updates_purged 落库。
```

### 5.3 全量回归

首跑命中 1 项与本次改动无关的既有竞态（产品审查创建状态断言，见 §2.3，单跑通过）；修复后复跑：

```text
uv run pytest -q
→ 758 passed, 6 skipped（v0.176.0 基线 752 + 6 项新用例）
```

## 6. 回滚方案

- 撤回本 CR 提交：删除脚本与配置项、还原 `retention.py`；无迁移与数据变化。

## 7. 遗留与下一步

- 更新单的 payload/diff 快照较大，清理只按时间不按体积；无归档（与其他直接删除型清理一致，审计记录删除事实）；
- `law_articles` 语料本身不清理（全量快照，随更新覆盖），本 CR 不涉及；
- 与来源变化历史清理各自独立调度，可按同一 cron 串联。

## 8. 决策记录

1. **只删终结态**：pending 是「还没人处理」的待办证据，与来源变化历史「未确认不删」同一原则。
2. **跳过监听引用而非级联清理引用**：`draft_update_id` 是自动建单的去重依据之一，删掉单据再清引用会丢掉「这张单据从哪来」的线索；把更新单多留一段时间成本更低。
3. **放在既有 `law/retention.py`**：同一领域的两条留存策略同模块维护，脚本侧各自独立（单一职责）。
4. **默认 0 关闭**：更新单是低频小表，多数部署没有清理压力；显式配置才删，避免新版本升级后意外清掉历史。
5. **无归档**：与来源变化历史一致（均为运维辅助数据而非证据主体）；审计记录删除条数与口径，归档链路的两个消费者（审查、问答/审计流水）已覆盖真正的证据型数据。