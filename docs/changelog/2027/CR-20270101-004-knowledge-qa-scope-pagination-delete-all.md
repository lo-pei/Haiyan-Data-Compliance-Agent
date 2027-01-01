# CR-20270101-004 · 本地知识库问答记录：范围切换（当前库/全部历史）+ 分页控件 + 删除全部

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20270101-004 |
| 项目版本 | v0.409.0 → v0.410.0 |
| 变更类型 | feat（新增能力：问答历史范围切换与分页、批量删除本人全部记录；向后兼容） |
| 日期 | 2027-01-01 |
| 责任人 | A（本地知识库维护） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261230-015（本地知识库问答记录落库与历史/详情/删除）、CR-20270101-003（同批次前置：单条导出与留存清理脚本）、交接计划《IDCA-剩余工作详细计划书-20261230.md》§4.5.3「本地知识库问答的后续小项」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

CR-20261230-015 的问答历史 UI 固定为「当前知识库最近 20 条」，CR-20270101-003 补了单条导出与留存清理脚本，但交接计划 §4.5.3 列出的三个可用性缺口仍未解决：

1. **看不到全部历史**：`GET /qa-records` 早就支持不传 `base_id` 返回全部，但 UI 只能看当前分知识库；分知识库删除后其历史记录（仍可读）在页面上无入口。
2. **超过 20 条无法翻页**：接口支持 `limit/offset` 与 `total`，页面却只取最近 20 条且无分页控件，用户无法查看更早记录。
3. **无法批量清理**：只能逐条删除；积累较多时清理成本高，用户侧也没有「删除全部」入口（留存脚本是运维手段，不面向用户）。

**范围边界（本批不做）**：不做已删除知识库的「按 base 分组筛选」、不做跨知识库搜索问答记录、不做软删除/回收站、不把批量删除接入归档（清理直接硬删除）；不改变单条导出与留存清理脚本的行为。

## 2. 变更内容

### 2.1 领域层：`src/idca/domains/knowledge/local_store.py`

- 新增 `delete_qa_records(session, *, user, base_id=None) -> (data, detail)`：
  - 条件固定为 `tenant_id + user_id`（跨账号 / 跨租户无法命中），`base_id` 去空白后仅作附加过滤；
  - 不校验分知识库是否仍存在，便于连已删除知识库的历史一起清理；
  - `delete(...).execution_options(synchronize_session=False)` + `commit()`，返回 `{"deleted": N, "base_id": "<base_id 或空串>"}`；
  - 审计 `detail = {"scope": "base"|"all", "base_id": ..., "deleted": N}`，**不含**问题与回答原文。

### 2.2 接口：`src/idca/api/routers/knowledge_workspace.py`

- 新增 `DELETE /api/v1/knowledge/workspace/qa-records`：
  - 仅要求登录（`CurrentUser`）；未认证 401；
  - 可选查询参数 `base_id`（不传 / 空串 = 删除本人全部记录）；
  - 响应 `{deleted, base_id}`，写审计 `knowledge_qa_records_deleted`（范围 + 条数）；
  - 与既有 `DELETE /qa-records/{record_id}` 路径不冲突，单条删除语义不变。

### 2.3 前端：`apps/web/src/lib/knowledgeWorkspaceApi.ts`、`components/KnowledgeHub.tsx`、`components/KnowledgeQaHistoryPanel.tsx`

- `knowledgeWorkspaceApi.ts`：新增 `deleteAllWorkspaceQaRecords(baseId?)`（`DELETE /qa-records`，可选 `?base_id=`）。
- `KnowledgeHub.tsx` 的 `AskPanel`：
  - 新增模块常量 `QA_RECORD_PAGE_SIZE = 20`；
  - 新增状态 `recordScope`（`"base" | "all"`）、`recordOffset`、`deletingAll`、`deleteAllError`、`deleteAllNotice`；
  - 列表加载改为按范围 + `offset` 请求（`scope === "base"` 时传 `base.id`，否则不传 `base_id`），依赖 `[base.id, recordScope, recordOffset, recordsVersion]`；
  - 空页回退：删除后当前页为空但总数 > 0 时自动跳到最后一页（用 `total` 计算最后页起点，最多重取一次）；
  - 切换范围：回到第一页并清空选中记录与提示，避免跨知识库串详情；
  - 单条删除成功后递增 `recordsVersion` 重载一次，校准 `total` 与分页；
  - 新增 `removeAllQaRecords()`：按当前范围调用批量删除，成功后清空列表 / 选中 / 当前回答 / 页码归零并提示「已删除 N 条问答记录，原始笔记未受影响。」，失败展示局部错误；
  - 新问答提交成功时若不在第一页则回到第一页（新记录排最前），在第一页则保留乐观插入；
  - 快照面板的 `baseId` 在「全部知识库」范围下传空串，使其他知识库的记录也能正常展示快照（不再被判为「不属于当前知识库」）。
