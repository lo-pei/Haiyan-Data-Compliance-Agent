# CR-20261231-026 · 迁移 head 断言同步到 0101（并修复一条跨文件污染用例）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-026 |
| 项目版本 | v0.407.22 → v0.407.23 |
| 变更类型 | test（测试断言修正，不改产品代码） |
| 日期 | 2026-12-31 |
| 责任人 | A（测试与迁移维护） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261230-015（head 推到 0098）、CR-20261230-016（head 推到 0099 并同步全部 head 断言）、CR-20261231-009（索引卫生迁移 `0100_index_hygiene`）、CR-20261231-010（租户时间序迁移 `0101_tenant_time_indexes`）、CR-20261231-025（本批主改动） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

`CR-20261230-016` 建立了惯例：**每次 head 前进都要同步全部测试里的 head / 链路断言**（当次 grep `0098` 一并更新了 7 个测试文件）。`CR-20261231-009` / `010` 把 head 从 `0099_revision_finding_dispositions` 推到 `0100_index_hygiene`、再到 `0101_tenant_time_indexes`，但只跑了子集回归（CR-010 验证的是 `test_reviews` / `test_batch_review` / `test_auth` / `test_data_manifest`，共 55 passed），迁移相关断言没有跟着走。

后果：在 CR-20261231-025 收尾跑全量 `pytest tests` 时出现 **13 条失败，全部是同一类过期断言**——测试仍要求 `alembic heads` / `alembic_version` 是 `0099`，而实际已经是 `0101`。这不是产品缺陷，但会让「全量绿」这个验收口径失效，也会掩盖真正的回归。

修完这 13 条后再跑全量，又暴露 **1 条与 head 无关的顺序依赖用例**：`tests/test_law_update_impact.py::test_impact_possible_related_mixed_sources_and_tenant_scope` 断言「影响清单的精确条目只含本用例的结论」，但该清单是**按租户 + 法规代码全量扫描**引用快照，而它用的是 conftest 的公共租户 `TENANT_A`——其它用例通过真实审查链路留下的 PIPL 第四十五条 快照会被一并计入。单跑本文件通过、全量跑失败，属于用例隔离缺陷（不是产品缺陷）。本 CR 一并修掉。

## 2. 变更内容

只改测试期望，不改产品代码、不改迁移、不改测试所验证的行为。

| 文件 | 改动 |
| --- | --- |
| `tests/test_revision_checks.py` | `test_migration_head_0099_chain` → `test_migration_head_0101_chain`：head 断言改 0101，并补 `0101 → 0100 → 0099` 两跳；`upgrade head` 后的 `alembic_version` 断言（2 处）改 `0101_tenant_time_indexes`；相关注释同步 |
| `tests/test_knowledge_qa_history.py` | `test_migration_head_is_0099_and_chain` → `test_migration_head_is_0101_and_chain`：同上，`chain[:8]` → `chain[:10]` 并补两条；2 处 `alembic_version` 断言改 0101；文档字符串与升级注释同步（顺带修掉 102 字符的 E501） |
| `tests/test_revision_dispositions.py` | `test_migration_head_0099_and_chain` → `test_migration_head_0101_and_chain`：同上；2 处 `alembic_version` 断言改 0101；注释 `0098 → 0099（head）` 改为 `0098 → head（0099 → 0100 → 0101）` |
| `tests/test_report_snapshots.py` | head 断言与 `chain[:8]` 同步；`upgrade head` 后的版本断言改 0101 |
| `tests/test_law_impact_notices.py` | `test_migration_head_is_0099_and_chain` → `test_migration_head_is_0101_and_chain`：同上；2 处版本断言改 0101 |
| `tests/test_review_citations.py` | head 断言改 0101，补 `0101 → 0100 → 0099` 两跳（该用例只校验链路完整，仍以 0099 为锚点向下走） |
| `tests/test_backup_restore_drill.py` | 不再断言 `script.get_heads() == [drill.EXPECTED_HEAD_FOR_FEATURE]`：脚本里的 `EXPECTED_HEAD_FOR_FEATURE = "0099_revision_finding_dispositions"` 是「0096→0099 升级新增 `revision_finding_dispositions`」的**历史锚点**，脚本本身已按「预期 head 不等于锚点时该检查不适用并告警」实现（`backup_restore_drill.py` 的 `_warnings`/特征检查分支），把锚点当 head 断言是测试写错了。改为断言「head = 0101」+「锚点仍是 0099 且仍在迁移链上」 |
| `tests/test_law_update_impact.py` | `test_impact_possible_related_mixed_sources_and_tenant_scope` 改为**独立租户**：用 `AuthService.create_user()` 建 `impact-scope-<hex12>` 租户 + `tenant_admin` 账号，登录拿 token，`_seed_review` / `_add_finding` / `generate_notices` 全部用该租户，跨租户对照仍用 `TENANT_B`。精确清单按租户全量扫描，共用公共租户时必然受其它用例污染；断言本身（精确只含 1 条、可能相关 3 条 / 2 个审查、租户隔离）一条未改 |

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 否 | 只改 `tests/` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移；head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 行为不变：这些用例只在「迁移链 head 变化」时才需要跟进；本次把期望值对齐现状。
- 唯一的语义变化在 `test_backup_restore_drill.py`：先前它要求「脚本内置锚点 == 当前 head」，等于逼着每次加迁移都必须改备份演练脚本的锚点（但脚本并不需要、也没有对应的新特征表可查）。现在锚点回归其本意（固定在 0099 的历史检查），head 由 `alembic heads` 运行时决定。
- `test_law_update_impact.py` 的用例改用自建租户，断言与产品行为都没有变化；副作用只是该用例会多建 1 个租户、1 个账号与 1 个登录审计行（测试库为会话级临时 SQLite，随进程销毁）。
- 回滚：`git checkout -- tests/test_revision_checks.py tests/test_knowledge_qa_history.py tests/test_revision_dispositions.py tests/test_report_snapshots.py tests/test_law_impact_notices.py tests/test_review_citations.py tests/test_backup_restore_drill.py tests/test_law_update_impact.py`。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 失败基线 | CR-20261231-025 收尾的 `pytest tests -q`（未修本 CR） | **13 failed / 1272 passed / 6 skipped**，13 条全部为 `0099` 过期断言 |
| 受影响文件 | `pytest tests/test_revision_checks.py tests/test_knowledge_qa_history.py tests/test_revision_dispositions.py tests/test_backup_restore_drill.py tests/test_report_snapshots.py tests/test_law_impact_notices.py tests/test_review_citations.py -q` | **95 passed** |
| 顺序依赖用例 | `pytest tests/test_law_update_impact.py -q` | 修前 **18 passed**（单跑不暴露问题）；修后 **18 passed**，且精确清单断言在独立租户下只受本用例数据影响 |
| 全量回归 | `pytest tests -q` | **1285 passed / 6 skipped，exit 0**（修前同一个命令为 1272 passed / 13 failed） |
| 静态检查 | `ruff check`（8 个测试文件） | 通过（同时修掉 `test_knowledge_qa_history.py` 的 E501） |
| 迁移链 | `alembic heads` | `0101_tenant_time_indexes (head)` |

