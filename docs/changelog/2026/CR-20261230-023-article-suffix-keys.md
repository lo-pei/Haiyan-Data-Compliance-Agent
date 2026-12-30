# CR-20261230-023 · P1-B：条号后缀（之一/之二）解析统一，影响清单/规则关联/问答引用检查不再混匹配

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261230-023 |
| 项目版本 | v0.400.0 → v0.400.1 |
| 变更类型 | fix（条号解析边界；无迁移、无 API/UI 结构变化） |
| 日期 | 2026-12-30 |
| 责任人 | A（法规更新域与回归） |
| 关联 CR | CR-20261230-010（只读精确影响清单）、CR-20261230-013（精确复查提示闭环）、CR-20261230-022（提示撤回服务层），交接计划 P1-B §4.2.3「条号解析：`第X条之一/之二` 当前按基本条号解析，可能与基本条号变更混匹配」 |
| Git commit | 见包含此文件的提交 |

## 1. 问题与目标

此前 `updates.py` 的 `article_number()` / `referenced_numbers()` 只提取基本条号数字：

- 「第四十五条之一」被解析成 `45`，与「第四十五条」完全等价；
- 更新单变更「第四十五条」时，快照引用「第四十五条之一」的 finding 会被列入精确影响清单并生成复查提示；
- 变更「第四十五条之一」时，引用「第四十五条」的 finding、规则（`affected_rules_report`）与问答记录（`qa_reference_check`）也会被误命中；
- 反之，删除「第四十五条之一」时规则关联与问答检查却报「已核对无关联 / 无引用」，掩盖真实影响。

本 CR 新增统一的 `article_keys()`：把条号引用解析为 `(基本条号, 后缀序号)` 集合，基本条后缀为 0、「之一/之二…」为 1/2…；影响清单、规则关联、问答引用检查三处统一改用该解析，使基本条与增补条互不混匹配。

**范围边界**：不改数据库模型/迁移（head 仍 0099）、不改 API 响应字段/状态码/权限、不改前端；不处理 P1-B 剩余的「可能相关」折叠、站外通知、规则清单与提示严格同源、大租户分页/限流、Action 按负责人限制、任务级深链。

## 2. 实现

### 统一解析（`src/idca/domains/law/updates.py`）

- 新增 `_ARTICLE_WITH_SUFFIX = 第([数字]+)条(?:之([数字]+))?` 与 `article_keys(article_text) -> set[tuple[int, int]]`：
  - 单条「第四十五条」→ `{(45, 0)}`；
  - 后缀条「第四十五条之一 / 之二 / 之十」→ `{(45, 1)}` / `{(45, 2)}` / `{(45, 10)}`；
  - 顿号列举逐项解析（「第四十五条、第四十五条之一」→ `{(45, 0), (45, 1)}`）；
  - 「第四十四条至第四十七条」只展开基本条 `(44,0)…(47,0)`（区间不含后缀条，与原 `referenced_numbers` 口径一致）；
  - 无法解析（「附件一」、空串）返回空集。
- 旧 `referenced_numbers()` / `article_number()` 保留原签名与原行为（`citations.resolve_law_articles` 与既有测试仍在使用），新逻辑只走 `article_keys()`。

### 规则关联（`updates.py::affected_rules_report`）

- `_wanted_numbers` 替换为 `_wanted_keys`（`{(条号, 后缀): 原始条号文本}`，无法解析的条号跳过）；规则引用 `ref["numbers"]` 改为 `ref["keys"] = article_keys(article)`。
- 命中求交、删除条文提示（`removed_rules`）与预览 `affected_rules_status` 共用同一次 key 交集：变更「第二十九条之一」时不再命中引用「第二十九条」的 `CN-PIPL-29-001`，`no_match` 与 `unmapped` 区分保持；变更基本条仍正常命中。
- `_rule_hit` 的 `matched_references[].changed_articles` / `changed_articles` 通过 `_labels()` 还原原始条号文本并保序去重（区间/重复文本不再重复列出）。

### 影响清单与复查提示（`src/idca/domains/law/impact.py`）

- `_changed_numbers` 替换为 `_changed_keys`；`match_snapshot(citation_snapshot, law_code, changed_keys)` 改用 `article_keys(snapshot.article_no)` 与变更键求交。
- 快照「第四十五条之一」与变更「第四十五条」互不命中；快照「第四十五条之一」与变更「第四十五条之一」命中。提示生成/撤回全部建立在 `build_impact` 之上，无需改 `impact_notices.py`。

### 问答引用检查（`updates.py::qa_reference_check`）

