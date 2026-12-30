# CR-20261230-024 · P1-B：法规更新影响清单新增“可能相关”只读折叠线索

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261230-024 |
| 项目版本 | v0.400.1 → v0.401.0 |
| 变更类型 | feat（只读影响清单新增 `possible_related` 字段与法规页折叠区；无数据库迁移） |
| 日期 | 2026-12-30 |
| 责任人 | A（法规更新域与前端集成） |
| 关联 CR | CR-20261230-010（只读精确影响清单）、CR-20261230-013（精确复查提示闭环）、CR-20261230-023（条号后缀解析，本次复用 `article_keys`），计划 §4.2.1「可能相关只读折叠区」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核/产品建议与交接计划 §4.2.1 要求：对无法精确匹配（缺 `citation_snapshot`）的旧结论，提供独立的「可能相关」只读折叠区——不得进入精确清单、精确计数或生成复查提示。此前影响清单完全排除旧记录，用户只能看到「0 影响」，无法知道哪些旧结论可能与本条变更有关。

本 CR 实现确定性、可审计、只读的「可能相关」候选：

1. **只针对无有效引用快照的旧 finding**：快照已记录法规代码或条号的一律视为权威（精确匹配以快照为准），不再按展示字段复活；
2. **两条确定性线索**：
   - `law_article`：finding 记录的法规（`law_code` 列，或按展示法规名称反查/名称归一）与更新单法规一致，且展示条号与本次变更条号解析后有交集；
   - `rule_mapping`：finding 的 `rule_id` 命中本次变更的影响规则（`affected_rules`，按法规代码过滤），且记录法规为空或一致；
3. **严格边界**：不进入 `summary` 精确计数、不生成 `LawImpactNotice`、不写审计/不改任何数据；仅 API 返回与法规页折叠区展示，审查/任务链接保持只读。

**范围边界**：不改数据库模型/迁移（head 仍 `0099`）、不改既有精确清单字段语义、不改复查提示生成/撤回逻辑；不做站外通知、规则清单与提示严格同源、大租户分页/限流、Action 按负责人限制或任务深链。

## 2. 实现

### 后端领域（`src/idca/domains/law/impact.py`）

- `IMPACT_NOTES` 追加第 4 条边界说明：「可能相关」仅为线索、未核实、不进精确计数、不生成提示。
- 新增常量：`POSSIBLE_RELATED_FINDING_LIMIT = 50`、`POSSIBLE_RELATED_REVIEW_LIMIT = 20`、`POSSIBLE_RELATED_NOTE`、`POSSIBLE_REASON_LAW_ARTICLE = "law_article"`、`POSSIBLE_REASON_RULE_MAPPING = "rule_mapping"`。
- 新增 `_snapshot_authoritative()`：快照 `law` 对象里记录了非空 `law_code` 或 `article_no` 即视为权威，排除出候选；空快照（`None` / `{}` / `{"law": {}}` / `{"schema": "x"}`）按展示字段判断。
- 新增 `_resolved_finding_law_code()`：优先 `Finding.law_code`，为空时用 `law_code_from_name()` 反查（`updates.py` 的 `_law_name_key` 提升为公开 `law_name_key`，名称归一含去「中华人民共和国」前缀与书名号）。
- 新增 `possible_related_match()`（纯函数，便于单测）：先做权威快照过滤；`law_match && article_keys(article) ∩ changed_keys` → `law_article`（`matched_articles` 还原命中的变更条号文本）；否则 `rule_id ∈ affected_rule_ids && (code 为空或一致)` → `rule_mapping`；其他返回 `None`。
- 新增 `_build_possible_related()`：
  - 复用 `affected_rules_report(changed, law_code)` 得到本次影响规则集合（与更新预览同一解析）；
  - 查询当前租户 finding（`law_code` 匹配/为空/`rule_id` 命中影响规则，`id NOT IN 精确命中集合`，`tenant_id` 过滤），逐条走 `possible_related_match`；
  - 仍按当前租户审查分组（审查不存在/跨租户丢弃），按 `created_at desc, id` 与严重度/规则/id 排序；
  - 按常量上限截断，返回 `{note, review_count, finding_count, truncated, reviews[{review_id, document_filename, review_status, created_at, candidates[{finding_id, rule_id, rule_name, severity, law, article, decision_status, decision_note, match_reason, match_detail, matched_articles}]}]}`；`review_count`/`finding_count` 为截断前总数；
  - `empty_possible_related()` 给出稳定空结构，空 diff / added-only / 无候选时照常返回。
- `build_impact()` 初始结果加入 `possible_related` 空结构；精确匹配循环收集 `exact_finding_ids`，在「精确无命中提前 return」之前计算并写入 `result["possible_related"]`，保证仅可能相关时也能返回折叠区，并保证精确/可能相关不重叠。
- `affected_rules_report` 与 `impact_notices.py` 不改：提示生成只读 `impact.reviews`/`tasks`，可能相关天然不生成提示。

### API 模型（`src/idca/api/schemas.py`）

- 新增 `LawImpactPossibleFindingRead`、`LawImpactPossibleReviewRead`、`LawUpdateImpactPossibleRelated`；`LawUpdateImpactRead` 增加 `possible_related`（带默认工厂，旧响应兼容）。路由与权限不变。

### 前端（`apps/web`）