未覆盖：PostgreSQL 目标的迁移执行（无环境，仍由 `alembic upgrade head --sql` 离线脚本覆盖）。

## 6. 回滚方案

1. `git checkout -- tests/test_revision_checks.py tests/test_knowledge_qa_history.py tests/test_revision_dispositions.py tests/test_report_snapshots.py tests/test_law_impact_notices.py tests/test_review_citations.py tests/test_backup_restore_drill.py tests/test_law_update_impact.py`。
2. 版本与记录：四处版本号回退到 `0.407.22`，删除本 CR，回退变更索引行与 `STATE.md` 对应段落，重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤。

## 7. 遗留与下一步

- **head 变了就要跟测试**：以后每次新增迁移，除了 `alembic heads` / `build_data_manifest.py --check`，还要 grep 旧 head 并跑受影响测试文件；只跑子集回归（本次的根因）会漏。
- 迁移链断言目前分散在 7 个文件、各自写死 head，属于可收敛的重复；若后续迁移继续高频前进，建议抽一个 `tests/helpers/head.py` 统一读取（本批未做，避免一次改动面过大）。
- **断言「租户级全量扫描」的用例统一自建租户**：这类用例（影响清单、工作台统计等）只要共用 conftest 的 `TENANT_A`，就会被其它用例留下的数据影响；本批只修了已暴露的这一条，其余同类用例（如 `test_workbench_continue.py` 已有清理、`test_law_impact_notices.py` 部分用例）可在遇到漂移时按同一模式处理。
- 真实 PostgreSQL 与 RLS 扩表仍待环境（见 CR-20261231-025 §7）。

## 8. 决策记录

1. **选「对齐现状」而不是「放宽断言」**：把 head 断言改成从 Alembic 动态读取会让「head 意外变化」不再被测试发现；当前 `build_data_manifest.py --check` 与 `alembic check` 已经在守 head 一致性，测试里保留显式期望值更容易定位。
2. **`test_backup_restore_drill.py` 单独按语义修**：其余 6 个文件是纯字符串替换，这个用例的期望本身有偏差（把历史锚点当 head），按脚本既有设计改成「锚点仍在链上」比把常量改成 0101 更准确——后者会让「0096→0099 特征表」的检查名不副实。
3. **`test_law_update_impact.py` 用独立租户，而不是放宽断言或清库**：影响清单是租户级全量扫描，「只含 1 条精确命中」这类断言只有在干净租户里才成立；放宽成「至少包含」会丢掉本用例最有价值的排他性校验，而在测试里删别的用例的数据又会让结果依赖执行顺序。单建租户 + 管理员账号（沿用 `test_review_citations.py` 已有的 `AuthService.create_user` + 登录取 token 用法）既能保住断言，也不影响其它用例。
4. **本 CR 只修测试，不趁机重构**：把 head 断言抽公共助手是合理方向，但会牵动 7 个文件的结构，与本批「RLS 前置改造」主题无关，留作下一次迁移前进时的机会。