- `_qa_article_numbers` 替换为 `_qa_article_keys`；`wanted = _wanted_keys(removed_nos)`，`article_nos` 通过 `_labels()` 还原（去掉 `article_number` 只取基本条导致的误报/漏报）。
- 删除「第四十五条之一」不再命中引用「第四十五条」的问答记录；引用「第四十五条之一」的记录只被同一后缀条命中。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/domains/law/updates.py`、`src/idca/domains/law/impact.py` |
| 接口 API | 否 | 字段/结构/状态码不变，仅匹配结果更准确（`/law/updates/{id}/impact`、`/impact-notices`、更新单预览/详情、`qa_reference_check` 调用方） |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 规则 YAML 未改；仅为规则关联的条号比较口径 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无新事件、无 detail 变化 |

## 4. 兼容性与迁移

- 旧数据无需迁移：`Finding` 展示字段（`law`/`article`）、`citation_snapshot`、`LawQaRecord.result` 都按原样读取，只在比较时重新解析条号。
- 唯一可见变化是「基本条 vs 之一/之二」过去被混算的命中会分离：对应更新单的影响计数/提示/规则清单可能变少（误命中消失）或变多（此前漏掉的后缀条命中重新出现），属于修正而非兼容破坏。
- 「之一/之二」以中文数字解析（之一=1、之十=10）；规则/更新单/快照如果写阿拉伯数字后缀（如「45条之1」）目前不在解析范围，与既有中文条号写法一致。
- 无接口与配置变更；`referenced_numbers` 与 `article_number` 继续保留给既有调用方与测试。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 解析单测 | `test_article_keys_separates_base_and_suffix_articles`（单条/之一/之二/之十/顿号混写/区间/附件一/空串） | 通过 |
| 影响清单单测 | `test_match_snapshot_unit_edge_cases` 新增基本条 vs 后缀条互不命中、同后缀命中 | 通过 |
| 影响清单集成 | `test_impact_treats_suffixed_articles_as_distinct`（变更「第四十五条之一」「第三十条之一」，基本条与「之二」均不命中，摘要计数 2） | 通过 |
| 规则关联 | `test_affected_rules_does_not_mix_suffixed_articles`（变更「第二十九条之一」→ 空 / `no_match`；基本条仍命中 `CN-PIPL-29-001`） | 通过 |
| 问答引用检查 | `test_qa_reference_check_is_tenant_scoped` 增补：删「第四十五条之一」不命中引用基本条的记录；引用「第四十五条之一」的记录只被同一后缀命中 | 通过 |
| 定向回归 | `pytest tests/test_law_updates.py tests/test_law_update_impact.py tests/test_law_impact_notices.py tests/test_law_impact_withdrawal_service.py` | **79 passed**（195.18s，1 既有 alembic 弃用警告） |
| 静态检查 | `ruff check` 四个改动文件 | All checks passed |
| 数据清单 | `scripts/build_data_manifest.py --generate` / `--check` | 28/28 通过（版本 0.400.1） |
| 变更日志校验 | `scripts/check_changelog.py --mode all` | 通过 |

未覆盖：未连真实 PostgreSQL；未在真实库上对含「之一/之二」的条文做端到端影响清单/提示演示（真实库当前无此类更新单；由单测与 API 集成测试覆盖）；未重跑完整后端测试套件。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/law/updates.py src/idca/domains/law/impact.py tests/test_law_updates.py tests/test_law_update_impact.py`。
2. 版本与记录：三处版本号回退到 `0.400.0`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤（未改表结构与接口）。

## 7. 遗留与下一步

- P1-B 第三阶段仍余：关键词「可能相关」只读折叠、站外通知投递、规则清单与提示严格同源（跨一致性测试/口径说明）、大租户收件箱/影响面板分页与限流、Action 按负责人限制、任务级深链。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余与 Phase 5 5 人试点/模块拆分待续；RLS 事务级租户上下文与 PG 实测仍待独立 CR；代码审核余量 medium 38 / low 31 未变。
- 本轮只跑定向回归（79 passed），未重跑完整后端套件；提交前可在空闲时补全量 `pytest`。

## 8. 决策记录

1. **新增 `article_keys` 而不是改 `referenced_numbers`**：`citations.resolve_law_articles` 依赖「区间只认基本条、单条不回落」的既有语义，直接改 `referenced_numbers` 会牵连法规引用快照定位；新增独立解析器，影响面限定在更新的三处匹配逻辑。
2. **三处一次改齐**：影响清单、规则关联、问答引用检查是同一更新单的三种下游展示；只改一处会留下「提示不命中但规则清单/问答检查命中」的口径分叉，且计划书 §4.2.3 已把条号解析列为同一待办。
3. **区间不含后缀条**：「第四十四条至第四十七条」按基本条展开，不猜测「第四十四条之一」是否在区间内（法规文本中存在增补条时区间语义本身有歧义），保守只展开基本条并在测试中固定。
4. **规则/更新单/快照仍按中文数字后缀解析**：与项目既有条号写法（中文数字 + 条）一致；阿拉伯数字后缀不在本轮范围，避免引入不存在的语料格式。
