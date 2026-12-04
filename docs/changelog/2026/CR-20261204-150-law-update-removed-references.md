# CR-20261204-150 · 删除条文引用检查

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-150 |
| 项目版本 | v0.112.0 → v0.113.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端与前端） |
| 关联里程碑 | M1 内测 · 法规库治理 |
| 关联 CR | CR-20261204-130（问答反馈）、CR-20261204-134（更新单自动建单）、CR-20261204-092（会签与回滚） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规更新单应用删除条文时，此前只提示「哪些内置规则受影响」，但没有提示两类真实引用：

1. **删除条文仍被内置规则引用**：规则以该条为判定依据，条文删掉后规则失去法条支撑（此前只对变化条号计算影响规则，删除条号不单列）。
2. **租户问答记录仍引用删除条文**：历史问答答案的依据/召回里含这些条号，删除后这些答案的法条依据失效，但没有任何入口可以发现。

运营需要在上报/应用更新前就知道影响面，而不是事后从问答记录里翻。

## 2. 变更内容

### 2.1 领域服务（`domains/law/updates.py`）

- 新增 `removed_rule_refs(diff, law_code)`：取 `diff["removed"]` 的条号，复用 `affected_rules` 求与内置规则（仅 PIPL）的交集，返回「删除条文仍被哪些规则引用」清单。
- `preview_update` 在返回前写入 `diff["removed_references"]`：创建更新单时该清单随 diff 一并持久化。
- `apply_update` 在写回 diff 前按最新库状态**重算** `removed_references`：从预演到应用期间语料或规则可能变化，以应用时口径为准。
- 新增 `_qa_article_numbers(result)`：从问答结果快照的 `retrieved` 与 `basis` 中提取条号并解析成中文数字（兼容 `第四十五条` 这类格式），非对象结果回空集。
- 新增 `qa_reference_check(session, tenant_id, law_code, removed_nos)`：租户内、`status == "answered"`、`law_code in (law_code, "")`（未限定法规的提问也计入）、按 `created_at` 与 `id` 倒序取最近 `QA_SCAN_LIMIT = 5000` 条，逐条取条号交集；返回 `{article_nos（升序）, qa_records（命中条数，按记录计）, scanned, truncated}`。超过上限时 `truncated = true`。

### 2.2 Schema 与接口

- 新增 `LawQaReferenceCheckRead`：`article_nos` / `qa_records` / `scanned` / `truncated`。
- `LawCorpusDiffRead` 增 `removed_references: list[LawAffectedRuleRead]`（默认空列表，兼容历史更新单的 diff JSON 无该键）。
- `LawCorpusUpdateRead` 增 `qa_references: LawQaReferenceCheckRead | None`。
- `routers/law.py` 的 `_update_read` 增 `tenant_id` 参数：非空时现算 `qa_reference_check` 并填入 `qa_references`；`create_corpus_update` 与 `get_corpus_update` 传入 `user.tenant_id`，列表/应用/会签/回滚/弃用沿用默认值不计算（避免列表接口放大开销）。

### 2.3 前端（`/law` 更新单）

- 删除条文被内置规则引用时显示红色提示：逐条列 `${rule_id} ${name}（${changed_articles}）`。
- 存在删除条文时显示「问答引用检查」按钮：按需拉取详情，结果行显示「本租户 N 条问答仍引用：…」，超过扫描上限附「（仅扫描最近 5000 条）」；未命中显示「本租户最近 N 条问答未引用删除条文」。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移；更新单 diff JSON 新增 `removed_references` 键，旧记录缺键按空列表处理 |
| 接口 | 更新单创建与详情响应新增 `qa_references`；diff 新增 `removed_references`（均向后兼容） |
| 前端 | `/law` 页面更新单区块 |
| 测试 | `tests/test_law_updates.py` 新增 4 项用例 |

## 4. 兼容性与迁移

- 无迁移。历史更新单详情返回 `removed_references: []`（字段默认空列表），前端不显示红色提示，符合「当时未计算」的语义。
- `qa_references` 只在创建与详情响应出现；列表接口不返回该字段（`None`），旧客户端不受影响。
- 问答引用按请求租户现算，不落库：更新单全租户共享而问答记录按租户隔离，持久化会把某一租户的引用情况泄露给其他租户。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_law_updates.py -q` → **20 passed**。新增覆盖：`removed_rule_refs` 只对 PIPL 命中、非 PIPL/空删除回空；预览差异的 `removed_references`（`test_preview_reports_removed_references_for_pipl`）；`qa_reference_check` 租户隔离（TENANT_A 命中、TENANT_B 为 0、空删除返回全零结构）；更新单创建与详情返回 `qa_references`（创建者/复核者非零、外部租户为 0，用例末尾清理数据）。

**5.2 静态检查**：`ruff check src tests scripts` 全部通过；`apps/web` 下 `npx tsc --noEmit` 无错误。

**5.3 全量回归**：`pytest -q` → **465 passed + 6 skipped**；设 `IDCA_TEST_POSTGRES_URL`（嵌入式 PostgreSQL 16）后 **470 passed + 1 skipped**，SQLite 与 PostgreSQL 两档均为本次改动后实测。

## 6. 回滚方案

1. 前端回退更新单区块的提示与按钮（接口字段可继续返回，页面不读即可）。
2. 移除路由里的 `qa_references` 计算与 schema 字段；已持久化的 `removed_references` 留在 diff JSON 中无害，可保留。
3. 无数据库变更，无需 downgrade。

## 7. 遗留与下一步

- 问答引用只扫描最近 5000 条已回答记录（`truncated` 标记提示可能不全），更早记录未计入。
- 只按条号命中计数，不逐条列出「哪条问答失效」；不做引用自动改写或失效标注。
- `qa_reference_check` 在详情请求时现算，每次打开详情都会扫一次库；租户问答量很大时可考虑缓存或异步化。
- 规则引用只覆盖 PIPL 内置规则（沿用 `affected_rules` 的口径），自定义规则与外部制度不在范围内。

## 8. 决策记录

- **引用检查不落库**：更新单是全租户共享的，而问答记录按租户隔离；若把某租户的引用统计写进更新单，会向其他租户泄露该租户的问答活跃情况。因此按请求租户现算。
- **应用时重算 `removed_references`**：创建到应用之间语料或规则可能变化，以应用时口径为准，避免应用后显示过期影响面。
- **扫描上限 5000 并提供 `truncated`**：一次删除条文的全表扫描在大租户上可能很慢；用上限 + 显式标记换取确定性延迟，页面明确告诉用户结果可能不全。
- **按条号而非按全文匹配**：问答结果里条号是结构化字段（`retrieved` / `basis`），按条号匹配准确且成本低；全文匹配会把正文里的引用也算进来，超出「答案依据失效」的语义。
- **`law_code in (law_code, "")` 也统计未限定法规的提问**：这类提问可能召回到被删除条文，漏掉会低估影响面。