- `KnowledgeQaHistoryPanel.tsx`：
  - props 新增 `scope` / `onScopeChange` / `pageSize` / `offset` / `onPageChange` / `deletingAll` / `deleteAllError` / `deleteAllNotice` / `onDeleteAll`；
  - 标题「最近问答」改为「问答记录」，计数改为「共 N 条 · 第 X/Y 页」，说明文案按范围区分（当前知识库 / 全部知识库含已删除库历史）；
  - 标题右侧新增范围切换（`本知识库` / `全部知识库`，`aria-pressed` 标示当前项）与「删除全部」按钮（`data-testid="qa-history-delete-all"`）；
  - 删除全部二次确认区（`role="group"` + `data-testid="qa-history-delete-all-confirm"`）：写明范围、条数与「不会删除原始笔记 / 不可恢复」，失败可重试，成功后显示 `qa-history-delete-all-done` 提示；
  - 列表下方新增分页 `<nav aria-label="问答记录分页">`（上一页 / 第 X/Y 页 · 共 N 条 / 下一页，加载中禁用），仅 `pageCount > 1` 时渲染。

### 2.4 测试：`tests/test_knowledge_qa_history.py`

- 新增 `test_delete_all_qa_records_scope_isolation_and_audit`：
  - 构造同一账号两个分知识库（base1 两条、base2 一条）与另一租户（outsider）一条记录；
  - 未认证 `DELETE /qa-records` → 401；
  - `?base_id=base1` → `{"deleted": 2, "base_id": base1}`，base1 记录消失、base2 与另一租户记录保留，列表 total 分别 0 / 1；
  - outsider 删除全部 → 只删自己 1 条，不碰 TENANT_A 记录；
  - 本人删除全部 → `deleted: 1`，再删 → `deleted: 0`，列表 total 归零；
  - 审计 `knowledge_qa_records_deleted`：`scope=base` 一条（租户、操作者、`base_id`、`deleted=2`，字段集合固定）；`scope=all` 两条（deleted 0/1）与 TENANT_B 一条（deleted 1）；序列化后不含问题原文。

### 2.5 文档与版本

