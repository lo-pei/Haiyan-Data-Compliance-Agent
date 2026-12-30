# CR-20261230-007 · P0-3：完整报告冻结、版本列表与历史下载

## 元信息

| CR 编号 | CR-20261230-007 |
| --- | --- |
| 项目版本 | v0.384.0 → v0.385.0 |
| 变更类型 | feat（不可变报告字节快照、版本列表、历史下载、迁移 0094、前端报告版本面板） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成/生产迁移/真实浏览器验证；协作者 report-freeze-backend、report-freeze-ui） |
| 关联 CR | CR-20261230-004（审查引用快照）、产品建议书二.3、产品与功能完善计划 Phase 2 P0-3 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

CR-20261230-004 已让审查结论保存法规引用快照，但报告文件本身仍在每次导出时按**当前**审查状态、模板、抬头、整改任务等实时生成；后续改变 finding 决定、模板或设置，旧报告无法保持原貌。本 CR 增加“完整报告冻结”：用户对指定格式/模板主动保存一份完整文件字节，按审查从 1 递增版本号，之后只能读取/下载已保存字节，不再重新渲染，并提供历史版本列表。

> 现有“导出 Markdown / Word / PDF”仍是**实时导出当前状态报告**，不会自动冻结；冻结是新增加的显式“冻结当前报告”动作。本 CR 不改变既有导出接口行为与导出统计口径。

## 1. 实现

### 数据模型与迁移

- `src/idca/platform/models.py` 新增 `ReportSnapshot`（表 `report_snapshots`）：
  - 标识与归属：`id`、`tenant_id`（索引）、`review_id`（外键 `reviews.id`，CASCADE，索引）；
  - 版本与内容：`version`（同一租户/审查内从 1 递增）、`format`（md/docx/pdf）、`template`（standard/executive/audit）、`filename`、`media_type`、`sha256`、`size_bytes`、`content`（`LargeBinary NOT NULL`，完整原始字节）；
  - 追溯：`created_by`、`created_at`；
  - 唯一约束 `uq_report_snapshots_tenant_review_version(tenant_id, review_id, version)`，复合索引 `ix_report_snapshots_tenant_review_created`。
- 迁移 `0094_report_snapshots`（`down_revision=0093_review_citation_snapshot`）：建表、索引、外键与唯一约束；downgrade 删表/索引，SQLite/PostgreSQL 离线 DDL 已验证；真实库已从 0093 升级到 **0094_report_snapshots (head)**。
- 旧审查没有报告版本：不回填、不自动为历史报告生成快照；页面空状态提示“尚未冻结报告版本”。

### 共用渲染与 API

- 新增 `src/idca/domains/reviews/report_render.py`：`render_report` 统一解析租户默认/显式模板、报告抬头与保密声明、整改任务、Word 版式，按格式生成完整字节、媒体类型、保存文件名与 `Content-Disposition`。既有 `GET /reviews/{id}/report` 改为调用它，**对外行为不变**；冻结服务也调用它，保证实时导出与冻结同源。
- 新增 `src/idca/domains/reviews/report_snapshots.py`：`ReportSnapshotService.create/list/get`；创建时渲染后一次性落库字节、大小、SHA-256；版本号为最大版本 + 1，唯一约束兜底，冲突时回滚并短暂退避重试（最多 8 次），仍失败返回可读 409。列表中延迟加载 `content`，不读取/不返回正文。
- API（`src/idca/api/routers/reviews.py`、`src/idca/api/schemas.py`）：
  - `POST /api/v1/reviews/{review_id}/report-snapshots`，`ReviewWriteUser`（`review:write`），201；请求 `{format?: "md"|"docx"|"pdf"（默认 md）, template?: "standard"|"executive"|"audit"|null}`，`template` 为空取租户默认；返回 `id/review_id/version/format/template/template_label/filename/media_type/sha256/size_bytes/created_by/created_at`。无效格式/模板为可读 400；审查不存在/跨租户为 404。审计 `report_snapshot_created`（含版本/格式/模板/sha256/大小，不记正文）。
  - `GET /api/v1/reviews/{review_id}/report-snapshots?limit=20&offset=0`，`ReviewReadUser`，`limit 1..100`，按 `version` 降序；返回 `{items,total,limit,offset}`；列表项不含 `content`。
  - `GET /api/v1/reviews/{review_id}/report-snapshots/{snapshot_id}/download`，`ReviewReadUser`；按租户+审查+快照三重校验；直接返回**落库原始字节**与保存的 `media_type`、`Content-Disposition` 文件名，不重新渲染；不存在/跨租户/不属于该审查一律 404；审计 `report_snapshot_downloaded` 仅记元数据。
