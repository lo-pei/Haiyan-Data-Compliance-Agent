# CR-20261230-002 · P0-1：跨法规同条号规则关联修正；区分无关联与未映射

## 元信息

| CR 编号 | CR-20261230-002 |
| --- | --- |
| 项目版本 | v0.379.0 → v0.380.0（按本轮实施顺序；日期补全见 CR-20261230-001，首页见 CR-20261230-003） |
| 变更类型 | fix/feat（规则引擎、法规语料更新影响提示、API 投影与前端提示） |
| 日期 | 2026-12-30 |
| 责任人 | A（规则/后端/前端；协作者 rules-fix） |
| 关联 CR | 产品建议书二.1、产品与功能完善计划 Phase 1 P0-1、CR-20261224-* 法规更新流水线 |
| Git commit | 见包含此文件的提交 |

## 问题复现（改动前）

`src/idca/domains/law/updates.py::affected_rules` 对 PIPL 以外法规直接返回空，对 PIPL 只比对条号。复现结果（来自用户建议书并经协作者改动前复跑）：

| 输入 | 改动前 | 期望 |
| --- | --- | --- |
| PIPL · 第二十九条 | `CN-PIPL-29-001` + `CN-DSL-29-001`（跨法误串） | 仅 `CN-PIPL-29-001` |
| DSL · 第二十九条 | 空列表（误导为无影响） | 仅 `CN-DSL-29-001` |
| PIPL · 第二十四条 | 4 条 PIPL + `CN-CSL-24-001` + `CN-NDSR-24-001` | 仅 4 条 PIPL 规则 |

## 修改

### 规则引用显式化（`src/idca/rules/dsl.py`、11 个内置 YAML）
- `Rule` 增加可选 `law_code`（显式法规代码）和 `references: list[RuleReference]`（`law_code? / law? / article`，支持同规则引用多部法规；`law` 仅展示）；
- 45 条内置规则全部补显式 `law_code`（PIPL 36、DSL 5、CSL 3、NDSR 1）；规则集版本仍为 2026.12.24；`detect`/语义/建议内容未变；
- 旧规则若没有 `law_code`，仍可按法规主体名称反查；反查失败的引用进入 `unresolved_rules` 待核对清单，不归到任何法规。

### 匹配与状态（`src/idca/domains/law/updates.py`）
- 新增 `RULE_LAW_NAMES`、`RULE_IMPACT_MATCHED/NO_MATCH/UNMAPPED`、`law_code_from_name`、`affected_rules_report`；
- 先按法规代码过滤引用，再解析条号（含 `第四十四条至第四十七条` 范围、顿号列举）求交集；同条多规则逐条返回，同条多法规分别匹配，绝不串法；命中项保留原字段并增加 `law`、`law_code`、`matched_references`（可展开看到法规、条号、规则名称）；
- `affected_rules_report` 返回：
  - `status` / `mapped`：`matched`（有规则命中）、`no_match`（已核对无关联规则）、`unmapped`（**暂未建立映射，不能视为零影响**）；
  - `removed_status` / `removed_rules`、`unresolved_rules`（待核对旧引用清单）；
- `affected_rules()` 保持返回规则列表，兼容旧调用方；新增 `affected_rules_report()` 供更新预览、删除提示、应用重算使用；
- `preview_update` / `apply_update` 各自只调用一次报告函数，`affected_rules`、`diff.removed_references` 与状态均从同一命中结果派生，写入 `diff.affected_rules_status`、`diff.removed_references_status` 持久化；`removed_rule_refs` 同源；
- 删除、改号（旧号删除+新号新增）、内容改写路径均按新匹配结果生成提示。

### API、前端与命令行呈现（lead 集成补齐）
- `src/idca/api/schemas.py`：`LawAffectedRuleRead` 增加 `law / law_code / matched_references`；新增 `LawAffectedReferenceRead`；`LawCorpusDiffRead` 增加 `affected_rules_status / removed_references_status`（否则 Pydantic 会丢弃新字段）；
- `apps/web/src/lib/types.ts` + `apps/web/src/app/law/page.tsx`：
  - 更新单卡片与创建成功提示区分：命中 N 条 / 「已核对，无关联规则」/「暂未建立该法规的规则映射，不能据此视为零影响」/ 旧记录状态未记录；
  - 删除条文时，若有删除引用显示；若删除且状态 `unmapped` 显示 warning 提醒无法确认规则影响；
- `scripts/diff_law_corpus.py`：预演输出区分 `unmapped` / `no_match` / 旧记录，并列出 `unresolved_rules` 待核对引用和删除条文引用的规则。

## 验证

- 新回归（`tests/test_law_updates.py`）：33 passed（原 20 + 新增/加强 13）；lead 在集成 API schema 后复跑仍 33 passed；
  - PIPL·第二十九条 → 仅 `CN-PIPL-29-001`；DSL·第二十九条 → 仅 `CN-DSL-29-001`；PIPL·第二十四条 → 仅 `CN-PIPL-24-001/002/003/004` 四条 PIPL 规则；PIPL·第44–47条范围边界、17/23/31条同条多规则通过；
  - CSL/NDSR/DSL 第二十四条各自隔离，DSL 无规则返回 `no_match`，未知法规 `unmapped`；
  - 空变更、不可解析条号、未知法规、`unresolved_references` 旧引用待核对、失败/成功路径；preview、create_update、apply_update 对删除/改号/改写的状态与删除提示一致；未知法规预览与建单持久化 `unmapped`；
  - lead 补充 API 断言：创建未知法规更新单，响应 `diff.affected_rules_status == "unmapped"`、`affected_rules == []`，防止接口再次把未映射显示成零影响。
- 相邻回归（协作者执行）：`test_rules.py + test_profile.py + test_semantic.py` 53 passed；`test_law.py`、`test_law_watch_segments.py`、`test_law_source_changes.py`、`test_law_structured_diff.py`、`test_law_rollback_approval.py`、`test_settings_law_approvers.py` 共 53 passed；
- `py_compile` 改动 Python 文件通过；`npx tsc --noEmit` 通过（含前端状态显示）；
- 未重跑全量评测；内置规则仅补显式法规代码，未改规则语义和检测逻辑，规则集版本不变。

## 影响范围、限制与回滚

- 影响：法规更新单预览/建单/应用/列表/详情/CLI；45 条规则引用结构增加显式字段（向后兼容）；旧更新单没有状态字段时前端显示“历史记录未记录核对状态”，不做过度声称；
- 不在本 CR 范围（后续阶段）：P0-3 引用快照、法规变更通知历史工作/整改、`watch.py` 自动草稿更明显展示未映射、前端展开 `matched_references` 详情（当前只展示规则名）；
- 回滚：恢复 `updates.py`、`dsl.py`、11 个规则 YAML、schemas/law 页面与 CLI 脚本；规则 YAML 只增 `law_code` 字段，无 DB schema 变更；更新单 diff 的额外 status 字段可保留或忽略；
- 工作区有并行未提交改动，本次未单独 git 提交/推送。