- 四处版本号 `0.409.0` → `0.410.0`（`pyproject.toml` / `src/idca/__init__.py` / `uv.lock` / `README.md` 徽章）；`docs/data-manifest.json` / `docs/data-snapshot.md` 重新生成（head 仍 `0102_revision_check_amendments`）。
- 新建本 CR；`docs/changelog/README.md` §6 末尾追加索引行；更新 `docs/changelog/STATE.md`（版本、§2 新增行、§3 接口清单补批量删除行、§4/§7/§8 遗留项收敛）与 `docs/产品与功能完善计划-20261229.md`（版本链、Phase 2 状态与执行记录）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/knowledge/local_store.py`、`api/routers/knowledge_workspace.py`、前端 `knowledgeWorkspaceApi.ts` / `KnowledgeHub.tsx` / `KnowledgeQaHistoryPanel.tsx` |
| 接口 API | 是（只增） | 新增 `DELETE /api/v1/knowledge/workspace/qa-records`（可选 `base_id`）；既有列表/详情/删除/导出接口与响应结构不变 |
| 数据模型/迁移 | 否 | 无表结构变化，无迁移；head 保持 `0102_revision_check_amendments` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是（沿用登录身份） | 批量删除严格限定 `tenant_id + user_id`，跨账号/跨租户不可命中；未认证 401；审计只记范围与条数 |
| 审计 | 是（新增事件） | `knowledge_qa_records_deleted`：`scope` / `base_id` / `deleted`，不含问答原文 |

## 4. 兼容性与迁移

- **数据库**：无迁移，已有库与既有记录不受影响。
- **API**：纯新增端点；`DELETE /qa-records/{record_id}` 与列表/详情/导出语义均未改变。
- **前端**：问答历史标题由「最近问答」改为「问答记录」，并新增范围切换、分页与「删除全部」；原有单条选择 / 快照 / 行内删除行为保留；「全部知识库」范围下快照面板不再做 base 归属校验（记录本就可能属于其他知识库）。
- **行为变化**：单条删除后会重新加载当前页（此前仅本地过滤），`total` 与分页更准确，当前页删空时自动回退到最后一页。
- **回滚**：无需数据库回滚；回退代码与前端后，历史批量删除已产生的数据删除不可恢复（如需恢复依赖数据库备份），审计流水可保留。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 新增批量删除用例 | `pytest tests/test_knowledge_qa_history.py -k "delete_all" -q` | **1 passed**（24.55s） |
| 问答记录整文件回归 | `pytest tests/test_knowledge_qa_history.py -q` | **16 passed**（186.21s） |
| 静态检查 | `ruff check`（`local_store.py` / `knowledge_workspace.py` / `test_knowledge_qa_history.py`） | All checks passed |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | exit 0 |
| 全量回归 | `pytest tests -q` | **1293 passed / 6 skipped**，exit 0（2090.17s；较上批 1292 增加 1 条新增用例） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 通过；**28/28 项通过**（版本 0.410.0、head `0102_revision_check_amendments`） |

未覆盖：真实浏览器点击验收（范围切换、翻页、删除全部二次确认与空页回退）未做，仅做类型检查与后端集成测试；PostgreSQL 实库未跑（本批无迁移）；未对大批量（数百条）记录做性能测量。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/knowledge/local_store.py src/idca/api/routers/knowledge_workspace.py apps/web/src/lib/knowledgeWorkspaceApi.ts apps/web/src/components/KnowledgeHub.tsx apps/web/src/components/KnowledgeQaHistoryPanel.tsx tests/test_knowledge_qa_history.py`。
2. 数据库：无迁移，无需 `alembic downgrade`（head 仍 `0102_revision_check_amendments`）；回滚不会恢复已被批量删除的问答记录，需从数据库备份恢复。
3. 版本与记录：四处版本号回退到 `0.409.0`，删除本 CR 文件，回退变更索引行、`STATE.md` 与 `docs/产品与功能完善计划-20261229.md` 对应段落，重跑 `scripts/build_data_manifest.py --generate`。

## 7. 遗留与下一步

- **已删除知识库的「按库筛选」未做**：当前「全部知识库」范围只是不分库地列出（行内显示记录所属知识库名），没有按已删除分知识库分组或筛选的控件。
- **问答记录跨库搜索未做**：不能按问题关键词 / 状态筛选问答历史（法规问答记录已有同类筛选，可参照补齐）。
- **批量删除无归档**：直接硬删除；如合规要求先归档，可复用 `reviews/archive.py` 另立 CR。
- **真实浏览器验收未做**：范围切换、翻页、删除全部二次确认、空页回退与快照面板在「全部知识库」下的表现，建议在真实页面点一遍。
- **性能**：列表按 `(tenant_id, user_id, created_at)` 索引分页，未对超大记录量（万级）压测。
- 真实 PostgreSQL 仍未跑（本批无迁移与方言专属语法）。

## 8. 决策记录

1. **批量删除按「范围」而不是按 id 列表**：用户可感知的语义是「清空当前知识库的历史 / 清空我的全部历史」，范围式接口更简单、请求体更小，也避免前端先取全量 id；风险由前端二次确认与后端审计（范围 + 条数）兜住。
2. **不校验 `base_id` 是否存在**：分知识库删除后其历史仍可读（CR-20261230-015 的既有语义），若校验存在性反而无法清理这些「孤儿历史」。
3. **「全部知识库」下快照面板不校验 base 归属**：面板原来的校验是为防止切换 base 后的陈旧响应串库；在全部范围内记录本就可能属于其他知识库，改由父组件在切换范围时清空选中并作废在途响应（`recordsSeqRef`）来保证不串。
4. **单条删除后重新加载当前页**：此前只做本地过滤，`total` 会与服务端不一致、分页页码也可能失真；改为重载一次，并在当前页变空时回退到最后一页，体验与数据一致性兼顾。
5. **删除全部成功后清空 `currentRecordId` 与选中态**：避免快照面板继续请求已删除记录；同时保留 `result`（上方内联回答）不变，用户仍可看到刚才的回答。
6. **分页固定每页 20 条**：与后端 `limit` 上限 50 兼容、与既有交互一致；不提供每页条数切换，避免增加 UI 复杂度。