- 时间戳修正：SQLite 取出的 `created_at` 为 naive UTC，`_snapshot_read` 在无时区时补 UTC，使 API 返回 `...Z`；前端时间格式器同时兼容无时区旧串，避免本地显示早 8 小时（联调中实际发现并修复）。

### 前端

- 新增 `apps/web/src/components/ReportSnapshotPanel.tsx` 并接入 `apps/web/src/app/reviews/[id]/page.tsx`，位于审查内容/复核记录下方：
  - 标题“报告版本”，明确说明冻结保存完整文件字节，之后决策、模板、法规或整改变化不会改写旧版本，实时导出仍是当前状态报告。
  - 控件：格式 select（PDF 默认 / Word / Markdown）、“冻结当前报告”按钮、页面当前模板提示（模板由页面顶部“报告模板”控制）；仅审查 `completed` 时可冻结，请求中有同步 ref 防连点与禁用状态。
  - 进入页面加载最近 20 个版本；空状态、加载中、读取失败可重试且只在面板内显示错误，不影响审查详情与复核/整改；冻结成功刷新列表并显示“已冻结为报告版本 vN”，刷新失败时把已返回的版本并入列表并说明。
  - 历史版本行显示 vN、模板名、格式、创建时间（本地时区）、创建者、大小、SHA-256 前 12 位与“下载”按钮；每行独立 busy；下载使用服务端保存的原始字节与 `Content-Disposition` 文件名（兼容无 header 时回退元数据），401 刷新一次，403 显示明确权限原因。旧版本下载对任意审查状态都可用。
  - `types.ts` 增加 `ReportFormat/ReportTemplate/ReportSnapshot/ReportSnapshotPage`；`api.ts` 增加 `createReportSnapshot`、`listReportSnapshots`、`downloadReportSnapshot` 与文件名/错误处理辅助。
- 边界：当前 UI 只加载最近 20 个版本（超过时提示数量，API 已支持 offset，未做“加载更多”）；未预隐藏无 `review:write` 用户的冻结按钮，点击后由后端 403 并在面板内报错。

## 2. 验证

### 自动检查

- 新增 `tests/test_report_snapshots.py` **16 项**：三格式（md/docx/pdf）冻结、默认/显式模板、版本递增与列表倒序、下载原始字节/哈希/大小/媒体类型/文件名一致、无效参数/不存在 404、跨租户拒绝、只读用户可读不可冻结（403）、不可变（改 finding 决策/人工意见、转整改、改租户报告设置后旧字节不变，新版本才反映变化）、并发版本分配（冲突重试、冲突耗尽 409、4 并发版本 1..4）、迁移 0094 downgrade/upgrade 与 0093 链路；`test_review_citations.py` 的迁移 head 断言更新为 0094。
- Lead 运行：
  - 新增与迁移测试：`tests/test_report_snapshots.py tests/test_review_citations.py` → **26 passed**（时区修正后复跑）；
- 最终（时区修正后）：报告/审查相关 12 个测试文件加 `test_health.py` → **113 passed**（其中报告/审查相关 12 文件 **112 passed**，含新增 16 项、`test_reviews.py`、全部报告模板/PDF/封面/设置/Word 版式、归档加密、finding 决策、整改等）；
  - `npx tsc --noEmit` → **exit 0**（时区修正后复跑）；`py_compile` 通过。
- 协作者另报告新增 16 项、15 个 report/review 文件 133 passed，以及 PostgreSQL 离线 DDL 渲染验证。

### 生产迁移与真实浏览器联调

