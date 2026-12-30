# CR-20261230-011 · P0-3：法规问答引用快照、basis 原句核验与现行语料对比

## 元信息

| CR 编号 | CR-20261230-011 |
| --- | --- |
| 项目版本 | v0.388.0 → v0.389.0 |
| 变更类型 | feat/fix（法规问答条文快照与现行版对比、basis 原句核验、record_id 回填、历史会话水合修复） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成/真实问答与真实现行版变更验证；协作者 qa-citations-backend、qa-citations-ui） |
| 关联 CR | CR-20261230-004（审查引用快照）、CR-20261230-007（报告冻结）、产品建议书二.3、计划 Phase 2 P0-3 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

法规问答在生成时已把召回的 `retrieved` 条文、`basis` 引用与答案一并存入 `LawQaRecord.result`，但界面只展示引用条号、原句与“本次召回”条号列表，用户无法直接查看问答当时的条文版本、施行日期、来源，也无法判断之后的条文变化。本 CR 为**法规问答**新增只读快照与现行版对比：

- 从问答记录的 result 取问答时条文快照与模型引用，不调用模型、不回查当前条文充当旧依据；
- 逐项与当前 `LawArticle` 比较原文、主题、语料版本、施行日期、来源；
- 对 basis 引用原句只在问答时快照中逐字核验，未匹配/无快照/无原句不显示为通过；
- 修复 `qaSession` 直达链接的 SSR 水合不一致，使恢复历史会话后也能展示快照面板。

> 本 CR 只覆盖**法规问答（LawQaRecord）**；知识库/个人知识库问答尚无完整服务端历史与版本模型，引用快照继续作为后续阶段。开放接口/报告导出也未新增问答快照引用格式。

## 1. 实现

### 后端

- 新增 `src/idca/domains/law/qa_citations.py`：只读 `citation_snapshot(session, record)`：
  - 读取 `LawQaRecord.result` 的 `retrieved` 与 `basis`；有效 retrieved 项需 `law_code`、`article_no` 非空，支持 `article_id`/落库 `LawArticleRead.id` 形状；畸形项跳过，保持原顺序。无有效 retrieved → `snapshot_missing`、`items=[]`、`total=0`；可识别 basis 仍输出且 `snapshot_found=false`。
  - 现行条文按 `law_code + article_no` 查询 `LawArticle`；查不到时 `current.available=false`、文本字段为空、message 说明“现行语料中未找到对应条文，无法比对”。
  - 对比字段与顺序固定：`content, topic, corpus_version, effective_date, source_url`；值归一为字符串，不同字段列入 `changes`。`current.available=false` → `changed=null`、`status=current_unavailable`、`changes=[]`。
  - 顶层 `status`：无有效 retrieved → `snapshot_missing`；全部 same → `same`；任一 changed/current_unavailable → `changed`。`changed_count` 仅统计 status=changed 项；`unavailable_count` 仅统计 current_unavailable 项；message 给出“一致 / 存在差异：N 条已变化、M 条现行语料缺失 / 未保存问答时条文快照，无法与现行语料对比”。
  - basis 核验仅依据问答时 retrieved 快照：优先 article_id、否则 article_no；匹配到且 quote 非空时用 `quote.strip() in snapshot.content` 判断 True/False；quote 为空或未找到快照则 null；note 说明“可在问答时条文快照中核对 / 未能在快照原文中逐字匹配，可能为改写 / 未提供原句 / 未找到对应条文快照”。绝不回查现行语料作为快照依据。
- 新增 `GET /api/v1/law/qa-records/{record_id}/citations`（`src/idca/api/routers/law.py`）：
  - `LawReadUser`，租户隔离；记录不存在/跨租户 404；只读，不写审计。
  - 返回 `ApiResponse[LawQaCitationSnapshotRead]`。Schema（`src/idca/api/schemas.py`）：`LawQaCitationCurrentRead`、`LawQaCitationArticleRead`、`LawQaCitationDiffRead`、`LawQaBasisCitationCheckRead`、`LawQaCitationSnapshotRead`；字段与契约见代码。
- **record_id 回填**：`GET /qa-records/{id}` 与 `GET /qa-sessions/{sid}` 的每条 result 若 `record_id` 为空，在响应中补为当前 `LawQaRecord.id`，不覆盖非空值、不写入数据库（`_qa_record_detail`）；解决旧记录先保存 result 后赋 record_id 导致会话恢复取不到快照的问题。`/citations` 使用路径 record_id。
- 无数据库迁移；head 保持 `0096_revision_confirmations`。

