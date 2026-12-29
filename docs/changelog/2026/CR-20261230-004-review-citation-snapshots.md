# CR-20261230-004 · P0-3：审查结论引用快照、报告只读旧依据与现行版对比

## 元信息

| CR 编号 | CR-20261230-004 |
| --- | --- |
| 项目版本 | v0.381.0 → v0.382.0 |
| 变更类型 | feat/fix（审查引用留存、报告、API、迁移、前端侧栏） |
| 日期 | 2026-12-30 |
| 责任人 | A（后端/报告；协作者 citations-backend）、A（前端；协作者 citations-ui） |
| 关联 CR | 产品建议书二.3、产品与功能完善计划 Phase 2 P0-3、CR-20261230-002（规则显式法规代码） |
| Git commit | 见包含此文件的提交 |

## 用户要求与依据

按产品建议书二.3「把每一条重要结论变成能复核的引用」：让审查结论、报告导出回看都能找到当时的法规条号、版本、施行日期和条文原文；法规语料后续更新或原件不可用时，不能静默换版；旧报告仍可读当时依据，并可主动与现行版对比。

## 1. 范围与数据模型

- 本 CR 先覆盖 **审查结论（Finding）** 及其报告、详情侧栏；法规问答/知识库引用的同类快照仍属后续阶段。
- `Finding` 新增两列（`src/idca/platform/models.py`）：
  - `law_code: str = ""`（便于按法规/条号反查）；
  - `citation_snapshot: JSON = {}`（旧审查无快照保持空对象）。
- Alembic 新迁移 `0093_review_citation_snapshot`（`down_revision=0092_data_integrity`），SQLite/PostgreSQL 兼容；实测临时 SQLite 升级/降级通过。生产 `var/idca.db` 迁移结果见 §5。
- 快照 schema `idca-review-citation-v1`（`src/idca/domains/reviews/citations.py`）：
  - `captured_at` UTC ISO；
  - `rule`: `rule_id / rule_name / rule_set_version / severity / category / suggestion`；
  - `document`: `document_id / filename / sha256 / page_count`；
  - `law`: `law_code / law_name / article_no / article_text / topic / corpus_version / effective_date / effective_date_status / source_url / snapshot_status`；
  - `article_text` 来自审查执行当时的内置 `LawArticle` 法规语料（PIPL/DSL/CSL 等）；支持「第X条至第Y条」范围和顿号引用，区间内任一条缺失按未收录处理；
  - `snapshot_status`: `captured`（已保存条文原文）/ `article_not_indexed`（有法规代码但当时语料未收录）/ `law_code_missing`（无法确定法规代码）；没有原文时明确标出，不拿现行语料补位；
  - `effective_date` 缺失时存空串且 `effective_date_status="pending"`，报告/UI 显示「日期待核」，不推算生效日。

## 2. 审查执行与报告

- `ReviewService.execute`：在规则引擎命中、语义合并后，按当时法规语料一次性加载涉及法规并捕获每条 Finding 快照，随 Finding 同一事务入库；不改变命中规则、双通道、证据 quote/char 区间、人工复核/整改/恢复逻辑。
- 报告（`src/idca/domains/reviews/report.py`）三种格式 × 三种模板（Markdown/DOCX/PDF × standard/executive/audit）均只读取 `finding.citation_snapshot`，展示：
  - 审查时法规名+条号；条文原文；语料版本；施行日期（缺失→日期待核）；来源链接；
  - 无快照旧数据：回退原 `law/article` 并注明「未保存审查时法条快照」，**不回查现行语料冒充历史依据**；
  - `article_not_indexed` / `law_code_missing` 明确提示未收录或未确定法规代码。
  - 原 Evidence 原文引用与字符位置逻辑保持；缺口表不展示法条依据，保持原表。
- `archive.py` 归档 findings 时一并保留 `law_code` 与 `citation_snapshot`，不丢历史快照。
- **未声称**：本 CR 不是完整不可变报告归档；审查时间/规则版本/人工决定已有持久化，但报告仍按当前审查/整改状态动态生成；完整报告快照与知识库/QA 引用快照留待后续阶段。

## 3. 对比 API 与前端

- 新增 `GET /api/v1/reviews/{review_id}/findings/{finding_id}/citation`（`ReviewReadUser` 权限，租户隔离；跨租户/不存在 finding 404，无权限 403）：
  - `data.snapshot`：落库快照；旧数据为 `{}`；
  - `data.current`：实时读 `LawArticle` 的十个键（`available/law_code/law_name/article_no/article_text/topic/corpus_version/effective_date/source_url/message`）；
  - `status`：`same` / `changed` / `snapshot_missing` / `current_unavailable`；`changed` 为 bool 或 null（不可比时 null）；
  - `changes`：按 `article_text → topic → effective_date → corpus_version → source_url` 顺序列出存在差异的字段名；
  - `snapshot_missing`：旧数据无快照，`current` 仍返回现行条文但 message 明确「不代表审查当时依据」；
  - `current_unavailable`：快照未收录原文或现行语料找不到该条文，`changed=null`；
- 前端（`apps/web/src/app/reviews/[id]/page.tsx` + `lib/reviewCitation.ts` + `lib/api.ts#getFindingCitation` + types）：
  - 在「证据与依据」区域原引用与位置之后加入「审查时引用快照」面板：法规名/条号、法规编码、主题、施行日期、语料版本、条文原文（长文可折叠）、来源链接、快照状态；可展开查看规则版本/规则名称/文档名/文档版本/文档 SHA-256/快照保存时间；
  - 无快照旧数据、`article_not_indexed`、`law_code_missing` 均有明确说明，不用现行语料填充快照空位；
  - 来源链接仅允许 http/https，其他协议/畸形地址按纯文本展示；
  - 「与现行版对比」按需请求：loading/错误状态仅作用于面板 `role=alert`，不影响采纳/驳回/恢复/转整改；展示四种 status、变更字段标签、现行版条文/版本/施行日期/来源及 message；
  - 切换 finding/审查时清空对比状态并使旧请求失效；`details/summary` 原生键盘可操作，窄屏长文换行；沿用中性灰白样式。

