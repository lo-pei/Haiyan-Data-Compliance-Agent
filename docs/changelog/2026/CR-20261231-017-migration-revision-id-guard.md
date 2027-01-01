# CR-20261231-017 · 迁移 revision id 长度约束与历史例外登记

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-017 |
| 项目版本 | v0.407.13 → v0.407.14 |
| 变更类型 | maintainability / test（审核报告 low #87：`0026_classification_rule_versions` 的 revision id 33 字符超出 Alembic 默认 `VARCHAR(32)`） |
| 日期 | 2026-12-31 |
| 责任人 | A（后端与数据模型维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-146（PG 版本列加宽）、CR-20261227-003（离线脚本输出 VARCHAR(255)），审核报告 low #87 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核 low #87 指出：`alembic/versions/0026_classification_rule_versions.py` 的 revision id 是 33 字符，超过 Alembic 默认 `alembic_version.version_num VARCHAR(32)`。

本批核查后确认两点，并据此处置：

1. **不能改名**：该 id 已写入既有环境的 `alembic_version` 表，改名会让这些库找不到当前版本（视为未知版本 → 拒绝升级）。同理后续多条修订也已写入。
2. **超长 id 不止一条**：穷举后发现共 **8 条**超过 32 字符（最长 40）：

   | revision id | 长度 |
   | --- | --- |
   | `0026_classification_rule_versions` | 33 |
   | `0048_tenant_remediation_approvers` | 33 |
   | `0049_tenant_remediation_alert_recipients` | 40 |
   | `0068_product_reviewer_note_ignored` | 34 |
   | `0072_product_reviewer_note_reasons` | 34 |
   | `0074_remediation_reopen_pending_unique` | 38 |
   | `0079_assistant_context_compression` | 34 |
   | `0099_revision_finding_dispositions` | 34 |

   它们能被容纳，是因为 `alembic/env.py` 在 PostgreSQL 上预建/加宽版本列到 `VARCHAR(255)`（CR-146，离线 `--sql` 同样输出 255）；SQLite 文本列无长度约束。

因此处置是「登记 + 守住新增」：把例外写进迁移文件注释与本测试，让**新增**修订不再超长。

**范围边界**：新增 `tests/test_migration_revision_ids.py`；在 `0026_classification_rule_versions.py` 的模块 docstring 补充说明。不改任何 revision id、不改迁移逻辑、不改 `env.py`（加宽逻辑已存在）。

## 2. 实现

- `tests/test_migration_revision_ids.py`（新增，AST 解析 `alembic/versions/*.py`，不 import 迁移模块）：
  - `_revision_ids()`：解析每个文件的模块级 `revision = "..."` 赋值。
  - `test_revision_ids_fit_default_version_column()`：超过 32 字符且不在 `DOCUMENTED_LONG_IDS` 白名单 → 失败，并列出「文件 → revision」。
  - `test_documented_exception_still_exists()`：白名单项必须真实存在且确实超长，避免记录过期后无人清理。
  - `test_chain_is_single_head_and_ids_unique()`：每个迁移文件都有 `revision` 且链上只有一个 head（与 `alembic heads` 对齐）。
- `0026_classification_rule_versions.py`：模块 docstring 追加说明——33 字符 id 不可改名、由 `env.py` 的 `VARCHAR(255)` 容纳、新增修订请 ≤ 32 字符并指向本测试。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增测试文件、1 个迁移文件的 docstring |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 未改 revision id 与迁移语句；head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 纯新增测试与注释，不影响任何环境的升级/回滚路径。
- 后续新增迁移若 revision id 超 32 字符，CI 会直接失败并给出文件名；需要时在白名单显式登记并说明理由（例如确实要保留长 id）。
- 回滚：删除测试文件并 `git checkout` 迁移文件。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新测试 | `.\.venv\Scripts\python.exe -m pytest tests/test_migration_revision_ids.py -q` | **3 passed** |
| 超长 id 穷举 | AST 扫描 `alembic/versions/*.py` 统计 `len(revision) > 32` | 8 条（33/33/40/34/34/38/34/34），与白名单一致 |
| head 一致性 | `.\.venv\Scripts\python.exe -m alembic heads` | `0101_tenant_time_indexes (head)`，与链校验用例结论一致 |
| Lint | `ruff check tests/test_migration_revision_ids.py alembic/versions/0026_classification_rule_versions.py` | All checks passed |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.14、head 0101） |

未覆盖：未在 PostgreSQL 上实测「版本列宽度不足时报错」与「加宽后写入 40 字符 id 成功」两个场景（本机无 PG 环境）。

## 6. 回滚方案

1. 代码：删除 `tests/test_migration_revision_ids.py`；`git checkout -- alembic/versions/0026_classification_rule_versions.py`。
2. 版本与记录：三处版本号回退到 `0.407.13`，删除本 CR，回退索引行、`STATE.md`、审核报告进度行与计划表对应段落，并 `build_data_manifest.py --generate`。
3. 无数据库回滚步骤（未改任何 revision id 或迁移语句）。

## 7. 遗留与下一步

- 审核余量（本批后）：medium 约 12 / low 约 10（主要剩 `globals.css` #48 深色兜底清单等）。
- 下一批建议：`apps/web/src/app/globals.css` #48（深色主题兜底把 Tailwind 任意值类写成手写转义选择器清单，组件新增浅色就静默漏兜）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **不改名 revision id**：改名会让所有既有环境的版本表指向不存在的 id，升级链断裂；长度约束可以用列宽解决，而版本标识一旦发布就不该变。
2. **不只改 0026 而穷举全部**：审核只点了 1 条，但同一约束对全部修订生效；穷举后发现 8 条，登记全部才能让白名单与事实一致。
3. **用 AST 解析而不是 import 迁移模块**：import 会执行模块级代码（部分迁移模块会 `require` 环境），也要求全部依赖可用；AST 只读源码，快且无副作用。
4. **把「白名单项必须仍存在且仍超长」也写成用例**：否则白名单会随时间腐化——被登记的 id 若已不存在，测试仍绿，问题会被掩盖。
5. **顺带校验单 head**：链校验的扫描逻辑与长度校验共用，几乎零成本；多 head 是迁移事故里最难排查的一类，值得顺手锁住。