### 前端

- 新增 `apps/web/src/components/QaCitationSnapshotPanel.tsx`，在 `apps/web/src/app/law/page.tsx` 当前激活答案区“引用条文/本次召回”之后渲染，传入 `answer.record_id`；`applyAskSession` 对旧数据防御性将空 `record_id` 补为 `item.id`（保留其它字段、不改原响应对象）。
- 面板行为：
  - 自动加载一次，加载中 `role=status` 与“核对中…”；支持“重新核对”刷新（保留旧数据时显示重新核对提示），请求期间禁用/aria-busy；切换记录重新请求、序号守卫忽略陈旧结果；错误仅面板内 `role=alert` 并提供重试。record_id 为空时不发请求并显示无法核对提示。
  - 顶层状态标签：`same=与现行语料一致`、`changed=存在差异`、`snapshot_missing=未保存问答时条文快照`；未知状态不冒充一致。展示总数/变化数/现行版不可用数与 message。
  - 逐条展示问答时快照：法规名·条号、主题、语料版本、施行日期（空显示“日期待核”）、来源（仅 http/https 点击，`target=_blank`、`rel=noopener noreferrer`）、可折叠原文；当前版状态为 same/changed/current_unavailable。changed 时显示变更字段中文标签（content→条文原文、topic→主题、corpus_version→语料版本、effective_date→施行日期、source_url→来源链接）及现行版对应值；current_unavailable 显示后端 message。
  - basis 原句核验逐条显示法规·条号、原句（长文本可折叠）、引用理由、snapshot_found/quote_verified 原始值、note 与结论文案：仅 `snapshot_found=true && quote_verified=true` 显示“原句已在问答时快照中核对”；false 显示可能为改写；未找到快照/无原句/未知均明确标注未通过或未核验。
  - 中性灰白细边框小字号，语义 section/h3/h4/heading、button、details/summary、aria-labelledby、aria-busy、role=status/alert；`flex-wrap`/`min-w-0`/`wrap-anywhere` 窄屏不溢出。
- **问答会话水合修复**：`/law?qaSession=…` 直达/刷新时原在首次渲染 `useState` 初始化器读取 `readQaListState().session`，SSR 拿不到 window 导致 React hydration mismatch。现改为 `initialAskSession` 初始为空，挂载后 effect 读取地址栏并同时设置 `initialAskSession`/`askSessionId`，再加载会话。修复后该链接不再出现水合告警；普通 `/law` 路径未受影响。

## 2. 验证

### 自动检查

- 新增 `tests/test_law_qa_citations.py` **17 项**（含 `/ask` 落库到 `/citations` 的替身 LLM 集成）：test 覆盖 same/changed/current_unavailable/snapshot_missing、五字段顺序、basis 精确命中/改写未命中/无原句/未找到快照、record_id 详情与会话回填且数据库 JSON 不变、404/跨租户、只读性；另对既有 law QA 与 law 相邻套件回归。
- Lead 运行：`test_law_qa_citations.py`、`test_law_qa.py`、`test_law_qa_archive.py`、`test_law.py`、`test_law_updates.py`、`test_law_update_impact.py`、`test_schema_guard.py` → **111 passed**。
- `npx tsc --noEmit` → **exit 0**（水合修复后再次通过）；`py_compile` 通过；无迁移（head `0096_revision_confirmations`）。
- 协作者另报告：新测试 17 项、law QA 相关 54 项、law 相邻 143 项、schema guard 3 项，合计去重 200 passed；ruff 通过。

### 真实模型问答与浏览器验证

- 测试前备份：`var/backups/idca-before-qa-citations-uitest-20261230T141338.db`。
- 通过真实 `POST /api/v1/law/ask` 使用已配置模型（DeepSeek，约 7.2 秒）提问：“个人信息处理者在处理个人信息前应当告知哪些事项？”，law=PIPL、top_k=5：
  - 返回 answered，引用 5 条：PIPL 第十七条、第十八条、第三十条、第三十五条、第二十三条；全部 `corpus_version=2026.12.2`，`effective_date=2021-11-01`，官方来源链接一致。
  - 记录 `record_id=3a71e8a7-6e33-48ef-a068-c946cb829357`、会话 `bb22f62a-5842-4072-9fec-02eff9c9cc94`。`GET /qa-sessions/{sid}` 的 result.record_id 已回填为同一 id。
  - 初始 `GET /citations`：`status=same`、total=5、changed_count=0、unavailable_count=0、message=“问答时条文快照与现行语料一致”；5 条 basis 均 `snapshot_found=true`、`quote_verified=true`。