- 迁移前备份：`var/backups/idca-before-report-snapshots-20261230T123716.db`；`alembic upgrade head` 将真实 `var/idca.db` 从 0093 升到 **0094_report_snapshots**（表/列/索引创建成功，初始 0 行）。
- 迁移后、测试前再次备份：`var/backups/idca-before-report-freeze-uitest-20261230T123721.db`。
- 使用已有完成审查 `27476d9d-6eff-48f2-a4cc-52622297927e`（`eval-t10-10-20261224231438.txt`，15 条 finding，测试前均待复核）在 **真实 Headless Chrome 登录态**验证：
  1. 初始“报告版本”面板显示空状态；冻结按钮可用，格式默认 PDF、页面模板为标准报告。
  2. 选择 Markdown 并点击“冻结当前报告”：v1 创建成功；API 列表/下载均 200，sha256 `b4eab4db8958…`，大小 10710 bytes，媒体类型 `text/markdown; charset=utf-8`，下载字节哈希与元数据一致；点击界面“下载”后浏览器实际保存文件与该哈希一致，文件名 `eval-t10-10-20261224231438-标准报告.md`；面板显示“已冻结为报告版本 v1”。
  3. 页面刷新后 v1 仍在；修正后的创建时间显示为本地 `2026/12/30 12:38:11`（API `2026-12-30T04:38:11Z`）。
  4. 通过真实 API 将 finding `CN-PIPL-17-001` 由待复核改为采纳并填写“补充人工复核意见-报告冻结验证-20261230”；刷新页面可看到新复核记录。再次选择 Markdown 冻结 v2：v2 sha256 `7a1344f90688…`、10780 bytes，报告正文包含该意见；v1 的字节、sha256、大小与元数据保持不变，且 v1 不包含该意见。列表按 v2、v1 倒序。
  5. 切换页面模板为“管理层摘要”，选择 Word 冻结 v3：sha256 `e3eda6562230…`、39453 bytes，媒体类型为 DOCX，文件魔数 `PK`；切换为“监管举证”，选择 PDF 冻结 v4：sha256 `955c486c6da1…`、68349 bytes，媒体类型 `application/pdf`，文件魔数 `%PDF-`。API 下载字节与各自元数据一致，UI 列表四项版本、模板、格式与创建时间正确。
  6. 审计：`report_snapshot_created` 4 条、`report_snapshot_downloaded` 6 条（UI 1 次 + API 多次下载），均只含元数据。
- **测试后恢复**：停止后端，恢复迁移后/测试前备份；删除临时 Chrome 下载目录与登录 token；重启后端。恢复后核对：文档 12 / 审查 12 / finding 190 / 报告版本 **0**；被修改 finding 回到待复核且无意见；快照审计事件 **0**；`report_snapshots` 表仍存在（迁移保留在 0094 head），旧审查未生成任何自动快照。

## 3. 未完成边界 / 已知风险

- **不自动冻结**：现有实时导出不创建快照；需要留痕时须显式点击“冻结当前报告”。如果后续产品要求“每次导出自动冻结”，需另行调整交互/权限/统计口径。
- 一次冻结只保存**一个格式 + 一个模板**的完整文件；同一审查的多个格式共用同一递增版本序列，不构成跨格式的同版分组。无版本去重、删除或留存清理策略；继续冻结会持续占用数据库空间（PDF/Word 字节完整入库，备份体积随之增长）。
- UI 仅加载最近 20 个版本并提示总数，未做翻页/加载更多；无并发冻结的前端刷新协作（其他标签页冻结后需刷新或重新进入）。
- 新建快照要求 `review:write`；只读用户可列表/下载，但不能冻结。前端不预先知道权限，无权限时点击冻结会显示 403 原因。
- 真实迁移与联调只在 SQLite 完成；PostgreSQL 仅由协作者做离线 DDL 渲染，未连 PG 实库验证并发/锁重试与 RLS。
- 时区修正只覆盖本 CR 新增的报告版本 API 与面板；其它页面既有的无时区时间串显示不在本 CR 范围。
- 未新增前端真实浏览器自动化用例（本次为 lead 手工 CDP 脚本 + tsc + 后端测试）；未运行 `next build`（避免破坏共享 dev 缓存）。

## 4. 文件与回滚

- 后端：`src/idca/platform/models.py`、`alembic/versions/0094_report_snapshots.py`、`src/idca/domains/reviews/report_render.py`（新）、`src/idca/domains/reviews/report_snapshots.py`（新）、`src/idca/api/schemas.py`、`src/idca/api/routers/reviews.py`。
- 前端：`apps/web/src/lib/types.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/components/ReportSnapshotPanel.tsx`（新）、`apps/web/src/app/reviews/[id]/page.tsx`。
- 测试：新增 `tests/test_report_snapshots.py`，更新 `tests/test_review_citations.py` 迁移 head。
- 文档/版本：本 CR、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`（版本徽章与报告能力说明）、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 回滚：回退代码与版本号；若需撤销数据库表可 `alembic downgrade 0093_review_citation_snapshot`（将删除全部已冻结报告版本字节，先备份）。测试数据已清理，真实库现处于 0094 且无测试快照；工作区有并行未提交改动，本次未单独 git 提交/推送。