## 4. 验证

- 后端协作者：`tests/test_review_citations.py` 新增 **10 个用例**；目标套件（test_review_citations、test_reviews、test_report_templates、test_report_pdf、test_finding_decisions、test_batch_decision、test_review_remediation、test_review_retention、test_review_archive_crypto、test_review_retry、test_review_backoff、test_review_lease、test_semantic、test_batch_review、test_open_api）**135 passed**；ruff 通过；临时 SQLite 迁移升级/降级通过。
- Lead 集成复跑：`tests/test_review_citations.py tests/test_reviews.py tests/test_report_templates.py tests/test_report_pdf.py tests/test_review_remediation.py tests/test_finding_decisions.py -q` → **60 passed**；`npx tsc --noEmit` 通过。
- 覆盖内容：PIPL/DSL/CSL 新审查快照（含第44–47条区间）、NDSR 未收录条文（article_not_indexed）、修改 LawArticle 后旧审查快照与 Markdown/DOCX/PDF 仍显示旧条文与旧版本、对比接口 same/changed/current_unavailable、旧数据无快照接口与报告提示、缺失日期显示「日期待核」、跨租户/不存在/无权限、迁移 head/down_revision。
- 前端协作者：`npx tsc --noEmit` 与 `npx next build` 通过；Node 临时逻辑测试 11 组通过（快照识别/日期/URL 安全/changes/状态文案/页面接线）；隔离真实联调结果见 §5。
- 迁移生产库后 lead 最终复跑（`test_review_citations.py`、`test_reviews.py`、`test_report_templates.py`、`test_report_pdf.py`、`test_report_cover.py`、`test_report_settings.py`、`test_report_word_layout.py`、`test_review_archive_crypto.py`、`test_finding_decisions.py`、`test_review_remediation.py`）→ **91 passed**；`tsc`、`py_compile`、`check_changelog` 通过；后端 `/healthz` 为 `0.382.0`，迁移 head 为 `0093_review_citation_snapshot`。

## 5. 集成与生产迁移（lead 补充）

- 生产库迁移：写库前备份（`var/backups/idca-before-citation-snapshot-*.db`）；`alembic upgrade head` 将 `var/idca.db` 从 `0091_ui_background` 升到 **`0093_review_citation_snapshot (head)`**（同时应用 0092 data_integrity）；`findings` 新增 `law_code` / `citation_snapshot` 列；既有 **12 个审查 / 190 条 finding** 保持空快照（`law_code=''`、`citation_snapshot='{}'`），未回填、不冒充当时依据。
- 重启后端：`/healthz` 返回 `version=0.382.0`，Web 200。
- Lead 真实库 API 验证：审查列表 200（12 条），审查详情 200（15 条 finding，含 `law_code` / `citation_snapshot` 字段且旧 finding 为 `{}`）；`GET /reviews/{review_id}/findings/{finding_id}/citation` 返回 200，旧数据 `status=snapshot_missing`、`changed=null`、`changes=[]`，`current.available=true` 且 message 明确“未保存审查时法条快照；current 为现行语料条文，不代表审查当时的依据”。
- Lead 真实库 Headless Chrome 验证（旧审查 `27476d9d…`）：审查详情「证据与依据」显示「未保存审查时法条快照（仅记录法规名称与条号）」；点击「与现行版对比」后显示「未保存审查时快照，无法对比 / snapshot_missing」「变化字段：无可比快照」与实时现行条文，没有页面级异常；真实库旧数据不显示伪造的条文快照。
- 前端协作者隔离真实联调（临时 SQLite + 真实 FastAPI:18000/Next:13000/Headless Chrome，未触碰真实 DB）：75 项浏览器检查通过，覆盖 `changed`（`changes=article_text/effective_date/corpus_version/source_url`）、`same`、`snapshot_missing`、`current_unavailable`；快照展示、旧数据 fallback、`article_not_indexed`、加载/失败隔离（`role=alert`，不影响采纳/驳回）、切换 finding 清空对比状态、来源链接 only http/https、键盘展开、1440/1024/768/390 无横向溢出。联调后对 UI 做了两处调整：长条文折叠阈值 200→500 字；对比结果移至「与现行版对比」按钮正下方。
- 测试/文档校验（最终）：见 §4；变更日志校验 `check_changelog --mode all` 通过。

## 6. 限制、后续与回滚

- **覆盖范围**：当前仅对内置结构化语料（PIPL/DSL/CSL 等）保存条文原文；NDSR 规则在语料未收录时明确 article_not_indexed，不能展示原文。NDSR 及其他法规条文入库后新建审查即可自动捕获；历史审查不会回填。
- 旧审查没有快照：不回填、不推测；界面/报告明确标注「未保存审查时法条快照」。
- QA 问答/知识库/开放接口的引用快照、完整报告冻结/报告版本列表、法规改版后针对受引用历史工作的定向通知（P1-B）不在本 CR；后续按计划补齐。
- `citation_snapshot` 为 JSON 列；未来格式变更须保持 schema 版本判别（当前 `idca-review-citation-v1`）。
- 回滚：迁移 downgrade 移除 `law_code`/`citation_snapshot`；回滚代码与前后端；已存快照随列删除（如有重要数据须先备份 DB）。生产迁移前数据库备份：`var/backups/idca-before-citation-snapshot-*.db`。
- 工作区有并行未提交改动，本次未单独 git 提交/推送。