- 真实 Headless Chrome 打开 `/law?qaSession=bb22f62a…`：
  - 面板自动加载，显示“问答引用快照 / 与现行语料一致 / 条文总数 5 / 存在差异 0 / 现行版不可用 0”；逐条显示条号、主题、语料版本 2026.12.2、施行日期 2021-11-01、官方来源链接、可折叠原文；basis 5 条全部显示“原句已在问答时快照中核对”，无面板错误。
  - 临时修改现行语料：将 PIPL 第十七条正文追加“（测试修订）”并把 corpus_version 改为 `2026.12.30-qa-test`；删除现行 PIPL 第十八条（测试后随备份恢复）。点击“重新核对”后：
    - 面板显示“存在差异”，“条文总数 5 / 存在差异 1 / 现行版不可用 1”，message“问答时条文快照与现行语料存在差异：1 条已变化，1 条现行语料缺失”。
    - 第十七条：显示变化标签“条文原文、语料版本”，问答时快照原文仍为 230 字版，现行版原文 236 字并带“有变化”，现行语料版本 `2026.12.30-qa-test`；第十八条：显示“现行版不可用：现行语料中未找到对应条文，无法比对”；其余三条仍一致。
    - basis 5 条仍全部按问答时快照核对为 True，未因现行条文变化而误报引用原句失效。
  - **水合验证**：修复前 `/law?qaSession=…` 出现 React hydration mismatch 异常；修复后同链接与普通 `/law` 均无 console error/exception，面板正常加载。
- **测试后恢复**：停止后端、恢复测试前备份、关闭 Chrome、删除 token、重启后端。恢复后核对：文档 12 / 审查 12 / finding 190 / 法规更新单 0 / 法规问答记录 0 / 修订稿复查 0 / 报告版本 0；law_articles 210 条，第十七条原文恢复原尾句、第十八条已恢复；迁移 head 0096。

## 3. 未完成边界 / 已知限制

- 只补齐**法规问答**的引用快照/对比；知识库问答（云端/本地）尚无持久化问答历史与条文版本快照，仍属后续。
- 仅展示与对比问答时 result 中已有的 `retrieved` 条文与 `basis` 引用；旧记录未保存 retrieved 会显示 snapshot_missing，无法回填当时原文；basis 未找到对应快照时只标记未核验。
- basis 原句核验是逐字包含检查；模型可能引用改写、省略或标点变化，此时 quote_verified=false，界面如实提示“可能为改写/未逐字匹配”，不等于引用完全错误，也不重新调用模型判断。
- `/citations` 只读取并比较，不修正历史问答记录、不保存比较结果；比较为实时结果，现行语料/条文后续变化会改变下次对比状态。
- 现行条文被删除/查不到时仅显示 current_unavailable；可能因法规版本改名/改号造成，需人工核对，本 CR 不做条号映射。
- `result.record_id` 仅在 `/qa-records/{id}`、`/qa-sessions/{sid}` 响应回填；POST `/qa-records/{id}/feedback` 等其它返回该详情形状的端点未统一回填（后续可复用小 helper）；数据库原 JSON 仍未改。
- 本次实际模型调用、浏览器对比与临时语料修改/删除仅在本地 SQLite 验证，测试后已恢复；未做 PostgreSQL、多租户真实模型与知识库问答端到端验证。
- 未新增前端自动化测试（mock/SSR 与静态断言由协作者、真实浏览器/console 检查由 lead 完成）；未运行 next build（避免破坏共享 dev 缓存）。

## 4. 文件与回滚

- 后端：新增 `src/idca/domains/law/qa_citations.py`、`tests/test_law_qa_citations.py`；修改 `src/idca/api/routers/law.py`、`src/idca/api/schemas.py`。
- 前端：`apps/web/src/lib/types.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/components/QaCitationSnapshotPanel.tsx`（新）、`apps/web/src/app/law/page.tsx`（面板接入、applyAskSession 回填、会话水合修复）。
- 文档/版本：本 CR、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`（版本徽章）、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 无数据库迁移；回滚只需还原上述代码/版本。测试生成的真实法规问答记录、临时修改/删除的法规条文与被修改的语料版本均已通过备份恢复清理；工作区有并行未提交改动，本次未单独 git 提交/推送。
