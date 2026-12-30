# CR-20261230-026 · P1-B 规则清单与提示口径说明：跨一致性测试 + 更新单/影响面板口径说明

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261230-026 |
| 项目版本 | v0.402.0 → v0.402.1 |
| 变更类型 | test / docs（跨一致性测试与 UI 口径说明；无后端逻辑/接口/模型/迁移变更） |
| 日期 | 2026-12-30 |
| 责任人 | A（法规更新域与前端集成） |
| 关联 CR | CR-20261230-010（只读影响清单）、CR-20261230-013（精确复查提示闭环）、CR-20261230-023（条号后缀解析统一），计划 §4.2.3「规则清单与提示严格同源、避免 UI 让用户误以为规则数为提示数」与 §7 Q6 默认立场「先做跨一致性测试/说明，不擅自重写规则匹配」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

产品验收要求「审批预览影响规则与通知清单使用同一结果」。现有实现中两者是不同轴：

- **影响规则**（`LawCorpusUpdate.affected_rules`，来自 `preview_update` / `create_update` / `apply_update` 的 `affected_rules_report`）：规则库维度——内置规则引用的条文与更新单 `diff` 的「新增 + 变化 + 删除」条号求交集；
- **影响清单/复查提示**（`build_impact` / `LawImpactNotice`）：历史审查维度——历史 finding 的 `citation_snapshot` 条号与更新单 `diff.updated + diff.removed` 求交集，`added` 不影响历史引用；提示的 `rule_summaries` 只来自精确命中的 finding 的规则信息。

两者共用同一更新单、同一 `article_keys()` 条号解析与同一 `diff.updated/removed` 集合，但**口径与数量并不一一对应**（规则可能因新增条文命中；提示只覆盖历史审查已保存快照的结论）。此前缺少显式的跨一致性测试，UI 也没有说明两者口径不同，用户可能把更新单「影响规则 N 条」误当成复查提示/受影响审查数量。

本 CR 按计划 §7 Q6 的安全默认：「先做跨一致性测试/说明，不擅自重写规则匹配」，不改变任何匹配逻辑与字段。

## 2. 实现

### 跨一致性测试（`tests/test_law_updates.py`）

新增 `test_impact_notices_share_changed_articles_and_rule_scope_with_update`，用真实 PIPL 内置规则与领域服务构造一次更新（updated 第二十四条、removed 第二十九条、added 第三十一条）：

1. `preview_update` 的 `affected_rules` 与 `create_update` 持久化结果一致；规则库口径含新增条文命中的规则（`CN-PIPL-31-001` 的 `changed_articles == ["第三十一条"]`），`removed_references` 仅含被删除条文的 `CN-PIPL-29-001`；
2. `build_impact` 的 `summary.changed_articles == ["第二十四条", "第二十九条"]`（仅 updated → removed，不含 added）；精确命中只包含快照引用第二十四条的结论，快照引用新增第三十一条的结论不命中；
3. 用影响清单的 `changed_articles` 重新调用 `affected_rules_report`，结果恰好等于更新单 `affected_rules` 中「变化+删除」命中的子集（`CN-PIPL-24-001..004`、`CN-PIPL-29-001`），逐条 `changed_articles` 与更新单存储值一致，且 `CN-PIPL-31-001` 不在该范围——证明两边共享同一变更条文集合与同一条号解析；
4. `generate_notices` 只为精确命中的审查生成 1 条提示，`notice.rule_summaries` 仅含命中的 `CN-PIPL-24-001` 一条，而更新单 `affected_rules` 有更多规则——证明提示规则摘要来自命中结论而非更新单全部影响规则。

### UI 口径说明（`apps/web/src/app/law/page.tsx`）

- 「最近更新单」区块标题下新增一次说明：「“影响规则”来自规则库的条文引用映射（按新增、变化、删除条文核对）；历史审查与整改的受影响情况、复查提示在对应更新单的“受影响历史工作”中按审查时引用快照匹配。两者口径不同、数量不一一对应。」
- `LawUpdateImpactPanel` 影响摘要说明追加：「本摘要按历史审查引用快照统计，与更新单“影响规则”的规则库口径不同，数量不一一对应。」
- 仅文案，不改交互、请求、字段与权限。

### 后端/接口/数据

- 无改动：匹配逻辑、响应字段、数据库模型与迁移（head 仍 `0099_revision_finding_dispositions`）均不变。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是（仅测试与文案） | `tests/test_law_updates.py`、`apps/web/src/app/law/page.tsx` |
| 接口 API | 否 | 无字段/状态码/权限变化 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 不改规则匹配；测试使用现有内置规则 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 纯测试与静态文案改动：不改变接口、数据结构或既有行为，无需数据迁移与回滚数据。
- 新增测试使用现有测试库快照/恢复模式（`_snapshot_law` / `_restore_law`），在 `finally` 中清理更新单、复查提示、finding、审查，不残留数据。
- 文案中「影响规则」链接/字段名称与既有更新单数据一致，无旧数据兼容问题。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新增跨一致性测试 | `pytest tests/test_law_updates.py -k impact_notices_share` | **1 passed**（15.43s） |
| 既有测试未受影响 | 本批未改业务逻辑，未重跑 `test_law_updates.py` 全文件（新增测试使用同一夹具与清理逻辑） | — |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 静态检查 | `ruff check tests/test_law_updates.py` | All checks passed |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 均通过（版本 0.402.1） |

未覆盖：未在真实浏览器中目视确认两处口径说明的排版（纯文案，tsc 通过；建议下次浏览器回归时顺带确认）；未重跑全量后端套件。

## 6. 回滚方案

1. 代码：`git checkout -- tests/test_law_updates.py apps/web/src/app/law/page.tsx`。
2. 版本与记录：三处版本号回退到 `0.402.0`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- P1-B 第三阶段仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制、任务级深链（影响面板/提示到 `/remediation?task=...` 的链接）；规则清单与提示「严格同源」如产品要求统一数据源（而非口径说明 + 跨一致性测试），需另行确认口径后立项。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；代码审核余量 medium 38 / low 31 未变。

## 8. 决策记录

1. **不改匹配逻辑，只加跨一致性测试与口径说明**：计划 §7 Q6 明确「先做跨一致性测试/说明，不擅自重写规则匹配」；规则库口径（含新增条文）与历史审查口径（仅变化+删除）是业务语义差异，不是缺陷，强行统一会让任一侧失真。
2. **测试断言用「子集 + 逐条 changed_articles 一致」而非全等**：更新单 `affected_rules` 合法包含新增条文命中的规则；影响清单的规则范围是它在 updated+removed 上的投影，子集断言同时验证共享解析与预期差异。
3. **提示规则摘要取自命中结论**：`notice.rule_summaries` 来自精确命中 finding 的 `rule_id/rule_name/article`，不是更新单 `affected_rules` 列表；跨测试显式断言 `len(stored_rules) > len(notice.rule_summaries)`，固定「规则数 ≠ 提示数」这一契约。
4. **口径说明放在用户最先看到「影响规则」的位置**：更新单列表标题下与影响面板摘要两处各一次，避免每个更新单条目重复堆砌说明文字。