- `src/lib/types.ts`：新增 `LawUpdateImpactPossibleReason` / `LawUpdateImpactPossibleFinding` / `LawUpdateImpactPossibleReview` / `LawUpdateImpactPossibleRelated`，`LawUpdateImpact` 增加 `possible_related`。
- `src/app/law/page.tsx`：`LawUpdateImpactPanel` 在受影响整改任务与说明与边界之间新增默认折叠的 `<details>`「可能相关（仅线索，未核实）」（显示 `finding_count 条结论 / review_count 个审查`、边界说明、按审查分组的候选、线索类型标签「法规/条号线索」「规则映射线索」、`match_detail`、复核状态/备注、审查链接、截断提示）；影响摘要说明同步改为「旧记录若仅有线索列在下方折叠区，不进入精确统计，也不生成复查提示」；新增 `POSSIBLE_REASON_LABELS`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/impact.py`、`domains/law/updates.py`（`law_name_key` 公开）、`api/schemas.py`、`apps/web/src/lib/types.ts`、`apps/web/src/app/law/page.tsx` |
| 接口 API | 是（新增字段） | `GET /api/v1/law/updates/{id}/impact` 新增 `possible_related`；既有字段与 `summary` 不变；权限/状态码不变 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 不改规则 YAML，仅复用 `affected_rules_report` 的影响规则结果 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 仍按当前租户过滤 finding 与审查，跨租户数据不出现；只读无写入 |
| 审计 | 否 | 不新增审计事件、不写审计 |

## 4. 兼容性与迁移

- `possible_related` 为新增只读字段：老客户端忽略未知字段即可；前端与后端同步升级。空 diff / added-only / 无候选时返回稳定空结构（`review_count=0`、`finding_count=0`、`truncated=false`、`reviews=[]`）。
- `notes` 从 3 条增至 4 条（新增「可能相关」边界说明）；返回顺序固定为 `IMPACT_NOTES`。
- 既有精确清单/提示行为不变；此前被精确清单排除的旧 finding 现在会出现在 `possible_related`（仅线索展示，不改变计数与提示）。
- 无数据库变更、无数据回填；旧 finding 的 `law_code`/`law`/`article` 展示字段原样读取，不修改历史数据。
- `updates.py` 仅将 `_law_name_key` 重命名为公开 `law_name_key`，仓库内调用点同步更新，函数语义不变。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 匹配单测 | `test_possible_related_match_unit_edge_cases`（无快照 law_article / 名称反查 / 未知名称等同 / 权威快照排除 / 空快照纳入 / 其他法规与无交集排除 / rule_mapping / 法规为空规则命中 / 其他法规不命中 / 无关规则不命中） | 通过 |
| 集成：混合来源与租户隔离 | `test_impact_possible_related_mixed_sources_and_tenant_scope`（精确仅含快照命中、可能相关含 law_article 与 rule_mapping、精确 finding 不重复、其他租户不出现、只有可能相关的审查不生成复查提示、`summary` 不变） | 通过 |
| 集成：上限与空结构 | `test_impact_possible_related_truncated_limits`（默认 3 条/2 审查；限额 1 时截断为 1 审查 1 条且总数如实；added-only 空结构） | 通过 |
| 回归既有精确清单 | `test_impact_excludes_findings_without_matching_snapshot` 更新为：精确清单不含旧 finding，`possible_related` 只含 `OLD-1/EMPTY-LAW/NO-LAW`（均为 `law_article`），权威快照不参与 | 通过 |
| 定向测试 | `pytest tests/test_law_update_impact.py` | **14 passed**（38.03s） |
| 相关回归 | `pytest tests/test_law_update_impact.py tests/test_law_impact_notices.py tests/test_law_impact_withdrawal_service.py tests/test_law_updates.py` | **82 passed**（185.30s，1 既有 alembic 弃用警告） |
| 前端类型 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 静态检查 | `ruff check` 改动 Python 文件 | All checks passed |
| 数据清单 / 日志 | `build_data_manifest.py --generate/--check`、`check_changelog.py --mode all` | 28/28 通过（版本 0.401.0）；变更日志校验通过 |

未验证：未在真实浏览器中打开 `/law` 折叠区截图验收（本轮只读 UI 依赖 tsc 与 API 集成测试）；未连接真实 PostgreSQL；未在真实库写入任何数据。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/law/impact.py src/idca/domains/law/updates.py src/idca/api/schemas.py apps/web/src/lib/types.ts apps/web/src/app/law/page.tsx tests/test_law_update_impact.py`。
2. 版本与记录：三处版本号回退到 `0.400.1`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤（无表结构变化；`possible_related` 为新增只读字段）。

## 7. 遗留与下一步

- P1-B 第三阶段仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、规则清单与提示严格同源（跨一致性测试/口径说明）、大租户收件箱/影响面板分页与限流、Action 按负责人限制、任务级深链（`/remediation?task=` 已支持，影响面板/通知可接）。
- 前端真实浏览器验收与窄屏检查待补；本轮未做全量后端套件，仅定向四文件 82 passed。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；代码审核余量 medium 38 / low 31 未变。

## 8. 决策记录

1. **只做确定性线索，不做模糊关键词**：`law_article`（法规+条号）与 `rule_mapping`（影响规则映射）可复现、可解释、可测试；不做自由文本关键词匹配，避免误报与「看起来相关」的噪音。
2. **权威快照优先**：旧 finding 若快照已记录法规代码或条号，说明审查时已有依据，精确匹配已按快照裁决；即便快照未命中，也不按展示字段把它拉回「可能相关」，避免与精确清单冲突或掩盖快照缺失问题。
3. **可能相关独立分组、不进 `summary`**：`summary` 继续保持精确口径（`affected_*_count`），可能相关只放在 `possible_related` 自己的计数里，避免用户把线索误当已确认受影响项目；`impact_notices` 只读 `reviews`/`tasks`，天然不生成提示。
4. **固定上限 50 条/20 审查 + `truncated`**：大租户下控制响应体量；总数如实返回，截断时提示到审查页核对，后续再按需加分页参数。
5. **`possible_related` 无候选也返回稳定空结构**：前端字段与测试形状稳定，避免「字段不存在」与「无候选」语义混淆。
