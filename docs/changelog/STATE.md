# 当前基线快照 STATE

> 本文件每次改动后**重写**，用于回答「现在在哪、下一步做什么」。
> 历史事实请查 [变更索引](README.md#6-变更索引) 与各 CR 文件。
> 最后更新：2026-12-22 · 对应版本 `v0.293.1` · 对应 CR [CR-20261222-371](2026/CR-20261222-371-vendor-model-catalog.md)

---

## 1. 项目基线

| 项 | 当前值 |
| --- | --- |
| 项目 | IDCA 智能数据合规 Agent |
| 当前版本 | `v0.293.1` |
| 当前里程碑 | M1 内测（进行中；版本号已进入 0.248.0，M2 试点「3 家客户跑通真实文档」门槛未达成；里程碑重排草案见 [决策与外部阻塞推进](../决策与外部阻塞推进.md) §2） |
| 阶段 | 主体能力可用：登录 → 上传 → 切分 → 规则+语义双通道审查 → 人工复核 → 报告导出 |
| 后端 | Python 3.12（uv），FastAPI + SQLAlchemy + Alembic，SQLite 开发 / PostgreSQL 生产 |
| 前端 | Next.js 15.5 + React 19 + Tailwind v4（`apps/web`） |
| 设计规范 | [docs/design/DESIGN.md](../design/DESIGN.md) |
| 远端 | `https://github.com/lo-pei/idca.git`（公开） |
| 分支保护 | **未生效**：免费账号私有仓库不支持，待学生包 Pro |

## 2. 已完成

| 项 | 产物 |
| --- | --- |
| 需求与设计 | [项目开发计划书](../项目开发计划书.md) v1.1，17 章 |
| 设计规范 | 反 AI 味 10 条、色彩/字体/栅格 token、8 项验收清单 |
| 品牌 Logo | [design/logo](../design/logo/README.md)：方向 A「校验通过 + 数据流线」matplotlib 生成脚本 + 300dpi PNG + SVG + 参考图（CR-344）；尚未接入前端品牌位 |
| 变更日志机制 | [changelog](README.md) 三件套 + [校验器](../../scripts/check_changelog.py) + CI |
| 文档闭环 | 上传 → 解析（txt/md/pdf/docx）→ 条款切分（带偏移）→ 入库 |
| 认证与 RBAC | JWT + Argon2id + 20 权限码 + 6 角色预设，租户取自令牌 |
| 会话管理 | 浏览器侧 access/refresh 走 httpOnly Cookie（SameSite=Lax），401 自动续期一次；Bearer 保留给脚本；刷新令牌轮换 + jti 吊销名单，登出即失效 |
| 登录防护 | 连续失败 5 次锁定 15 分钟（可配），锁定期内密码正确也拒绝；成功登录清零计数 |
| 审计日志 | 新表 `audit_logs`（迁移 0011）：登录成功/失败（未知账号、密码错误、锁定中、停用）、账号锁定、登出、令牌吊销（登出/轮换）、文档上传、审查创建、复核决策全部留痕，含租户、操作者、IP、UA、trace_id；写入失败只记日志，不影响主流程 |
| 审计查询 | `GET /api/v1/audit-logs`（`audit:read`）：租户内按事件/操作者/IP/追踪 ID/时间范围过滤 + 分页倒序（IP 与追踪 ID 自 CR-181 起，精确匹配）；`/audit-logs/export` 按同一筛选导出 CSV（上限 5000 条、带 BOM、含「追踪ID」列）；前端「审计日志」页含全部事件筛选、IP 与追踪 ID 输入、分页、导出与无权空态 |
| 审计读取留痕 | 查询审计流水写 `audit_logs_read`（筛选条件、分页、命中总数），导出 CSV 写 `audit_logs_exported`（同组筛选 + 实际条数）；写入在查询之后，不改变返回结果；前端「审计日志」页新增两个事件筛选项 |
| 审计排序修复 | `record_audit` 写入显式带微秒的 `created_at`（SQLite `CURRENT_TIMESTAMP` 只到秒，同秒流水曾按随机 UUID 排序导致「最新一条」取错）；查询仍为时间倒序 + `id` 兜底，新增同秒连续写入的回归用例 |
| 版本与评测元数据 | `idca.__version__` 同步到 `0.58.3`（`/healthz` 与 OpenAPI 显示真实版本）；评测脚本在 git 不可用时把「代码版本」回落为 `v{__version__}`，不再输出 `unknown` |
| 审计留存 | `IDCA_AUDIT_RETENTION_DAYS`（默认 180，0 关闭）+ [scripts/purge_audit_logs.py](../../scripts/purge_audit_logs.py)（`--days`、`--dry-run`、`--archive-dir`、`--no-archive`），按截止时间先归档再删除过期流水（CR-216），不自动调度 |
| 真实客户端 IP | `IDCA_TRUSTED_PROXIES` 白名单（IP 或 CIDR，非法条目启动即报错）：直连地址命中网段时取 `X-Forwarded-For` 最左的合法地址（`unknown`/带端口等非法值回落直连、IPv6 归一），否则记录直连地址；登录与业务路由共用同一解析（CR-212） |
| 迁移 | Alembic 0001–0076，SQLite 与 PostgreSQL 均 `alembic check` 无漂移；PG 下版本列自动按需加宽到 VARCHAR(255)（CR-146 修真缺陷） |
| 租户隔离 | 令牌 + 服务层强制过滤 + PG RLS 策略 |
| 规则引擎 | YAML DSL（any/all/none/near/regex/negated/unless/组合）+ 33 条《个保法》规则，规则集 2026.12.18（45-001 可携带权改「承诺协助即达标 + 拒绝否决」、23-001 单独同意词表正则化、29-001 敏感词补「体检」、17-001 对象词补「体检/健康档案/病史」、44-001 语义放宽为「任一可执行权利途径即达标」）；语法见 [规则DSL语法](../rules/规则DSL语法.md) |
| 文档索引 | [docs/README.md](../README.md)：规划与设计、规则、评测、变更与进度四类入口 |
| 风险复核 | 采纳/驳回 + 复核意见 + 责任人留痕，审查页实时统计；支持类别/严重度/状态组合筛选、勾选后批量采纳/驳回（上限 100 条，任一条越权即整批拒绝） |
| 复核历史 | 迁移 0023 新建 `finding_decisions`：每次采纳/驳回追加一行（规则与名称快照、结论、意见、操作者邮箱、时间），重跑审查重建风险项也不覆盖；`GET /reviews/{id}/decisions`（`review:read`）时间倒序分页，迁移 0025 加 `restored_from`；审查页「复核记录」服务端分页（每页 10 条），`POST /reviews/{id}/decisions/{decision_id}/restore` 按历史结论重写当前风险项并追加恢复记录（风险项已被重跑重建时 400），写审计 `finding_decision_restored`；归档一并写入 `decisions`（含 `restored_from`），清理时随审查删除 |
| 报告导出 | Markdown、Word 与 PDF 三种格式，三套模板（标准/管理层摘要/监管举证）；抬头、标题、保密声明按租户配置并可按模板覆盖，默认值开箱可用；封面附加文案（报送对象 + 附加说明）可按租户配置（CR-176）；Word 报告版式三选一（经典 / 公文 / 商务）可按租户配置并作用于 DOCX 导出（CR-177） |
| 报告 Word 封面与页码 | 审查报告三模板 DOCX 均带封面（机构名/标题/受审文档名/审查编号/规则集版本/日期/保密声明）、页眉与 PAGE 页码页脚，首页封面不继承页眉页脚；共享助手 `add_docx_cover` / `add_docx_page_footer` 沉淀于 `reviews/report.py`，DPIA 同步复用去重（无迁移、无接口变化，CR-161） |
| 批量审查与看板 | `POST /reviews/batch`（1–50 份、去重、单条失败跳过）+ `GET /reviews/stats`；工作台四格进度看板、文档多选与批量发起，进行中自动刷新 |
| 语义通道 | OpenAI 兼容接入，8 条规则启用语义判定，冲突标记交人工，异常自动降级；`semantic-v4` 按「动作 + 业务对象」判定目的具体性；23-001 判据补充「承诺告知接收方即算满足」后，2026-12-03 在 dev-3 用 `deepseek-v4.1-flash` 真机复测：23-001 TP=2 / FP=0 / FN=0（d3-06 不再误报、d3-08/d3-09 仍判违反），10 份 `semantic_status` 全部 ok；同日冲突复核后 17-001 判据认「服务级目的算具体」、29-001 补「体检」，dev-3 冲突 4 → 2（只剩 44-001 规则偏宽），dev-4 / semantic-1 复跑 P/R 1.000；CR-098 用 dev-5 证明 44-001 语义过严（四项齐全口径），改为「任一可执行途径即达标」后 dev-5 P/R 1.000、dev-3 冲突 2 → 1；test-v9 复核 P=0.875 / R=1.000 / 高风险 1.000、17-001 TP=3 / FP=0 |
| 评测方案 | [金标集评测方案](../eval/金标集评测方案.md)：36 份分层样本、标注口径、9 项发布门槛 |
| 评测闭环 | [eval](../../eval)：dev 12 份（调参用，已饱和）+ dev-3 10 份（45-001 / 23-001 定向）+ dev-4 8 份（17-001 / 29-001 定向）+ dev-5 8 份（44-001 部分权利定向）+ test / test-v2 / test-v3 / test-v4 / test-v5 / test-v6 / test-v7 / test-v8 / test-v9 / robust-1 ~ robust-7 / semantic-1 / semantic-2 均已运行消耗 |
| 封存指标 | test-v7（标准写法基准）：首跑 P=1.000 / R=0.972 / F1=0.986 / 引用 100% / 高风险 0.947（未达 0.95）；2026-12-02 规则集 2026.12.13 复测 P=1.000 / R=0.986 / 高风险 0.947（唯一 FN 为 17-001）；补近义词后规则集 2026.12.14 复测 P=1.000 / R=1.000 / 高风险 1.000（**调参后复测，不作封存证据**） |
| 鲁棒性下界 | robust-1（8 份全同义改写）：P=**0.000**（FP=49 / TN=2），证明 test-v7 的 1.000 不具鲁棒性；robust-2 误报 30→5；robust-3 误报 9→0 且 7 条违规全命中；robust-4 收紧后 R 0.400→1.000；robust-5 补拒绝/推诿写法后 R 0.000→1.000；robust-6 补跨句与后置否决后 R 0.000→1.000；robust-7 补 17-001 近义空泛词后 R 0.000→1.000 且 FP=0；dev 集 P/R 仍为 1.000 |
| 交接清单 | [下一步清单](../下一步清单.md)：P0 与 P1 全部完成，下一步语义通道评测与全文/片段声明 |
| 质量结论 | test-v9 复核九项门槛全部通过（P=0.875 / R=1.000 / 高风险 1.000 / 冲突 4.6%），17-001 误报已收敛到 0；CR-081 用 dev-3 新样本修掉 45-001 规则误报（含 test-v9 离线复算 P 0.929→1.000）与 23-001 规则侧「单独取得您的同意」漏配；23-001 语义判据已在 dev-3 真机复测通过（TP=2 / FP=0 / FN=0，d3-06 不再误报）；CR-097 复核 dev-3 的 4 条冲突，17-001 认服务级目的、29-001 补体检，dev-4 / dev-3 / semantic-1 复跑 P/R 1.000；CR-098 补 dev-5 证明 44-001 旧语义过严（4 条 FP），放宽为「任一可执行途径即达标」后 dev-5 P/R 1.000、dev-3 冲突 2 → 1（剩 d3-02「只给可携带路径」）；sample 规模仍小、标注非人工，整体质量不得对外宣称达标 |
| 法规库与检索 | 迁移 0028 新建 `law_articles`（全租户共享、无 `tenant_id`，按法规代码 + 条文号唯一）；内置三部法规全文语料共 210 条——《个人信息保护法》74 条（`corpus_version=2026.12.2`，按中国人大网官方文本录入并经中央网信办镜像核对）、《数据安全法》55 条、《网络安全法》81 条（2025-10-28 修正版；两法 `corpus_version=2026.12.1`，以官方 docx 为正本、网页镜像与 2016 年原版逐条核对，附施行日期与官方链接）；语料文件 `knowledge/laws/*.yaml`（文件名即法规代码），启动时空表逐份自动导入、已有数据不覆盖；`GET /law/articles`（关键词 + 条文号检索，内存加权排序）、`/law/articles/{id}`、`/law/laws`；新增权限码 `law:read`；`scripts/import_law_articles.py` 默认导入全部内置语料（`--file` 单文件 / `--dry-run`，逐文件写审计 `law_articles_imported`）；对外引用以官方发布文本为准 |
| 法规问答 | `POST /law/ask` 问答：中文问题按二元组召回条文（要点权重 3、正文封顶 3），`law-qa-v2` Prompt 要求只用给定条文并输出五段式；可选 `session_id` 支持多轮（迁移 0070：记录带会话编号，同会话带入最近 4 轮，`GET /law/qa-sessions/{id}` 按租户恢复）；引用条号必须在召回集内、`quote` 必须在原文连续出现，核验不过即丢弃，全丢则拒答；模型未配置或调用失败返回 503（`code=1006`）；每次问答写审计 `law_question_answered`（不记原文，记会话编号与历史轮数）；真机冒烟：第四十五条引用可在原文定位、未编造时限；记录可标记有用/没用并附原因（迁移 0040 四列，审计只记原因字数）；问答记录按 180 天留存，`scripts/purge_law_qa_records.py`（`--days` / `--dry-run`）清理过期记录并写审计 `law_qa_records_purged`；`GET /law/qa-records/feedback-stats` 汇总好评/差评/未评价与按法规好评率（只统计有反馈记录，租户内聚合） |
| 归档远端治理 | SigV4 支持桶子资源（`query` + 额外头签名）：`scripts/set_s3_lifecycle.py` 写生命周期（到期删除 / 非当前版本 / 分片清理），`scripts/set_s3_replication.py` 先开版本控制再写跨区复制；`IDCA_REVIEW_ARCHIVE_S3_OBJECT_LOCK_DAYS`（默认 0）开启对象级 COMPLIANCE 保留期，清理与失败重投都透传；对象锁需建桶时开启，脚本只覆盖不删除 |
| DPIA 评估 | 迁移 0029 新建 `dpia_assessments`；内置 5 场景 11 题问卷（`knowledge/dpia/questions.yaml`），确定性评分（场景基础分 + 选项分，≥60 高 / ≥30 中），必答缺失存 `draft` 并列出缺口；`GET /dpia/template`、`POST /dpia`、列表/详情、Markdown、Word 与 PDF 报告（Word 封面 + 页眉页脚，页脚含 PAGE 页码；PDF 内嵌中文字体，缺字体 503）；`reviewer` 增 `workflow:read/write`，审计 `dpia_created` / `dpia_report_exported`（含导出格式） |
| 事件响应 | 迁移 0030 新建 `data_incidents`；登记时按「高危 / 敏感类别 / 人数阈值（监管 100、个人 1000）」判定通知义务并给出理由；`sla` 按「发现时间 + 72 小时」计算剩余与逾期，标记已上报即记录首次时间；`POST/GET/PATCH /incidents`、`GET /incidents/{id}/report`（Markdown 报送草稿）；审计 `incident_created` / `incident_updated` / `incident_report_exported`；无通知通道与前端 |
| 法规问答页面 | `/law`：提问（问题 / 法规 / 召回条数）→ 结论、适用条件、例外、建议、引用原文与召回条号；检索（关键词 / 条文号 / 法规）+ 条文详情（施行日期、语料版本、官方链接）+ 分页；问答记录区支持按状态 / 法规代号 / 问题关键词筛选与「重置」，每条可标记「有用 / 没用」（没用可填原因，审计只留字数）；标题栏展示整体好评率、好评数与未评价数；按 `law:read` 过滤；审计页补「法规问答」筛选；问句召回改为按词稀有度加权（修复高频词挤出第四十五条的缺陷） |
| C4 页面 | `/dpia`：场景问卷 → 风险等级、得分与结论，评估记录与 Markdown/Word/PDF 报告；`/incidents`：登记 → 通知义务与 72h 时限、标记上报/通知、报送草稿；导航按 `workflow:*` 过滤，审计补 DPIA 与事件 5 个筛选项；问卷「第三方」题选项键去重（`not_applicable` / `none`） |
| 整改闭环 | 迁移 0031 新建 `remediation_tasks` / `remediation_events`；五状态机 open→in_progress→pending_review→verified→closed（驳回退回 in_progress 且必填理由，复验记录复验人/时间/意见）；逾期排除已复验与已关闭；`/remediation/tasks` 创建/列表/统计/详情/流转 5 个接口，审计 `remediation_task_created` / `remediation_task_transitioned`；页面 `/remediation` 含指标、新建、详情动作与流转时间线 |
| 法规更新流水线 | 迁移 0032 新建 `law_corpus_updates`（全租户共享，无 `tenant_id`）；`domains/law/updates.py` 提供 `diff_corpus`（新增/变化/删除/未变，版本号不计入内容字段）、`referenced_numbers`（中文数字与「第X条至第Y条」区间）、`affected_rules`（与规则 `article` 求交集，仅 PIPL）、`preview/create/apply/discard`；应用时按最新库状态重算差异、增改删条文并递增语料版本；`POST/GET /law/updates`、详情、`/apply`、`/discard`，新增 `law:write`（仅两个管理员角色），审计 `law_corpus_update_created/applied/discarded`；`scripts/diff_law_corpus.py` 支持预演/提交/应用/弃用；`/law` 页新增「语料更新」区块（YAML 提交、最近 5 条与影响规则、应用/弃用） |
| 法规来源监听 | 迁移 0033 新建 `law_source_watches`（全租户共享）：法规代码/名称、来源地址、内容指纹、状态 ok/changed/error、错误摘要、检查间隔（默认 1440 分钟）、连续失败、启用开关与最近检查/变化时间，`(law_code,url)` 唯一；`domains/law/watch.py` 抓取来源页后折叠空白取 SHA-256，首次只建基线、变化置 `changed` 并保留到人工确认、异常置 `error` 且不清空旧指纹；`GET/POST /law/sources`、详情、`PATCH`（改地址重置基线）、`/check`、`/ack`，沿用 `law:read`/`law:write`；审计 `law_source_created/updated/changed/check_failed/acknowledged`（不记正文，连续失败不重复写）；进程内 `LawWatchWorker`（`IDCA_LAW_WATCH_INTERVAL_MINUTES` 默认 0 关闭）与 `scripts/check_law_sources.py`；`/law` 页新增「来源监听」区块，审计页补 5 个筛选项；迁移 0041 加 `draft_update_id`/`draft_signature`，`IDCA_LAW_WATCH_AUTO_DRAFT`（默认关闭）开启后变化时按最新抓取自动生成 `pending` 更新单（法规元信息沿用现行语料、只让正文参与差异、按「法规+变化条号+内容指纹」去重、绝不自动应用），审计 `law_source_draft_created` |
| 法规更新会签与回滚 | 迁移 0035 给 `law_corpus_updates` 加 `approvers`/`approval_threshold`/`snapshot`/`rolled_back_by`/`rolled_back_at`，新建 `law_corpus_update_approvals`；创建更新单可配会签人（≤10）与通过人数，`apply` 前未达阈值 422、非会签人 `POST /law/updates/{id}/approve` 403、驳回即弃用；差异项补字段级新旧值与 `content_diff`（限 120 行），另有结构化款/项差异 `structured_diff`（CR-175：按行拆款/项、同类型下标配对、每侧 ≤60 单元/变化 ≤60 条/单条 ≤500 字符，超限截断），应用时把变化/删除条文旧值写快照，`POST /law/updates/{id}/rollback` 恢复快照并删除本次新增条文（仅最近一次可回滚）；审计 `law_corpus_update_approved/rejected/rolled_back`；`/law` 页面补会签、正文差异（款/项变化 + 并排视图）、回滚，列表批量取会签行 |
| 整改会签与提醒 | 迁移 0034 给 `remediation_tasks` 加 `approvers`（JSON 邮箱列表）/`approval_threshold`/`reminder_sent_at`/`escalated_at`，新建 `remediation_approvals`（逐人 pending/approved/rejected、意见、时间，`(task_id,approver_email)` 唯一）；配置会签人后 `approve` 逐人记录、达到阈值才 `verified`（未达写 `countersign`），非会签人 403、重复通过 422，驳回退回 `in_progress` 且重新提交重置会签行；`domains/compliance/remediation_watch.py` 对临近到期（`IDCA_REMEDIATION_REMINDER_HOURS` 默认 24）写一次提醒、逾期写一次升级，审计 `remediation_task_reminded/escalated`，进程内 `RemediationWatchWorker`（`IDCA_REMEDIATION_WATCH_INTERVAL_MINUTES` 默认 60，0 关闭）；`/remediation` 补会签进度与提醒/升级标记，`stats` 增 `due_soon`/`escalated`，审计页补 2 个筛选项；创建任务未填会签人时按 `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY`（JSON：严重程度 → 邮箱数组/逗号串）自动带出，显式填写优先，配置缺失或非法时退回单人复验并在创建事件标注来源 |
| 整改通知 Webhook | 新增 `domains/compliance/remediation_alerts.py`：提醒/升级置位后 best-effort POST JSON，`IDCA_REMEDIATION_ALERT_WEBHOOK_URL` 留空只写审计，超时 `IDCA_REMEDIATION_ALERT_WEBHOOK_TIMEOUT_SECONDS`（默认 5 秒），接收人 `IDCA_REMEDIATION_ALERT_RECIPIENTS`（逗号/分号分隔）随载荷下发；同一任务同一动作只推一次，成功/失败分别写 `remediation_task_notified` / `remediation_task_notify_failed`（含 `notify_event`、`recipients`），推送失败不回滚提醒/升级状态；`summary` 增 `notified` / `notify_failed` 并在 worker 日志打印，审计页补 2 个筛选项 |
| 整改邮件通道 | 新增 `platform/email.py`：SMTP 配置 `IDCA_SMTP_HOST/PORT/USERNAME/PASSWORD/FROM/STARTTLS/TIMEOUT_SECONDS`，`send_email` 用 `asyncio.to_thread` 包装 `smtplib`，失败返回错误不抛出；整改提醒/升级在 Webhook 之外可同时发邮件，收件人取 `IDCA_REMEDIATION_ALERT_RECIPIENTS`（为空回落责任人），两通道各落一条 `alert_deliveries`（`channel=webhook|email`），任一成功即算通知成功；`alert_delivery.dispatch` 让自动/手动重投按通道分发，邮件记录按 target 逗号拆收件人重发 |
| 法规来源失败退避与告警 | `domains/law/watch.py` 新增 `retry_delay_minutes` / `next_attempt_at`：连续失败按 `interval × 2^(n-1)` 倍增（封顶 `IDCA_LAW_WATCH_BACKOFF_MAX_MINUTES` 默认 10080 分钟），`is_due` 据此延后自动巡检（`--force` 与手动检查不受影响）；新增 `domains/law/alerts.py`：连续失败达到 `IDCA_LAW_WATCH_ALERT_THRESHOLD`（默认 2）推 `law_source_failed`、从阈值以上清零推 `law_source_recovered`，`IDCA_LAW_WATCH_ALERT_WEBHOOK_URL` 留空关闭，失败只记日志；`LawSourceRead` 增 `next_attempt_at`，`/law` 来源行显示「下次检查」，`check_law_sources.py --dry-run` 输出失败次数与下次时间；退避带确定性抖动（`IDCA_LAW_WATCH_BACKOFF_JITTER_RATIO` 默认 0.1、合法 0~1/3、0 关闭、越界启动报错），种子取来源 ID + 失败次数，同一来源每次算出的下次检查时间一致；未到封顶时上下浮动，到封顶后自封顶值向下打散，偏移后仍不低于来源间隔、不突破封顶 |
| 文档画像 | 11 个场景特征，词表由规则 `provides` 反向推导，已消除画像与规则漂移 |
| 文档完整性 | 11 个章节识别；上传时可声明全文/片段，声明优先于自动推断，缺口结论据此区分「仅供参考」与「确实缺失」 |
| 结论分组 | 判定口径收敛到 `is_coverage_gap`；接口输出 `is_gap` / `gap_count`；工作台与复核页按证据类、缺口分组 |
| 审查异步化 | 创建即返回 `running`，审查与任务同事务入队（`review_jobs`），进程内单并发 worker 轮询执行；失败写 `reviews.error`；复核页轮询 1.5 秒、工作台有未完成审查时 4 秒自刷新 |
| 队列观测与重试 | 审查读接口带 `job`（状态/尝试次数/错误/时间/下次可执行时间），看板新增「排队中」；`POST /reviews/{id}/retry` 仅对 failed 生效，清空错误并重新入队；重跑前清空旧结论，完成时任务与审查同事务收尾 |
| 队列指标与退避 | 迁移 0013 给 `review_jobs` 加 `next_run_at`；失败未达上限（默认 3 次）按 30→60→120 秒指数退避自动重排，达上限才判 failed；`stats` 新增平均等待（近 24 小时）、近 1 小时完成数、队首等待；工作台指标条与「等待重试」状态；手动重试忽略退避 |
| 报告按租户配置 | 迁移 0014 新建 `tenant_settings`；`GET/PUT /settings/report`（`settings:read` / `settings:write`）保存抬头、标题、保密声明与默认模板，空值回落全局 `IDCA_REPORT_*`；导出未传 `template` 时用租户默认；前端「报告设置」页与审计事件 `settings_updated`；启动时同步预置角色权限 |
| 任务回收 | 启动时把上次进程遗留的 `running` 任务与审查判失败并给出原因；单任务超时（默认 300 秒）判定失败；停机先停循环、5 秒宽限后再退出 |
| 队列租约与清理 | 迁移 0015 给 `review_jobs` 加 `lease_owner` / `lease_expires_at`；领取改为 CAS 条件更新，执行期每 1/3 租约（默认 600 秒）心跳续租；只有租约过期才回收，回收按剩余次数退避重排或判 failed，运行期每 60 秒巡检；`scripts/purge_review_jobs.py`（`--days` 默认 30、`--dry-run`）清理终态任务行 |
| 报告导出审计与分模板抬头 | 迁移 0016 给 `tenant_settings` 加 `report_template_branding`（JSON）；三套模板可分别覆盖标题/保密声明，空值回落租户通用与全局配置；导出写审计 `report_exported`（审查 ID、格式、模板、操作者）；设置页新增分模板输入，审计页补事件筛选 |
| 导出指标与审查留存 | `GET /reviews/stats` 新增近 24 小时导出次数与模板分布（取自 `report_exported` 审计）；工作台指标条展示导出次数；新增 `IDCA_REVIEW_RETENTION_DAYS`（默认 0 长期保留）与 `scripts/purge_reviews.py`，按保留期删除终态审查及其风险项/证据/任务行，不删原始文档 |
| 导出趋势与导出量告警 | `GET /reviews/stats` 新增 `report_exports_trend`（近 7 个本地自然日、升序、缺日补 0）与 `report_export_alert`（阈值/近 24 小时次数/是否触发）；阈值取 `IDCA_REPORT_EXPORT_ALERT_THRESHOLD`（默认 0 关闭）；工作台指标行加 7 根竖条趋势与红色告警条，读取处走可选链以兼容旧后端响应；无新表、无迁移 |
| 审查清理前归档 | 新增 `domains/reviews/archive.py`：把审查、风险项、证据、复核结果与任务行展开为 gzip NDJSON，按租户拆到 `<目录>/<tenant_id>/reviews-<UTC 时间戳>-<pid>.ndjson.gz`，根目录写 `manifest-*.json`（条数、字节数、SHA-256）；可选 AES-256-GCM 加密（`.enc`，明文即删）与 HMAC-SHA256 清单签名（`.sig`）；`purge_reviews` 先归档→加密→清单→签名→投递，全部成功才删除，任一失败抛 `ArchiveDeliveryError` 且一行不删；清理按租户写审计 `reviews_purged`（`ops-script`，含 encrypted/delivered/signature/key_id）；`ReviewRetentionWorker` 按 `IDCA_REVIEW_PURGE_INTERVAL_HOURS` 调度（默认 0 关闭） |
| 归档密钥与投递记录 | 密钥环支持轮换：KMS 地址 / 密钥环 JSON / 密钥文件（KMS/Secret 挂载）/ 旧单密钥依次回落，`IDCA2` 文件头带 `key_id`，旧 `IDCA1` 仍可解，清单记录 `key_id`；迁移 0027 新建 `archive_deliveries`（逐文件、成功失败都落库、backend/attempts/bytes/error），失败先提交记录再中止删除；`GET /reviews/archive-deliveries` 租户内分页与状态筛选；S3 原生投递按 SigV4 签名（不引入 boto3），配置 bucket 时优先于 HTTP 网关 |
| 归档留存与重试 | 新增 `archive_retention.py` 与三个脚本：按 mtime 清理本地归档（`IDCA_REVIEW_ARCHIVE_RETENTION_DAYS`，0 长期保留，按租户写审计 `review_archives_purged`，删后清空目录）；按 `created_at` 清理投递记录（`IDCA_ARCHIVE_DELIVERY_RETENTION_DAYS` 默认 90）；失败投递按本地仍存在的文件重传并追加新记录，缺文件跳过；全部支持 dry-run |
| 数据资产分类分级 | 迁移 0017 新建 `datasources` / `data_assets` / `data_fields` / `classifications`；CSV 导入字段元数据，13 条规则按「样例优先、字段名其次」识别，五档分级（公开/内部/个人信息/敏感个人信息/待确认）；人工确认不回退，重导不覆盖；`GET/POST /assets/*` 六个接口与「数据资产」页；审计新增 `data_source_created` / `data_fields_imported` / `data_field_reclassified` |
| 数据源连接器与地图 | 迁移 0018 给 `datasources` 加 `config/status/last_synced_at/last_error`；PostgreSQL / MySQL / SQLite 连接器从环境变量取 DSN（凭据不落库），Inspector 内省表/字段/注释并限量采样，只读且禁读系统 schema；`POST /assets/sources/{id}/test·sync` 与 `GET /assets/map`，同步写审计 `data_source_synced`；前端数据地图按级别占比着色、点资产下钻台账；MySQL 由 CI `mysql:8.0` 任务验证 |
| 台账导出与批量确认 | `GET /assets/fields/export` 按数据源/级别/状态导出 CSV（14 列、BOM、上限 1 万条，写审计 `data_fields_exported`）；`POST /assets/fields/decisions` 批量确认 1–100 个字段（同一级别/类别、整批事务、任一条越权整批拒绝，写审计 `data_fields_reclassified_batch`）；前端台账支持勾选/全选、批量改级与导出 |
| 采样脱敏与 Excel 台账 | 样例值在识别后、入库前统一掩码（证件/手机保留首尾、邮箱保留域名、文本保留少量首尾），页面与导出不再出现明文；历史样例可用 [scripts/remask_field_samples.py](../../scripts/remask_field_samples.py) 一次性重掩码；导出支持 `format=xlsx`（冻结首行、自动筛选、列宽），审计记录格式 |
| 台账分页与字段热力 | 字段台账改服务端分页（每页 20 条）并支持按资产过滤，导出沿用同一筛选；数据地图每个资产内嵌字段级热力方块（级别着色，单租户上限 2000 字段，超出提示截断），点资产下钻台账；地图标题栏可导出 CSV / Excel（按资产一行，含级别计数与敏感占比，写审计 `data_map_exported`） |
| 定时与增量同步 | 迁移 0019 给 `data_assets` 加 `meta_hash`、`datasources` 加 `last_attempt_at`；同步按表结构指纹跳过未变表（不采样、不写字段），变化表删远端已删列，表清单完整时删远端已删表（含分级）；源配置 `sync_interval_minutes`（0 关闭）+ 进程内 `AssetSyncWorker` 巡检，自动同步写审计 `trigger=auto`；前端创建表单可设间隔并展示跳过/清理条数 |
| 分级矩阵模板切换 | 三套内置矩阵（GB/T 35273-2020 默认、GB/T 43697-2024、金融 JR/T 0197-2020）外置在 `knowledge/matrices/*.yaml`；迁移 0020 给 `tenant_settings` 加 `classification_matrix`，`GET/PUT /settings/classification` 切换并写审计 `classification_matrix_updated`；导入/同步按租户模板识别，统计返回当前模板；数据库源 `sync?full=true` 忽略指纹重新采样，供切换后刷新已有字段；设置页改「平台设置」并新增矩阵区块 |
| 矩阵版本与自定义规则 | 迁移 0024 给 `classifications` 加 `matrix_id` / `matrix_version`、给 `tenant_settings` 加 `classification_custom_rules`（JSON）；导入/同步写入矩阵快照，台账 CSV/Excel 增「分级矩阵」「矩阵版本」两列；租户可维护最多 20 条自定义规则（regex + keywords，命中优先于内置、`rule_id` 带 `custom:` 前缀），`GET/PUT /settings/classification` 读写，非法规则 422，审计记录条数与规则 ID；设置页提供 JSON 编辑器 |
| 规则表单与变更历史 | 设置页自定义规则改结构化表单（ID/名称/类别/级别/正则/置信度/关键词，新增/删除，前端定位到第几条的校验）；迁移 0026 新建 `classification_rule_versions`，规则内容实际变化时按租户追加一版快照（规则全量 + added/changed/removed 摘要 + 矩阵 + 操作者），重复保存与只切矩阵不记；`GET /settings/classification/history`（`settings:read`）时间倒序分页，设置页展示版本、规则数、操作者、矩阵与变更名称，可加载更早 |
| 规则启停、试跑与恢复 | 自定义规则新增 `enabled`（停用不参与识别、快照仍保留）；`POST /settings/classification/test` 按已保存规则试跑，返回命中来源 custom/builtin/default、规则、级别与置信度；`POST /settings/classification/history/{version}/restore` 恢复某一版规则并追加新版本，写审计 `classification_rules_restored`；设置页补启用勾选、命中测试区块与每条历史的「恢复此版」，审计页补事件筛选；无迁移 |
| 全量同步脚本 | `scripts/full_sync_after_matrix.py` 复用 `full_sync_sources` 批量执行全量同步：支持 `--tenant` / `--source` / `--dry-run`，CSV 源跳过并提示重新导入，逐源写审计 `data_source_synced`（`trigger=script`、`full=true`、`actor_email=ops-script`），有失败退出码 1 |
| 库结构前置校验 | `platform/db.py` 新增 `missing_tables` / `require_schema` / `SchemaNotReadyError`：对比 `Base.metadata` 与库内表，缺表时给出缺失张数、前 6 张表名、当前连接（隐藏密码）与「`alembic upgrade head` 或改指已迁移库」两条出路；API lifespan 首步校验，4 个运维脚本缺表时输出 `[错误]` 并以退出码 2 结束；`get_engine()` 为 SQLite 文件库自动补建父目录；默认 `var/idca.db` 已迁移至 0020 |
| 同步历史与失败告警 | 迁移 0021 新建 `data_source_syncs`、给 `datasources` 加 `consecutive_failures`；每次手动/定时/脚本同步都落一条历史（触发方式、是否全量、成败、耗时、错误、计数快照），成功清零计数、失败自增；`GET /assets/sources/{id}/syncs` 分页查询、`GET /assets/sync-alerts` 列连续失败源；失败补审计 `data_source_sync_failed`（manual/auto/script）；资产页新增告警条、「连续失败 N 次」徽标与「同步记录」最近 5 次明细 |
| 同步历史留存 | `IDCA_ASSET_SYNC_HISTORY_RETENTION_DAYS`（默认 90，0 长期保留）+ [scripts/purge_sync_history.py](../../scripts/purge_sync_history.py)（`--days` / `--dry-run`，缺表退出码 2）；按 `started_at` 删除过期历史，只清明细、不改源状态与连续失败计数 |
| 同步退避与告警阈值 | 新增 `domains/assets/backoff.py`：连续失败按 2 的幂倍增等待（30 分钟源 30→60→120→240，`IDCA_ASSET_SYNC_BACKOFF_MAX_MINUTES` 默认 360 封顶且不低于源间隔）；`is_due` 复用同一计算；数据源响应新增 `next_attempt_at`；告警清单按 `IDCA_ASSET_SYNC_ALERT_THRESHOLD`（默认 2）过滤，`GET /assets/sync-alerts?min_failures=` 可覆盖；前端告警条与卡片显示下次重试时间；退避带确定性抖动（`IDCA_ASSET_SYNC_BACKOFF_JITTER_RATIO` 默认 0.1、合法 0~1/3、0 关闭、越界启动报错），种子取源 ID + 失败次数，未到封顶时上下浮动、到封顶后自封顶值向下打散，偏移后仍不低于源间隔、不突破封顶 |
| 告警通知与确认静默 | 迁移 0022 给 `datasources` 加 `alert_silenced_until` / `alert_acknowledged_at` / `alert_acknowledged_by`；`domains/assets/alerts.py` 在失败达到阈值与恢复时 best-effort 推送 Webhook（`IDCA_ASSET_ALERT_WEBHOOK_URL` 留空关闭）；`POST /assets/sources/{id}/alert/ack` 与 `/alert/silence`（0 解除、1–720 小时）写审计 `data_source_alert_acked` / `data_source_alert_silenced`；`sync-alerts` 默认排除静默并支持 `include_silenced`；前端告警条可确认、静默、取消静默 |
| 历史样例脱敏 | 新增 `domains/assets/remask.py` 与 [scripts/remask_field_samples.py](../../scripts/remask_field_samples.py)：按当前规则重新掩码存量 `data_fields.sample`，已含 `*` 的片段保持不变、可重复执行；支持 `--dry-run` 与 `--tenant`，缺表退出码 2；只改样例，不重跑识别、不动分级与复核 |
| 高风险复测与 17-001 | 2026-12-02 用 test-v7 全量复测：P=1.000 / R=0.986 / 高风险 0.947，唯一 FN 为 t7-06 · 17-001「获得更顺畅的体验」；按「先造样本后调参」新增 robust-7（4 违规 + 3 合规），基线 FN=4，补「更顺畅/更便捷/更好/更高效」等近义词后 P/R/高风险 1.000、FP=0；规则集升至 2026.12.14，test-v7 调参后复测 1.000（不作封存证据） |
| 语义通道实测 | v4 在 test-v9 复核：规则基线 P=0.929 / R=0.929 / 高风险 0.875 → 语义 P=0.875 / R=1.000 / 高风险 1.000 / 冲突 4.6%，17-001 TP=3 / FP=0；semantic-2 开发集 P/R 1.000、FP=0；test-v9 两遍 AI 标注 Kappa 0.954（70/71）；每份约 810 prompt + 1,014 completion tokens |
| 45-001 与 23-001 修复 | 新增 [dev-3](../../eval/datasets/dev-3)（10 份，先标注后运行）：45-001 改为「承诺协助转移即达标 + 拒绝否决」，23-001 单独同意词表正则化并把语义判据写入规则 YAML；规则集 2026.12.16，dev-3 基线 P/R 1.000（旧规则 P=0.500 / R=0.750），15 个历史数据集 TP/FP/FN/TN 无变化，test-v9 规则通道 45-001 FP 消除（P 0.929→1.000）；23-001 语义侧待真机复测 |
| 前端控制台 | 登录 / 工作台（上传 + 审查记录 + 文档列表）/ 审查详情 / 审计日志四页，多视口无溢出 |
| 视觉验收 | `apps/web/scripts/shoot.mjs` 截图 + 溢出与控制台错误检测；CI 的 `design` 任务上传 `.screenshots` 作为基线产物（暂无像素比对） |
| 设计规则门禁 | CI 用 Impeccable 4.12.1 扫描登录页 1280/390 两档；`design` 任务用 CDP 挂载登录态，覆盖工作台与审查详情两档，命中 primary finding 即失败 |
| 容器化 | `deploy/api.Dockerfile`（uv + 启动自动迁移）、`apps/web/Dockerfile`（Next standalone 三阶段）、compose 三服务 postgres/api/web + `.env.example`；web 镜像的 `NEXT_PUBLIC_*` 走 `build.args`（构建期内联，CR-147 修复）；`scripts/check_compose.py` 静态校验（路径/端口/健康依赖/卷/构建参数）接入 CI，CI 新增 `images` 任务实际构建两个镜像；本机仍无 Docker，镜像构建以 CI 为准 |
| vLLM 私有化部署 | `deploy/vllm/docker-compose.vllm.yml` 叠加在 compose 之上：vLLM 服务（OpenAI 兼容容器网 8000 → 宿主机 8001、nvidia GPU 预留、权重 `./models:/models:ro` 只读、`/health` 健康检查且 `start_period` 600s）+ api 接入（`IDCA_LLM_BASE_URL=http://vllm:8000/v1`、模型名/密钥与 vLLM 参数同源、超时默认 120s、`service_healthy` 依赖），基础编排不动；[deploy/vllm/README.md](../../deploy/vllm/README.md) 含 14B 默认 / 32B 双卡档位、模型获取、启动验证、D2 回归流程与验收口径、故障排查；`src/idca/llm/probe.py` + [scripts/check_vllm_endpoint.py](../../scripts/check_vllm_endpoint.py) 核对模型名并用 semantic-v4 单规则冒烟（退出码 0/1/2）；CI 增叠加文件静态校验；新增 probe 5 + compose 5 个用例（CR-155，v0.116.0；真机启动与 D2 回归待 GPU） |
| RLS 真库验证 | `tests/test_rls_postgres.py` 建非超级用户角色，验证 documents/segments 本租户可读、无上下文零可见、跨租户写入被拒；迁移 0003 的 `varchar = uuid` 运算符错误已修正；CR-146 用嵌入式 PostgreSQL 16.16.0 在本机跑通完整迁移链（0001–0043）与 4 项 RLS + 1 项 PG 连接器用例（5 passed），并修复 revision id `0026_classification_rule_versions`（33 字符）超出 Alembic 默认 `VARCHAR(32)` 版本列导致 PG 迁移中断的缺陷（env.py 预建/加宽版本表，CI `rls` 任务加 `alembic check`） |
| 审查测试竞态 | `ReviewService.create(enqueue=False)` 支持同步执行，消除 worker 与测试同时执行同一审查导致的偶发结论覆盖 |
| 整改附件 | 迁移 0036 新建 `remediation_attachments`（任务、租户、文件名、类型、大小、SHA-256、存储路径、上传人、时间）；`POST/GET /remediation/tasks/{id}/attachments` 与 `GET/DELETE .../{attachment_id}`，沿用 `workflow:read/write`；扩展名白名单（pdf/doc/docx/txt/md/png/jpg/jpeg/xlsx/xls/zip），单文件上限取 `IDCA_MAX_UPLOAD_MB`；文件按 `租户/remediation-任务/附件` 独立目录落盘，任务详情返回 `attachments`；审计 `remediation_attachment_uploaded/deleted`；`/remediation` 详情可上传、下载、删除 |
| 整改转派与期限 | `PATCH /remediation/tasks/{id}`（`workflow:write`）可改责任人/期限，`due_at=null` 移除期限；`verified`/`closed` 拒绝调整，空更新 422；每次调整追加一条 `update` 事件（自动生成「责任人 A → B；期限 X → Y」备注）并写审计 `remediation_task_updated`；`/remediation` 详情新增调整表单，时间线补「转派/调整」标签 |
| 整改重开 | 状态机新增 `closed → open`：重开必须填写理由（空理由 422），清空 `reminder_sent_at` / `escalated_at` 重新纳入巡检，追加 `action=reopen` 事件并写审计 `remediation_task_transitioned`（`detail.action=reopen`）；`/remediation` 已关闭任务新增「重开任务」按钮，复用备注框填理由 |
| 通知投递控制台 | `GET /api/v1/alert-deliveries`（`workflow:read`）按租户分页查询，支持 `status`（sent/failed）、`event` 与 `since` / `until`（含边界，倒置 422）过滤，列表不含原始载荷；`POST /{id}/retry`（`workflow:write`）仅失败记录可手动重投，结果写回次数/状态/错误并审计 `alert_delivery_retried`；新增 `/deliveries` 页面与导航项，展示目标、尝试次数、错误与下次尝试时间，支持日期筛选 |
| 同步告警投递 | 数据源同步跨阈值失败/恢复时，除推送 Webhook 外再落一条 `alert_deliveries`（租户取数据源所属租户、`related_id` 为数据源 ID、事件 `sync_failed` / `sync_recovered`）；发送失败进入统一退避重试，可在 `/deliveries` 查看与手动重投；记录失败不影响同步结果 |
| 投递留存清理 | `purge_sent(days=90)` 只删保留期外的已送达记录，失败记录保留给重试与排障；`scripts/purge_alert_deliveries.py` 提供 `--days` 与 `--dry-run`，实际删除写审计 `alert_delivery_purged`；`days<=0` 拒绝执行 |
| 附件租户配额 | 整改附件上传前汇总租户已用字节数，超过 `IDCA_REMEDIATION_ATTACHMENT_QUOTA_MB`（默认 500，0 不限）返回 422「租户附件配额不足」；删除附件即释放额度，跨租户互不影响；单任务附件数量另有上限 `IDCA_REMEDIATION_ATTACHMENT_LIMIT`（默认 20，0 不限），超限 422「单个任务附件已达上限」 |
| 通知投递记录与重试 | 迁移 0037 新建 `alert_deliveries`（租户、通道、事件、目标地址、原始载荷与 SHA-256、状态、尝试次数、错误、关联对象、下次尝试时间）；`platform/alert_delivery.py` 提供落库、到期查询、指数退避（300 秒起、封顶 1 天、最多 5 次）与重投；整改提醒/升级与法规来源失败/恢复告警发送后各落一条；`scripts/retry_alert_deliveries.py`（`--limit` / `--dry-run`）重投到期记录并写审计 `alert_delivery_retried`，审计页新增筛选项 |
| 法规来源段落指纹 | 迁移 0038 给 `law_source_watches` 加 `segment_fingerprints`（条号 → 段哈希）与 `changed_sections`（最近变化条号）；`domains/law/watch.py` 新增 `split_articles`（只认行首/空白后的「第X条」，排除正文引用）、`segment_fingerprints`、`article_number`（中文条号解析排序）、`changed_articles`（新增/修改/删除）；整页指纹变化时给出受影响条号，首次只建基线、抓取失败保留旧值、确认后清空；`LawSourceRead` 增 `segment_count` / `changed_sections`，`/law` 来源行展示受影响条号或「整页变化」提示 |
| 法规问答历史 | 迁移 0039 新建 `law_qa_records`：问答时把提问与完整结果快照（依据/条件/例外/建议/召回/置信度）按租户落库，正常作答、模型拒答与未检索到条文三条路径都保存，返回体补 `record_id`；`domains/law/qa_history.py` 提供保存、分页、详情与 Markdown 报告；`GET /law/qa-records`（摘要列表）、`/{id}`（含快照）、`/{id}/report`（导出，审计 `law_qa_report_exported`）；`/law` 页新增「问答记录」区块（最近 5 条、拒答理由与导出） |
| 法规告警邮件通道 | `domains/law/alerts.py` 新增 `parse_recipients` / `email_recipients` 与 `send_email_alert`（复用 `platform/email.payload_email`）；`watch.notify_check_result` 改为按通道各发一次并各落一条 `alert_deliveries`（`channel=webhook` 目标为 URL、`channel=email` 目标为逗号收件人），任一成功即算通知成功，全失败保留 `failed` 记录供 `scripts/retry_alert_deliveries.py` 按通道重投；收件人取 `IDCA_LAW_WATCH_ALERT_RECIPIENTS`（逗号/分号分隔，留空不启用），配了收件人但无 `IDCA_SMTP_HOST` 时静默跳过、不留记录；审计事件 `law_source_failed` / `law_source_recovered` 不变 |
| 法规来源变化历史 | 迁移 0042 新建 `law_source_changes`（来源、法规、受影响条号 JSON、内容指纹、`trigger=manual|auto`、发现时间、确认时间与确认人）：`watch.check_source` 判定变化时与来源状态同事务追加一条，首次建基线与未变化不写；`acknowledge_source` 确认时把未确认历史逐条置确认人与时间且不删记录；`GET /law/sources/{id}/changes`（`law:read`）按发现时间倒序分页，可按确认状态（`acknowledged`）与发现时间（`since`/`until`）筛选并返回与筛选无关的 `pending_total`；`/law` 来源条「变化历史」含「全部 / 待确认 / 已确认」筛选、待确认计数、按所选批量确认、起止日期筛选、逐字差异展开与上一页/下一页分页（CR-144/145）；变化判定时与来源状态同事务更新 `section_texts` 条文正文快照并生成条级字符级差异（迁移 0043，快照超 200 KB 清空、差异受上限约束）；修订条号另附款/项结构化对齐（CR-178：来源快照折叠空白无换行，按「（一）」项标记断行后拆款/项，紧凑形态 summary/changes，单条号 ≤20 条、总载荷 ≤8000 字符，超限从后往前摘并置 `structured_truncated`，无迁移） |
| 法规来源变化历史留存 | `domains/law/retention.py` 的 `purge_source_changes` 按 `detected_at` 删除超期且已确认的 `law_source_changes`（未确认一律保留，`days<=0` 抛错，`dry_run` 只统计）；[scripts/purge_law_source_changes.py](../../scripts/purge_law_source_changes.py)（`--days` 缺省取 `IDCA_LAW_SOURCE_CHANGE_RETENTION_DAYS`，默认 180、0 关闭；实际删除写审计 `law_source_changes_purged`）；不自动调度、无归档 |
| 法规来源变化历史批量确认 | 新增 `watch.acknowledge_changes` 与 `POST /law/sources/{id}/changes/ack`（`law:write`，1–100 个 ID）：只确认所选记录、已确认幂等、含未知/跨来源 ID 整批 422；全部待确认清空且来源仍为 `changed` 时回到 `ok` 并清空最近变化条号，否则保持 `changed`；写审计 `law_source_changes_acknowledged`（请求/实际确认数、剩余待确认、来源状态）；`/law` 变化历史面板支持逐条勾选、全选本页待确认与「确认所选（n）」，并新增起止日期控件（按浏览器本地日界转 UTC 调既有 `since`/`until`），重新加载自动清空勾选 |
| 多副本巡检错峰 | `platform/pacing.py` 的 `instance_start_offset` 按副本序号把首轮巡检在周期内均匀错开（单副本恒为 0、越界取模）；法规来源监听、数据源同步、整改提醒三个 worker 共用 `IDCA_WATCH_INSTANCE_INDEX`（默认 0）与 `IDCA_WATCH_INSTANCE_COUNT`（默认 1，须大于 index，越界启动报错）；停止事件可立即打断错峰等待；不提供分布式锁/选主，手动与脚本触发不受影响；`ReviewRetentionWorker` 先等满间隔且清理幂等，未纳入 |
| 自动建单跨来源合并与失败告警 | 自动草稿 payload 带 `auto_draft` 标记与 `watch_sources` 来源清单；同法规下存在待审、未动过会签的自动草稿时，新来源的变化并入同一张单并用最新条文表重算 diff 与影响规则：草稿里仍是现行原文的条号换用新修订，新来源尚未同步的条号保留草稿版本，两边都是各自修订且不一致时保留先到版本、把冲突条号写进备注；人工更新单永不参与合并；审计 `law_source_draft_merged`；建单异常时按法规告警通道（Webhook/邮件）推一次 `law_source_draft_failed` 并落投递记录，来源状态与巡检不受影响 |
| 问答反馈统计增强 | 迁移 0044 给 `law_qa_records` 加 `prompt_version`（旧记录按方言从 `result` JSON 回填，保存问答时写入摘要值）；`GET /law/qa-records/feedback-stats` 新增 `since` / `until`（按提问时间闭区间，倒置 422）与 `by_prompt[]`（按版本分组的计数与好评率，总数降序），前端统计区补起止日期控件与「按 Prompt 版本」明细（CR-148） |
| 投递详情与批量重投 | `platform/alert_delivery.py` 新增 `payload_dict`（坏 JSON 回 `{}`）、`get_record` 与 `retry_many`；`GET /alert-deliveries/{id}` 返回解析后的原始载荷与签名，`POST /alert-deliveries/retry-batch`（1–20 个 ID、去重）先整批校验（不存在或跨租户 404、非 failed 422）再发送，任一条不合规则整批不发，写审计 `alert_deliveries_retried`；`/deliveries` 页可勾选失败记录批量重投、逐条展开载荷（CR-149） |
| 删除条文引用检查 | `domains/law/updates.py` 新增 `removed_rule_refs`（删除条文仍被哪些内置规则引用，写入 diff 的 `removed_references`，创建时持久化、应用时按最新状态重算）与 `qa_reference_check`（租户内已回答问答对删除条文的引用，只扫最近 5000 条、超限 `truncated`）；更新单创建与详情响应新增 `qa_references`（按请求租户现算，列表不计算）；`/law` 更新单对删除条文显示规则引用红色提示与「问答引用检查」按钮（CR-150） |
| 开放 API | 迁移 0045 新建 `api_keys`（只存 SHA-256 哈希，明文仅创建响应返回一次）；独立前缀 `/open/v1` 提供 4 条只读路由（审查列表/详情、统计、归档投递状态，覆盖 D5 的三个 M2 能力），用受限 API Key 鉴权（`X-API-Key` 优先、兼容 `Bearer idca_sk_...`）；范围白名单仅 `review:read` / `report:read`，单租户有效 Key 上限 20，`last_used_at` 60 秒节流回填，吊销幂等；管理接口 `/api/v1/api-keys`（签发/列表/吊销，新权限码 `apikey:manage`），审计 `api_key_created` / `api_key_revoked`；读模型抽到 `api/presenters.py` 与内部接口同源；按 Key 限流已实现（CR-179：进程内 1 秒滑动窗口 QPS + 库内每日配额（迁移 0058 加 `rate_limit_qps` / `daily_quota` 两列与 `api_key_usage` 表）、429/1010 + `Retry-After`、`X-RateLimit-*` / `X-Quota-*` 响应头、Key 级覆盖与 `POST /api/v1/api-keys/{id}/limits`（审计 `api_key_limits_updated`），默认 5 QPS / 每日 10000 次、0 关闭）；请求级审计已实现（CR-180：迁移 0059 新建 `open_api_request_logs`，/open/v1 每请求一行（401 也记录、无 Key/租户归属；429/403 归属到 Key）、同步旁路写入失败不影响响应、开关 `open_api_request_log_enabled`；查询接口 `GET /api/v1/open-api-request-logs` 与读留痕、留存清理脚本默认 30 天）；版本化与弃用已完成（CR-182：`/open/v1` 全部响应（含 401/404/429）带 `X-API-Version: v1`；`IDCA_OPEN_API_DEPRECATED` 开启后叠加 `Deprecation` / `Sunset`（RFC 8594，`IDCA_OPEN_API_SUNSET_AT` 为 ISO 8601、非法值不输出 Sunset）；公开 `GET /open/v1/meta` 与集成方子集 `GET /open/v1/openapi.json`（从完整 schema 裁剪、`$ref` 闭包、注入 `ApiKeyAuth`、公开端点豁免、`app.state` 缓存）；CORS 暴露三个新头） |
| 开放接口管理页面 | 「开放接口」页（`/open-api`，导航按 platform_admin / tenant_admin / auditor 过滤）：接入信息卡读公开 `/open/v1/meta`，展示接口版本、应用版本、弃用状态与 Swagger UI / 集成方子集入口；Key 管理（仅平台/租户管理员）支持列表（名称/前缀/权限/限流覆盖/最近使用/状态）、签发（`review:read` / `report:read`、到期日期、QPS 与每日额度覆盖；明文一次性展示 + 复制 + 手动隐藏）、吊销二次确认、限流覆盖行内编辑（空值回落全局）；请求流水按 Key ID / 状态码 / 起止日期筛选、每页 20 条分页，状态码着色并展示方法/路径/耗时/IP/追踪 ID；Key 区 403 降级为权限说明（CR-183）；流水筛选（Key ID/状态码/起止日期）与页码已写入地址栏（白名单与假日期校验、非默认才写、越界页钳到最后一页、草稿改动不写，CR-234） |
| 报告占位符清单 | 试点交付包附件 [报告占位符与可配置项清单](../报告占位符与可配置项清单.md)（D4 交付物）：三套模板结构与定位、四项可配置项（机构名/标题/保密声明/默认模板）与回落链、占位符矩阵（抬头、基本信息 8 行、逐条 13 字段 × 模板 × 格式）、覆盖缺口两态措辞、关联导出物、法务验收核对表与已知限制；如实记录 DOCX 与 Markdown 的字段覆盖差异（CR-157） |
| 问答差评原因分类 | 迁移 0046 给 `law_qa_records` 加 `feedback_reason`（`String(32)`，默认空串）：6 类固定原因代码 → 中文标签定义在 `qa_history.FEEDBACK_REASONS`；反馈接口 `reason` 非空且不在枚举内 422、好评清空、审计记代码；`feedback-stats` 增 `by_reason[]`（只统计差评、含「未注明原因」桶、标签由后端返回、计数降序）；`/law` 页差评后行内原因下拉、统计区原因分布（CR-158） |
| DPIA 报告 PDF 导出 | 引入 `fpdf2` 2.9：`report_pdf` 内嵌中文字体生成 A4 报告（概览 / 答案明细 / 待补充项 / 结论，页脚含机构名、保密声明与页码）；字体由 `IDCA_PDF_FONT_PATH` 指定，未设置时按候选表探测（Windows 黑体/雅黑/宋体、Linux 文泉驿/Noto），全部缺失返回 503（`code=1009`）而不生成乱码文件；`GET /dpia/{id}/report?format=pdf`、审计 `dpia_report_exported` 记 `format=pdf`；`/dpia` 页加「导出 PDF」；API 镜像安装 fonts-wqy-microhei（CR-159） |
| DPIA Word 封面与页脚 | 报告正文前新增封面页（机构名 / 报告标题 / 评估信息 / 保密声明）；`different_first_page_header_footer` 使首页不继承页眉页脚；页脚居中「机构名 · 保密声明 · 第 N 页」，页码为 PAGE 域（Word 打开时计算）；`branding=None` 回落默认抬头；无迁移、无接口变化（CR-160） |
| 审查报告 PDF 导出 | 新建 `platform/pdf.py` 共享 PDF 基建（字体定位 `IDCA_PDF_FONT_PATH` + 候选表、缺字体 503 `code=1009`；`make_pdf` 页脚「抬头 · 第 N 页」，封面首页不写页脚；`add_pdf_cover` 居中封面）；审查报告三模板新增 `build_pdf`，字段与 Markdown 同构；DPIA PDF 改复用共享基建并补封面；`GET /reviews/{id}/report?format=pdf`、审计记 `format=pdf`、前端「导出 PDF」按钮（CR-162） |
| 审查报告 DOCX 字段同构 | 标准模板逐条补「判定来源」，监管举证模板补「判定来源/复核人/通道冲突」（对齐 Markdown 与 PDF 的字段与措辞）；管理层摘要仍按设计只保留结论、高风险清单与整改建议；至此 DOCX 标准/监管举证与 Markdown 逐条字段同构，报告占位符清单 §4.4/§6/§7 同步改 ✅；无迁移、无接口变化（CR-163） |
| 租户级附件上限 | 迁移 0047 给 `tenant_settings` 加 `attachment_quota_mb` / `attachment_limit`（NULL 回落全局、0 不限制）；`GET/PUT /settings/attachments`（`settings:read` / `settings:write`）读写覆盖值与生效值，PUT 整表替换、只接受非负整数（配额 ≤ 102400 MB、数量 ≤ 1000），写审计 `settings_updated`（`section=attachments`）；整改附件上传按「租户覆盖优先、否则全局」解析配额与单任务数量；设置页新增「附件存储上限」区块（生效值、跟随全局输入、清空覆盖）（CR-164） |
| 租户级自动会签人 | 迁移 0048 给 `tenant_settings` 加 `remediation_approvers_by_severity`（JSON，NULL 回落全局 `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY`，非 NULL 整表替换）；`GET/PUT /settings/remediation-approvers`（`settings:read` / `settings:write`）读写覆盖、三档生效值与全局映射，PUT 归一化（去重/小写/≤10 位，未知档位或超限 422），空对象 = 显式关闭，null = 清除覆盖，写审计 `settings_updated`（`section=remediation_approvers`）；创建整改任务按「租户覆盖优先、否则全局」自动带出会签人，缺失档位不回落全局；设置页新增「自动会签人」区块（CR-165） |
| 整改转派通知 | 新增 `domains/compliance/remediation_notify.py`：`PATCH /remediation/tasks/{id}` 转派成功（责任人实际变化）后通知新责任人——Webhook 复用整改告警地址（载荷 `recipients` 取全局接收人供路由，附 `previous_owner` / `actor_email`），邮件收件人固定为新责任人（不受全局接收人配置影响），两通道各落一条 `alert_deliveries`（`event=remediation_task_transferred`，失败进既有退避重试与 `/deliveries` 手动重投）；审计复用 `remediation_task_notified` / `remediation_task_notify_failed`（按 `notify_event` 区分）；仅调整期限或显式传回原责任人不通知，双通道未配置时静默，通知失败不影响转派；`remediation_watch` 的投递记录改复用共享 `record_delivery_safely`（CR-166） |
| 整改告警接收人（按严重度） | 迁移 0049 给 `tenant_settings` 加 `remediation_alert_recipients_by_severity`（JSON，NULL 回落全局 `IDCA_REMEDIATION_ALERT_RECIPIENTS`，非 NULL 整表替换、缺失档位不回落）；`GET/PUT /settings/remediation-alert-recipients`（`settings:read` / `settings:write`）读写覆盖、三档生效值与全局映射，PUT 归一化（去重/小写/≤10 位，未知档位或超限 422），空对象 = 显式关闭，null = 清除覆盖，写审计 `settings_updated`（`section=remediation_alert_recipients`）；提醒/升级与转派通知的 Webhook 载荷 `recipients` 与提醒/升级邮件收件人统一经 `SettingsService.alert_recipients_for` 按「任务严重度 → 租户覆盖 → 全局」解析（该档无接收人时邮件回落任务责任人），转派邮件仍固定新责任人；设置页新增「整改告警接收人」区块（CR-167） |
| 批量转派整改任务 | `POST /api/v1/remediation/tasks/batch-transfer`（`workflow:write`）：1~50 个任务去重后逐条转给同一责任人，逐项返回 `updated` / `skipped`（原因：任务不存在含跨租户、已完成或已关闭、责任人未变化），跳过项无写入；成功项复用单条转派的 `update` 事件与转派通知（仅原责任人非空时通知，单条失败不回滚），写一条汇总审计 `remediation_task_batch_transferred`；整改页任务列表加勾选（已关闭禁用）与批量转派工具条，翻页/切筛选清空勾选（CR-168） |
| 整改重开次数统计与上限 | 迁移 0050 给 `remediation_tasks` 加 `reopen_count`（默认 0，closed→open 每次 +1）、给 `tenant_settings` 加 `remediation_reopen_limit`（NULL 回落全局 `IDCA_REMEDIATION_REOPEN_LIMIT`，默认 0 不限制，上限 100）；`GET/PUT /settings/remediation-reopen`（`settings:read` / `settings:write`）读写覆盖值/生效值/全局值，null 清除覆盖，写审计 `settings_updated`（`section=remediation_reopen`）；重开超过生效上限 422「重开次数已达上限 N 次」（状态校验之后判定）；`stats` 增 `reopened`（发生过重开的任务数）与 `reopen_total`（累计次数），`RemediationRead` 增 `reopen_count`；设置页新增「重开次数上限」区块，整改页统计条与详情展示重开次数（CR-169） |
| 整改重开审批 | 迁移 0051 新建 `remediation_reopen_requests`（pending/approved/rejected，决策写回同一行，任务删除级联）并给 `tenant_settings` 加 `remediation_reopen_approval`（NULL 回落全局 `IDCA_REMEDIATION_REOPEN_APPROVAL`，默认关闭）；`GET/PUT /settings/remediation-reopen-approval`（`settings:read` / `settings:write`）读写三值覆盖，写审计 `settings_updated`（`section=remediation_reopen_approval`）；开启后 `reopen` 只登记待审批申请（任务保持 closed、不累计 `reopen_count`、事件 `reopen_request`，待审期间重复申请与超上限仍 422），`POST /remediation/reopen-requests/{id}/approve|reject`（`workflow:write`，仅 pending 可处理，申请人不能自审 403，通过前重新校验状态与上限，通过后置 open、计数 +1、事件 `reopen`，驳回必填理由、任务保持关闭、可重新申请）；列表增 `reopen_pending` 过滤与行内 `pending_reopen` 标记，`stats` 增 `reopen_pending`；设置页新增「重开审批」三态区块，整改页统计条「重开待审 N」、「仅看待审重开」筛选、详情申请框与「通过重开/驳回重开申请」按钮（CR-170） |
| 租户级整改通知邮件模板 | 迁移 0052 给 `tenant_settings` 加 `remediation_email_templates`（JSON，NULL 回落内置默认、非 NULL 按事件合并覆盖）；`platform/email.py` 定义三个模板事件（reminded/escalated/transferred）、按事件白名单的占位符、内置中文默认模板（主题保持 `[IDCA] {{event}}：{{title}}`）与 `email_content`（租户模板优先、未覆盖或脏数据回落默认、未模板化事件仍回落载荷 JSON）；`GET/PUT /settings/remediation-email-templates`（`settings:read` / `settings:write`）读写覆盖/生效/默认模板、事件与占位符清单，PUT 校验（非空、主题 ≤200、正文 ≤4000、未知事件或占位符 422），null 清除覆盖，写审计 `settings_updated`（`section=remediation_email_templates`）；提醒/升级与转派邮件按租户模板渲染，并修复告警邮件收件人未按租户接收人配置发送的缺陷；设置页新增「整改通知邮件模板」区块（CR-171） |
| 租户级法规更新会签人 | 迁移 0053 给 `tenant_settings` 加 `law_approvers_by_code`（JSON，NULL = 未配置、提交更新单不自动带出；非 NULL 整表替换、键为法规代码大写、特殊键 `*` 为默认组）；`GET/PUT /settings/law-approvers`（`settings:read` / `settings:write`）读写覆盖、生效映射、单法规 10 位与法规数 20 个上限，PUT 校验非法键/超限 422，null 清除覆盖，写审计 `settings_updated`（`section=law_approvers`）；创建更新单省略 `approvers` 时按「精确法规代码 → `*` 默认组」自动带出，显式 `[]` 表示本次不会签、手填优先，审计 detail 带 `approvers_source`；watch 自动草稿按部署默认租户配置带出（CR-172） |
| 法规更新回滚走会签 | 迁移 0054 给 `law_corpus_updates` 加 `rollback_requested_by` / `rollback_requested_at`，新建 `law_corpus_rollback_approvals`（逐人 pending/approved/rejected、意见与时间，`(update_id, approver_email)` 唯一）；配置了会签人的更新单回滚不再立即执行，而是登记回滚申请（`pending=true`、result 为空），由同一批会签人按同一阈值会签，达阈值时先重新校验前置条件（已应用、无更晚应用、有快照）再自动执行（status→rolled_back）；任一驳回即取消本次申请并在备注追加理由，任何人可撤回（`/rollback/cancel`）与重新申请（上一轮会签行重置 pending）；未配置会签人的更新单保持立即回滚；审计 `law_corpus_update_rollback_requested/approved/rejected/cancelled`，回滚事件 detail 带 `via=direct|countersign`；`/law` 页面展示回滚会签进度 x/y、逐人结论、申请人与时间，会签人可通过/驳回、任何人可撤回（CR-173） |
| 审批组成员管理 | 迁移 0055 给 `tenant_settings` 加 `approval_groups`（JSON，NULL = 未配置；非 NULL 为 `[{name, members}]` 整表替换，最多 20 组、组名 1~60 字符且忽略大小写唯一、每组 1~10 位成员，成员复用 `normalize_approvers` 去空去重小写）；`GET/PUT /settings/approval-groups`（`settings:read` / `settings:write`）读写覆盖、生效组、组数/成员数上限，null 清空，脏数据逐组告警跳过，写审计 `settings_updated`（`section=approval_groups`）；创建法规更新单与整改任务新增可选 `approver_group`，服务端按名称大小写不敏感解析并整体带出会签人（与手填 `approvers` 互斥 422、未知组 422，审计 detail 带 `approver_group` 与 `approvers_source`）；审批组只是模板，修改不影响已建单据；设置页新增「审批组」区块，`/law` 与 `/remediation` 创建表单新增「从审批组填入」下拉（读取失败静默隐藏，提交仍走手填 approvers）（CR-174） |
| 开放接口 Key 用量可见与用量留存 | `GET /api/v1/api-keys` 响应新增 `usage_today`（当日 UTC 已用次数，取自跨副本共享的 `api_key_usage`）与 `daily_limit`（Key 覆盖回落全局后的生效每日配额，0 = 不限；新读模型 `ApiKeyUsageRead`，create/revoke/limits 响应不变）；`/open-api` Key 列表新增「今日用量」列（已用 / 配额，用尽标红，窄屏并入状态列），保存限流覆盖与吊销后重拉列表以刷新生效值；`ratelimit.daily_usage_map` 批量读取当日用量、`purge_usage` 按 `day` 字符串比较清理过期行（`days<=0` 长期保留），新增 `IDCA_OPEN_API_USAGE_RETENTION_DAYS`（默认 90）与 `scripts/purge_api_key_usage.py`（`--days` / `--dry-run`，审计 `api_key_usage_purged`）（CR-184） |
| 请求流水导出与自动刷新 | `GET /api/v1/open-api-request-logs/export`（`audit:read`）：沿用列表的 Key/状态码/时间四项筛选与时间倒序，单次上限 5000 条，带 BOM 的 UTF-8 CSV（列：时间、Key ID、方法、路径、状态码、耗时、IP、User-Agent、追踪 ID），`filename*=UTF-8''` 中文文件名（`开放接口请求流水.csv`），导出写审计 `open_api_request_logs_exported`（筛选 + 条数）；`/open-api` 请求流水节新增「导出 CSV」按钮（导出中禁用）与「自动刷新（15 秒）」开关，自动刷新走静默模式不置加载态（CR-185） |
| API Key 按日用量趋势 | `GET /api/v1/api-keys/{key_id}/usage-history`（`apikey:manage`）：`days` 默认 30、1–90（越界 422），返回最近 N 天（含今日，UTC 日界）按日用量 `[{day,count}]`，**缺日补 0、日期升序**；租户级存在性校验（跨租户/不存在 404），读用量不写审计；`ratelimit.usage_history` 复用 `api_key_usage`、上限 `MAX_USAGE_HISTORY_DAYS = 90` 与留存口径对齐；`/open-api` Key 行内「趋势」展开 30 天迷你柱状图（无图表库：flex 柱按峰值归一、有量 `bg-ink` / 零值 `bg-line`、`title` 悬停），7/30/90 三档窗口切换、合计与单日峰值摘要、全零显「暂无调用记录」，`useRef` 序号守切换竞态（CR-186） |
| 审查详情页视图持久化 | 审查详情页类别/严重度/状态筛选写入 URL（`category` / `severity` / `status`，仅写非默认值、`replaceState` 不产生历史栈，非法值回落「全部」，类别在结论加载后校验、不存在即回落），分享链接与刷新保留；勾选按审查存 sessionStorage（`idca.review-selection.<reviewId>`，同标签页刷新恢复、清空即删键、存储不可用时静默放弃，重跑重建风险项后自动剔除失效 id）；`viewRestored` 状态闸门保证先恢复再回写；无后端变化、无迁移（CR-187） |
| 审查详情页工作现场持久化 | 复核记录页码按审查存 sessionStorage（`idca.review-history-page.<reviewId>`，0 不落键、越界钳制到最后一页、非法值回落第 1 页；初始值直接读存储，避免挂载回写先于装载清键）；导出模板存 localStorage（`idca.report-template`，枚举校验、非法值视为未保存、仅手动切换时写入，租户默认回填以最新存储为准）；未提交意见草稿按审查存 sessionStorage（`idca.review-note-drafts.<reviewId>`：finding id → 文本、`@batch` 为批量意见，输入即写、清空删键、提交成功与恢复历史结论时清除、重跑后剔除失效 id）；存储不可用时静默放弃（CR-188） |
| 审查记录状态筛选与分页入 URL | `GET /api/v1/reviews` 新增可选 `status` 查询参数（`pending|running|completed|failed` 正则枚举，非法 422，服务端过滤且 total 与分页一致）；工作台审查记录区新增状态下拉，状态与页码写入地址栏（`status` 非默认才写、`page` 1 起且 >1 才写、`replaceState` 不产生历史栈、非法值回落「全部 / 第 1 页」、越界页码钳制到最后一页并回写、切换状态重置页码、列表请求在恢复之后发出）；无迁移（CR-189） |
| 产品审查抓取与观测基建 | 平台抓取器 `platform/webfetch.py`（SSRF 加固：仅 http/https 与 80/443、拒绝 userinfo、公网 IP 解析校验（可注入 resolver）、逐跳重定向复验、2 MB 解码后上限、Content-Type 白名单、固定 UA 无 Cookie；快照 gzip + SHA-256 + final_url + 重定向链）；静态抽取 `knowledge/html_facts.py`（stdlib HTMLParser：可见文本/链接/脚本域名/表单字段/隐私政策候选，base href 与浏览器同语义）；`domains/compliance/product_observations.py`（7 观测项均内置启发式与误报提示；无政策入口→high；粘贴模式 DOM 观测一律 unknown；`derive_verdict` 三档结论）；配置 `IDCA_PRODUCT_FETCH_*` 与 `IDCA_PRODUCT_PASTED_MAX_CHARS`；无迁移、无路由（CR-190） |
| 产品审查主链路 | `/api/v1/product-reviews`（POST 创建 / GET 列表 / GET 详情 / GET 报告，权限复用 `review:read/write`）：抓取首页（CR-190 加固抓取器）→ 隐私政策发现与二次抓取（可见正文 ≥500 字算可达）→ 7 项观测 → 政策/粘贴正文经 `DocumentService.create_from_text` 进入既有审查流水线（33 规则 + 语义通道）→ 读取时惰性定稿三档结论（`WHERE status='running' AND verdict=''` 条件更新，幂等）；三张新表（迁移 0061：`product_reviews` / `product_observations` / `product_reviewer_notes`），快照 gzip + SHA-256 + final_url；Markdown/Word/PDF 报告为独立函数，复用租户抬头与版式；审计 `product_review_created` / `product_review_exported`；独立复核端点与前端页见 CR-192（CR-191） |
| 产品审查独立复核 | `llm/product_reviewer.py`（Prompt `product-reviewer-v1`：防提示注入、target/stance 白名单、quote 逐字校验、去重与 30 条上限、整份结构非法即失败）+ `build_reviewer_channel()`（`IDCA_REVIEWER_ENABLED/MODEL/BASE_URL/API_KEY/TIMEOUT_SECONDS/MAX_NOTES`，默认关闭、模型与端点可回落主 LLM）；`ProductService.run_reviewer`（要求 completed；失败记 `reviewer_status=failed` 并 503；成功按 `run_id` 追加意见并更新模型/Prompt 版本/时间）；`POST /product-reviews/{id}/reviewer-notes`（`review:write`，审计 `product_reviewer_triggered` 仅计数与版本）；报告「六、独立复核意见」章节生效；前端 `/product-review` 页面与导航（录入/列表/观测表/逐条复核跳转/复核区/三格式导出/2s 轮询）；无迁移（CR-192） |
| 数据出境评估 | `/api/v1/cross-border`（GET 模板 / POST 创建 / GET 列表与详情 / GET 报告，权限 `workflow:read/write`）：14 题场景问卷 + 六项豁免；`knowledge/cross_border.py` 规则表（问卷/引用/版本）→ `evaluate()` 确定性判定 R0–R7（CIIO/重要数据→安全评估；豁免→免三类程序；敏感 ≥1 万或非敏感 ≥100 万→安全评估；10 万–100 万→标准合同或认证；敏感 <1 万且总数 <10 万→边界建议法务确认；其余豁免）；义务清单（O1 告知与单独同意 / O2 影响评估 / O3 按路径 / O4 出境记录建议）与缺口推导，draft 不给确定路径；新表 `cross_border_assessments`（迁移 0062，答案/义务/引用全量快照）；Markdown/Word/PDF 九章报告；审计 `cross_border_created` / `cross_border_report_exported`；前端页见 CR-194（CR-193） |
| 数据出境评估前端页 | `/cross-border` 页面：模板动态渲染 14 题问卷（单选下拉/六项豁免复选/文本）、提交后就地展示路径标签+状态+边界提示+待补充项+义务清单（状态着色）+判定依据+结论原文、Markdown/Word/PDF 导出、记录列表分页与详情回看；导航「数据出境」（workflow 角色）；演示记录「演示：客户数据出境评估 2026Q4」（CR-194） |
| 审查记录语义快照 | `reviews` 新增 `semantic_model` / `semantic_prompt_version`（迁移 0063，存量空串）：`SemanticChannel` 自带 model 与 Prompt 版本，`ReviewService.execute` 在调用模型前写入快照——失败也保留「尝试了什么」；无通道时为空。`ReviewRead` 与审查详情页头部展示（空串隐藏）；列表摘要不含；测试覆盖成功/失败两条快照断言（CR-195） |
| 最近文档搜索与分页 | `GET /api/v1/documents` 新增可选 `keyword`（≤100 字符，按文件名 ilike）并与既有 limit/offset 组合；响应仍为列表（向后兼容）；工作台「最近文档」加文件名搜索框（按钮/Enter 提交）与清空、每页 20 的上一页/下一页（请求 21 条探测 hasMore）、筛选态摘要「本页 N 份（已筛选）」与分区分空态；勾选跨页保留、「全选当前」仅当前页；测试覆盖分页边界与关键词精确/无命中（CR-196） |
| 审查记录文件名搜索 | `GET /api/v1/reviews` 新增可选 `keyword`（≤100 字符，按 `document_filename` ilike，与 status/document_id 条件并列、total 同步收紧）；工作台审查记录区新增文件名搜索框（按钮/Enter）与清空，关键词写入 URL `q`（非空才写、`replaceState`、与 status/page 一并恢复并回填输入框，搜索重置页码）；空态区分「没有匹配关键词」；测试覆盖精确/公共/状态组合/无命中（CR-197） |
| 产品审查留存清理 | `purge_products`（`domains/compliance/product.py`）：按 `created_at` 早于保留期整行删除产品审查，显式按依赖顺序清理复核意见→观测→主表（不依赖 SQLite FK 级联），dry-run 只计数，`days<=0` 报错；**不动关联文档与审查**（各有留存策略）。`scripts/purge_product_reviews.py`（`--days` 默认取配置、`--dry-run`，删除后审计 `product_reviews_purged` 仅记条数与保留期）；配置 `IDCA_PRODUCT_REVIEW_RETENTION_DAYS`（默认 0 长期保留）；3 项测试（级联删除/dry-run/参数校验）（CR-198） |
| 敏感读取留痕 | `GET /documents/{id}/segments` 写 `document_content_viewed`（document_id、段落数）；`GET /reviews/{id}` 仅在 completed/failed 写 `review_viewed`（状态、结论数、document_id），运行中轮询不写避免审计洪泛；审计页事件筛选新增两项；审计写入失败不影响读取（既有旁路语义）；测试覆盖两类事件（CR-199） |
| 复核意见 run 折叠与已处理标记 | `product_reviewer_notes` 新增 `acknowledged_at` / `acknowledged_by`（迁移 0064，存量未标记）；`ProductService.acknowledge_note` 租户+产品双校验、幂等不覆盖原操作者与时间；`POST /product-reviews/{id}/reviewer-notes/{note_id}/acknowledge`（`review:write`，审计 `product_reviewer_note_acknowledged` 记 product/note/run）；前端复核区按 run 分组（最近展开、历史折叠，含模型/Prompt/时间/条数），未处理显示「标记已处理」、处理后显示操作者与时间；测试覆盖幂等（UTC 归一比较）/跨租户/权限/审计（CR-200） |
| 通知投递成功率统计 | `delivery_stats`（`platform/alert_delivery.py`）：租户内按 `created_at` 窗口计数 total/sent/failed，`success_rate`（无数据为 None）、`by_event` 前 5（sent/failed/total，按总量降序）；`GET /api/v1/alert-deliveries/stats?days=1..30`（`workflow:read`，越界 422）；`/deliveries` 页概览条（近 7 天总/送达/失败/成功率/失败最多事件，失败标红），随列表与重投刷新；2 项统计测试（CR-201）；已扩展 `by_channel`（通道 sent/failed/total）与 `daily`（逐日缺日补 0、UTC 日界、升序），前端概览条含通道明细与 7 天堆叠迷你趋势柱（失败段 danger、悬停日期/数量），新增通道/逐日用例（CR-204） |
| 审查任务分阶段进度 | `review_jobs` 新增 `progress`（迁移 0065，存量 0）：execute 在「尚无结论写入」的节点写入 10/25/55/85，完成与任务终态同事务写 100；`retry()` 与 `_apply_failure` 归零；`ReviewJobRead` 增字段（只增）；详情页「执行中 · 进度 P%」与工作台列表行尾百分比；测试断言完成 100，浏览器实测 42%（CR-205） |
| 投递失败原因归类 | `classify_failure_reason` 固定桶（超时/域名解析/证书·TLS/HTTP 4xx/5xx/连接失败/其他/无错误信息；timeout 优先于 connect）；`delivery_stats` 新增 `by_reason` 前 5（仅失败行，合计与 failed 相等）；schema 只增；投递概览条展示「失败原因：…」；测试覆盖各桶与空错误直写行（CR-206） |
| 登录锁定运维解锁 | `AuthService.unlock_login(email, dry_run)`（仅真实清零时写 `account_unlocked` 审计、actor 固定 ops-script、detail 仅 target_email；dry-run 不落库不写审计；幂等）与 `list_locked_accounts`（按期未过账号升序）；`scripts/unlock_login.py`（`--list-locked`/`--email`/`--dry-run`，退出码 0/1/2）；审计页新增「账号解锁」筛选；测试覆盖预演/清零/幂等/未知账号，开发库端到端实测（CR-207） |
| 投递统计任意起止窗口 | `delivery_stats` 支持 `since/until`（两端必填、跨度 ≤90 天、daily 闭区间补零、回显区间与窗口天数），days 模式不变；stats 端点 datetime 参数 `_as_utc` 归一、服务层 ValueError 转 422；前端统计跟随列表日期筛选（两端齐备才传自定义区间，单边回落近 7 天——修复单边 422 的中间态），概览与趋势标签使用本地日期区间；测试覆盖包含/排除与单边/倒置/超 90 天 422（CR-208） |
| 工作台页大小切换 | 审查记录每页 10/20/50（默认 10，`size` 入 URL、非默认才写、随 status/q/page 恢复回填、切换重置页码；limit/offset、分页文案、下一页禁用与越界钳制动态化）与最近文档每页 10/20/50（默认 20，本地状态，多取一条探测随动、切换重置偏移）；无后端改动；浏览器实测切换/URL/刷新保持（CR-209）；最近文档的搜索词/页码/页大小已入 URL（`dq`/`dpage`/`dsize`，非默认才写、恢复先于请求、越界页回落第 1 页并清 dpage，CR-210） |
| 法规问答记录归档式清理 | `domains/law/qa_retention.py`（自 `qa_history.py` 迁入并扩展）：过期问答删除前按租户 gzip NDJSON（`law-qa-*.ndjson.gz`）→ 可选密钥环加密（AES-256-GCM，`IDCA2` 密钥 ID）→ SHA-256 清单（`manifest-law-qa-*.json`）→ 可选 HMAC 签名 → S3 SigV4（优先，含对象锁）或 HTTP 网关投递；加密/签名/投递复用 `IDCA_REVIEW_ARCHIVE_*` 配置，本地目录 `IDCA_LAW_QA_ARCHIVE_DIR`（默认 `var/law-qa-archives`）；逐文件写 `archive_deliveries`，任一环节失败数据库一行不删；审计 `law_qa_records_purged` 改为按租户（含 count/retention_days/archived/delivered/encrypted/key_id/manifest/signature）；共享助手 `stamp`/`tenant_of`/`resolve_key_ring`/`s3_target`/`record_deliveries` 沉淀到 `reviews/archive.py`（审查留存行为不变）；`scripts/purge_law_qa_records.py` 默认先归档、新增 `--archive-dir` / `--no-archive`；无迁移（CR-211） |
| 受信代理 CIDR 与启动校验 | `parse_trusted_networks`（config）：`IDCA_TRUSTED_PROXIES` 按逗号解析 IP/CIDR（`strict=False` 归一，主机名/带端口/越界掩码启动即报错，`_validate_trusted_proxies` 校验）；`deps.client_ip` 改为网段匹配（IPv4/IPv6 同版本），转发最左值必须是合法 IP（非法回落直连）、输出经 `ipaddress` 归一，白名单解析按配置串 `lru_cache`；多级代理仍只取最左一跳（CR-212） |
| 法规问答记录单条删除 | `qa_history.delete_record`（租户内取记录、硬删除、返回快照）与 `DELETE /law/qa-records/{id}`（`law:write`，跨租户/不存在 404）；审计 `law_qa_record_deleted` 只记 record_id/law_code/status/had_feedback，不记问题与结论原文；`/law` 问答记录行内「删除」（`canWrite` 门控、二次确认、删除中禁用、成功后刷新列表与反馈统计）；单条删除不入归档，留存清理仍走归档链路（CR-213） |
| 整改附件配额使用率 | `remediation.attachment_usage`（租户内件数 + 字节合计 + 生效上限；`quota_mb=0` 时 `quota_bytes`/`usage_ratio` 为 None，占比 4 位小数）与 `GET /remediation/attachments/usage`（`workflow:read`，读模型 `AttachmentUsageRead`）；设置页「附件存储上限」区块展示「当前已用 X · 附件 N 个 · 配额占用 Z%」（不限制时省略占比），加载失败静默、保存/清空覆盖后重拉用量；无迁移（CR-214） |
| 审查详情页选中项持久化 | 选中风险项按审查存 sessionStorage（`idca.review-selected-finding.<reviewId>`）：初始值直接读存储、经 `viewRestored` 闸门回写、空值删键；加载与轮询完成统一 `preferredFinding`（上次选中的（若仍存在）→ 首个证据类 → 首条，重跑后失效 id 自然回落）；`jumpTo` / `restoreDecision` 复用同一写入 effect；浏览器实测刷新后选中项与高亮保持；无后端改动（CR-215） |
| 审计日志归档式清理 | `platform/audit_retention.py`（自 `audit.py` 迁入并扩展）：过期流水删除前按租户 gzip NDJSON（`audit-*.ndjson.gz`，无租户流水归 `_platform`）→ 密钥环加密 → SHA-256 清单（`manifest-audit-*.json`）→ HMAC 签名 → S3/HTTP 投递（复用 `IDCA_REVIEW_ARCHIVE_*`，本地目录 `IDCA_AUDIT_ARCHIVE_DIR` 默认 `var/audit-archives`）；逐文件写 `archive_deliveries`，任一环节失败不删；删除按租户写审计 `audit_logs_purged`（ops-script，含 archived/delivered/encrypted/key_id/manifest/signature）；`scripts/purge_audit_logs.py` 默认先归档、新增 `--archive-dir` / `--no-archive`；无迁移（CR-216） |
| 法规语料更新单留存清理 | `domains/law/retention.py` 新增 `purge_corpus_updates`：按 `created_at` 删除过期且终结（applied / discarded / rolled_back）的更新单，pending 一律保留；跳过仍被来源监听 `draft_update_id` 引用的单据；会签与回滚会签行显式按序删除；`days<=0` 报错、dry-run 只统计；`scripts/purge_law_corpus_updates.py`（`--days` 默认取 `IDCA_LAW_UPDATE_RETENTION_DAYS`，默认 0 长期保留 / `--dry-run`，实际删除写审计 `law_corpus_updates_purged`）；无迁移、不自动调度（CR-217） |
| 复核历史批量恢复 | `ReviewService.restore_decisions_batch`：去重后整批校验（未知/跨审查 404、目标风险项被重跑重建 400），全部通过才逐条重写并各追加一行 `restored_from` 恢复记录、一次提交；`POST /reviews/{id}/decisions/restore-batch`（`review:write`，1–100，审计 `finding_decisions_restored_batch` 记 count）；审查详情页复核记录勾选 + 「恢复所选（n）」（已重建行不显示勾选、翻页/加载清勾选、恢复后清被恢复项草稿并选中最后恢复项）；无迁移（CR-218） |
| 产品审查列表筛选与翻页修复 | `GET /product-reviews` 新增可选 `status`（pending/running/completed/failed 正则、非法 422）与 `keyword`（标题 ilike、≤100 字符）；`list_products` 状态精确匹配 + 标题模糊，计数与查询同条件；前端列表筛选条（状态下拉即时生效、关键词按钮/Enter 提交、查询/重置、筛选回第 1 页、过滤空态区分）；顺带修复翻页缺陷——`loadList` 曾依赖 `offset`，点下一页后挂号 effect 立即以 0 偏移重查把页面拉回首页，改为 `offsetRef` 记忆当前页、回调只依赖筛选条件（轮询/复核/重试刷新沿用当前页）；无迁移（CR-219） |
| 事件响应统计看板 | `incidents.stats`：租户内一次拉取聚合——总数、`by_status`（四状态固定键）、`by_severity`（三档固定键）、`notify_required`、`notified_regulator`、`overdue_regulator`（应通知监管、未上报且过 72h，与详情页 `sla` 同口径）、`trend`（近 7 个 UTC 自然日缺日补 0、升序）；`GET /incidents/stats`（`workflow:read`，声明在 `/{incident_id}` 之前，新读模型 `IncidentStatsRead` / `IncidentTrendPoint`）；事件页看板条（总数、高严重度与待上报逾期标红、应通知/已上报、状态分布、7 天迷你趋势柱），随列表与登记/更新刷新、失败静默；无迁移（CR-220） |
| 事件看板趋势窗口 | `incidents.stats` 新增 `days`（默认 7，1~90，越界 `ValueError`），趋势按 `range(days-1..0)` 生成；`GET /incidents/stats?days=`（`Query(ge=1, le=90)`，越界 422），其余计数仍全量；事件页趋势区新增 7/30/90 切换、标题随窗口变化、柱宽自适应（7/30/90 三档收窄），看板加载与列表加载解耦（切窗口只重查看板），登记/更新后两者都刷新；无迁移（CR-223） |
| 产品审查列表 URL 状态 | `readProductListState` 读取 `status`（running/completed/failed，与下拉一致）/`q`（≤100 字）/`page`（≥1），非法值回落；挂载后先恢复再发首查，恢复页码只用于首屏（`restoredOnceRef`），后续筛选变化仍回第 1 页；非默认值才写回地址栏（`replaceState`），列表返回后偏移越界钳到最后一页、无记录回第 1 页；刷新与分享可还原，纯前端、无后端改动（CR-224） |
| 事件看板类别分布 | `incidents.stats` 新增 `by_category`：遍历事件 `categories`，非空类别各计一次（多类别事件出现在多个键），返回前按「次数降序、类别名升序」排序；`IncidentStatsRead.by_category` 默认空字典（向后兼容）；事件页看板新增「类别分布」块，展示前 5 类、无类别显示「—」；无迁移（CR-225） |
| 通知投递重试抖动 | `alert_delivery.retry_delay_seconds` 新增可选 `jitter_ratio` / `seed`：按 SHA-256(seed) 在基准延迟上做 `[1-r, 1+r]` 偏移，结果钳制到 `[1, 86400]` 秒；`record_delivery` 用 `event:target:channel` 派生种子，`mark_attempt` 用 `记录 ID:尝试次数`；新增 `IDCA_ALERT_DELIVERY_RETRY_JITTER_RATIO`（默认 0.1、0 关闭、上限 1/3，越界启动报错）；无迁移（CR-226） |
| 问答记录时间筛选 | `qa_history.list_records` 新增 `since` / `until`（按 `created_at` 闭区间，计数与查询同条件）；`GET /law/qa-records` 新增 `since` / `until`（ISO，统一转 UTC，倒置 422「开始时间不能晚于结束时间」）；`/law` 问答记录筛选条新增「提问起始 / 提问截止」日期输入（本地日界换算、互相约束、重置清空），空结果文案计入时间条件；无迁移（CR-227） |
| 问答记录分页 | 问答记录列表每页固定 5 条，显示「共 N 条 · 第 x / y 页」与上一页/下一页；`loadQaRecords` 按 `qaRecordPage` 传 `offset`，筛选应用/重置与提问成功后回第 1 页；删除本页最后一条且不在首页时回上一页，记录数缩水后页码越界自动钳到最后一页；纯前端、无后端与接口改动（CR-228） |
| 审计日志 URL 状态 | `readAuditListState` 读取 `event`（限事件下拉已列出的值）/`actor`（≤255）/`ip`（≤64）/`trace`（≤64）/`since`/`until`（YYYY-MM-DD 且回写一致）/`page`（≥1），非法值回落；恢复完成后再发首查，非默认值才写回地址栏（`replaceState`）；列表返回后页码越界钳到最后一页、无记录回第 1 页；导出仍按已应用筛选，不读地址栏；纯前端、无后端改动（CR-229） |
| 事件类别下钻 | `incidents.list_incidents` 新增 `category`：无类别沿用原 SQL 分页；有类别时按租户 + 状态取出后读时过滤 `category in categories` 再切片，总数取过滤后长度；`GET /incidents?category=`（空串不过滤）；事件页看板类别分布改为按钮，点击筛选并回第 1 页、再次点击或「类别：X ×」清除，列表标题栏显示当前类别；无迁移（CR-230） |
| 整改任务导出 | `GET /remediation/tasks/export`（声明在 `/tasks/{task_id}` 之前）：按列表同款筛选 `status` / `owner_email` / `overdue` / `reopen_pending` 与同一排序取前 5000 条，输出带 BOM 的 UTF-8 CSV（编号/标题/来源/来源单号/严重程度/状态/责任人/会签人数/阈值/重开次数/截止/创建时间），写审计 `remediation_tasks_exported`（筛选 + 条数）；页面任务列表筛选条新增「导出 CSV」按钮；审计页补该事件选项；无迁移（CR-231） |
| 事件列表 URL 状态 | `readIncidentListState` 读取 `status`（四状态白名单）/`category`（≤100 字）/`page`（≥1），非法值回落；挂载后先恢复再发首查，非默认值才写回地址栏（`replaceState`）；列表返回后页码越界钳到最后一页、无记录回第 1 页；看板趋势窗口与详情面板不入 URL；纯前端、无后端改动（CR-232） |
| 投递失败原因筛选 | `alert_delivery.FAILURE_REASONS` 固定 8 桶与 `classify_failure_reason` 对齐；`list_records` 新增 `reason`：有原因时只取失败记录、读时归类过滤后再分页；`GET /alert-deliveries?reason=`（不在桶内 422）；投递页筛选条新增「失败原因」下拉，`reason` 一并写入地址栏（CR-233） |
| 问答记录页大小 | `/law` 问答记录列表页大小改为 5/10/20 三档（默认 5）：`loadQaRecords` 的 `limit`/`offset` 与越界钳制按 `qaPageSize` 计算，切换时页码归零、分页行新增「每页」下拉；页大小为本地状态不入 URL；纯前端、无后端改动（CR-235） |
| 整改任务导出 Excel | `GET /remediation/tasks/export` 新增 `format=csv\|xlsx`（其它值 422）：CSV 与 Excel 共用 `_task_row` 同列同序，Excel 由 openpyxl 生成（首行加粗冻结、列宽按内容估算封顶 48），审计 `remediation_tasks_exported` 的 detail 增加 `format`；整改页拆成「导出 CSV / 导出 Excel」两个按钮；无迁移（CR-236） |
| 通知投递页快捷区间 | 筛选条新增「近 7 天 / 近 30 天 / 近 90 天 / 清除」：按本地自然日（含今天）回填既有起止日期输入，列表与统计随现有 `refresh` 依赖自动重查；90 天对齐统计接口跨度上限，清除后统计回落近 7 天；纯前端，无后端与测试改动（CR-221） |
| 通知投递页 URL 状态 | 状态/事件/日期筛选与页码写入地址栏：`readDeliveryListState` 读取 `status`（sent/failed）/`event`（≤100 字）/`since`/`until`（YYYY-MM-DD 且回写一致）/`page`（≥1），非法值回落；恢复完成后再发首次请求，非默认值才写回（`replaceState` 不产生历史栈）；列表返回后页码越界钳到最后一页、无记录回第 1 页；刷新与分享可还原，纯前端、无后端改动（CR-222） |
| 产品审查失败重试 | `ProductService.retry`（仅 failed）：取证管线抽取为 `_collect_evidence/_assign_evidence/_sync_observations/_ingest_and_enqueue`（创建与重试共用，观测**先删后插**）；原文档 parsed 且可用 → 只重建审查挂同一文档，否则有 `input_url` → 重新取证重建观测与审查，皆无 → 422「请重新发起」；`POST /product-reviews/{id}/retry`（`review:write`，审计 `product_review_retried` 记 id/状态/新审查）；前端失败态「重试审查」按钮；粘贴正文不落库故粘贴型失败仍需重新发起；3 项重试测试（重新取证/重建审查/守卫与权限）（CR-202） |
| 报告复核处理状态 | 产品审查报告「独立复核意见」章节：摘要「意见处理：已处理 x / y 条」、逐条末尾「（已处理 · 操作者 · 时间）」或「（未处理）」，Markdown/Word/PDF 共用同一文本构造；测试在标记前后分别导出并断言；导出即快照、不自动回填（CR-203） |
| 整改列表 URL 状态 | `readRemediationListState` 读取 `status`（五状态白名单）/`overdue=1`/`reopen=1`/`page`（≥1），非法值回落默认；挂载后先恢复筛选与页码、置 `listRestored` 后再发首查（不先按默认条件查一次），非默认值才写回地址栏（`replaceState` 不产生历史栈）；列表返回后页码越界钳到最后一页、无记录回第 1 页；导出仍按已应用筛选、不读地址栏；纯前端、无后端改动（CR-237） |
| 分级台账 URL 状态 | `readAssetListState` 读取 `source` / `asset`（≤64）/`level`（五档白名单）/`page`（≥1），非法值回落；数据源按 id 匹配、不存在回落第一个，资产仅在 `source` 匹配时恢复一次（导入/同步/确认告警后不覆盖当前筛选）；概览加载完成后再同步地址栏，非默认才写（首数据源不写 `source`、资产与页码需有数据源）；字段返回后越界页钳到最后一页；页码归零改为分级下拉/清除资产/地图钻取时显式触发；纯前端、无后端改动（CR-238） |
| 事件看板与详情 URL 状态 | `readIncidentListState` 扩展 `days`（仅 7/30/90，默认 7）与 `incident`（≤64）：挂载恢复趋势窗口；详情按 id 读取，不存在/已删除/无权限时静默放弃并清掉参数；详情恢复期间用 `detailRestoring` 暂停地址栏回写，避免 `selected` 就绪前参数被清；趋势窗口与选中详情非默认才写（`replaceState`）；纯前端、无后端改动（CR-239） |
| 出境评估列表筛选 | `list_assessments` 新增可选 `status` / `route`（与 `tenant_id` 条件叠加，`total` 同条件）；`GET /cross-border` 新增 `status`（completed/draft）与 `route`（四条路径）查询参数，`Query(pattern)` 白名单、非法值 422；页面列表头新增两个下拉（切换回第 1 页）、空态区分筛选无命中，筛选与页码写入地址栏（`status`/`route`/`page`，非默认才写、越界钳最后一页）、模板与列表请求拆分；新增 `test_list_filters`；无迁移（CR-240） |
| 投递失败原因下钻 | 统计条「失败原因」各桶改为按钮：点击写入 `reason` 筛选并回第 1 页、再次点击清除，选中桶高亮；下钻与原因下拉选中时均联动把状态切到「失败」（服务端 reason 分支强制只筛失败记录，避免「已送达 + 原因」必然空列表）；非固定 8 桶的原因保持纯文本；统计为看板窗口口径、下钻不自动加日期；纯前端、无后端改动（CR-241） |
| 整改列表页大小 | 整改任务列表新增 10/20/50 页大小切换（默认 10）：请求 `limit`/`offset`、越界钳制、总页数与「下一页」均按 `pageSize` 计算，切换回第 1 页并清空勾选；`readRemediationListState` 增加 `size`（白名单、非法回落 10），非默认才写地址栏并与页码一并恢复；无后端改动（CR-242） |
| 复核历史结论筛选 | `list_decisions` 新增可选 `decision`（与租户/审查条件并列，`total` 同条件）；`GET /reviews/{id}/decisions` 新增 `decision`（accepted/rejected，`Query(pattern)` 白名单、非法 422）；审查详情「复核记录」新增结论下拉（切换回第 1 页、清空勾选、空态区分筛选无命中），筛选为本地状态不入 URL；新增 `test_decision_history_filter`；无迁移（CR-243） |
| 审计日期快捷区间 | 审计筛选条新增「近 7 天 / 近 30 天 / 近 90 天 / 清除日期」：按本地自然日（含今天）回填起止日期草稿，只改草稿、点「查询」后应用并写地址栏；「清除日期」只清日期、保留其它草稿；新增 `dateInputValue` 助手；纯前端、无后端改动（CR-244） |
| DPIA 记录分页 URL 状态 | `/dpia` 评估记录新增 10/20/50 页大小与页码写入地址栏：`readDpiaListState` 读取 `page`/`size`（白名单，非法回落 10/第 1 页），`listRestored` 门控首查，非默认才写（`replaceState`），返回后越界页钳到最后一页；分页行新增「每页」下拉、切换回第 1 页；纯前端、无后端改动（CR-245） |
| 产品审查页大小 | 产品审查列表新增 10/20/50 页大小切换（默认 10）：`readProductListState` 返回 `pageIndex`/`pageSize`（`size` 白名单、非法回落 10），请求、越界钳制、页码与上一页/下一页按 `pageSize` 计算，切换回第 1 页并归零轮询 `offsetRef`，`size` 非默认写入地址栏；纯前端、无后端改动（CR-246） |
| 事件列表页大小 | `/incidents` 新增 10/20/50 页大小切换（默认 10）：`readIncidentListState` 增加 `size`（白名单、非法回落 10）并返回 `pageIndex`/`pageSize`，请求、越界钳制、总页数与「下一页」按 `pageSize` 计算，切换回第 1 页，`size` 非默认写入地址栏并与 `status`/`category`/`days`/`incident`/`page` 共存；纯前端、无后端改动（CR-247） |
| 出境列表页大小 | 出境评估列表新增 10/20/50 页大小切换（默认 10）：`readCrossBorderListState` 增加 `size`（白名单、非法回落 10）并返回 `pageIndex`/`pageSize`，请求与越界钳制（含二次请求最后一页）按 `pageSize` 计算，切换回第 1 页，`size` 非默认写入地址栏并与 `status`/`route`/`page` 共存；纯前端、无后端改动（CR-248） |
| 台账页大小 | 分级台账新增 20/50/100 页大小切换（默认 20，接口上限 200）：`readAssetListState` 增加 `size`（白名单、非法回落 20），字段请求、越界钳制与总页数按 `pageSize` 计算，切换回第 1 页，`size` 非默认写入地址栏并与 `source`/`asset`/`level`/`page` 共存；纯前端、无后端改动（CR-249） |
| 开放接口流水页大小 | 请求流水新增 20/50/100 页大小切换（默认 20，接口上限 100）：`readLogListState` 增加 `size`（白名单、非法回落 20），请求、越界钳制与总页数按 `pageSize` 计算，切换回第 1 页，`size` 非默认写入地址栏并与 `key`/`status`/`since`/`until`/`page` 共存；自动刷新沿用当前页大小；纯前端、无后端改动（CR-250） |
| 投递列表页大小 | 通知投递列表新增 15/30/50 页大小切换（默认 15，接口上限 100）：`readDeliveryListState` 增加 `size`（白名单、非法回落 15），请求、越界钳制与总页数按 `pageSize` 计算，切换回第 1 页，`size` 非默认写入地址栏并与 `status`/`event`/`reason`/`since`/`until`/`page` 共存；统计看板不随页大小变化；纯前端、无后端改动（CR-251） |
| 审计导出超限提示 | 审计导出后按当前筛选 `total` 判断：超过 5000 条显示「共 N 条，CSV 仅包含最近 5000 条，请缩小范围分批导出」，未超限不提示；查询/重置/再次导出清空提示；`EXPORT_LIMIT` 与后端上限一致；纯前端、无后端改动（CR-252） |
| 开放接口导出超限提示 | 流水导出后按当前筛选 `total` 判断：超过 5000 条显示「共 N 条，CSV 仅包含最近 5000 条，请缩小范围分批导出」，未超限不提示；查询/重置/再次导出清空提示；`EXPORT_LIMIT` 与后端上限一致，与审计页同口径；纯前端、无后端改动（CR-253） |
| 复核历史页大小 | 审查详情「复核记录」新增 10/20/50 页大小切换（默认 10）：`readHistorySize` 按审查读 sessionStorage（白名单、非法回落 10），`loadHistory` 的 `limit`/`offset`、越界钳制与总页数按页大小计算，切换回第 1 页；页大小与页码一起按审查持久化（默认不落键）；纯前端、无后端改动（CR-254） |
| 复核历史操作者/时间筛选 | `list_decisions` 新增可选 `actor`（精确匹配 `actor_email`）、`since`/`until`（`created_at` 闭区间），与租户/审查/结论条件并列、`total` 同条件；`GET /reviews/{id}/decisions` 新增对应查询参数（`actor` ≤255、ISO 时间、倒置 422）；历史区新增操作者/起始/截止草稿与「查询/清除条件」，应用后回第 1 页并清空勾选；新增 `test_decision_history_actor_and_time_filter`；无迁移（CR-255） |
| 法规问答记录页码/页大小入 URL | `/law` 问答记录的页码与页大小写入地址栏（`qaPage` / `qaSize`）：`readQaListState` 惰性初始化（白名单、非法回落默认），非默认才写、`replaceState` 保留其他参数与 hash；越界页仍按 `total` 钳到最后一页并回写；应用/重置筛选、切换页大小、新增提问仍回第 1 页；纯前端、无后端改动（CR-256） |
| 法规问答筛选入 URL | 问答记录筛选写入地址栏（`qaStatus` / `qaLaw` / `qaKeyword` / `qaSince` / `qaUntil`）：状态白名单、日期经 `readQueryDate` 校验（可解析的 `YYYY-MM-DD`，否则视为未填）、非法值在回写中清理；已应用筛选与草稿同步恢复，草稿输入不写 URL；与页码/页大小一并回写；纯前端、无后端改动（CR-257） |
| 产品审查结论/取证筛选 | `list_products` 新增可选 `verdict`（`is not None` 判断，空串代表未定稿）与 `fetch_status`；`GET /product-reviews` 新增 `verdict`（`high_risk|attention|no_issue|pending`，`pending` 映射空串）与 `fetch_status`（`ok|failed|skipped`）查询参数，非法 422、total 同条件；页面加「结论/取证」下拉，`verdict`/`fetch` 非默认写入地址栏并与状态/关键词/页码/页大小共存；补 `test_list_filters_by_verdict_and_fetch`；无迁移（CR-258） |
| 法规问答页码跳转 | `/law` 问答记录分页区新增「跳至 __ 页 + 跳转」：`jumpQaPage` 按 1 起解析、空/非数字不动作、越界钳到首/末页、跳转后清空输入，回车等同点击；页码仍经既有加载 effect 与地址栏回写；纯前端、无后端改动（CR-259） |
| 法规问答反馈统计窗口入 URL | `/law` 反馈统计时间窗口写入地址栏（`fbSince` / `fbUntil`）：复用 `readQueryDate` 日期校验、非空才写、`replaceState` 保留其他参数；与记录筛选/页码/页大小互不影响，统计仍即时生效；纯前端、无后端改动（CR-260） |
| 整改列表页码跳转 | `/remediation` 分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：`jumpToPage` 按 1 起解析、空/非数字不动作、越界钳到首/末页、跳转后清空输入；页码仍经既有加载 effect 与地址栏回写；纯前端、无后端改动（CR-261） |
| 事件列表页码跳转 | `/incidents` 分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：同样的解析与边界钳制口径，跳转后清空输入；不影响 `days`/`incident` 的 URL 状态；纯前端、无后端改动（CR-262） |
| 产品审查复核状态筛选 | `list_products` 新增可选 `reviewer_status`；`GET /product-reviews` 新增 `reviewer_status`（`none|ok|failed`，非法 422、total 同条件）；页面加「复核」下拉，`reviewer` 非默认写入地址栏并与状态/结论/取证/关键词/页码/页大小共存；补 `test_list_filters_by_reviewer_status`；无迁移（CR-263） |
| 产品审查页码跳转 | `/product-review` 分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：按 1 起解析、空/非数字不动作、按 `total`/`pageSize` 钳到首/末页、跳转后清空输入；跳转换算为 offset 调既有 `loadList`，地址栏与轮询沿用原逻辑；纯前端、无后端改动（CR-264） |
| 投递列表页码跳转 | `/deliveries` 分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：同样的解析与边界钳制口径，跳转后清空输入；不影响状态/事件/原因/日期筛选、勾选与统计看板；纯前端、无后端改动（CR-265） |
| 审查记录页码跳转 | 工作台「审查记录」分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：按 `reviewTotal`/`reviewPageSize` 钳到首/末页、跳转后清空输入；「最近文档」无总数不在此列；纯前端、无后端改动（CR-266） |
| 开放接口流水页码跳转 | `/open-api` 请求流水分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：同样的解析与边界钳制口径，跳转后清空输入；不影响筛选、URL 回写与 15 秒自动刷新；纯前端、无后端改动（CR-267） |
| 台账页码跳转 | `/assets` 字段分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：按 `pageTotal`/`pageSize` 钳到首/末页、跳转后清空输入；页码变化仍清空勾选；纯前端、无后端改动（CR-268） |
| DPIA 页码跳转 | `/dpia` 评估记录分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：同样的解析与边界钳制口径，跳转后清空输入；不影响已展开的评估结果；纯前端、无后端改动（CR-269） |
| 出境列表页码跳转 | `/cross-border` 评估记录分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：按 `total`/`pageSize` 钳到首/末页、跳转后清空输入，跳转换算为 offset 调既有 `loadList`；不影响筛选与展开结果；纯前端、无后端改动（CR-270） |
| 复核记录页码跳转 | 审查详情「复核记录」分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：按 `decisionTotal`/`historyPageSize` 钳到首/末页、跳转后清空输入，走既有 `loadHistory` 保留筛选并清空勾选；纯前端、无后端改动（CR-271） |
| 审计页码跳转 | `/audit` 分页区新增「跳至 __ 页 + 跳转」（回车等同点击）：同样的解析与边界钳制口径，跳转后清空输入；导出仍按筛选取最近 5000 条，不受页码影响；纯前端、无后端改动（CR-272） |
| 法规条文检索 URL 与跳转 | `/law` 条文检索筛选与页码写入地址栏（`searchQ`/`searchLaw`/`searchArticle`/`searchPage`）：草稿与已应用同步恢复、非默认才写；补越界页钳制与页码跳转；与问答区 `qa*`/`fb*` 参数互不覆盖；纯前端、无后端改动（CR-273） |
| 开放接口按 Key 下钻 | `/open-api` 流水筛选的 Key 输入改为下拉：能列出 Key 时显示「全部 Key」+ 名称/前缀（值仍为 Key ID），无 Key 管理权限时保留手填；选择后点查询生效并沿用 URL/页码逻辑；纯前端、无后端改动（CR-274） |
| 审查记录文档筛选 | 工作台审查记录新增「文档」下拉（选项来自最近文档当前页），复用后端 `document_id` 过滤；`rdoc` 非空写入地址栏，与状态/关键词/页大小/页码共存；已选文档不在当前页时用记录文件名回显附加选项；纯前端、无后端改动（CR-275） |
| 变化历史页码跳转 | `/law` 来源详情「变化历史」分页区新增「跳至 __ 页 + 跳转」：按来源保存草稿、支持回车、非数字不动作、越界钳到首/末页；跳转复用 `loadSourceChanges` 保留确认状态筛选与时间窗；纯前端、无后端改动（CR-276） |
| 数据地图字段筛选 | `/assets` 数据地图新增「按字段名筛选热力」（大小写不敏感、纯客户端）：只保留含匹配字段的资产、方块只画匹配项并显示匹配数；无命中时提示并注明 2000 字段快照上限；导出不受筛选影响；纯前端、无后端改动（CR-277） |
| DPIA 再评估与版本对比 | 迁移 0066 给 `dpia_assessments` 加 `previous_id`（自链，带索引）与 `version`；`POST /dpia` 可带 `previous_id`，场景须一致、原评估已有后继时 422、跨租户/不存在 404，`version = 上一版本 + 1`；`GET /dpia/{id}/compare?with=` 返回两条记录摘要、得分差、风险方向（up/down/same）与逐题新旧选项（`unchanged` 计未变项），审计 `dpia_created` 增 `version`/`previous_id`；前端表单以历史版本回填并提示「再评估（基于 vN）」、详情显示 `vN` 与「与上一版本对比」面板、列表版本徽标（CR-278） |
| 复核恢复差异预览 | 审查详情「复核记录」的单条恢复与批量恢复改为先出预览：按风险项合并（同一风险项选中多条以后选为准）、列出当前结论/意见 → 恢复后结论/意见、「有变化/一致」标记与变化项统计；确认后才调用既有恢复接口，取消不动数据；预览基于当前页已加载历史与本地风险项状态，切页/筛选/重新加载自动收起；纯前端、无后端改动（CR-279） |
| 地图字段级导出 | `/assets/map/export` 新增 `granularity=field`：按字段一行导出（复用台账 16 列），支持 `keyword` 按字段名不区分大小写筛选、上限 1 万条；资产汇总仍为默认；审计 `data_map_exported` 增 `granularity` / `fields` / `keyword`；前端地图新增「导出粒度」下拉（资产汇总 / 字段明细），字段明细带当前字段名筛选并提示上限；`AssetService.export_fields` 增 `keyword` 参数（CR-280） |
| 复核历史重跑重映射 | 审查执行（含手动重试）删除并重建风险项后，按 `rule_id` 把 `finding_decisions.finding_id` 重映射到新风险项（同一审查内 rule_id 唯一，新结论落库后统一 UPDATE），历史恢复与批量恢复不再因重跑必然 400；规则不再命中时保留原指向并仍拒绝恢复；无迁移、无接口变化（CR-281） |
| 复核历史全选本页 | 审查详情「复核记录」新增「全选本页 / 取消全选本页」：只选当前页可恢复（风险项仍存在）的行，按页面时间倒序反序追加，使同一风险项的最新一条在批量恢复中最后生效；与 CR-279 恢复预览共用勾选状态，翻页/筛选/重新加载自动清空；纯前端、无后端改动（CR-282） |
| 出境再评估与版本对比 | 迁移 0067 给 `cross_border_assessments` 加 `previous_id`（自链，带索引）与 `version`；`POST /cross-border` 可带 `previous_id`（上一评估不存在/跨租户 404、已有后继 422、版本 = 上一版本 + 1）；`GET /cross-border/{id}/compare?with=` 逐题对比答案（单选/多选按选项标签、自填文本 80 字截断）并给出路径是否变化；审计 `cross_border_created` 增 `version`/`previous_id`；前端结果页显示 `vN`、「基于此版本再评估」回填问卷与版本对比面板，列表显示版本徽标（CR-283） |
| 分级规则恢复预览 | 新增 `GET /settings/classification/history/{version}/preview`（`settings:write`）：用 `diff_rules(当前规则, 目标快照)` 返回 added/changed/removed、两侧规则数与矩阵是否变化，只读不写；设置页历史行「预览恢复」先出预览面板（矩阵不同时提示恢复不切矩阵），确认后才调用既有恢复接口；补 `test_restore_preview_compares_current_with_snapshot`；无迁移（CR-284） |
| 产品复核 run 对比 | `/product-review` 详情在「独立复核意见」区新增「对比最近两次复核」（≥2 个 run 时显示）：按「目标类型:目标键」对比两次 run，汇总新增、不再提出、立场变化与延续的数量与目标清单；纯前端基于既有 `reviewer_notes` 归组，无后端改动（CR-285） |
| 投递记录通道筛选 | `GET /alert-deliveries` 新增 `channel`（webhook/email，非法值 422），`list_records` 同条件过滤；`/deliveries` 筛选条新增「通道」下拉，`channel` 与其他筛选/页码一并写入地址栏（非默认才写、非法值回落）；补 `test_alert_deliveries_api` 通道筛选与非法值用例；无迁移（CR-286） |
| 事件类别分布展开 | `/incidents` 看板「类别分布」默认仍展示前 5 类，新增「展开全部（N）/ 收起」切换，展开后显示全部类别并可继续点击下钻筛选列表；纯前端、无后端改动（CR-287） |
| 产品复核批量标记 | 新增 `POST /product-reviews/{id}/reviewer-notes/acknowledge-batch`（`review:write`）：`note_ids` 1–100、服务端去重、整批校验（未知/跨产品 404）、已处理幂等，写审计 `product_reviewer_notes_acknowledged`；`/product-review` 每个 run 增加「本 run 全部标记已处理（N）」按钮，成功后刷新详情；补 `test_reviewer_notes_batch_acknowledge`；无迁移（CR-288） |
| 事件通知通道 | 新增 `POST /incidents/{id}/notify`（`workflow:write`）：按 `IDCA_INCIDENT_ALERT_WEBHOOK_URL` / `IDCA_INCIDENT_ALERT_RECIPIENTS` 逐通道发送事件元信息（Webhook 走 httpx、邮件复用 `platform/email.py`），每通道各落一条 `alert_deliveries`（`event=incident_notification`），未配置任何通道 422；审计 `incident_notified` 只记事件 ID 与通道送达结果；`/incidents` 详情新增「发送通知」按钮与逐通道结果提示；补 `test_notify_incident_webhook_and_email`；无迁移（CR-289） |
| 审计事件筛选补齐 | `/audit` 事件下拉新增 33 个既有审计事件并补颜色：复核历史恢复、数据源同步失败、数据地图导出、归档/审计/问答留存清理、法规问答反馈/删除/导出、出境评估、事件通知、整改调整/批量转派/附件、投递批量重试、语料回滚撤回、来源变化批量确认/自动建单/草稿合并、产品审查全链路、开放接口 Key 与流水；`settings_updated` 文案改为「平台设置更新」；纯前端、无后端改动（CR-290） |
| 产品复核意见忽略标记 | 迁移 0068 给 `product_reviewer_notes` 加 `ignored_at` / `ignored_by`；新增 `ProductService.ignore_notes`（去重、空列表 422、整批校验、幂等）与 `POST /product-reviews/{id}/reviewer-notes/ignore-batch`，审计 `product_reviewer_notes_ignored`；报告复核意见区改为「已处理 X / 已忽略 Y / 共 N 条」且忽略优先展示；`/product-review` 单条与按 run 新增「忽略」入口，已忽略不再计入待处理；补 `test_reviewer_notes_batch_ignore`（CR-291） |
| 通知记录关联筛选与事件内嵌 | `GET /alert-deliveries` 新增 `related_id`（≤64，空白不过滤），`list_records` 同条件过滤；`/incidents` 详情新增「最近通知记录」（按 `event=incident_notification` + `related_id` 取 5 条，展示时间/通道/状态/失败摘要），发送通知后自动刷新，读取失败静默回落；`test_lists_and_filters` 补关联对象筛选与无命中用例；无迁移（CR-292） |
| 事件一键转整改任务 | `/incidents` 详情新增「转整改任务」：复用 `POST /remediation/tasks`，标题 `事件整改：{标题}`、`source=incident`、`source_id=事件 ID`、严重程度沿用事件、责任人为当前用户、无期限，描述自动汇总事件元信息与措施；`/remediation` 详情在 `source=incident` 时显示「来源事件 xxxxxxxx」链接回 `/incidents?incident=<id>`；纯前端、无后端改动（CR-293） |
| 投递控制台关联筛选 | `/deliveries` 筛选条新增「关联对象」输入（≤64、空白不过滤、输入回第 1 页），请求带 `related_id`，非空才写入地址栏 `related`，刷新/分享可还原；与状态/事件/原因/通道/日期/分页共存；统计看板不随该筛选变化；纯前端、无后端改动（CR-294） |
| 整改来源筛选与事件关联列表 | `GET /remediation/tasks` 与 `/tasks/export` 新增 `source`（manual/review/dpia/incident，非法 422）/ `source_id`（≤36）筛选，导出审计同步记录；`/incidents` 详情新增「关联整改任务」（按 `source=incident` + `source_id` 取 5 条，展示标题/状态/责任人/期限/逾期，转整改后自动刷新，读取失败静默）；补来源筛选与非法值用例（CR-295） |
| 整改详情通知记录 | `/remediation` 详情在「流转记录」上方新增「通知记录」：按 `related_id=<任务 ID>` 取最近 5 条提醒/升级/转派投递，展示时间、事件（中文映射）、通道、状态与失败摘要，任务详情刷新后自动重载，读取失败静默；纯前端、无后端改动（CR-296） |
| 通知记录内嵌重投 | 事件详情的「最近通知记录」与整改详情的「通知记录」中，失败记录新增「重投」按钮：复用 `POST /alert-deliveries/{id}/retry`，成功后事件页刷新记录并提示、整改页重拉任务详情触发刷新，失败展示接口错误；纯前端、无后端改动（CR-297） |
| 整改来源统计 | `stats` 新增 `by_source`（manual/review/dpia/incident 固定四键、缺省 0、历史空来源归 manual），`RemediationStatsRead` 只增字段；工作台指标条展示「事件来源 N」；来源筛选校验改用领域层 `SOURCES` 常量；补统计用例；无迁移（CR-298） |
| 事件通知邮件模板 | 迁移 0069 给 `tenant_settings` 加 `incident_email_template`（JSON）；`GET/PUT /settings/incident-email-template`（`settings:read/write`）返回覆盖值/生效/默认/占位符/长度上限，PUT 支持 `null` 清除覆盖，未知占位符与格式错误 422；通知发送按租户模板渲染（严重程度/状态/类别中文化），未覆盖回落内置默认；审计 `settings_updated`（section=incident_email_template）；补默认/校验/渲染用例（CR-299） |
| 事件模板语法与设置页 | 事件通知模板占位符统一为 `{{name}}`（单花括号按普通文本保留，未知占位符 422），通知渲染改用正则替换；设置页新增「安全事件通知邮件模板」区块（占位符提示、保存、清空覆盖、最近操作人，未覆盖时回填生效默认）；补单花括号保留与渲染用例（CR-300） |
| 事件模板测试发送 | 新增 `POST /settings/incident-email-template/test`（`settings:write`）：用当前生效模板渲染固定样例事件并发送到单个收件人，SMTP 未配置/失败返回 `delivered=false` 与原因；审计 `incident_template_test_sent`（不记正文、不落投递记录）；设置页新增测试收件人与「测试发送」，审计页补事件选项；补测试并在末尾清理模板覆盖避免污染（CR-301） |
| 事件整改覆盖指标 | `GET /incidents/stats` 新增 `remediation_tasks`（来源为事件的整改任务数）与 `incidents_with_remediation`（去重后覆盖事件数，只统计仍存在事件），读时聚合；`/incidents` 看板新增「整改覆盖 / 关联任务」；补任务递增与同事件去重用例；无迁移（CR-302） |
| 通知记录内嵌投递载荷 | 事件与整改详情的通知记录新增「详情/收起」：复用 `GET /alert-deliveries/{id}` 展示目标、尝试次数、载荷摘要与格式化载荷，单选展开、切换选中自动收起，加载失败提示；纯前端、无后端改动（CR-303） |
| 审计事件下拉补忽略 | `/audit` 事件下拉增加「产品复核意见批量忽略」（`product_reviewer_notes_ignored`）并配 `text-warn` 颜色；对照后端全部 `event="..."` 常量复核，清单无其他缺口；纯前端、无后端改动（CR-304） |
| 事件模板页面内预览 | 新增 `POST /settings/incident-email-template/preview`（`settings:write`）：用固定样例事件渲染草稿主题/正文，未知占位符 422，不保存、不发送、不写审计；设置页新增「预览」按钮与预览框（样例标注明示未发送）；补渲染/校验/权限用例（CR-305） |
| 法规问答多轮会话 | 迁移 0070 给 `law_qa_records` 加 `session_id` 与 `(tenant_id, session_id, created_at)` 索引；`POST /law/ask` 可选 `session_id`（留空生成），同会话带入最近 4 轮问答（历史不作引用依据），响应与记录返回会话编号；新增 `GET /law/qa-sessions/{session_id}`（租户内、升序、≤50 条、含每轮结果快照，跨租户 404）；Prompt 升 `law-qa-v2`；法规页显示会话轮次、新会话与「继续会话」；补上下文注入、恢复与隔离用例（CR-306） |
| 整改模板预览与测试发送 | 新增 `POST /settings/remediation-email-templates/preview`（按事件渲染草稿 + 固定样例任务，未知事件/占位符 422，不保存/不发送/不写审计）与 `/test`（用生效模板发送到单个收件人，SMTP 失败返回原因，审计 `remediation_template_test_sent`）；设置页三类模板各加预览框与底部测试发送，审计页补事件选项；补渲染/校验/权限/审计用例（CR-307） |
| 问答会话写入地址栏 | `/law` 的当前会话编号写入 `qaSession`（只接受 `[A-Za-z0-9_-]{1,36}`）；挂载后按编号恢复轮次、最近答案与法规范围，失效编号清参数并提示；新会话与恢复失败移除参数，保留筛选/页码/检索与 hash；纯前端、无后端改动（CR-308） |
| 通知记录查看全部 | 事件与整改详情的通知记录标题新增「查看全部」，带 `related=<事件/任务 ID>` 直达 `/deliveries`，复用既有 `related` 地址栏筛选；纯前端、无后端改动（CR-309） |
| 问答会话列表 | 新增 `GET /law/qa-sessions`（`law:read`，`limit` 1–50、`offset` ≥0）：只统计会话编号非空的记录，按最近更新倒序，摘要取首问标题（≤120 字）、首条法规、轮次、最后状态与时间，读时聚合；`/law` 新增「最近会话」区块（最多 10 个）与「继续会话」，提问后自动刷新；补排序/分页/隔离用例；无迁移（CR-310） |
| 问答会话整段导出 | `qa_history.session_report_markdown`（会话信息 + 逐轮提问/结论或拒答/依据/适用条件/例外/建议/记录元信息）+ `GET /law/qa-sessions/{id}/report`（`law:read`，空会话 404，文件名 `法规问答会话-<id8>.md`）；审计 `law_qa_session_exported` 只记会话编号与轮次、不含原文；`/law` 最近会话行新增「导出会话」；顺带 `ruff --fix` 整理 3 处既有导入排序违规；无迁移（CR-311） |
| 删除整段问答会话 | `qa_history.delete_session`（按租户 + 会话编号批量硬删除、返回条数）+ `DELETE /law/qa-sessions/{id}`（`law:write`，0 条即 404，返回 `{deleted, session_id, records}`）；审计 `law_qa_session_deleted` 只记编号与条数、不含原文；与单条删除同口径（硬删除、不入归档，留存清理仍走 `qa_retention` 先归档）；`/law` 最近会话行新增「删除会话」（`canWrite` 门控、确认显示轮数、删除中禁用，删除当前续问会话时清空会话编号、刷新会话与记录列表）；无迁移（CR-312） |
| 复核意见忽略撤销 | `ProductService.unignore_notes`（整批校验，只清空已忽略行的 `ignored_at`/`ignored_by`，未忽略幂等跳过，一次提交；行上不留撤销人）+ `POST /product-reviews/{id}/reviewer-notes/unignore-batch`（`review:write`，`note_ids` 1–100，新请求模型 `ProductReviewerNoteUnignoreBatchRequest`）；审计 `product_reviewer_notes_unignored`（product_review_id、note_ids、run_ids、count）；产品审查页已忽略意见行新增「取消忽略」（按意见记录忙状态、与已处理/忽略互斥禁用）；「已处理」与「忽略」互相独立；无迁移（CR-313） |
| 工作台批量发起回首页 | `runBatchReviews` 成功后 `setPageIndex(0)` 并显式 `refresh(0)`（避免回调默认参数取旧闭包页码），地址栏 `page` 随既有 URL 回写 effect 清除，新发起的审查直接出现在列表顶部；单条重试**保持当前页**（重试原地重跑、`created_at` 与排序位置不变，重置反而丢失位置——与旧 STATE 描述不同，按排序语义处理）；纯前端（CR-314） |
| 复核意见已处理撤销 | `ProductService.unacknowledge_notes`（整批校验，只清空已处理行的 `acknowledged_at`/`acknowledged_by`，未处理幂等跳过，一次提交；行上不留撤销人）+ `POST /product-reviews/{id}/reviewer-notes/unacknowledge-batch`（`review:write`，`note_ids` 1–100，请求模型 `ProductReviewerNoteUnacknowledgeBatchRequest`）；审计 `product_reviewer_notes_unacknowledged`（product_review_id、note_ids、run_ids、count）；产品审查页已处理意见行新增「撤销已处理」（按意见记录忙状态、与忽略/批量按钮互斥禁用）；与「忽略」互相独立；无迁移（CR-315） |
| 复核意见 run 级撤销 | run 工具栏按状态分组渲染至多四个按钮：待处理非空显示「本 run 全部标记已处理（n）/ 全部忽略（n）」，已处理非空显示「本 run 全部撤销已处理（n）」，已忽略非空显示「本 run 全部撤销忽略（n）」；撤销复用既有 `unacknowledge-batch` / `unignore-batch`（1–100、幂等）；新增两个 run 级忙状态，run 级与单条按钮共享互斥禁用；同时具备两种标记的意见分别计入两个撤销计数；纯前端（CR-316） |
| 问答会话重命名 | 迁移 0071 新建 `law_qa_session_titles`（租户 + 会话编号唯一、标题 ≤60、更新人/时间）；`list_sessions` 覆盖优先并返回 `custom_title`；`set_session_title`（要求会话存在，否则 404）/ `clear_session_title`（幂等）；`PUT /law/qa-sessions/{id}/title`（`law:write`，去空格后 1–60，审计 `law_qa_session_renamed` 只记 `title_chars`）与 `DELETE .../title`（审计 `law_qa_session_title_cleared`）；`delete_session` 连带删除覆盖行（删除后重建同名会话不复活标题）；`/law` 最近会话行「重命名」（`canWrite`、prompt 预填、留空清除）与「已重命名」标记（CR-317） |
| 变化历史确认全部 | `watch.acknowledge_all_changes`（单条 UPDATE 跨页清空该来源待确认、幂等返回实际条数、确认人不被覆盖；无待确认且来源仍为 changed 时回 ok 并清空条号）+ `POST /law/sources/{id}/changes/ack-all`（`law:write`，来源不存在 404、返回 `LawSourceChangeAckRead`）；审计沿用 `law_source_changes_acknowledged` 并加 `mode=all`；`/law` 变化历史面板「确认全部待确认（N）」（`window.confirm` 写明跨页与不可撤销，刷新来源与历史；与「全选本页+确认所选」并存）；无迁移（CR-318） |
| 会话列表分页 | `loadAskSessions(pageIndex)` 按每页 10 个分页加载并返回结果，新增 `askSessionPage` 状态；提问成功后回第 1 页刷新，重命名/删除保持当前页、删除清空当前页时回落上一页；头部「共 N 个 · 每页 10 个」，总数超过一页时显示上一页/下一页与页码；页大小固定 10、分页不进地址栏；纯前端（CR-319） |
| 审计事件枚举 | `GET /api/v1/audit-logs/events`（`audit:read`）：租户内按事件分组统计事件名与次数、名称升序，读模型 `AuditEventCountRead`；只读元数据、不写审计读留痕；`/audit` 下拉改为「全部事件 + 后端枚举事件（已知中文标签、未知事件显示原名、按标签中文排序）」，请求失败静默保留内置清单；URL 事件校验由对照清单改为形态校验（未知事件由后端按 0 条返回）；无迁移（CR-320） |
| 整改附件在线预览 | 附件下载端点新增 `inline` 参数：`inline=1` 按扩展名白名单内联返回（`.pdf` / `.png/.jpg/.jpeg` / `.txt/.md`），媒体类型由服务端按扩展名决定（不信任上传声明的 content_type）、统一 `X-Content-Type-Options: nosniff`、PDF 加 `Content-Security-Policy: sandbox`；白名单外 422；不带 `inline` 下载语义不变；`/remediation` 附件行「预览」+ 弹窗（图片 `<img>`、PDF/文本 `<iframe>`，地址带 `inline=1` 走浏览器原生加载与 Cookie 鉴权）；预览与下载同路径、均不写审计（CR-321） |
| 复核意见标记原因 | 迁移 0072 给 `product_reviewer_notes` 加 `acknowledged_reason` / `ignored_reason`（Text、默认空串）；新增 `ProductReviewerNoteAckRequest`，acknowledge 单条/批量与 ignore-batch 请求模型增加可选 `reason`（≤200 字、strip 后入库、幂等不覆盖、撤销时清空）；单条已处理端点接受可选 JSON 体（无体兼容）；审计 `product_reviewer_note_acknowledged` / `product_reviewer_notes_acknowledged` / `product_reviewer_notes_ignored` 的 detail 记非空 `reason`；报告复核意见区追加「· 原因：…」；`/product-review` 单条与 run 级「已处理/忽略」改为先展开内联原因输入（可选、确认后提交、取消不提交）；补 `test_reviewer_note_reasons`（CR-322） |
| 代码审核 P0 修复 | `apps/web/scripts/shoot.mjs` 循环变量遮蔽 `node:path` 致 C4 截图段必崩（改名 `route`）；`scan-authed.mjs` 审查详情扫描目标由列表 `/reviews` 改指详情 `/reviews/{id}`；`scripts/diff_law_corpus.py` 建单补传 `tenant_id`（会签人按租户带出，不再绕过会签）；`incidents.sla_state` 逾期仅对 `notify_regulator=true` 的事件计算（与看板口径一致）；`product._observation_counts` 兼容 dict/ORM（无政策路径 `verdict_basis` 计数不再全记 info）；产品报告复核意见区去除双项目符号；补无上报义务逾期与观测计数断言（CR-323，来源 [代码审核报告](../代码审核报告-20261216.md)） |
| 仓库清理与维护指南 | 删除根目录误建空目录×4、散落日志×5、`.screenshots/`、`apps/web/.next` 与 `var/` 下 60+ 个历史评测库/探针脚本/旧存储目录（释放约 60 MB；保留 `var/idca.db` 与 `storage/`；805 个跟踪文件零删除）；`.gitignore` 补 `.claude/`、`data-legal-skills-review/` 与本地分析产物（业务逻辑图 HTML、审核原始 JSON）；新增 [项目结构与维护](../项目结构与维护.md)（目录职责、分层、命令、产物约定、周期维护、受保护区域、FAQ）并更新 docs 索引与冷启动顺序（CR-324） |
| 仓库 README 重写 | 新增根目录 `README.md`（12 节：项目概览、核心链路、设计底线、功能矩阵、快速开始、账号与权限、数据与安全边界、目录结构、质量保障、已知限制、文档导航、许可与引用），按当前仓库核对规则集 `2026.12.18`（33 条 / 9 域 / 8 语义）、43 表、72 迁移、175 路由（含 `/open/v1` 6 条）、14 页面、28 脚本、98 测试文件 795 测试函数（收集 811 项）、23 数据集、45 封存报告、325 条 CR；补齐 `docs/README.md` 中悬空的 `../README.md` 入口；PATCH 版本 `v0.282.2 → v0.282.3`（CR-325） |
| README 版式复刻 | 按同账号 LexiNote / Agent Alex / CEDAS / CALR / CLIO 的 README 模板重排根目录 README：H1 + 加粗标语 + 定位句 + shields.io badges + 锚点导航 + 核心约束引用块；12 节结构与 LexiNote 对齐并补当前状态、常用命令、语义通道配置、评测数字表；全文 `---` 分隔、表头 `:---` 对齐、结尾 `**IDCA · 规则先判，证据可查**`；PATCH 版本 `v0.282.3 → v0.282.4`（CR-326） |
| 整改巡检原子领取 | `remediation_watch` 新增 `claim_escalation` / `claim_reminder` 条件更新（`WHERE status IN 开放 AND 标记为空`，仅 `rowcount=1` 才写审计与通知；状态复核并入同一条 UPDATE）；首轮扫描只取 id、领取后 `refresh` 读回、去死分支；补 `test_claim_escalation_is_atomic` 与 `test_claim_reminder_skips_closed_and_escalated`（带数据清理，任意文件顺序可跑）；审核报告 P1 #2/#10 + medium #46（CR-327） |
| DPIA 再评估唯一约束 | 迁移 0073 加部分唯一索引 `uq_dpia_assessments_successor`（`(tenant_id, previous_id)` WHERE `previous_id IS NOT NULL`，同一评估最多一个后继、首评不受限）；模型同步索引；`dpia.create_assessment` 移除后继计数预检，改捕获 `IntegrityError` → rollback → 422「该评估已有后续版本，请基于最新版本再评估」；补 `test_dpia_successor_unique_constraint`（CR-328，审核报告 P1 #34） |
| 重开申请 pending 唯一 | 迁移 0074 加部分唯一索引 `uq_remediation_reopen_requests_pending`（`(tenant_id, task_id)` WHERE `status='pending'`，同任务同刻最多一条待审申请；历史决定行不受限）；`transition` 待审申请提交捕获 `IntegrityError` → 422「该任务已有待审批的重开申请」；直接重开改条件更新原子领取（`status='closed'` 且未达上限才置位并自增 `reopen_count`，`rowcount=0` 重读区分上限/状态报错）；补 `test_pending_reopen_request_unique_constraint`（CR-329，审核报告 P1 #9） |
| UI 主题刷新（WorkBuddy 配色） | `globals.css` 换色板（冷浅灰蓝底 `#f5f7f9`、藏蓝主色 `#1b3555`、金色点缀、警示 `#8f6212`、危险 `#b42318` 与主色分离、`color-scheme: light`）+ `@theme` 圆角/投影令牌 `rounded-card`(16px)/`rounded-control`(10px)/`shadow-card`；14 个页面 293 处卡片/控件 className 批量加圆角、22 处主按钮加圆角；DESIGN.md 色表/圆角/按钮规则同步；用户试用反馈「太方正、配色不适」（CR-330） |
| 登录与账号设置完善 | 后端：`PATCH /auth/me`（显示名 strip ≤100）、`POST /auth/change-password`（校验当前密码、≥8 位、不得与当前相同、清锁定）、管理员用户管理 `/users`（`admin:user`：列表(关键词/分页)/角色选项/新建(邮箱唯一、密码策略、≥1 角色)/PATCH(显示名·角色·启停；不能停用自己或改自己角色；跨租户 404)/重置密码并解锁；审计 `password_changed`/`profile_updated`/`user_created`/`user_updated`/`user_password_reset`）；前端：登录页显示/隐藏密码与记住邮箱、头部用户菜单（账号设置/用户管理/退出）、`/account` 账号设置页、`/users` 用户管理页；补 `test_account_users.py` 4 项（CR-331） |
| Codex 式侧边栏与账号入口收纳 | AppShell 重构：深色侧栏 248px（`#171717` 等侧栏令牌）——品牌 / 「对话」(/) / 「新建任务」(`/new`) / 「项目」9 个业务模块（沿用角色过滤，去掉「规则库·未开放」占位）/ 「历史对话」最近 5 条审查记录（状态圆点）/ **账号固定左下角**（头像+显示名⋯：账号设置/用户管理/平台设置/开放接口/退出登录）；用户管理·平台设置·开放接口从主导航收纳进账号菜单与 `/account`「管理中心」区；新增 `/new` 新建任务页（6 类任务卡片）；移动端顶栏菜单；主区独立滚动；DESIGN.md 同步（CR-332） |
| 隐藏开发态 DevTools 指示器 | `next.config.ts` 加 `devIndicators: false`（Next 15.5）：隐藏 `next dev` 左下角圆形 N（生产本就不显示），不再遮挡侧栏账号区；position 选项实测无效故关闭（CR-333） |
| 对话页（agent 开始窗口） | 根路径 `/` 改为 Codex 式开始窗口：居中「今天要处理什么合规任务？」+ 大输入框（Enter 发送）+ 6 个建议 chips；发送后对话态（用户气泡 + 意图识别卡 + 入口按钮），确定性关键词路由（出境/DPIA/产品/事件/整改/资产/审计/法规/文档）；原工作台迁至 `/workbench`，侧栏「项目」首项新增「文档审查」；`reviews/[id]` 与 `/new` 链接同步；会话为内存态不落库（CR-334） |
| 交互文字不可选中与账号区收紧 | `@layer base` 设 `button/summary/label/nav/aside/header { user-select:none }`、对话页标题与提示加 `select-none`（双击控件文字不再弹翻译/搜索浮层，正文仍可选中）；侧栏账号区去掉「⋯」、改单行紧凑（24px 头像 + 仅显示名，行高 ~54→36px，邮箱进 title）；DESIGN.md 增「文字选中规范」（CR-335） |
| 对话开始窗口极简化 | 去掉副标题、免责小字、6 个建议 chips、Enter 提示；只留一句标题 + 单行输入框（可增高）+ 圆形 ↑ 发送键，placeholder「有什么合规任务需要处理？」；意图路由与对话态不变（CR-336） |
| 输入框复刻 Codex | textarea 内联 `outline:none` 消除聚焦黑框（外框 `focus-within` 柔和高亮）；大圆角白框两段式——上输入、底工具条：左「选择项目文件夹」胶囊（showDirectoryPicker 优先 / webkitdirectory 回退，仅记录文件夹名、不上传文件）、右圆形 ↑ 发送键（禁用浅灰）；所选文件夹名显示在按钮上（CR-337） |
| Codex 桌面版布局复刻 | 侧栏改浅色（`#f7f6f4` 令牌，激活项加粗、头像 `bg-ink/10`）；主区居中圆形终端 logo + 「今天我们要创造什么？」；输入框顶栏「此计算机 / 选择项目」（浅米底 `#f3f2ef`）、占位「随心输入」、底栏「+（占位）· 帮我批准（下拉：帮我批准/先问我/只读分派）· 合规分派 · 麦克风（SpeechRecognition 可用时语音转文字）· ↑（空输入浅蓝禁用）」；意图路由/对话态不变（CR-338） |
| 输入框重排与模型选择器 | 删「此计算机」；灰条移到白卡下方（宽 94%、下圆角、被白卡叠压）且两组件改为「选择项目」「默认权限」（三档圆角列表）；「合规分派」换模型选择器——9 个内置模型（倍率/标签、选中✓）、底部「配置自定义模型」弹窗（名称/Base URL/API Key，存 localStorage `idca.customModel`）；模型偏好仅 UI 记录（CR-341） |
| 账号级助手偏好 | 迁移 0075 新建 `user_assistant_prefs`（每用户一行：通用人设提示词 ≤500 / 个性 ≤200 / 常用行为风格 ≤200，strip 后入库、空串清空）；`GET/PUT /api/v1/auth/me/preferences`（仅本人、未登录 401、超长 422、审计 `assistant_prefs.update` 只记字数不记正文）；`/account` 新增「助手偏好」区块；`test_assistant_prefs.py` 5 项（CR-352，提示词优化按钮·阶段 1 CR-B） |
| 提示词优化接口（优化提示词·阶段 1） | `POST /api/v1/prompts/optimize`（已登录）：入参 `content`（≤2000 字，空/超长 422）+ 可选 `context`（当前项目名 ≤100、当前对话摘录 ≤6 条 / ≤2000 字，服务端再截断；请求体里的 user_id/project_id 等身份字段忽略）；元提示改写为主（`llm/prompts/prompt_optimize_v1.md`，`prompt-optimize-v1`，`PromptOptimizerChannel` 输出 optimized/changes/questions/intent 并清洗：围栏剥除、changes ≤5×20 字、questions ≤3×40 字、intent 非法回落 other），`IDCA_LLM_ENABLED=false` 或模型失败（`degraded_reason=model_error|invalid_output`）时降级模板引擎（`template-v1`，与 CR-342 文案一致、带前缀幂等）；账号偏好按登录用户本人读取注入（`preferences_used`）；按用户限流 10 次/分（429 + Retry-After）；审计 `prompt.optimize` 只记元数据（不记草稿/上下文/偏好/结果正文）；6 个新配置 `IDCA_PROMPT_OPTIMIZE_*`；`test_prompt_optimize.py` 16 项（CR-353，阶段 1 CR-A） |
| 对话页优化提示词接入（阶段 1） | 魔棒按钮改为调 `POST /api/v1/prompts/optimize`：点击**就地改写**、**再次点击还原优化前原稿**（第三次点击切回缓存优化稿，不重复调用）、手动编辑 / 发送 / 清空即清缓存；状态条「已优化 · 模型生成 · {model} / 模板扩写（模型暂不可用） · 再点魔棒还原」+ 透明说明 TooltipHint + 按钮激活态（`aria-label` 还原优化前的提示词 / `aria-pressed` / loading 旋转环 / 行内错误）；上送 `context` = 当前会话 messages 最近 6 条 / 2000 字（assistant 取 `reply.title\\nreply.body`）+ 所选项目名（不送审查记录 / 其它数据）；结果与原文相同不进入往返态；等待期间输入被改动则丢弃结果；删除前端本地模板扩写（空输入填示例保留）（CR-354，阶段 1 CR-C） |
| 输入框底栏缩小与快捷操作 | 底栏圆钮 32→28px（图标 14px）、间距收紧；所有圆钮默认无背景、悬停加深（`#eceae6`）、选中 / 展开再加深一档（`#e2e0db`，替换原蓝色选中底）；**发送按钮全底栏唯一默认背景 = 浅蓝**（`#9cc2ee`，悬停 `#86b2e7`，禁用 `#cfdbea`）；加号旁新增「快捷操作」按钮（闪电图标）+ 菜单：**Skill · 技能**（二级列表 5 个技能，选中把起始提示词填入输入框并聚焦）/ **压缩上下文**（本地把较早消息折叠为一条摘要、保留最近 2 条，无对话时禁用）；状态条字号 13→12px（CR-355） |
| 账号资料扩展与每日优化额度 | 迁移 0076：`users` 加 `avatar`（头像 data URL，≤200KB）/ `phone`(30) / `wechat`(60)，新表 `prompt_optimize_usage`（user+day 唯一）；`PATCH /auth/me` 扩展为可选字段（显示名 / 邮箱（格式 + 唯一）/ 手机号 / 微信，仅改显式传入字段）；`PUT/DELETE /auth/me/avatar`（PNG/JPEG/WebP data URL，非法 / 超 200KB 422，审计只记字数 / 清除标记）；`GET /auth/me/quota`（每日优化上限 / 已用 / 剩余，-1 不限额）；`POST /prompts/optimize` 接入每日额度（`IDCA_PROMPT_OPTIMIZE_DAILY_QUOTA` 默认 50，超限 429 + Retry-After 到 UTC 日界；按用户隔离）；审计均只记元数据；新增测试 5 项（CR-356） |
| 侧栏账号区与账号设置弹窗 | 左下账号区：头像（图片 / 首字母）+ 账号名称 + 剩余额度环（SVG 环，弧长 = 剩余比例；使用 <50% 蓝 `#3d7fd6`、≥50% 橙 `#d98a1c`、≥75%（剩余 ≤25%）橙红 `#e0531f`；TooltipHint「今日剩余额度 N/limit」；`GET /auth/me/quota`，优化成功后派发 `idca:quota-updated` 刷新；不限额不显示）；账号菜单改受控（点外关闭）、缩小（w-48 / 12px / py-1）、悬停去蓝改中性灰；**「账号设置」打开居中弹窗**（遮罩 + max-w 720 / max-h 86vh 滚动 + 关闭 × + Esc），其余三项仍跳转；`/account` 内容抽为 `components/AccountSettings.tsx`（page / modal 两态），增强：头像上传（PNG/JPEG/WebP）→ 240px 圆形裁剪弹窗（拖动调位置、滑杆 1–3× 调大小、偏移夹紧、Esc 只关裁剪框）→ 导出 256×256 JPEG、`PUT /auth/me/avatar`、移除头像；账号名称 / 绑定邮箱 / 绑定手机号 / 绑定微信 + 「保存资料」；`TooltipHint` 抽为共用组件（CR-357） |
| 进入程序开屏画面 | `components/AppSplash.tsx` + `layout.tsx` 挂载（覆盖所有页面入口）：全屏 `--paper` 底 + 终端标记 SVG（圆环 + 旋转弧 + 提示符）+ 「IDCA / 正在进入工作台…」；SSR 首屏即渲染，水合后约 0.52s 淡出（300ms 过渡）并卸载；`prefers-reduced-motion` 下不动画、仅约 0.12s 停留；`aria-hidden` 不干扰读屏（CR-358） |
| 底栏权限四档 / 快捷操作右侧展开 / 模型选择器 logo / 上下文使用 | 底栏圆钮 28→30px（图标 16px）、状态条 13px；**权限四档**：仅可查看 / 工作区内修改（默认）/ 完全权限 / 自动审查 EXP，菜单紧凑行（盾图标 + EXP 徽标 + ✓），选择后灰条文字改为所选名称（`localStorage.idca.permission`）；选「完全权限」弹居中确认弹窗（风险说明 + 取消 / 我已知晓，仍要启用）；**快捷操作**：菜单展开时不显示悬停提示；三项 Skill · 技能 / MCP · 连接器 / 压缩上下文，前两项悬停（或点击）在右侧展开 flyout（不覆盖菜单；<640px 内联）：Skill 5 项；MCP 8 个连接器（北大法宝·法律智能检索 / 企查查 / 华宇元典法律数据 / ima / 腾讯文档 / 腾讯会议 / GitHub / 通达信，字母圆标 + `role=switch` 开关，`localStorage.idca.mcpConnectors`，底部「管理连接器」提示即将开放）；**模型选择器**：药丸按钮显示 ModelMark logo + 模型名称/版本，列表每项带 logo，hover/选中改中性灰；**上下文使用**：灰条最右小环 + 百分比，点击弹层（已用 %、~用量 / 1M、堆叠条、对话消息 / MCP 工具 / 工具定义 9.8K / 系统提示词 1.9K / 技能 3.6K / 剩余空间，估算说明）（CR-359） |
| 侧栏账户卡片与额度环缩小 | 左下账号按钮改为圆角卡片：`rounded-[12px]` 白底 + 1px 边框（默认 `side-line`，悬停 `#c9c5bd`，展开 / 选中蓝边 `#2f6fe0`）；行内仍为 头像 + 账号名称 + 额度环；额度环从 20px 缩小到 14px（viewBox 16 / r6 / 描边 2，颜色阈值不变；TooltipHint「今日剩余额度 N/limit」不变）（CR-360） |
| 侧栏收起 / 级联安全三角 / MCP 图标 / 模型名全显 | 侧栏品牌行右侧新增「收起侧边栏」按钮（panel-left 图标），收起后主区顶部显示「展开侧边栏」按钮；状态存 `localStorage.idca.sidebarCollapsed`；快捷操作 Skill / MCP 右侧飞层新增**三角安全区**（`pointInTriangle`：从菜单项移向飞层时指针留在「离开点 → 飞层左侧上下两角」三角内不关闭；越出三角或 800ms 超时才收起；离开飞层自身 / 窄屏内联立即收起）；MCP 连接器图标改为彩色圆角方块 + 自绘线性图形（天平 / 放大镜 / 法典书页 / 知识星点 / 文档 / 摄像机 / 代码括号 / K 线）；模型选择器去掉字母分组标题与字母开头，平铺 31 项；按钮与列表完整展示模型名称（仅 `<640px` 窄屏截断防溢出）（CR-361） |
| 账号区还原底色与上下文弹层去脚注 | 侧栏左下账号区还原为侧栏原底色（去掉白底卡片 / 边框 / 蓝边选中），悬停 `hover:bg-side-hover` 加深、展开 `bg-side-active`；**去掉账号区上方分隔横线**（`border-t` 移除）；上下文明细弹层删除「估算值：按字符数近似换算；上下文窗口 1M tokens。」脚注（CR-362） |
| MCP 连接器官网正版 logo | `apps/web/public/mcp-logos/` 新增 8 个官网正版图标（本地打包、不依赖外链）：北大法宝（pkulaw.com favicon，红「法」）、企查查（qcc-static favicon.png 60px）、华宇元典（chineselaw.com/元典智库 favicon 128→png）、ima（ima.qq.com 官方 SVG）、腾讯文档（docs.idqqimg favicon 32→png）、腾讯会议（官网 logo128.png）、GitHub（githubassets favicon.png）、通达信（tdx.com.cn favicon 128→png）；`MCP_CONNECTORS` 改为 `{id,name,logo}`，删除自绘 McpLogo 组件，列表项渲染 `<img>` 20px 圆角图标（CR-363） |
| 文档库页面与文件类型配色个性化 | 新增独立页面 `/library`（侧栏顶部「文档库」入口，移动端菜单同步，非弹窗）：筛选框 + 树状目录——**历史对话**（对话页会话本地持久化 `localStorage.idca.chatSessions`，点击经 `/?session=<id>` 恢复会话）/ **文档产出**：审查报告（完成态审查 × `审查报告.docx/.pdf/.md`，点击下载）、上传文档（`/documents` 列表按扩展名归类，点击去工作台）、数据导出（数据资产分级台账 / 数据地图 / 整改任务 `.xlsx`，点击导出）；文件类型配色：Word 蓝 `#2563eb`、PDF 红 `#dc2626`、表格绿 `#16a34a`、Markdown 紫 `#7c3aed`（灰色=对话 / 其它）；账号菜单新增「个性化」弹窗（`PersonalizeModal`）：四个颜色选择器 + 恢复默认，即时生效（`idca:doc-colors-updated`）并存 `localStorage.idca.docColors`；对话页 `send()` / 压缩上下文后 upsert 会话（标题取首条用户消息，保留 20 条）（CR-364） |
| 开屏退场动画：凝缩黑球 + 闪光消失 | `AppSplash` 阶段改为 visible(420ms) → condense(380ms) → flash(260ms) → done 卸载（原淡出 `.app-splash-leaving` 移除；`prefers-reduced-motion` 下 180ms 直接结束）：`app-splash-condense` 用 inset 0→`calc(50% - 34px)` + 圆角 0→50% + 底色纸色→`#050505`（整页凝缩为居中 68×68 黑色圆球，内容 160ms 淡出）；`app-splash-condensed` 黑球 260ms 缩至 0.2 并透明；`app-splash-flash::before` 白色径向闪光 96px（scale 0.4→1.15→2.4，opacity 0→1→0）（CR-365） |

| 对话页快捷操作与发送按钮反馈修正 | MCP 连接器飞层从 `top-0` 改 `bottom-0`、底边与触发项对齐向上展开（修复 1440×900 下面板 bottom=1032 超出视口、后 3 个连接器不可见；5 档视口实测面板与 8/8 开关均在视口内）；删除「已优化 · … · 再点魔棒还原」状态行并清理 `optimizeEngineLabel` / `optimizeResult` / `PromptOptimizeResult` 导入（魔棒 `aria-pressed`、tooltip 与往返还原保留）；发送按钮按 `hasInput = input.trim().length > 0` 切换背景：空淡蓝 `#9cc2ee`（disabled）→ 有内容深蓝 `#4176e6`（hover `#3567d2`），清空回落，150ms 过渡保留（CR-366） |

| 对话页输入框固定与全屏编辑、浮层位置修正 | 开始态与对话态共用同一视口高度 flex 列（`h-[calc(100dvh-96px)] lg:h-[calc(100dvh-56px)]`）+ 消息区内部滚动、底部 composer `shrink-0` → 发送前后 composer 实测均为 x=464 / y=724 / w=760 / h=110（改前 y 729→601；消息区自动滚到底）；超过可视高度（scrollHeight > clientHeight+2）时右上角出现「放大对话框」按钮 → 固定全屏编辑层（隐藏 AppShell、textarea flex 撑满 743px、保留控件/内容、Esc 或发送退出、按钮变「收起对话框」、焦点回文末）；上下文圆环 14→18px、明细浮层 w-80→w-64（320→256）并优先 `left-0` 右上展开、右侧空间不足回落右对齐；Skill 飞层 top-0→bottom-0 同 MCP 右上展开；魔法棒 tooltip/aria「还原优化前的提示词」→「还原」（CR-367） |

| 对话页 SSE 流式合规助手 + Agent 架构审核 | 新增 `src/idca/domains/assistant/`：`contracts.py` 请求校验、`tools.py` 只读工具注册表（`workspace_overview` 需 review:read、`search_law_articles` 需 law:read，参数/权限/超时闸门；法规精确条号）、`planner.py` 本地确定性规划器（原前端 routeIntent 后端化）、`runtime.py` 发 SDK 形状 SSE（system init → assistant thinking/tool_use → user tool_result → stream_event 文本 delta → assistant text → result；审计只记元数据）；可选 `IDCA_ASSISTANT_LLM_ENABLED` 走 OpenAI 兼容 tool-calling loop，失败回退本地；`POST /api/v1/assistant/runs`（login，text/event-stream）；`openai_compat.complete_chat`；前端 `streamAssistantRun` 流式解析、删前端 routeIntent、Message trace/streaming/error 与「执行过程」渲染、完成后写 localStorage；新增 `docs/Agent架构审核-20261222.md`（13 维审核 + P0/P1/P2 路线）与 `tests/test_assistant_runtime.py` 7 项（CR-368） |

| UI 反馈批次（Skill / 上下文 / 侧栏 / 余额 / 账号设置 / 字号 / 模型） | Skill 菜单删 desc、宽 48、单行 py-1（高 249→143）；上下文浮层始终左缘对齐 trigger 向右上，超出时只左移最小距离（1440/1280/1024 实测在视口内）；侧栏收起按钮移到标题行最左，收起态改 `fixed left-1 top-3` 不占流，formY 723 不变、main 无滚动、formX 464→340；QuotaRing→金色莫比乌斯环 `QuotaBalance`（左「小时额度」中 `optimize_remaining` 右「周额度/总用量」）；AccountSettings 改 3 个页签（基本资料/登录与安全/助手偏好）+ 弹窗固定头/可滚内容，`/account` 同页签布局；字体 token xs14/sm16/xl24/2xl28、body16，316 处 ≤13px 硬编码归并；MODELS 31→19 仅 DeepSeek/Doubao/GLM/Hy/Kimi/MiniMax/Qwen，移除 ModelMark 与 logo，非法旧 id 回落默认（CR-370） |

| 对话助手 v2：服务端运行配置 / 会话持久化 / 真实 MCP / hooks / 子 agent | 迁移 0077 新增 `assistant_preferences`（每用户：permission_mode 默认 view / model_id 默认 auto / mcp_connectors）、`assistant_sessions`、`assistant_runs`（user_text / reply / trace / usage / status / permission_profile）、`assistant_run_events`（run + seq 唯一）；`GET/PUT /assistant/preferences`、`GET /assistant/options`（权限四档枚举、真实模型目录 auto/local/IDCA_LLM_*、8 个 MCP 预设的 configured/available/reason）；`GET /assistant/sessions` / 详情（恢复 Message: reply/trace/error）/ fork（forked_from_id）/ DELETE、`GET /assistant/runs/{id}` + `/events`、`POST /assistant/runs/{id}/cancel`；`POST /assistant/runs` 支持只发 `text`（服务端历史 30 条/16000 字）并兼容 `messages`，流前落 running、流末落事件/trace/reply，init/result 带 permission_profile 与 mcp_servers；`domains/assistant/preferences.py` 为唯一配置源、运行快照写 `permission_profile`；`hooks.py`（UserPromptSubmit/PreToolUse/PostToolUse/Stop/SubagentStop；builtin.mode_gate/tool_budget/result_limit）；`mcp.py` 自研 Streamable HTTP 客户端（initialize/initialized/tools-list/tools-call、Mcp-Session-Id、SSE/JSON、HTTPS+公网 SSRF 校验、只读服务器/readOnlyHint、`mcp__<server>__<tool>` 前缀、权限码/超时/响应上限），服务器只由 `IDCA_ASSISTANT_MCP_SERVERS` 配置；`subagents.py` 内置 `law_researcher`（仅 search_law_articles、独立上下文、摘要回主模型）与 `delegate_law_research` 工具；前端 options/preferences 取代权限/模型/MCP 的 localStorage，模型列表服务端化并删除自定义模型/API Key 弹窗，会话经服务端恢复、DocLibrary 读服务端会话、新增停止生成按钮；`IDCA_ASSISTANT_SESSION_RETENTION_DAYS` + `scripts/purge_assistant_sessions.py --days/--dry-run`（按租户审计 assistant_sessions_purged）；新增 `tests/test_assistant_v2.py` 14 项（CR-369） |

| 模型选择补回七家目录 | 新增 `VENDOR_MODEL_CATALOG`（19 项：DeepSeek 3 / Doubao 2 / GLM 3 / Hy 2 / Kimi 2 / MiniMax 3 / Qwen 4）与 `withVendorModelCatalog()`：在 `GET /assistant/options` 真实选项（auto / local / 已配置模型）基础上补充未配置目录项并标记 `available=false`（disabled、原因「未配置 · 需管理员在服务端启用对应模型」）；服务端已配置同 id 项沿用真实可用性并换友好显示名（deepseek-v4.1-flash → DeepSeek-V4.1-Flash）；无 logo；不改后端/测试（CR-371） |

## 3. 接口清单

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/healthz` | 公开 |
| POST | `/api/v1/auth/login` | 公开，下发 `idca_access` / `idca_refresh` httpOnly Cookie；失败 5 次锁定 15 分钟 |
| POST | `/api/v1/auth/refresh` | 公开（凭刷新 Cookie），校验 jti 未吊销后重新签发并轮换；旧 refresh 立即失效 |
| POST | `/api/v1/auth/logout` | 公开，吊销当前刷新令牌 jti 并清除两个 Cookie |
| GET | `/api/v1/auth/me` | 已登录（Cookie 或 Bearer） |
| PATCH | `/api/v1/auth/me` | 已登录，更新自己的资料（可选字段：显示名 1–100 字 strip 后非空、邮箱格式与唯一性校验、手机号 ≤30、微信 ≤60）；审计 `profile_updated`（CR-331/CR-356） |
| POST | `/api/v1/auth/change-password` | 已登录，`current_password` + `new_password`（≥8 位、不得与当前相同），校验当前密码；审计 `password_changed`（CR-331） |
| PUT | `/api/v1/auth/me/avatar` | 已登录，上传 / 替换头像（`avatar` 为 data URL：PNG / JPEG / WebP，解码后 ≤200 KB，校验失败 422）；审计 `profile_updated` 只记 `avatar_chars`（CR-356） |
| DELETE | `/api/v1/auth/me/avatar` | 已登录，移除头像（`avatar=""`）；审计 `profile_updated`（`avatar_cleared`）（CR-356） |
| GET | `/api/v1/auth/me/quota` | 已登录，账号当日额度：`{optimize_daily_quota, optimize_used_today, optimize_remaining}`（剩余 -1 表示不限额；默认每日 50 次）（CR-356） |
| GET | `/api/v1/auth/me/preferences` | 已登录，读取自己的助手偏好 `{persona_prompt, personality, behavior_style}`（未设置返回空串）；只按登录用户本人定位（CR-352） |
| PUT | `/api/v1/auth/me/preferences` | 已登录，保存自己的助手偏好（人设 ≤500 / 个性 ≤200 / 行为风格 ≤200，超限 422，strip 后入库、空串清空）；审计 `assistant_prefs.update` 只记字数（CR-352） |
| GET | `/api/v1/users` | `admin:user`，租户内用户分页 `{items,total,limit,offset}`（`keyword` 匹配邮箱/显示名，`limit` 1–100、`offset` ≥0）；每项含角色码/角色名、`is_active`、`is_locked`、创建时间（CR-331） |
| GET | `/api/v1/users/roles` | `admin:user`，内置角色选项 `[{code,name}]`（CR-331） |
| POST | `/api/v1/users` | `admin:user`，新建用户：邮箱唯一 + 格式校验、密码 ≥8 位、至少一个角色；审计 `user_created`（CR-331） |
| PATCH | `/api/v1/users/{id}` | `admin:user`，修改显示名/角色/启停；不能停用自己或改自己的角色；跨租户 404；审计 `user_updated`（CR-331） |
| POST | `/api/v1/users/{id}/reset-password` | `admin:user`，重置密码（≥8 位）并清除登录失败计数与锁定；审计 `user_password_reset`（CR-331） |
| POST | `/api/v1/documents` | `document:write`，表单 `file` + 可选 `scope`（auto/full/fragment） |
| GET | `/api/v1/documents` | `document:read` |
| GET | `/api/v1/documents/{id}` | `document:read` |
| GET | `/api/v1/documents/{id}/segments` | `document:read` |
| POST | `/api/v1/reviews` | `review:write`，只落库入队并返回 `running`，结论由 worker 产出 |
| POST | `/api/v1/reviews/batch` | `review:write`，`document_ids` 1–50 个去重入队，单条失败进 `skipped` |
| GET | `/api/v1/reviews` | `review:read`，分页 `{items,total,limit,offset}`，不含 findings，含 `gap_count`、`error`、`job` |
| GET | `/api/v1/reviews/stats` | `review:read`，租户内审查总数/进行中/排队中/已完成/失败/文档数 + 平均等待、近 1 小时完成数、队首等待秒数、近 24 小时导出次数与模板分布 + 近 7 天导出趋势（`report_exports_trend`）与导出量告警（`report_export_alert`） |
| GET | `/api/v1/reviews/archive-deliveries` | `review:read`，归档投递记录分页 `{items,total,limit,offset}`，按时间倒序，`status=success|failed` 可筛；每条含文件、目标 URL、后端（http/s3）、尝试次数、字节数与错误 |
| GET | `/api/v1/reviews/{id}` | `review:read`，含 `gap_count`、`error`、`job`，每条 finding 带 `is_gap`；`status` 为 `running/completed/failed` |
| POST | `/api/v1/reviews/{id}/retry` | `review:write`，仅 `failed` 可重试；清空错误、任务重新入队 |
| GET | `/api/v1/reviews/{id}/findings` | `review:read` |
| GET | `/api/v1/reviews/{id}/decisions` | `review:read`，复核历史分页 `{items,total,limit,offset}`，时间倒序；可选 `decision`（accepted/rejected，非法值 422，CR-243）、`actor`（精确邮箱，≤255）与 `since`/`until`（ISO 闭区间，倒置 422，CR-255）；每条含规则快照、结论、意见、操作者、时间与 `restored_from` |
| POST | `/api/v1/reviews/{id}/decisions/{decision_id}/restore` | `review:decide`，按历史结论重写风险项并追加恢复记录（`restored_from` 指向原历史行），返回刷新后的审查详情；重跑重建风险项后历史已按 `rule_id` 重映射到新行（CR-281），只有该规则重跑后不再命中时才 400；写审计 `finding_decision_restored` |
| POST | `/api/v1/reviews/{id}/decisions/restore-batch` | `review:decide`，批量恢复 `{decision_ids}`（1–100，服务端去重）：整批校验（未知/跨审查 404、任一目标风险项重跑后不再命中 400 且不落任何更改），通过后逐条重写并各追加恢复记录，返回刷新后的审查详情；重跑后的历史同样按 `rule_id` 重映射（CR-281）；写审计 `finding_decisions_restored_batch`（review_id、count）（CR-218） |
| GET | `/api/v1/product-reviews` | `review:read`，租户内产品审查分页（`limit` / `offset`，时间倒序）；可选 `status`（`pending|running|completed|failed` 正则、非法 422）、`keyword`（标题 ilike、≤100 字符）、`verdict`（`high_risk|attention|no_issue|pending`，`pending` 等价 `verdict=""`，CR-258）、`fetch_status`（`ok|failed|skipped`，CR-258）与 `reviewer_status`（`none|ok|failed`，CR-263），计数与查询同条件；摘要含状态、结论三档与地址/取证摘要（CR-219 筛选） |
| POST | `/api/v1/product-reviews/{id}/reviewer-notes/ignore-batch` | `review:write`，批量标记复核意见为「忽略」：`note_ids` 1–100、可选 `reason`（≤200 字，随标记保存并进审计/报告，CR-322）、服务端去重、整批校验（未知/跨产品 404）、已忽略幂等（不覆盖原原因）；返回更新后的意见列表，写审计 `product_reviewer_notes_ignored`（CR-291/322） |
| POST | `/api/v1/product-reviews/{id}/reviewer-notes/unignore-batch` | `review:write`，撤销复核意见「忽略」：`note_ids` 1–100、整批校验（未知/跨产品 404）、未忽略幂等（只清 `ignored_at`/`ignored_by`/`ignored_reason`，不清已处理标记）；返回更新后的意见列表，写审计 `product_reviewer_notes_unignored`（product_review_id、note_ids、run_ids、count）（CR-313/322） |
| POST | `/api/v1/product-reviews/{id}/reviewer-notes/unacknowledge-batch` | `review:write`，撤销复核意见「已处理」：`note_ids` 1–100、整批校验（未知/跨产品 404）、未处理幂等（只清 `acknowledged_at`/`acknowledged_by`/`acknowledged_reason`，不清忽略标记）；返回更新后的意见列表，写审计 `product_reviewer_notes_unacknowledged`（product_review_id、note_ids、run_ids、count）（CR-315/322） |
| GET | `/api/v1/reviews/{id}/report` | `review:read`，`format=md|docx|pdf`，`template` 缺省时取租户默认（standard/executive/audit）；抬头与保密声明按租户及模板配置，导出写审计 `report_exported`；PDF 缺中文字体时 503（`code=1009`） |
| GET | `/api/v1/settings/report` | `settings:read`，返回报告配置生效值与分模板覆盖原始值（空值回落全局） |
| PUT | `/api/v1/settings/report` | `settings:write`，保存抬头/标题/保密声明/默认模板/分模板覆盖，写审计 `settings_updated` |
| GET | `/api/v1/settings/incident-email-template` | `settings:read`，安全事件通知邮件模板：覆盖原始值（null = 未覆盖）、生效模板、内置默认、占位符与长度上限（CR-299） |
| PUT | `/api/v1/settings/incident-email-template` | `settings:write`，保存事件通知邮件模板 `{template: {subject, body}\|null}`（null = 清除覆盖；未知占位符或格式错误 422），写审计 `settings_updated`（`section=incident_email_template`，CR-299） |
| POST | `/api/v1/settings/incident-email-template/test` | `settings:write`，用当前生效模板渲染固定样例事件并向 `to` 发送测试邮件（非法邮箱 422，SMTP 失败返回 `delivered=false` 与原因），写审计 `incident_template_test_sent`（CR-301） |
| GET | `/api/v1/settings/classification` | `settings:read`，当前租户分级矩阵、三套内置模板元数据与自定义规则 |
| PUT | `/api/v1/settings/classification` | `settings:write`，切换矩阵并保存自定义规则（不传 `custom_rules` 保留原值），非法模板 400、非法规则 422，写审计 `classification_matrix_updated` |
| GET | `/api/v1/settings/classification/history` | `settings:read`，自定义规则变更历史分页 `{items,total,limit,offset}`，时间倒序；每版含版本号、规则条数、added/changed/removed 摘要、矩阵、操作者与时间 |
| GET | `/api/v1/settings/classification/history/{version}/preview` | `settings:write`，恢复预览：当前自定义规则 → 目标快照的 added/changed/removed 差异、两侧规则数、矩阵是否变化；只读不写，版本不存在 404（CR-284） |
| POST | `/api/v1/settings/classification/history/{version}/restore` | `settings:write`，恢复某一版规则快照（不改矩阵），恢复动作追加新版本并写审计 `classification_rules_restored`；版本不存在 404 |
| POST | `/api/v1/settings/classification/test` | `settings:read`，按已保存规则试跑一次识别，返回来源（custom/builtin/default）、级别、类别、规则与置信度；只读不写库 |
| GET | `/api/v1/settings/attachments` | `settings:read`，整改附件上限：覆盖原始值（null = 未覆盖）、生效值、全局默认与最近操作人 |
| PUT | `/api/v1/settings/attachments` | `settings:write`，整表替换两项上限（null = 清除覆盖回落全局，0 = 不限制；配额 ≤ 102400 MB、数量 ≤ 1000，越界 422），写审计 `settings_updated`（`section=attachments`） |
| GET | `/api/v1/settings/remediation-approvers` | `settings:read`，自动会签人：覆盖原始值（null = 未覆盖）、按 high/medium/low 的生效值与全局映射、单档上限与最近操作人 |
| PUT | `/api/v1/settings/remediation-approvers` | `settings:write`，整表替换三档会签人（null = 清除覆盖回落全局；空对象 = 显式关闭；未知档位或单档 > 10 位 422），写审计 `settings_updated`（`section=remediation_approvers`） |
| GET | `/api/v1/settings/remediation-alert-recipients` | `settings:read`，整改告警接收人：覆盖原始值（null = 未覆盖）、按 high/medium/low 的生效值与全局映射、单档上限与最近操作人 |
| PUT | `/api/v1/settings/remediation-alert-recipients` | `settings:write`，整表替换三档接收人（null = 清除覆盖回落全局；空对象 = 显式关闭；未知档位或单档 > 10 位 422），写审计 `settings_updated`（`section=remediation_alert_recipients`） |
| GET | `/api/v1/settings/remediation-reopen` | `settings:read`，整改重开次数上限：覆盖原始值（null = 未覆盖）、生效值与全局值、最近操作人 |
| PUT | `/api/v1/settings/remediation-reopen` | `settings:write`，保存重开次数上限（0~100，null = 清除覆盖回落全局；0 = 不限制），写审计 `settings_updated`（`section=remediation_reopen`） |
| GET | `/api/v1/settings/remediation-reopen-approval` | `settings:read`，重开审批开关：覆盖原始值（null = 未覆盖）、生效值与全局值、最近操作人 |
| PUT | `/api/v1/settings/remediation-reopen-approval` | `settings:write`，保存重开审批开关 `{required: bool\|null}`（null = 清除覆盖回落全局），写审计 `settings_updated`（`section=remediation_reopen_approval`） |
| GET | `/api/v1/settings/remediation-email-templates` | `settings:read`，整改通知邮件模板：租户覆盖原始值（null = 未覆盖）、按事件合并后的生效模板、内置默认模板、可模板化事件与各事件占位符、主题/正文长度上限与最近操作人 |
| PUT | `/api/v1/settings/remediation-email-templates` | `settings:write`，按事件保存模板 `{templates: {event: {subject, body}}\|null}`（null = 清除覆盖回落默认；未列出事件沿用默认；未知事件或占位符、空白、主题 > 200 或正文 > 4000 字 422），写审计 `settings_updated`（`section=remediation_email_templates`） |
| POST | `/api/v1/settings/remediation-email-templates/preview` | `settings:write`，按事件渲染模板草稿 + 固定样例任务，返回 `{subject, body}`；未知事件/占位符或空白 422，不保存不发送（CR-307） |
| POST | `/api/v1/settings/remediation-email-templates/test` | `settings:write`，用当前生效模板渲染样例任务并向 `to` 发送测试邮件（非法邮箱/事件 422，SMTP 失败返回 `delivered=false` 与原因），写审计 `remediation_template_test_sent`（CR-307） |
| GET | `/api/v1/settings/law-approvers` | `settings:read`，法规更新会签人：覆盖原始值（null = 未配置）、按法规代码的生效映射（含 `*` 默认组）、单法规人数上限 10 与法规数上限 20、最近操作人 |
| PUT | `/api/v1/settings/law-approvers` | `settings:write`，整表替换法规 → 会签人映射（null = 清除覆盖；空对象 = 显式关闭；非法法规代码、单法规 > 10 位或 > 20 个法规 422），写审计 `settings_updated`（`section=law_approvers`） |
| GET | `/api/v1/settings/approval-groups` | `settings:read`，审批组：覆盖原始值（`groups`，null = 未配置）、生效组列表（脏数据逐组跳过）、组数上限 20 与每组人数上限 10、最近操作人 |
| PUT | `/api/v1/settings/approval-groups` | `settings:write`，整表替换审批组 `{groups: [{name, members}]\|null}`（null = 清空；组名 1~60 字符且忽略大小写唯一、每组 1~10 位成员、最多 20 组，超限或非法 422），写审计 `settings_updated`（`section=approval_groups`） |
| GET | `/api/v1/assets/stats` | `asset:read`，数据源/资产/字段数量、各级别分布与矩阵版本 |
| GET | `/api/v1/assets/sources` | `asset:read`，数据源列表（含资产/字段计数） |
| POST | `/api/v1/assets/sources` | `asset:write`，新建数据源（csv/manual），写审计 `data_source_created` |
| GET | `/api/v1/assets/sources/{id}` | `asset:read`，数据源详情（资产 → 字段 → 分级） |
| POST | `/api/v1/assets/sources/{id}/import` | `asset:write`，导入字段元数据 CSV（asset/field 必填），写审计 `data_fields_imported` |
| GET | `/api/v1/assets/fields` | `asset:read`，字段台账分页，支持级别/状态/数据源/资产过滤 |
| GET | `/api/v1/assets/fields/export` | `asset:read`，分级台账 CSV / Excel（BOM、上限 1 万条），按级别/状态/数据源/资产筛选，写审计 `data_fields_exported` |
| POST | `/api/v1/assets/fields/decisions` | `asset:write`，批量确认 1–100 个字段（整批事务），写审计 `data_fields_reclassified_batch` |
| PATCH | `/api/v1/assets/fields/{id}` | `asset:write`，人工确认分级，写审计 `data_field_reclassified` |
| GET | `/api/v1/assets/sources/{id}/syncs` | `asset:read`，同步历史分页（触发方式、成败、耗时、错误、计数快照） |
| GET | `/api/v1/assets/sync-alerts` | `asset:read`，连续失败达到阈值的数据源清单（次数、最近错误与时间、下次重试、确认与静默状态），`min_failures` 可覆盖默认阈值，`include_silenced` 一并返回静默条目 |
| POST | `/api/v1/assets/sources/{id}/alert/ack` | `asset:write`，确认告警并记录操作者，写审计 `data_source_alert_acked` |
| POST | `/api/v1/assets/sources/{id}/alert/silence` | `asset:write`，静默 `{hours: 0..720}`（0 解除），写审计 `data_source_alert_silenced` |
| POST | `/api/v1/assets/sources/{id}/test` | `asset:write`，测试数据库连接 |
| POST | `/api/v1/assets/sources/{id}/sync` | `asset:write`，按表结构指纹增量内省并同步分级（返回跳过表数、清理资产/字段数），`full=true` 忽略指纹重新采样；写审计 `data_source_synced`（`trigger=manual`） |
| GET | `/api/v1/assets/map` | `asset:read`，数据地图（数据源 → 资产，级别计数与敏感占比） |
| GET | `/api/v1/assets/map/export` | `asset:read`，导出数据地图 CSV / Excel：`granularity=asset`（默认，按资产一行：字段数、各级别计数、敏感占比三位小数）或 `field`（按字段一行，复用台账字段列，支持 `keyword` 按字段名不区分大小写筛选，上限 1 万条）；Excel 冻结表头，写审计 `data_map_exported`（含 `granularity`、`assets`/`fields` 与 `keyword`） |
| POST | `/api/v1/findings/{id}/decisions` | `review:decide` |
| POST | `/api/v1/reviews/{id}/decisions` | `review:decide`，批量复核 `{finding_ids(1..100),decision,note}`，返回刷新后的审查详情；任一条不属于该审查即 404 |
| GET | `/api/v1/rules` | `rules:read` |
| GET | `/api/v1/law/articles` | `law:read`，法规条文检索，参数 `q`（关键词，空格/顿号分隔）/ `law`（法规代码）/ `article`（条文号）/ `limit` / `offset`，按相关度排序 |
| GET | `/api/v1/law/articles/{id}` | `law:read`，条文详情（原文、要点、施行日期、官方链接、语料版本），不存在 404 |
| GET | `/api/v1/law/laws` | `law:read`，已入库法规清单、条数、语料版本与官方链接 |
| POST | `/api/v1/law/ask` | `law:read`，问答 `{question(2..500), law, top_k(1..8), session_id?(≤36)}`；留空生成会话，同会话带入最近 4 轮；返回 `status=answered|refused`、五段式答案、已校验引用 `basis[]`、`confidence`、`prompt_version`、召回条文 `retrieved[]`、`record_id` 与 `session_id`；作答/拒答均落问答记录，未配置模型 503 |
| GET | `/api/v1/law/qa-sessions` | `law:read`，多轮会话列表：只统计 `session_id` 非空记录，按最近更新倒序，返回首问标题、法规、轮次、最后状态与时间；`limit` 1–50 默认 10、`offset` ≥0（CR-310） |
| GET | `/api/v1/law/qa-sessions/{session_id}` | `law:read`，按会话读取问答记录（时间升序、≤50 条、含每轮 `result` 快照）；不存在或跨租户 404 |
| GET | `/api/v1/law/qa-sessions/{session_id}/report` | `law:read`，导出整段会话 Markdown（会话信息 + 逐轮问答，≤50 轮）；空会话/跨租户 404；审计 `law_qa_session_exported`（session_id、records）（CR-311） |
| DELETE | `/api/v1/law/qa-sessions/{session_id}` | `law:write`，删除整段会话的全部问答记录（租户内硬删除、不可恢复、不入归档）；0 条即 404；连带删除标题覆盖；审计 `law_qa_session_deleted`（session_id、records）；返回 `{deleted, session_id, records}`（CR-312） |
| PUT | `/api/v1/law/qa-sessions/{session_id}/title` | `law:write`，重命名会话（去空格后 1–60 字、空白 422、会话不存在 404）；写审计 `law_qa_session_renamed`（session_id、title_chars，不记原文）；返回 `{session_id, title}`（CR-317） |
| DELETE | `/api/v1/law/qa-sessions/{session_id}/title` | `law:write`，清除会话标题覆盖（幂等，无覆盖返回 `cleared:false`）；写审计 `law_qa_session_title_cleared`；返回 `{session_id, cleared}`（CR-317） |
| GET | `/api/v1/law/qa-records` | `law:read`，租户内问答记录分页（`limit` / `offset`），时间倒序；可按 `status`（`answered` / `refused`，其它值 422）/ `law_code`（去空格转大写精确匹配）/ `keyword`（问题原文包含匹配）/ `since` / `until`（按提问时间闭区间，ISO 转 UTC，倒置 422）过滤，计数与查询同条件；摘要不含完整快照（CR-227） |
| GET | `/api/v1/law/qa-records/{id}` | `law:read`，问答详情（含 `result` 快照），跨租户 404 |
| GET | `/api/v1/law/qa-records/feedback-stats` | `law:read`，问答反馈汇总：`total` / `helpful` / `unhelpful` / `unrated` / `helpful_ratio`（3 位小数，只算有反馈记录）与 `by_law[]`（法规代号、总数、好评、差评、好评率，总数降序）；可选 `since` / `until`（按提问时间闭区间，倒置 422）与 `by_prompt[]`（Prompt 版本同口径分组）与 `by_reason[]`（差评原因代码、中文标签与计数，只统计差评，空代码为「未注明原因」，计数降序）；租户内聚合，不含原文 |
| POST | `/api/v1/law/qa-records/{id}/feedback` | `law:read`，提交有用 / 没用评价 `{useful, note(≤500), reason(≤32，可选)}`，`reason` 只接受 `qa_history.FEEDBACK_REASONS` 代码、未知 422，好评清空原因；同一记录以最后一次为准，返回记录详情；跨租户 404；审计 `law_qa_feedback_recorded`（记 `feedback` / `reason` / `note_chars`，不记原因原文） |
| GET | `/api/v1/law/qa-records/{id}/report` | `law:read`，导出 Markdown（提问、结论、依据、条件/例外/建议与元信息）；审计 `law_qa_report_exported` |
| DELETE | `/api/v1/law/qa-records/{id}` | `law:write`，删除单条问答记录（租户内硬删除，跨租户/不存在 404）；审计 `law_qa_record_deleted`（record_id / law_code / status / had_feedback，不记原文）；返回 `{deleted, record_id}`（CR-213） |
| POST | `/api/v1/law/updates` | `law:write`，提交新语料（`payload` 对象或整份 `yaml` 二选一，另可带 `note` 与可选 `approvers`/`approval_threshold`），返回待审更新单（差异三态、字段新旧值、正文 diff、影响规则、删除条文仍被规则引用的 `removed_references`、本租户问答引用 `qa_references`、版本对比）；省略 `approvers` 时按租户「法规更新会签人」配置自动带出（精确法规代码 → `*` 默认组，未配置则无会签）、显式 `[]` 表示本次不会签、手填列表优先，审计 detail 带 `approvers_source`（tenant_config / none / manual / explicit_none）；无差异或缺 `corpus_version` 422 |
| GET | `/api/v1/law/updates` | `law:read`，更新单分页 `{items,total,limit,offset}`，时间倒序，可按 `status` / `law` 过滤，含会签人、逐人结论与回滚会签行 `rollback_approvals`（配置会签人的更新单） |
| GET | `/api/v1/law/updates/{id}` | `law:read`，更新单详情（差异、影响规则、删除条文规则引用 `removed_references`、本租户问答引用 `qa_references`、备注、会签、回滚申请（`rollback_requested_by/at`）与回滚会签行、应用/回滚人时间），不存在 404 |
| POST | `/api/v1/law/updates/{id}/approve` | `law:write` + 会签人，通过或驳回更新单；非会签人 403、重复通过 422；驳回置 `discarded` 并追加理由；审计 `law_corpus_update_approved/rejected` |
| POST | `/api/v1/law/updates/{id}/apply` | `law:write`，应用更新单：校验会签阈值、写入旧条文快照、按当前库重算差异、增改删条文并重建检索索引；仅 pending 可应用，否则 422；审计 `law_corpus_update_applied` |
| POST | `/api/v1/law/updates/{id}/rollback` | `law:write`，请求回滚：未配置会签人的更新单立即执行（恢复快照、删除本次新增条文；审计 `law_corpus_update_rolled_back`，`via=direct`）；配置了会签人的登记为回滚申请（`pending=true`、result 为空，由同一批会签人按同一阈值会签；审计 `law_corpus_update_rollback_requested`）；仅 applied、无更晚应用且无待会签申请时受理，否则 422 |
| POST | `/api/v1/law/updates/{id}/rollback/approve` | `law:write` + 回滚会签人，通过或驳回回滚申请：非会签人 403、重复通过 422、无待会签申请 422；通过累计达阈值时先重新校验前置条件（状态、更晚应用、快照），通过则自动执行回滚（status→rolled_back，审计另写 `law_corpus_update_rolled_back`，`via=countersign`），校验失败 422 且本次通过不落库、申请保持待定；驳回即取消本次申请并把理由追加到备注；审计 `law_corpus_update_rollback_approved/rejected` |
| POST | `/api/v1/law/updates/{id}/rollback/cancel` | `law:write`，撤回待会签的回滚申请（无申请 422），更新单保持 applied；审计 `law_corpus_update_rollback_cancelled` |
| POST | `/api/v1/law/updates/{id}/discard` | `law:write`，弃用待审更新单（可带原因），条文表不动；仅 pending 可弃用；审计 `law_corpus_update_discarded` |
| GET | `/api/v1/law/sources` | `law:read`，法规来源监听清单分页，可按 `status` / `law` 过滤，时间正序；含 `next_attempt_at`（失败退避并按来源确定性抖动后的下次检查时间）、`segment_count`、`changed_sections`（最近变化的条号）与 `draft_update_id`（自动生成的待审更新单） |
| GET | `/api/v1/law/sources/{id}` | `law:read`，来源详情（状态、指纹时间、连续失败与错误、逐段条数与受影响条号），不存在 404 |
| POST | `/api/v1/law/sources` | `law:write`，登记来源 `{law_code, law_name, url, check_interval_minutes(15..10080)}`，只建配置不抓取；重复地址/非法地址 422；审计 `law_source_created` |
| PATCH | `/api/v1/law/sources/{id}` | `law:write`，改名称/地址/间隔或停用；改地址清空指纹并重置状态；审计 `law_source_updated` |
| POST | `/api/v1/law/sources/{id}/check` | `law:write`，立即抓取一次，返回是否首次建基线/是否变化/上次状态；变化写 `law_source_changed`、首次失败写 `law_source_check_failed` |
| POST | `/api/v1/law/sources/{id}/ack` | `law:write`，确认来源变化，状态回到 ok 并把该来源未确认的变化历史逐条置确认时间与确认人；无待确认变化 422；审计 `law_source_acknowledged` |
| GET | `/api/v1/law/sources/{id}/changes` | `law:read`，来源变化历史分页（`limit`/`offset`），按发现时间倒序；可按 `acknowledged`（true 已确认 / false 待确认）与 `since` / `until`（发现时间闭区间）筛选；`pending_total` 恒为该来源待确认数、不随筛选变化；只含受影响条号、逐字差异 `diff`（条号级字符级差异，超限置 `truncated`，无快照时为空；修订条号另带可选 `structured` 款/项对齐，顶层可选 `structured_truncated`，CR-178）、触发方式（manual/auto）、发现与确认时间、确认人；不存在 404 |
| POST | `/api/v1/law/sources/{id}/changes/ack` | `law:write`，批量确认所选变化 `{ids(1..100)}`：只置确认时间与确认人，已确认按幂等处理；含未知或跨来源 ID 整批 422；全部待确认清空时来源回到 `ok`，否则保持 `changed`；写审计 `law_source_changes_acknowledged` |
| POST | `/api/v1/law/sources/{id}/changes/ack-all` | `law:write`，确认该来源全部待确认变化（跨页、单条 UPDATE、幂等返回 0、首次确认人不被覆盖）；来源不存在 404；返回 `{acknowledged, pending_total, source}`；审计 `law_source_changes_acknowledged`（`mode=all`）（CR-318） |
| GET | `/api/v1/dpia/template` | `workflow:read`，DPIA 问卷：场景、题目、选项分值与建议话术 |
| POST | `/api/v1/dpia` | `workflow:write`，创建评估 `{title, scenario, answers, previous_id?}`：带 `previous_id` 为再评估（同租户、场景须一致、原评估已有后继 422，版本号 = 上一版本 + 1）；非法场景/选项 422（`code=1008`），上一评估不存在/跨租户 404；写审计 `dpia_created`（含 `version`、`previous_id`） |
| GET | `/api/v1/dpia` | `workflow:read`，租户内分页，时间倒序 |
| GET | `/api/v1/dpia/{id}` | `workflow:read`，评估详情（答案、得分、风险、缺口、结论、`version`、`previous_id`），跨租户 404 |
| GET | `/api/v1/dpia/{id}/compare` | `workflow:read`，版本对比：路径评估为基准、`with` 为对比对象（必填、≤36 字符），返回两侧摘要、`score_delta`、`risk_changed`/`risk_direction` 与逐题新旧选项（只列不同项，`unchanged` 为相同项数）；自身对比 422，任一不存在/跨租户 404 |
| GET | `/api/v1/dpia/{id}/report` | `workflow:read`，导出评估报告；`format=md`（默认）、`docx` 或 `pdf`，其他值 422；PDF 缺中文字体时 503（`code=1009`）；写审计 `dpia_report_exported`（含格式） |
| POST | `/api/v1/incidents` | `workflow:write`，登记安全事件并判定通知义务，201；写审计 `incident_created` |
| GET | `/api/v1/incidents` | `workflow:read`，分页（可按 `status` 与 `category` 过滤），按发现时间倒序；类别为读时过滤 JSON 列，空串不过滤（CR-230） |
| GET | `/api/v1/incidents/stats` | `workflow:read`，租户事件看板：总数、`by_status` / `by_severity` 固定键计数、`by_category`（按事件所含类别计次、空类别忽略、次数降序）、`notify_required`、`notified_regulator`、`overdue_regulator`（应通知监管未上报且过 72h）、`remediation_tasks` / `incidents_with_remediation`（来源为事件的整改任务数与覆盖事件数，CR-302）、`trend`（近 `days` 个 UTC 自然日缺日补 0、升序；`days` 可选 1~90 默认 7，越界 422）（CR-220 / CR-223 / CR-225） |
| GET | `/api/v1/incidents/{id}` | `workflow:read`，详情含 `sla`（截止时间、剩余小时、是否逾期） |
| PATCH | `/api/v1/incidents/{id}` | `workflow:write`，更新状态/措施或标记已通知（记录首次时间）；写审计 `incident_updated` |
| GET | `/api/v1/incidents/{id}/report` | `workflow:read`，导出监管报送材料草稿（Markdown）；写审计 `incident_report_exported` |
| POST | `/api/v1/incidents/{id}/notify` | `workflow:write`，按配置向 Webhook / 邮件发送事件通知，逐通道返回是否送达与错误摘要；未配置任何通道 422；写审计 `incident_notified`（CR-289） |
| POST | `/api/v1/remediation/tasks` | `workflow:write`，创建整改任务（初始 open），可选 `approvers`（≤10）与 `approval_threshold`；未填会签人时按严重程度自动带出（配置缺失则单人复验）；审计 `remediation_task_created` |
| GET | `/api/v1/remediation/tasks` | `workflow:read`，分页，支持 `status` / `owner_email` / `source`（manual/review/dpia/incident，非法 422）/ `source_id`（≤36）/ `overdue` / `reopen_pending`（仅看待审重开），每行带 `pending_reopen` 标记（来源筛选见 CR-295） |
| GET | `/api/v1/remediation/tasks/export` | `workflow:read`，按列表同款筛选（含 `source` / `source_id`）与排序导出（上限 5000、同列表字段），`format=csv|xlsx`（默认 CSV、UTF-8 BOM；Excel 同列同序、首行加粗冻结，其它值 422），写审计 `remediation_tasks_exported`（含 `format` 与来源筛选，CR-231 / CR-236 / CR-295） |
| GET | `/api/v1/remediation/tasks/stats` | `workflow:read`，各状态数量、逾期数、24 小时内到期数（`due_soon`）、已升级数（`escalated`）、发生过重开的任务数（`reopened`）、累计重开次数（`reopen_total`）、待审批重开申请数（`reopen_pending`）与按来源计数 `by_source`（manual/review/dpia/incident，CR-298） |
| GET | `/api/v1/remediation/attachments/usage` | `workflow:read`，租户附件用量与生效上限：`attachment_count` / `used_bytes` / `quota_mb` / `quota_bytes`（不限制为 null）/ `limit` / `usage_ratio`（不限制为 null，4 位小数）（CR-214） |
| GET | `/api/v1/remediation/tasks/{id}/attachments/{attachment_id}?inline=1` | `workflow:read`，附件内联预览：按扩展名白名单（PDF/图片/txt/md）由服务端定媒体类型返回、nosniff、PDF CSP sandbox；白名单外 422；不带 `inline` 仍为下载（CR-321） |
| GET | `/api/v1/remediation/tasks/{id}` | `workflow:read`，详情（含 `reopen_count` 累计重开次数、`pending_reopen` 标记与 `pending_reopen_request` 待审批申请：申请人/理由/状态/决策）+ 流转记录 + 会签行（`approvals`）与提醒/升级时间，跨租户 404 |
| POST | `/api/v1/remediation/tasks/{id}/transition` | `workflow:write`，按状态机流转（start/submit/approve/reject/close/reopen）；有会签人时通过/驳回仅限名单内用户（否则 403），未达阈值写 `countersign`；驳回与重开必须填写理由；重开超过生效上限（租户覆盖优先、全局默认 0 不限制）返回 422「重开次数已达上限 N 次」；开启重开审批时 reopen 只登记待审批申请（任务保持 closed、不计数、事件 `reopen_request`），已有待审申请再申请 422；非法流转 422；审计 `remediation_task_transitioned` |
| PATCH | `/api/v1/remediation/tasks/{id}` | `workflow:write`，转派责任人或调整期限（`due_at=null` 移除）；`verified`/`closed` 或空更新 422；追加 `update` 事件；审计 `remediation_task_updated`；责任人实际变化时通知新责任人（Webhook/邮件，按通道落投递记录与 `remediation_task_notified` 审计，失败不影响转派） |
| POST | `/api/v1/remediation/tasks/batch-transfer` | `workflow:write`，批量转派 `{task_ids(1..50，去重), owner_email, note}`：逐项部分成功，返回 requested/updated/skipped 与逐项结果（跳过原因：任务不存在含跨租户 / 已完成或已关闭 / 责任人未变化）；成功项写 `update` 事件并通知新责任人；审计 `remediation_task_batch_transferred` |
| POST | `/api/v1/remediation/reopen-requests/{id}/approve` | `workflow:write`，通过重开申请：仅 pending 可处理（已处理 422），申请人不能审批自己的申请（403），任务须仍为 closed 且未超重开上限（通过前重新校验，超限 422 申请保持待审）；通过后任务置 open、`reopen_count + 1`、清提醒/升级、事件 `reopen`（note 合并申请理由与审批意见）；审计 `remediation_reopen_request_approved` |
| POST | `/api/v1/remediation/reopen-requests/{id}/reject` | `workflow:write`，驳回重开申请：理由必填（空白 422「驳回重开申请必须填写理由」），任务保持 closed、事件 `reopen_rejected`、申请置 rejected，可再次申请；审计 `remediation_reopen_request_rejected` |
| GET | `/api/v1/alert-deliveries` | `workflow:read`，租户内投递记录分页，按 `status` / `event` / `reason`（固定 8 桶，未知 422，只筛失败记录）/ `channel`（webhook/email，未知 422，CR-286）/ `related_id`（≤64，精确匹配，CR-292）/ `since` / `until` 过滤，时间倒序；不含原始载荷（CR-233） |
| POST | `/api/v1/alert-deliveries/{id}/retry` | `workflow:write`，仅失败记录可手动重投，按 `channel` 选择 Webhook 或 SMTP；结果写回记录；审计 `alert_delivery_retried` |
| GET | `/api/v1/alert-deliveries/{id}` | `workflow:read`，投递详情：附带解析后的原始载荷 `payload` 与 `payload_digest`（坏 JSON 回空对象），跨租户 404 |
| POST | `/api/v1/alert-deliveries/retry-batch` | `workflow:write`，批量重投失败记录 `{ids(1..20)}`：ID 去重后先整批校验（不存在或跨租户 404、非 failed 422），任一条不合规则整批不发；审计 `alert_deliveries_retried`（请求、成功、失败、尝试数） |
| POST | `/api/v1/remediation/tasks/{id}/attachments` | `workflow:write`，上传整改留证材料（表单 `file`），201；扩展名不在白名单 422，超 `IDCA_MAX_UPLOAD_MB` 413；审计 `remediation_attachment_uploaded` |
| GET | `/api/v1/remediation/tasks/{id}/attachments` | `workflow:read`，附件列表（按上传时间正序） |
| GET | `/api/v1/remediation/tasks/{id}/attachments/{attachment_id}` | `workflow:read`，下载附件（保留原文件名），跨租户或文件缺失 404 |
| DELETE | `/api/v1/remediation/tasks/{id}/attachments/{attachment_id}` | `workflow:write`，删除附件记录与磁盘文件；审计 `remediation_attachment_deleted` |
| GET | `/api/v1/audit-logs/events` | `audit:read`，租户内出现过的审计事件与次数（按事件名升序）；只读元数据、不写读留痕；供页面筛选下拉（CR-320） |
| GET | `/api/v1/audit-logs` | `audit:read`，租户内分页 `{items,total,limit,offset}`，按 `created_at` 倒序，支持 `event` / `actor_email` / `ip` / `trace_id` / `since` / `until`（IP 与追踪 ID 精确匹配，CR-181） |
| GET | `/api/v1/audit-logs/export` | `audit:read`，按同一组筛选导出 CSV（上限 5000 条，带 BOM，含「追踪ID」列） |
| GET | `/api/v1/api-keys` | `apikey:manage`，本租户 Key 列表（仅前缀与元信息，不含明文与哈希），时间倒序；附带 `usage_today`（当日 UTC 已用次数）与 `daily_limit`（生效每日配额，0 = 不限，CR-184）；前端「开放接口」页消费（CR-183） |
| POST | `/api/v1/api-keys` | `apikey:manage`，签发 Key（明文 `key` 仅在创建响应出现一次；范围仅 `review:read` / `report:read`，越界 400；有效上限 20），写审计 `api_key_created` |
| POST | `/api/v1/api-keys/{id}/revoke` | `apikey:manage`，吊销 Key（幂等，保留记录），写审计 `api_key_revoked` |
| POST | `/api/v1/api-keys/{id}/limits` | `apikey:manage`，调整 Key 级限流覆盖（只改传入字段、显式 null 回落全局；空变更与已吊销 400），写审计 `api_key_limits_updated` |
| GET | `/api/v1/api-keys/{id}/usage-history` | `apikey:manage`，按日用量趋势：`days` 默认 30、1–90（越界 422），最近 N 天（含今日，UTC 日界）`[{day,count}]`，缺日补 0、日期升序；跨租户/不存在 404；读用量不写审计（CR-186）；前端「开放接口」页 Key 行内迷你柱状图消费 |
| GET | `/api/v1/open-api-request-logs` | `audit:read`，开放接口请求级审计流水：租户内分页 `{items,total,limit,offset}`，按 `created_at` 倒序，支持 `api_key_id` / `status_code` / `since` / `until`；查询行为写审计 `open_api_request_logs_read`（CR-180）；前端「开放接口」页按 Key/状态码/时间筛选展示（CR-183） |
| GET | `/api/v1/open-api-request-logs/export` | `audit:read`，按同一组筛选导出 CSV（沿用列表筛选与排序，上限 5000 条，带 BOM，中文文件名），导出写审计 `open_api_request_logs_exported`（CR-185） |
| GET | `/open/v1/reviews` | API Key（`review:read`），开放审查结果分页 `{items,total,limit,offset}`，租户取自 Key；鉴权通过后按 Key 限流，放行回写 `X-RateLimit-*` / `X-Quota-*`，超限 429 + `Retry-After`（CR-179） |
| GET | `/open/v1/reviews/{id}` | API Key（`review:read`），开放审查详情（含风险项），跨租户 404 |
| GET | `/open/v1/stats` | API Key（`review:read`），开放统计看板（状态汇总、队列与导出指标） |
| GET | `/open/v1/archive-deliveries` | API Key（`report:read`），归档投递状态分页，`status=success\|failed` 可筛 |
| GET | `/open/v1/meta` | 公开（无需 Key），版本元信息：`version` / `deprecated` / `sunset_at` / `sunset_header` / `app_version` / `docs`（CR-182） |
| GET | `/open/v1/openapi.json` | 公开（无需 Key，`include_in_schema=False`），面向集成方的 OpenAPI 子集：仅 `/open/v1` 路径 + `$ref` 闭包 schema + `ApiKeyAuth` 安全方案，`app.state` 缓存（CR-182） |
| POST | `/api/v1/prompts/optimize` | 已登录，优化输入框草稿：`content`（空 / 超 2000 字 422）+ 可选 `context`（`project` ≤100、`conversation` 仅 user/assistant，服务端按 6 条 / 2000 字截断）；LLM 元提示改写为主、未启用 / 失败降级模板 `template-v1`（200）；响应含 `engine/changes/questions/intent/model/prompt_version/duration_ms/degraded_reason/context_turns/context_chars/preferences_used`；每用户 10 次/分（429）；审计 `prompt.optimize` 只记元数据（CR-353） |
| GET | `/api/v1/assistant/options` | 已登录，服务端真实能力目录：权限四档（含 effect/allows_write 如实说明）、模型目录（auto/local/IDCA_LLM_*，不可用带 reason）、MCP 连接器（configured/available/read_only/reason）、features（hooks/subagents）（CR-369） |
| GET/PUT | `/api/v1/assistant/preferences` | 已登录，读写每用户服务端运行配置 `{permission_mode,model_id,mcp_connectors}`；PUT 校验枚举 / 可用模型 / 已配置 MCP，非法 422；写 `assistant_preferences_updated` 审计（CR-369） |
| GET | `/api/v1/assistant/sessions` | 已登录，当前用户的会话分页 `{items,total,limit,offset}`（含 message_count），按 updated_at 倒序（CR-369） |
| GET/DELETE | `/api/v1/assistant/sessions/{id}` | 已登录，按 tenant+user 归属读取详情（messages 含 reply/trace/error）/ 删除会话及 runs/events；跨用户 404；删除写 `assistant_session_deleted`（CR-369） |
| POST | `/api/v1/assistant/sessions/{id}/fork` | 已登录，复制会话历史（含 trace/reply，不含原始事件）为 `forked_from_id` 新会话；审计 `assistant_session_forked`（CR-369） |
| POST | `/api/v1/assistant/runs` | 已登录，SSE 流式运行：可只发 `text`（服务端持久化历史 + 新消息，最多 30 条 / 16000 字）或兼容 `messages`（两者互斥）；落 assistant_runs + assistant_run_events，init/result 带 permission_profile 与 mcp_servers（CR-369） |
| GET | `/api/v1/assistant/runs/{id}` 与 `/events` | 已登录，运行元数据（status/engine/model/permission_profile/trace/reply/usage）与逐条 SSE 事件回放；跨用户 404（CR-369） |
| POST | `/api/v1/assistant/runs/{id}/cancel` | 已登录，取消运行：同进程登记的运行发取消事件（SSE 收尾 cancelled）；孤立 running 行直接标 cancelled；审计 `assistant_run_cancelled`（CR-369） |

## 4. 未开始

- 按严重程度自动选会签人已支持（全局 JSON 配置 + 租户级覆盖）；整改通知邮件模板已支持（CR-171：内置中文默认 + 租户按事件覆盖）；短信通道仍未做（依赖外部服务商账号，外部阻塞）
- 法规更新会签人已支持按租户「法规代码 → 会签人」配置自动带出（CR-172）；回滚已支持走会签（CR-173：配置会签人的更新单回滚登记为申请、同一批会签人同一阈值、达阈值先复检再执行、驳回即取消、可撤回）；审批组已支持租户级「组名 + 成员」模板（CR-174：最多 20 组、创建更新单/整改任务时可按组整体带出会签人、与手填互斥）；结构化款/项 diff 与并排视图已支持（CR-175：按行拆款/项、同类配对、上限截断），未配置会签人的租户仍需手填

## 5. 阻塞项 / 待确认

| # | 事项 | 影响 | 状态 |
| --- | --- | --- | --- |
| B1 | 计划书 §17.4 决策点 D1~D7 | 知识库范围、模型档位、连接器范围、报告模板、开放 API、vLLM 交付、飞书接入 | 已拍板（2026-12-04，D1–D7 按推荐默认；回执见 [决策与外部阻塞推进](../决策与外部阻塞推进.md) §1.3） |
| B2 | 排期与范围未定 | 3 人 × 24 周等于 360 人日 WBS；实际为 1 人 + AI 执行，代码已超 M1 范围 | 待确认（剩余工作包估算与重排草案见推进文档 §2） |
| B3 | 合规顾问未到位 | 影响规则校审与金标集标注质量 | 未启动（入职材料包与三项交付已备，见推进文档 §3） |
| B5 | 仓库仅 `lo-pei` 单账号 | 严格档要求 1 人 approve，作者无法自审 | 待邀请协作者（步骤见推进文档 §4） |
| B6 | 分支保护受账号计划限制 | main 可被直推覆盖 | 待学生包 Pro（配置步骤与过渡缓解见推进文档 §5） |

## 6. 本地开发

```powershell
# 后端
uv sync
alembic upgrade head
uv run uvicorn idca.api.main:app --reload --port 8000

# 前端（另开终端）
cd apps/web
npm install
npm run dev
```

浏览器打开 `http://127.0.0.1:3000`，用 `IDCA_BOOTSTRAP_EMAIL/PASSWORD` 创建的账号登录。

```powershell
uv run pytest -q            # 839 passed + 6 skipped（RLS/PG/MySQL 用例需对应数据库；设 IDCA_TEST_POSTGRES_URL 后实测 470 passed + 1 skipped，本轮新表后未复跑）
uv run ruff check .         # 静态检查
alembic check               # 迁移漂移检查
uv run python scripts/full_sync_after_matrix.py --dry-run   # 切换矩阵后全量同步（预演）
uv run python scripts/purge_sync_history.py --dry-run       # 同步历史留存清理（预演）
uv run python scripts/remask_field_samples.py --dry-run     # 历史样例重掩码（预演）
uv run python scripts/diff_law_corpus.py --file <语料.yaml> # 法规语料差异预演（加 --submit 生成更新单）
uv run python scripts/check_law_sources.py --dry-run        # 法规来源监听：列出到期来源（去掉 --dry-run 实际抓取）
uv run python scripts/purge_law_source_changes.py --dry-run # 来源变化历史留存清理（只删已确认，预演）
uv run python scripts/purge_law_qa_records.py --dry-run     # 法规问答记录留存清理（默认先归档，预演）
uv run python scripts/purge_audit_logs.py --dry-run         # 审计留存清理（默认先归档，预演）
uv run python scripts/purge_law_corpus_updates.py --dry-run # 更新单留存清理（默认 0 关闭，需 --days 开启，预演）
uv run python scripts/purge_api_key_usage.py --dry-run      # API Key 每日用量留存清理（默认 90 天，预演）
node apps/web/scripts/shoot.mjs   # 多视口截图（需前后端已启动）
```

一键启动（需 Docker）：

```powershell
cd deploy/compose
Copy-Item .env.example .env      # 修改 IDCA_JWT_SECRET 与初始化管理员密码
docker compose up -d --build
```

## 7. 已知限制

- 刷新令牌已可服务端吊销（jti 名单 + 每次刷新轮换），但无 token family：旧 refresh 被重放只拒绝单次，不会吊销该用户整条令牌链；也无多设备会话管理与「踢下线」入口。
- 刷新为轮换语义，多标签页并发刷新可能互相顶掉，落后的一次会 401 并回登录页。
- 登录锁定是账号级：可被用来故意锁死他人账号，无验证码、无 IP 维度；已提供运维解锁脚本 `scripts/unlock_login.py`（`--list-locked`/`--email`/`--dry-run`，审计 `account_unlocked`，CR-207），仍无界面解锁入口与自动解锁（到期自动解除是既有行为），解锁不区分运维人员（actor 固定 ops-script）。
- Cookie 依赖同站部署：默认 `SameSite=Lax`、`cookie_secure=False`；HTTPS 上线必须置 `IDCA_COOKIE_SECURE=True`，前后端跨站时需改 `SameSite=None` 并补 CSRF token。
- `/auth/login` 响应体仍返回 access 令牌（供脚本与评测），浏览器不再读取。
- 规则是关键词级确定性判定，不覆盖「表述存在但实质不符」，同义改写会漏判、表述缺失会误报，需靠复核剔除。robust-1 实测全同义改写后精确率 0.000；robust-2~7 逐轮把误报与漏判降到 0，规则集 2026.12.16。否决仍是句内匹配为主，跨句只覆盖「附件/附表/《》」范围；「具体流程见官网」「详见用户协议」仍会漏；45-001 已能识别「如需转移，我们会提供协助」「协助迁移至指定平台」并否决「不得转移」，但对「转移流程见官网」仍会误报。
- 语义通道 `semantic-v4` 已把 17-001 在 test-v9 收敛到 TP=3 / FP=0，冲突率 4.6%；23-001 的判据已在规则 YAML 补充「承诺告知接收方即算满足」，2026-12-03 在 dev-3 用 `deepseek-v4.1-flash` 真机复测通过（d3-06 不再误报、d3-08/d3-09 仍判违反）；同日冲突复核后 17-001 认「服务级目的算具体」、29-001 补「体检」，dev-3 冲突降到 2 条；CR-098 用 dev-5 证明 44-001 旧语义（四项齐全）过严，放宽为「任一可执行途径即达标」后 dev-3 冲突 1 条（d3-02 只给可携带路径：规则命中、语义判合规，仍保留人工复核）。结论依赖该模型，换模型或模型升级需重跑；语义通道只持久化违规结论，合规判定只能由「`semantic_status=ok` + 无输出」间接证明。语义只覆盖 8 条规则，合并策略只补召回、不消除规则误报；无重试、限流、缓存与用量入库，成本为独立脚本估算；Prompt 版本与模型已随审查记录落快照（`semantic_prompt_version` / `semantic_model`，失败也记录尝试项；存量空串表示未记录、不回溯推断，CR-195），列表摘要不含该快照。
- 语义判断为文档级，不做条款级定位；文档截断 8000 字符。
- 复核历史已按次追加（`finding_decisions`）并支持服务端分页、「恢复到某条历史结论」与批量恢复（CR-218：去重、整批校验、失败整批拒绝、逐条留痕）；恢复前已提供差异预览（CR-279：单条/批量均先展示「当前结论/意见 → 恢复后结论/意见」、有变化项统计与「有变化/一致」标记，确认后才写入；同一风险项选中多条时按最后选中生效并在预览中合并为一行；预览基于当前页已加载历史与本地风险项状态、无后端预演接口）；勾选仍不跨页，已支持全选/取消全选本页（只含可恢复行、按页面倒序反序追加使最新一条最后生效，CR-282）；重跑重建风险项时会按 `rule_id` 把历史 `finding_id` 重映射到新风险项（同一审查内规则唯一，CR-281），恢复可继续使用；若重跑后该规则不再产生风险项，历史仍不可恢复；历史已支持按结论筛选（采纳/驳回，`GET /reviews/{id}/decisions?decision=`、非法值 422、页面下拉为本地状态不入 URL，CR-243），已支持按操作者（精确邮箱）与时间范围筛选（`actor`/`since`/`until`，倒置区间 422，CR-255），页大小支持 10/20/50（默认 10、与页码一起按审查存 sessionStorage，CR-254），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-271）；恢复不校验规则集版本变化；`Finding` 上只有最后一次状态，无「当前结论来自哪条历史」的反向指针；批量复核对选中项各写一行，意见相同；历史随审查留存清理删除（仅归档文件保留）。
- 审计覆盖登录/锁定/登出/吊销、上传/审查/复核/重跑、报告设置与报告导出、数据源创建/同步/告警与分级确认/导出/矩阵切换、审计查询与审计导出；文档正文（段落）与已完成/失败审查详情读取已留痕（`document_content_viewed` / `review_viewed`；运行中轮询不写、报告正文查看仍不留痕，CR-199）；清理需部署侧 cron 调用脚本，默认先归档再删除（CR-216：复用审查归档链路，加密/签名/投递沿用 `IDCA_REVIEW_ARCHIVE_*`，失败不删，`--no-archive` 为显式直接删除）；导出上限 5000 条，超出仍截断但页面按筛选总数提示（CR-252）；检索支持事件/操作者/IP/追踪 ID/时间，IP 与追踪 ID（以及对 `actor_email`）均为精确匹配，历史行 `trace_id` 已由迁移 0060 从 `detail` 回填（`detail` 无该键的脚本流水仍为空），时间筛选页面按日期粒度，筛选条提供近 7/30/90 天与清除日期的快捷区间（只填草稿、点「查询」生效，CR-244）；筛选（事件/操作者/IP/追踪 ID/时间）与页码已写入地址栏（非默认才写、非法值回落、越界页钳到最后一页，CR-229），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-272）；受信代理白名单支持 IP/CIDR 且非法条目启动报错、转发值非法回落直连（CR-212），多级代理仍只取最左一跳、不做逐跳信任链；审计写入与业务提交不同事务，失败只记应用日志，无补偿与告警；新写入行时间戳带微秒，历史行仅到秒，同秒并列仍靠 UUID 兜底，极端并发下不保证严格写入顺序；审计页事件筛选已改为后端枚举（CR-320：`GET /audit-logs/events` 按租户统计出现过的事件与次数、名称升序、不写读留痕；页面下拉「全部事件 + 后端事件」，请求失败回落内置清单）；某事件从未发生时不出现在下拉中（查询场景的取舍），内置清单与 `EVENT_LABEL` 仍用于兜底与中文展示。
- 报告正文结构固定，无客户模板编辑、签章与目录；抬头/标题/保密声明与默认模板可按租户配置，且标题与保密声明可按模板覆盖；封面附加文案（报送对象 + 附加说明）可按租户配置（CR-176，仅租户级、不可分模板覆盖），Word 报告版式可三选一按租户切换（经典 / 公文 / 商务，CR-177：整版套用 Normal/标题样式与页面设置，不支持自定义样式组合），但仍无历史版本、无预览对比；Markdown 无页码（纯文本），DOCX 三模板均带封面、页眉与 PAGE 页码页脚（CR-161），其中标准与监管举证模板逐条字段与 Markdown 同构（CR-163 补齐判定来源、复核人与通道冲突），PDF 三模板均带封面与「第 N 页」页码页脚并与 Markdown 字段同构（CR-162；依赖中文字体，缺失时 503，无目录与 PDF/A）；管理层摘要按设计省略逐条字段；分模板不能覆盖机构名称；`PUT /settings/report` 为整表替换，未传分模板配置会清空覆盖；生成时间为服务器本地时区、无时区标识；字段矩阵见 [报告占位符与可配置项清单](../报告占位符与可配置项清单.md) §4.4。
- 审查由 API 进程内的 worker 执行：单并发、分阶段进度 10/25/55/85/100（失败与重排归零，CR-205；阶段点非按工作量加权，语义段无更细颗粒度）；失败自动重试为进程内退避（默认 3 次、30→60→120 秒）；租约过期的中断任务也会按剩余次数退避重排，但单副本崩溃后要等一个租约周期（默认 600 秒）才会被巡检接管；手动重试会完整重跑并清空原复核结论；任务超时只丢弃结果，已进入线程池的规则计算不会被真正中断。
- 租约依赖各副本时钟大致一致，无 fencing token：进程长时间暂停后在租约过期后才完成的服务层收尾没有二次校验；巡检间隔 60 秒是模块常量；租约与保留期是全局配置，不按租户区分。清理脚本不自动调度、直接删除无归档，且只删任务行，审查与风险项仍需各自的留存策略。
- 队列指标只覆盖近 24 小时平均等待与滚动 1 小时完成数，无历史趋势、无告警阈值，不按租户配置；退避期间审查 `status=running` 但 `error` 非空，外部调用方若以 `error` 判失败需调整。
- `__version__` 与 `pyproject.toml` 的版本号两处手工维护，发版时需同步；`eval/run_eval.py` 与 `scripts/check_changelog.py` 依赖 PATH 中的 git，容器/CI 无 git 时前者回落包版本、后者不可用。
- 报告导出指标覆盖近 24 小时总量/模板分布与近 7 天趋势，依赖审计流水存在；趋势窗口固定 7 天（`EXPORT_TREND_DAYS` 常量）且按服务器本地时区分桶，多时区租户会看到同一口径；告警阈值是全局配置（默认 0 关闭），只做页面提示，不写审计、不推 Webhook、不支持确认/静默；审查留存默认关闭，清理链路为「按租户 gzip → 密钥环/KMS 加密 → SHA-256 清单 → HMAC 签名 → S3 SigV4 或 HTTP 投递 → 删除」，逐文件写 `archive_deliveries`，任一环节失败都不删；归档与投递记录清理、失败重试均为独立脚本，需部署侧 cron 调度，且只清本地文件不调用 S3 删除/生命周期；归档按 mtime 判断，复制迁移可能误判；重试不探测远端是否已存在、不回写旧失败记录；仍无云 KMS SDK 与密钥吊销、无信封加密（DEK/KEK），S3 已支持对象级对象锁保留期、桶生命周期与跨区复制脚本（对象锁需建桶时开启；脚本不校验目标桶与 IAM、不提供删除与配置漂移检测），仍不支持分片/断点续传与 SSE-KMS，进程内调度多副本会各跑一次。
- 数据资产连接器支持 PostgreSQL / MySQL / SQLite，Oracle / ClickHouse / S3 未接入；MySQL 路径仅 CI 验证（推送后确认）；一次只读一个 schema/数据库，超 `max_tables` 会静默截断；采样入库前已掩码，但识别时平台仍短暂持有原始值，生产仍需脱敏视图或最小权限账号。
- 库结构校验只比对「表是否存在」，不校验列是否齐全与 `alembic_version` 是否落后（迁移中断仍会通过），也不替代 `alembic check` 的漂移检查；PostgreSQL 权限不足时仍抛驱动原生异常；API 遇缺表直接启动失败，无降级启动与 `/healthz` degraded 形态；脚本的拦截需新增脚本自行接入，未抽公共 CLI 运行器。
- 定时/增量同步：指纹只看表结构，数据更新不会触发重新采样；远端删表/删列会连带删除人工确认记录且无归档；无源级锁与多副本选举，手动与定时、多个副本可能重复同步（进程内巡检已按 `IDCA_WATCH_INSTANCE_INDEX/COUNT` 错峰启动，减少同时争抢但不保证只跑一次）；失败按连续次数 2 的幂退避（上限可配、确定性抖动，封顶后向下打散），手动/脚本重试不受退避限制；每轮巡检最多 20 个源，实际触发受 30 秒巡检粒度影响。
- 同步历史与告警：留存默认 90 天、由脚本清理，但需部署侧 cron 调度且直接删除无归档；保留期全局，不按租户或数据源区分，也不能只保留失败记录；只记批次汇总计数，无逐表明细与阶段耗时；告警阈值默认 2 次、全局可配，Webhook 为单 URL 全局配置且无签名/重试/投递记录，未配置时只留页面告警；确认只记最后一次操作者、无备注，静默最长 720 小时且到期不主动提醒，二者都不暂停退避与定时同步；历史只按源查询、页面只展示最近 5 条（无跨源「最近失败」与时间筛选）；`next_attempt_at` 为读时预测值，手动同步后立即变化；`consecutive_failures` 自 v0.45.0 起累计，历史失败不追溯。
- 事件响应为登记与时限工具：通知判定是阈值启发式，未区分「可能造成危害」的实质；逾期口径已与看板一致（CR-323：仅 `notify_regulator=true` 的事件计逾期，无上报义务的事件过 72 小时不再显示逾期）；Webhook 与邮件通知已支持（CR-289：`POST /incidents/{id}/notify` 逐通道 best-effort、各落一条 `alert_deliveries`、未配置 422、页面手动触发，失败不自动重试需到 `/deliveries` 重投；事件详情已内嵌最近 5 条通知记录（CR-292：按 `related_id` + `incident_notification` 读取，发送后自动刷新，读取失败静默；失败记录可一键重投，CR-297；通知记录可展开查看载荷与摘要，CR-303）；更多记录与批量重投仍在 `/deliveries`（详情页「查看全部」带 `related` 直达，CR-309）；无短信通道、发送模板已支持租户级主题/正文（CR-299 / CR-300：`{{name}}` 占位符白名单、未覆盖回落默认、设置页可编辑并可测试发送，CR-301，页面内预览见 CR-305）、无发送频控/去重、两通道各自提交非原子），整改任务联动已支持单向一键创建（CR-293：事件详情「转整改任务」复用整改创建接口、写 `source=incident` + `source_id`、整改详情回链事件；无重复创建约束、无状态回写），事件详情已列出关联任务（CR-295：按 `source` + `source_id` 取 5 条并展示状态/责任人/期限，任务列表与导出支持来源筛选），无监管模板配置；看板已提供（CR-220：总数、状态/严重度分布、应通知/已上报、逾期与登记趋势；读时聚合、趋势窗口 1~90 天可调（默认 7，页面 7/30/90，CR-223）、类别分布为事件次数口径、页面默认展示前 5 类并可展开全部（CR-287），可点击下钻筛选列表（CR-230，读时过滤）、整改覆盖与关联任务数（CR-302，按事件去重、不区分任务状态）、无历史留存；列表状态/类别与页码已写入地址栏（CR-232），趋势窗口（7/30/90）与选中详情已写入地址栏（`days` / `incident`，非默认才写、详情不可读时静默丢弃，CR-239），列表页大小 10/20/50 已入地址栏（`size`，非默认才写，CR-247），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-262））；时间按 UTC 存储，本地展示由前端处理；页面已提供（`/incidents`）。
- 整改闭环为固定五状态，会签人按任务配置且最多 10 位：无租户级审批角色，审批组已支持作为创建时的会签人模板（CR-174：创建任务可传 `approver_group` 整体带出、与手填互斥，审批组本身无任务级语义），不能加签、按组织选人转派或超时自动处理；驳回只记当前人结论，重新提交统一重置；提醒与升级已可推 Webhook/邮件（默认关闭、单 URL 全局配置、无签名/自定义 Header；接收人可按租户+严重度覆盖，未覆盖回落全局，CR-167），按通道落投递记录、失败进指数退避重试并可在 `/deliveries` 手动重投（CR-114/133/149），任务详情已内嵌最近 5 条提醒/升级/转派通知记录（CR-296），失败记录可一键重投（CR-297）、通知记录可展开查看载荷与摘要（CR-303），并提供「查看全部」带 `related` 跳转投递页（CR-309）；提醒/升级/转派三类邮件正文已模板化（CR-171：内置中文默认模板、租户按事件覆盖、占位符按事件白名单校验，主题保持旧格式），但无 HTML 正文、发送预览与测试发送；任务在未复验/未关闭前可转派与调整期限，转派成功后已通知新责任人（CR-166：Webhook/邮件、按通道落投递记录失败可重试、双通道未配置时静默、通知失败不影响转派），但仍无转派审批与按组织选人（批量转派已支持，CR-168：1~50 个逐项 updated/skipped、跳过原因三态、复用转派通知），不校验新责任人是否为本租户成员，期限可改到过去且不自动重算逾期显示；已关闭任务可重开（理由必填，不重置会签与复验快照；每次重开累计 `reopen_count`，租户可配重开次数上限、超限 422，CR-169，默认不限制；可开启重开审批（CR-170：reopen 先登记待审批申请，由其他 `workflow:write` 成员通过才重开，申请人不能自审，无审批组/名单与申请通知，驳回后可无限次重新申请；同任务最多一条 pending 由部分唯一索引兜底，直接重开为条件更新原子领取，CR-329）；多副本部署巡检会各跑一次（已按 `IDCA_WATCH_INSTANCE_INDEX/COUNT` 错峰启动）；提醒/升级置位已改为条件更新原子领取（CR-327：`UPDATE … WHERE status IN 开放 AND 标记为空`，仅命中行写审计与通知，重复/并发巡检不再重复推送；逐任务重读后的状态由领取条件原子兜底）；除批量转派（CR-168）与导出（CR-231：CSV，CR-236 补 Excel，均按列表筛选、上限 5000、无附件明细与多 sheet）外仍无其他批量操作；事件详情已可一键转整改任务（CR-293：`source=incident` + `source_id`、整改详情回链事件，无重复创建约束与状态回写）并列出关联任务（CR-295：按来源 + 来源 ID 取 5 条，任务列表与导出均支持来源筛选），但不与审查风险项建单，也不随事件状态自动联动；列表状态/仅看逾期/仅看重开待审与页码已写入地址栏（非默认才写、非法值回落、越界页钳到最后一页，CR-237），页大小支持 10/20/50（默认 10、`size` 入地址栏、切换回第 1 页，CR-242），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-261），导出不读地址栏。
- 整改附件支持上传/列表/下载/删除与白名单类型在线预览（CR-321：PDF/图片/txt/md 弹窗内嵌，服务端定媒体类型、nosniff、PDF CSP sandbox，其余类型 422 只能下载）；无缩略图、版本与备注，不按类型筛选；租户总量配额（默认 500 MB）与单任务数量上限（默认 20）均可按租户覆盖（CR-164；未配置回落全局、0 不限制），用量与配额占用可在设置页查看（CR-214：`GET /remediation/attachments/usage`，读时聚合、无缓存），并发上传仍可能略微超出；无病毒扫描；删除任务只级联删记录，磁盘文件需运维按租户目录清理；任务关闭后仍可继续追加附件。
- 通知投递记录已提供租户内列表、单条手动重投与时间范围过滤（`/deliveries`），列表不含原始载荷（详情接口已返回解析后的载荷与签名）；成功率已支持近 N 天聚合、失败最多事件 top、按通道分组、逐日趋势与失败原因固定桶 top5（CR-201/204/206：租户内、窗口 1–30 天、UTC 日界；原因归类为关键词启发式、长尾落「其他」，已支持按原因桶筛选（CR-233，读时过滤、只筛失败记录、未知桶 422），统计条的原因分布可点击下钻（再次点击清除、下钻时状态自动切到失败，CR-241）；支持任意起止窗口 since/until（两端必填、≤90 天，CR-208；前端统计跟随列表日期筛选，单边回落近 7 天；列表筛选条提供近 7/30/90 天与清除快捷区间，CR-221）），批量重投上限 20 条；日期筛选只到天（快捷区间与手填共用同一状态）；状态/事件/通道/日期/关联对象筛选与页码已写入地址栏（非默认才写、非法值回落、越界页钳到最后一页，CR-222 / CR-286 / CR-294），页大小 15/30/50 亦入地址栏（`size`，非默认才写，CR-251），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-265），详情展开与勾选仍不入 URL；载荷明文保存标题、责任人邮箱等内部信息，无加密；留存清理需外部调度，只清 90 天前的已送达记录，失败记录长期保留；手动重投不受 5 次上限约束；法规来源告警用默认租户，只有默认租户可见；重试已带确定性抖动（`IDCA_ALERT_DELIVERY_RETRY_JITTER_RATIO` 默认 0.1，CR-226），但仍无并发锁，多副本同时跑脚本可能重复投递。
- DPIA 为确定性问卷评分：模板不可按租户自定义、无附件与审批流、无评估人/复核人双签；再评估已支持（CR-278：`previous_id` 单向链 + `version` 自增，只能基于最新版本继续、场景须一致，历史记录不可原地修改；版本对比只读展示两条记录的分值与选项差异，不重算逐题分值、不显示模板已删除的题目；分叉由数据库部分唯一索引 `uq_dpia_assessments_successor` 兜底，并发再评估只有一个落库、另一个 422，CR-328）；报告支持 Markdown、Word 与 PDF（PDF 依赖系统字体或 `IDCA_PDF_FONT_PATH`，缺失时 503；API 镜像已装文泉驿微米黑）；Word 已有封面与页眉页脚（页脚含 PAGE 页码域）；PDF 已带封面与页脚页码（共享 `platform/pdf.py` 基建，CR-162）；Word 版式可随租户切换（与审查报告共用三套内置版式，CR-177）；页面已提供（`/dpia`），评估记录分页与页大小（10/20/50）已写入地址栏（非默认才写、越界页钳到最后一页，CR-245），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-269）。
- 法规库语料为三部法律全文共 210 条（个保法 74、数安法 55、网安法 2025 修正版 81；官方文本录入并交叉核对），用于检索定位与引用溯源，对外引用须以官方发布文本为准；网安法修正版的在线第二官方来源不可得（法规数据库站点为 SPA），`source_url` 暂为数据库首页；尚未收录行政法规、司法解释与国标；检索为关键词 + 权重，无向量、BM25、同义词扩展与 rerank；问答已支持多轮会话（CR-306：记录带 `session_id`、同会话带入最近 4 轮、`GET /law/qa-sessions/{id}` 恢复、Prompt 升 `law-qa-v2`），仍无可信度阈值拒答、无缓存/限流/流式输出；语料全局单版本，不支持租户私有制度库；前端检索与问答页面已提供（`/law`），问答记录已按租户落库并可导出、可反馈（CR-158）、可按状态/法规/关键词/提问时间筛选（时间筛选见 CR-227），记录列表默认每页 5 条、可切换 5/10/20（切换回第 1 页，CR-235；页码与页大小已写入地址栏，`qaPage` / `qaSize` 非默认才写、非法值回落、越界页钳到最后一页，CR-256），支持上一页/下一页与页码跳转（「跳至 __ 页」按 1 起、空/非数字不动作、越界钳到首/末页，CR-228 / CR-259），问答筛选（状态/法规/关键词/时间）与页码/页大小一并写入地址栏（`qaStatus`/`qaLaw`/`qaKeyword`/`qaSince`/`qaUntil`，状态白名单、日期需可解析、非法值回落并清理，CR-257），反馈统计时间窗口（`fbSince`/`fbUntil`）也写入地址栏、只影响统计看板（CR-260），条文检索的关键词/法规/条号与页码同样写入地址栏（`searchQ`/`searchLaw`/`searchArticle`/`searchPage`，非默认才写、越界页钳到最后一页，CR-273），支持单条删除（CR-213：`law:write`、硬删除、审计只记元信息）与先归档再删除的留存清理（CR-211：按租户 gzip → 密钥环加密 → SHA-256 清单 → HMAC 签名 → S3/HTTP 投递，任一环节失败不删），但单条删除不入归档、会话编号已写入地址栏（`qaSession`，刷新/分享可恢复整段会话，CR-308；问题与答案正文不入地址栏）、最近会话列表已提供（CR-310：按最近更新倒序、标题取首问；CR-319：每页 10 个分页、上一页/下一页，页大小固定、分页不进地址栏）、会话可重命名（CR-317：覆盖表持久化、`custom_title` 回显、清除回退首问、删除会话连带清理覆盖；无标题历史、无并发控制；被留存清理清空的会话覆盖行会残留）、整段导出 Markdown（CR-311：会话信息与逐轮问答、上限 50 轮、审计只记编号与轮次）、可整段删除（CR-312：`law:write`、硬删除不入归档、审计只记编号与条数）、无人工修订。
- 法规更新流水线为「提交 → 比对 → 确认 → 应用」的人工流程：站点抓取与定时比对已由来源监听补上（见下一条），但仍需人工下载语料；会签人可按租户「法规代码 → 会签人」配置自动带出（CR-172：精确代码 → `*` 默认组、无全局回落、未配置仍需手填；脚本建单已补传租户以生效自动带出，CR-323），也可在创建时按租户审批组整体带出（CR-174：组名 + 成员模板、与手填互斥、未知组 422；仍无组织架构选人，也不校验邮箱是否为本租户成员）；驳回即弃用、不能原单修改重提；只允许回滚最近一次应用，避免覆盖后续修订；快照只存变化/删除条文；回滚需 `law:write`，配置了会签人的更新单回滚须经同一批会签人按同一阈值通过（CR-173：登记为申请可撤回、驳回即取消可重新申请、达阈值先复检再执行、未配置会签人的仍立即执行），会签人不发通知；差异为文本行级 diff（限 120 行），另附结构化款/项对齐与并排视图（CR-175：按行拆款/项、同类型下标配对、每侧 ≤60 单元/变化 ≤60 条/单条 ≤500 字符超限截断；项只认行首中文数字标记，目与表格不识别）；删除条文引用检查已补（CR-150：更新单标注仍被内置规则引用的删除条文，详情按租户现算问答引用、只扫描最近 5000 条、条号粒度、不逐条定位失效答案）；更新单与语料全租户共享；更新单已有留存清理（CR-217：只删过期且终结的单据，pending 保留、监听引用跳过、无归档），语料表本身随更新覆盖不清理。
- 法规来源监听在整页文本指纹之外补了按「第X条」切段的逐段指纹：只认行首或空白后的条号（正文引用不算），只支持中文数字条号与条级粒度，款/项/目、阿拉伯数字条号、表格与无标题页面仍只能整页判变化；只给受影响条号、不给段内 diff；`changed_sections` 只保留最近一次且确认后清空；单次抓取有超时但无并发限制与 robots/频率控制；失败按连续次数 2 的幂退避（首次失败仍按原间隔，封顶 `IDCA_LAW_WATCH_BACKOFF_MAX_MINUTES` 默认 7 天；抖动为确定性偏移、比例由 `IDCA_LAW_WATCH_BACKOFF_JITTER_RATIO` 配置，默认 0.1、上限 1/3、越界启动报错，只打散失败后的重试时刻（未到封顶时上下浮动，到封顶后自封顶值向下偏移；间隔本身等于封顶的源不打散，保证不早于来源间隔），正常巡检间隔不抖动，多副本巡检轮次已按 `IDCA_WATCH_INSTANCE_INDEX/COUNT` 错峰启动（尽力而为，不保证只跑一次）），跨 `IDCA_LAW_WATCH_ALERT_THRESHOLD`（默认 2）与恢复时推 Webhook（单 URL 全局、无签名，投递记录与失败重试已由 CR-114 补上），未配置时只有来源状态与审计；不支持 JS 渲染、编码识别、ETag/Last-Modified 条件请求与代理配置；检测到变化默认不自动生成更新单（`IDCA_LAW_WATCH_AUTO_DRAFT` 开启后自动建待审单，同法规未动过会签的草稿会跨来源合并：草稿里仍是现行原文的条号换用新修订、两边修订不一致时保留先到版本并把冲突条号写进备注，人工更新单不参与；建单失败按同一告警通道推一次 `law_source_draft_failed` 并落投递记录）；变化判定时保存条文正文快照并生成条级字符级差异（CR-144：快照上限 200 KB、最多 10 条/段 60 段/段 300 字符/总 12000 字符，超限只给 `truncated`；快照超限即无 diff），多来源一致性只按条号先到先得、其余条号不交叉校验；来源只能停用不能删除，无租户隔离（变化历史由 CR-137 的脚本按保留期清理已确认记录）；进程内巡检（默认关闭）多副本会各跑一次（已支持启动错峰），仍需单副本或改用 cron 脚本保证严格只跑一次。
- 数据地图内嵌字段级热力（单租户上限 2000 字段、单资产卡片最多 80 个方块、超出提示截断），字段热力无独立页面；地图可导出 CSV / Excel：资产汇总或字段明细（CR-280：字段明细一行一字段、复用台账列、支持按字段名不区分大小写筛选、上限 1 万条；热力快照 2000 上限不影响导出）；资产/字段无改名接口。
- 分级矩阵提供三套内置模板（个人信息、GB/T 43697、金融 JR/T 0197），可租户切换；自定义规则已支持表单化、单条启停、命中测试、变更历史与版本恢复，但最多 20 条、无排序优先级、无批量启停；命中测试只按已保存配置跑且一次一个样例；恢复前已支持差异预览（CR-284：当前规则 → 目标快照的 added/changed/removed、两侧规则数、矩阵是否变化，确认后才写入；恢复只改规则不切矩阵），但仍不重算历史字段；变更摘要只到「哪条规则被改」不展示字段级差异；历史无留存清理与筛选，并发保存会撞 `(tenant_id, version)` 唯一约束（未做重试）；规则按租户全局生效，不按资产/数据源限定；矩阵升级不提示「哪些字段按旧版本识别」，切换也不自动重算历史字段，需数据库源全量同步或 CSV 重新导入；三套模板是起步口径，不等同监管完整映射。
- 分级台账导出支持 CSV / Excel，上限 1 万条且静默截断；样例已掩码，但历史数据可用 `scripts/remask_field_samples.py` 一次性重掩码，且掩码为启发式、无按类型配置；批量确认同一批只能设同一级别/类别，无撤销与变更历史，选择不跨数据源/页。
- 台账分页每页 20/50/100 可选（默认 20、`size` 入地址栏、非默认才写，CR-249），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-268）；数据源/资产/分级筛选与页码已写入地址栏（非默认才写：首数据源不写 `source`、资产需与 `source` 同现、页码需有数据源；非法值回落、越界页钳到最后一页，CR-238），单独粘贴资产参数会被丢弃；地图内嵌字段可按字段名筛选（大小写不敏感、只覆盖快照前 2000 字段，CR-277）。
- `POST /reviews` 返回的是创建时快照（`status=running`、`findings=[]`），依赖 POST 直接取结论的旧调用方会失效。
- RLS 仅在有 PostgreSQL 时生效，本机 SQLite 只有应用层过滤。
- 审查记录默认每页 10、最近文档默认每页 20，均支持 10/20/50 页大小切换（审查记录 `size` 入 URL、非默认才写、切换重置页码；最近文档页大小为本地状态，CR-209），审查记录已支持页码跳转（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-266），最近文档仍无页码跳转；审查记录已支持状态筛选（`status` 服务端过滤：pending/running/completed/failed）与「状态 + 页码」写入 URL（刷新与分享恢复、非法值回落、越界钳制，CR-189）；「最近文档」已支持文件名搜索与分页（每页 20、以多取一条探测下一页，无总量与页码跳转，CR-196；搜索/页码/页大小已入 URL，越界页回落第 1 页，CR-210），审查记录已支持按文档文件名搜索并写入 URL（`q` 参数、服务端过滤，CR-197），文档维度筛选 UI 已补（「文档」下拉来自最近文档当前页、`rdoc` 入地址栏、不在当前页时用记录文件名回显，CR-275），批量发起后回到第 1 页（CR-314：新审查排在顶部），单条重试保持当前页（排序位置不变）；文档与审查搜索均仅按文件名、不含正文。
- Impeccable 门禁只覆盖登录页；工作台与审查详情需登录态，由 design 任务登录后经 CDP 扫描（CR-323 修复 shoot.mjs 崩溃与详情页扫描目标错位后，登录态扫描覆盖面才与宣称一致）。
- 高风险召回已由 0.857 修复至 1.000（test-v4 定向验证）；依据是补「面部特征/刷脸」同义词与排除留存语境的「删除」，尚未在完整基准上复测。
- `24-003` 仍只认「自动化决策」「算法推荐」；`17-003`/`19-001` 对「保存五年／到期后删除」类表述仍会误报。
- test-v3 首跑后发现有 1 处标注错误（t3-05 · 52-001），已在报告内勘误，未改 gold、未重跑。
- 片段判定仍是关键词级：文中出现「安全」即视为覆盖该章，弱覆盖会被判成已覆盖，缺口可能漏算；用户声明可覆盖该推断，但声明本身无交叉校验。
- 声明只在创建文档时写入，暂不支持上传后修改；改声明需重新上传。
- 缺口项仍写入 `Evidence` 表（锚定首段），接口层用 `is_gap` 屏蔽展示，数据层尚未清理。
- 容器化未经本机构建验证（无 Docker）：镜像构建由 CI `images` 任务承担（首次推送后观察），compose 运行时（健康时序、卷挂载）仍无本机证据；`scripts/check_compose.py` 只查 context/dockerfile 存在、端口 vs EXPOSE、`service_healthy` 依赖、命名卷声明与 `NEXT_PUBLIC_*` 构建参数，不解析 RUN/COPY 合法性；API 容器启动即迁移，多副本并行启动会竞争迁移锁；前端镜像按同主机 8000 端口设计，跨域部署需另配 `NEXT_PUBLIC_API_BASE`（compose 已走 build.args，重建镜像才生效）与 Cookie 策略。
- vLLM 私有化部署为「含脚本不含硬件」：叠加编排与自检脚本只经静态校验和单元测试，未在 GPU 真机与 Docker 上验证 `docker compose config` 合并渲染与端到端冒烟；镜像默认 `latest` 未固定版本；AWQ 自动识别依赖 vLLM 版本（旧版需手动 `--quantization awq`）；GPU 数为硬编码 `count: 1`，32B 双卡需手改并同步 TP；`VLLM_API_KEY` 默认是本地占位密钥；D2 私有化语义回归（dev / semantic-1 对齐云端基线）未执行，需 GPU 环境按 `deploy/vllm/README.md` §5 跑；Helm 与 30 分钟部署演练仍未做。
- RLS 只覆盖 `documents` / `segments`，`reviews`、`findings`、`audit_logs` 仍只有应用层租户过滤；RLS 用例默认跳过，需设 `IDCA_TEST_POSTGRES_URL`；已在嵌入式 PostgreSQL 16.16.0 上实测通过（CR-146），CI `rls` 任务首次推送后确认。
- 登录态设计扫描依赖 GitHub 托管镜像预装 Chrome，审计页尚未纳入；截图只上传产物，无像素对比与阈值告警；`--cdp` 扫描按页面当前视口执行。
- 报告模板内置三套、正文不可在线编辑；抬头与默认模板按租户生效（空值回落全局），管理层摘要不含中低风险明细；导出内容不受页面筛选影响；导出本身不写审计。
- 预置角色权限在启动时对齐代码预设：自建角色不受影响，但若未来开放角色自定义，这套覆盖式同步需改为增量补权限。设置页对非管理员不显示入口，直接访问 URL 会看到 403 文案。
- 批量审查上限 50 份、逐条事务提交，单条失败只跳过不重试；只写一条 `reviews_batch_created` 审计，不为每条审查补 `review_created`；进度看板只有当前快照，无历史趋势与预计完成时间。
- 审查详情页的类别/严重度/状态筛选已写入 URL（分享链接与刷新保留，非法值回落「全部」，`replaceState` 不产生历史栈），勾选、复核记录页码、未提交的复核/批量意见草稿与当前选中的风险项存 sessionStorage（同一标签页刷新恢复、切换审查经 reviewId 键隔离、重跑后自动剔除失效 id；页码越界钳制到最后一页、非法值回落第 1 页；草稿提交成功即清除、恢复历史结论时清该条草稿；选中项失效时回落首个证据类；跨标签页不共享、多标签并发各算各的）（CR-187 / CR-188 / CR-215）；导出模板存 localStorage（跨审查与跨会话记忆，非法值回落租户默认，仅手动切换时写入）（CR-188）；筛选把选中项筛掉时详情区仍显示它（既有行为）。
- 问答反馈统计已支持按法规 / Prompt 版本分组、提问时间范围（CR-148，前端有日期控件与 `by_prompt` 明细）与差评原因分类（CR-158：6 类固定枚举、`by_reason` 含「未注明」桶、页面行内下拉与分布展示）；原因不可租户自定义、未与法规/版本交叉分组；`by_law` 未在前端展示；统计口径随 180 天留存清理变化，无独立趋势留存。
- 整改自动会签人可按租户配置三档（CR-165：整表替换、空对象显式关闭、无覆盖回落全局 JSON 配置），创建任务也可按审批组整体带出会签人（CR-174：租户级组名 + 成员模板、与手填互斥），但仍无审批角色与组织架构选人，也不校验邮箱是否为本租户成员；自动模式通过人数固定为全员通过；配置非法只在读取/创建任务时告警并退回空或单人复验；自动带出的会签人不发通知。
- 邮件通道已接整改提醒/升级、法规来源失败/恢复、自动建单失败与安全事件通知（CR-289）；同步告警仍只有 Webhook；整改提醒/升级/转派三类邮件正文已模板化（CR-171：内置中文默认模板、租户可按事件覆盖、占位符按事件白名单校验、主题保持 `[IDCA] <事件>：<标题>`），其它事件（法规来源告警等）仍为载荷 JSON 正文；无 HTML 模板；事件通知模板已支持测试发送（CR-301）与页面内预览（CR-305），整改通知模板已支持页面内预览与测试发送（CR-307）；占位符不做转义（纯文本邮件）；SMTP 密码为明文环境变量；收件人无订阅/退订与频率限制；无短信通道。
- 来源变化历史已支持逐字 diff（CR-144：存条文正文快照，上限 200 KB；字符级差异最多 10 条/60 段/段 300 字符/总 12000 字符，超限 `truncated`；快照超限或历史记录早于该功能则无 diff；修订条号另附款/项结构化对齐，见 CR-178：按「（一）」项标记断行，款边界不可恢复（项前导整段算第 1 款），单条号 ≤20 条/总 8000 字符、超限截断，仅覆盖修订条号、历史记录不回溯）与按确认状态、发现时间筛选、待确认总数、上一页/下一页分页（CR-145，每页 5 条；已支持页码跳转（按来源独立草稿、越界钳到首/末页），CR-276；批量确认支持所选（每页 5 条）与「确认全部待确认」跨页清空（CR-318：单条 UPDATE、幂等、二次确认写明不可撤销）），日期筛选只到天且按浏览器本地日界换算，确认不可撤销；留存清理仍由 `scripts/purge_law_source_changes.py` 按配置（默认 180 天、0 关闭）只删已确认记录，需部署侧 cron 调度、直接删除无归档，无人确认时未确认记录仍会持续增长。
- 开放接口为 M2 试点最小闭环：仅 4 条只读路由（审查列表/详情、统计、归档投递状态），不提供审查创建、报告下载等写操作；按 Key 限流已实现（CR-179：进程内 1 秒滑动窗口 QPS——多副本按副本数放大；库内每日配额 `api_key_usage`——UTC 日界、检查与自增非同事务、边界可轻微超出；默认 5 QPS / 每日 10000 次、0 关闭；Key 级覆盖可在签发或 `POST /api/v1/api-keys/{id}/limits` 设置），请求级审计已实现（CR-180：逐请求落库、401 也记录但无 Key/租户归属、同步旁路写且失败不影响响应；页面由 CR-183 补上（`/open-api` 请求流水区），高 QPS 下每请求一次库写有写放大，未鉴权请求同样落库、恶意刷 401 会放大写入；留存默认 30 天由脚本 + cron 清理、全局配置不按租户区分）；版本化与弃用已支持（CR-182：`X-API-Version` 恒带、`IDCA_OPEN_API_DEPRECATED` 开关输出 `Deprecation`/`Sunset`，公开 `/meta` 与集成方 `/openapi.json` 子集；弃用只做信号、不做自动停服，不支持多版本并存）；Key 只存 SHA-256、明文丢失只能吊销重签，单租户有效上限 20，`last_used_at` 有 60 秒节流滞后；权限范围只有 `review:read` / `report:read`，不支持按资源/路径细分；租户隔离走应用层过滤（与后期表一致，无 RLS 迁移），PG 未复跑用例；管理接口已有前端页面（CR-183：`/open-api` 页含 Key 管理与请求流水，Key 区仅平台/租户管理员、审计员只读流水；流水已支持按筛选导出 CSV（上限 5000 条、带 BOM、导出写审计 `open_api_request_logs_exported`，超过上限时页面按筛选总数提示，CR-253）与 15 秒自动刷新（静默刷新不置加载态）（CR-185）），Key 列表已展示当日用量与生效每日配额（CR-184：`usage_today` / `daily_limit`，用尽标红），`api_key_usage` 留存清理由 `scripts/purge_api_key_usage.py` 按 `IDCA_OPEN_API_USAGE_RETENTION_DAYS`（默认 90、0 长期保留）执行，需部署侧 cron 调度；Key 列表另可按 Key 查看按日用量趋势（CR-186：`GET /api/v1/api-keys/{id}/usage-history`，`days` 1–90 默认 30、缺日补 0、日期升序，行内迷你柱状图与 7/30/90 窗口切换，无租户级聚合与多 Key 对比）；请求流水的筛选（Key ID / 状态码 / 起止日期）与页码已写入地址栏（非默认才写、状态码白名单、假日期回写比对回落、越界页钳到最后一页、草稿未点查询不写，CR-234），自动刷新开关与 Key 用量趋势展开状态仍不入 URL，页大小已支持 20/50/100（默认 20、`size` 入地址栏、切换回第 1 页，CR-250），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-267），Key 筛选已改为下拉下钻（能列出 Key 时显示名称/前缀、值仍为 Key ID，无权限时保留手填，CR-274）。

- 产品审查基建（CR-190）：抓取器仅允许 http/https、80/443 端口与公网 IP（含逐跳重定向复验），超时 10s、响应体 2 MB、Content-Type 限 html/xhtml/plain；不执行 JS、无 Cookie、不检查 robots/ToS（上线前需法务评估，建议出口白名单/代理）；DNS rebinding 的 TOCTOU 窗口未根除；快照 gzip 存库但尚无留存清理与人工复核入口；HTML 抽取为 stdlib HTMLParser，SPA 动态渲染、iframe 与 JS 注入的同意组件会漏检（观测标注 unknown 与误报提示，粘贴正文兜底）；观测规则（跟踪域名/CMP/同意关键词）为内置常量，后续可外置 YAML 并升版本；抓取尚无调用方，行为在 CR-191 接入产品审查服务后对外生效。

- 产品审查（CR-191）：仅单页抓取（不执行 JS、SPA 漏检，粘贴正文兜底）；失败原单重试已支持（文档可复用则重建审查、否则按存储 URL 重新取证；粘贴正文不落库，粘贴型失败仍需重新发起；重试新建文档/审查行、旧行由审查留存处理，CR-202）；快照 gzip 存库（单页 ≤2 MB），留存清理由 `scripts/purge_product_reviews.py` 按 `IDCA_PRODUCT_REVIEW_RETENTION_DAYS`（默认 0 关闭）执行、需部署侧 cron 调度，整行删除（连带观测与复核意见）且不动关联文档与审查（CR-198）；观测规则为内置常量，粘贴模式 DOM 观测一律 unknown；产品列表已支持状态与标题关键词筛选、上一页/下一页可用（CR-219：筛选走服务端、回第 1 页，顺带修复翻页被拉回首页的缺陷；筛选与页码已写入地址栏（非默认才写、非法值回落、越界页钳到最后一页，CR-224），页大小已支持 10/20/50（默认 10、`size` 入地址栏、切换回第 1 页，CR-246），已支持结论、取证与复核状态筛选（`verdict`/`fetch_status`/`reviewer_status`，`pending` 映射未定稿、非法 422，页面三个下拉与 `verdict`/`fetch`/`reviewer` 入地址栏，CR-258 / CR-263），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-264））；内容审查失败原因复用 `fetch_error` 字段；权限复用 `review:*` 未细分 `product:*`；独立复核端点与前端页面尚未提供（CR-192）。

- 产品审查独立复核（CR-192）：手动触发（无自动触发与批量）；单次 1 次模型调用、材料上限约 3–8k 字，失败无自动重试；意见已按 run 折叠展示（最近展开、历史折叠）并支持单条「已处理」标记（acknowledged_at/by、幂等、审计 note_acknowledged，CR-200），已支持最近两次 run 的差异对比（CR-285：按目标类型:目标键汇总新增/不再提出/立场变化/延续），支持按 run 批量标记已处理（CR-288：`note_ids` 1–100、整批校验、幂等、审计），并支持「忽略」标记（CR-291：`ignored_at/by`、批量端点、审计、页面单条与按 run 忽略，已忽略优先展示且不再计入待处理；忽略与已处理互相独立）及撤销忽略（CR-313：`unignore-batch` 只清忽略标记、未忽略幂等、审计 `product_reviewer_notes_unignored`、页面已忽略行「取消忽略」）与撤销已处理（CR-315：`unacknowledge-batch` 只清处理标记、未处理幂等、审计 `product_reviewer_notes_unacknowledged`、页面已处理行「撤销已处理」）；两种撤销均支持 run 级批量（CR-316：按状态分组渲染、复用既有 batch 端点、共享互斥禁用），两种标记均可带原因（CR-322：`acknowledged_reason`/`ignored_reason` 列、三个标记端点可选 `reason` ≤200 字、幂等不覆盖、撤销清空、审计 detail 记非空原因、报告与页面展示；页面标记前展开内联原因输入；无独立标记历史表、改原因须先撤销再重标、原因上限固定 200 字），run 级撤销一次最多 100 条，折叠展开状态不持久化；报告已包含意见处理状态（已处理 X / 已忽略 Y / 共 N 条与逐条操作者/时间，导出快照不自动回填，CR-203 / CR-291；复核意见区双项目符号已修，CR-323）；复核行只读、不改主结论；前端无「重试内容审查」入口（重新发起替代）。

- 数据出境评估（CR-193）：问卷与规则静态内置，法规修订需改规则表并升 `RULE_VERSION`，条号与阈值对外使用前需法务复核；「重要数据不确定」与「含敏感 <1 万且总数 <10 万」只给边界提示；目的地等自由文本明文入库无脱敏；判定不按目的地改变路径；未与 DPIA 自动关联；列表已支持状态/路径筛选与分页（筛选、页码与页大小 10/20/50 写入地址栏，非默认才写、越界钳到最后一页，CR-240 / CR-248），页码跳转已支持（「跳至 __ 页」按 1 起、越界钳到首/末页，CR-270）；再评估已支持（CR-283：`previous_id` 单向链 + `version` 自增、禁止从旧版本分叉，`GET /cross-border/{id}/compare?with=` 逐题差异与路径变化）；权限复用 `workflow:*` 未细分 `crossborder:*`。

- 数据出境评估前端页（CR-194）：问卷不自动填充历史、无模板/草稿保存；结果页已支持「基于此版本再评估」（回填标题与答案、显示 `vN` 与版本对比面板，CR-283）；列表已支持状态/路径筛选、分页、页大小（10/20/50）与 URL 还原（CR-240 / CR-248），页码跳转已支持（CR-270）；导出为整份报告、无单章导出。

- 对话助手（CR-368 / CR-369）：v2 已把权限四档 / 模型选择 / MCP 开关改为服务端 `assistant_preferences`（默认 view/auto，无 MCP），但当前所有工具仍只读——`workspace`/`full`/`auto_review` 不会解锁写工具（`auto_review` 写入审批流未做），写工具接入前须先补审批与审计；真实 token usage / 成本账本 / 每用户限流未做，`usage` 仍多为 null；服务端上下文自动压缩未做（「压缩上下文」按钮现在只折叠当前页面显示，不改服务端历史）；取消与运行登记只在进程内，多副本需路由到同一 worker，未接入持久 run 队列/重试，崩溃会留下 running 行（可用 cancel 端点或留存脚本收尾）；会话留存默认 90 天由 `scripts/purge_assistant_sessions.py` 手动/cron 清理且不归档，4 张新表未加 PG RLS（服务层按 tenant_id+user_id 过滤），旧浏览器 localStorage 会话/偏好不自动迁移；MCP 仅环境级 `IDCA_ASSISTANT_MCP_SERVERS` 配置（无租户管理 UI / 凭据加密 / OAuth），只接 Streamable HTTP（无 legacy SSE / resources / prompts / sampling），只接只读服务器并过滤 `readOnlyHint=false`，工具入参只做轻量 JSON Schema 校验、每次 run 重新 tools/list 无缓存；MCP 私网访问需逐服务器显式 `allow_private_networks`；子 agent 仅 `law_researcher`（仅 search_law_articles、摘要回主模型），本地确定性规划器不使用子 agent；模型选择仅 auto/local/`IDCA_LLM_*` 单一配置，浏览器不再保存自定义模型 API Key；`IDCA_ASSISTANT_LLM_ENABLED` 仍默认关闭，模型路径真实网络调用未在本地真机验证；未引入 Claude Agent SDK（取舍见审核 §6）。

## 8. 下一步（按优先级）

1. 安排两名合规标注人员复标 test-v9，替换 AI pass 并重算人工 Kappa。
2. 44-001 残余：d3-02 类「只给可携带/迁移路径」仍报 44-001，是否把迁移并入达标词需再补样本，并与 45-001 的可携带权口径分开。
3. 来源监听补充：逐字 diff 已完成（CR-144，差异受条数/段数/字符数上限约束）；变化历史分页已完成（CR-145）；来源变化历史的款/项对齐已完成（CR-178，更新单侧为 CR-175；来源快照无换行，只按项标记断行）；后续可选：快照存储治理（历史见 CR-136，筛选见 CR-138，留存清理见 CR-137，批量确认与页面时间筛选见 CR-141，自动建单见 CR-134，退避抖动见 CR-139/140，多副本巡检错峰见 CR-142，跨来源合并与失败告警见 CR-143）。
4. 整改补充：~~按严重度/租户配置接收人~~（已完成，CR-167）、~~转派通知~~（已完成，CR-166）、~~批量转派~~（已完成，CR-168）、~~租户级配额与单任务附件上限的设置界面~~（已完成，CR-164）、~~重开次数统计与上限~~（已完成，CR-169）、~~重开审批~~（已完成，CR-170）、~~自动会签人的租户级配置与页面维护~~（已完成，CR-165）、~~告警邮件模板化~~（已完成，CR-171：整改提醒/升级/转派邮件按事件模板渲染、内置中文默认、租户可覆盖）、短信通道（外部阻塞，需服务商账号；投递详情与批量重投已完成，CR-149）。
5. 法规更新补充：~~会签人按法规自动带出~~（已完成，CR-172：租户级按法规代码配置、`*` 默认组兜底、显式 `[]` 关闭、无全局回落）、~~回滚走会签~~（已完成，CR-173：同一批会签人同一阈值、达阈值先重校验再执行、驳回即取消可重新申请、可撤回）、~~审批组成员管理~~（已完成，CR-174：租户级「组名 + 成员」模板、创建更新单/整改任务可按组整体带出、与手填互斥）、~~结构化款/项 diff 与并排视图~~（已完成，CR-175：按行拆款/项、SequenceMatcher 同类型配对、更新单返回并排视图数据、超限截断；删除条文引用检查已完成，CR-150，限最近 5000 条问答、条号粒度）。
6. 报告补充：Word 模板化（审查报告与 DPIA 的 Word 封面与页脚均已完成，CR-161 / CR-160；审查报告 PDF 导出已完成，CR-162：三模板封面 + 页码页脚、与 Markdown 字段同构；DOCX 与 Markdown 的字段缺口已补齐，CR-163：标准补判定来源、监管举证补判定来源/复核人/通道冲突，三格式逐条字段同构；DPIA PDF 与问答反馈差评原因分类已完成，CR-159 / CR-158；封面附加文案（报送对象 + 附加说明）已完成，CR-176；Word 报告版式三选一按租户配置已完成，CR-177）；报告侧无剩余开发项。
7. 外部阻塞：B1 已拍板（D1–D7 按推荐默认，2026-12-04），D1 的法规语料已补齐三部 210 条（PIPL 74 + 数安法 55 + 网安法 81，v0.115.0），D6 的 vLLM 部署脚本已交付（v0.116.0，`deploy/vllm` 编排 + 端点自检）；剩余 B2 排期口径确认、B5/B6 账号操作与 B3 顾问引入按 [决策与外部阻塞推进](../决策与外部阻塞推进.md) 执行。工程侧 D5 的 M2 步骤已交付（v0.117.0：`/open/v1` 只读接口 + 受限 API Key），按 Key 限流已完成（CR-179，v0.139.0：QPS + 每日配额 + 429/Retry-After + Key 级覆盖），请求级审计已完成（CR-180，v0.140.0：迁移 0059 + 查询接口 + 留存清理脚本），版本化与弃用已完成（CR-182，v0.142.0：X-API-Version 响应头、Deprecation/Sunset 配置开关、公开 `/open/v1/meta` 与集成方 OpenAPI 子集），管理端页面已交付（CR-183，v0.143.0：`/open-api` 的 Key 管理与请求流水），Key 当日用量可见与用量留存清理已完成（CR-184，v0.144.0），请求流水导出与自动刷新已完成（CR-185，v0.145.0），Key 按日用量趋势已完成（CR-186，v0.146.0）；D4 占位符与可配置项清单已交付（v0.117.1，《报告占位符与可配置项清单》进试点交付包，法务核对表待客户书面确认）。D2 私有化语义回归仍待 GPU 环境，按 `deploy/vllm/README.md` §5 执行。
8. 提示词优化按钮：阶段 1 已完成（CR-352 账号偏好 / CR-353 后端接口 / CR-354 前端就地改写 + 再点还原）；阶段 2 候选：租户自定义优化模板（`{content}` 必填、`{context}/{preferences}` 可选，迁移 0076）、原稿/优化稿对照与 changes/questions 展开面板、风格档（standard/concise/thorough）、继续优化（两轮迭代）/ 换一版、空输入 starter 菜单、Ctrl+Shift+O、intent 流程提示；阶段 3：反馈采集与离线评测（eval 数据集 + promptfoo 可选 + held-out/回归门禁）。详见 [提示词优化按钮设计规划](../提示词优化按钮设计规划-20261221.md)。

9. Agent 架构（CR-368 → CR-369）：CR-368 已落地 SSE 流式运行时 / 只读工具 / 本地默认规划器 / 可选模型 tool-calling loop + 失败回落 / 前端「执行过程」渲染；CR-369 已补服务端运行配置（权限四档 / 模型 / MCP 开关）、服务端会话 / run / 事件持久化与恢复 / fork / 删除、真实 MCP Streamable HTTP 客户端（只读 + 权限码 / SSRF / 超时闸门）、hooks 注册表（内置 mode_gate / tool_budget / result_limit）与 `law_researcher` 子 agent。审核与差距清单见 [Agent 架构审核](../Agent架构审核-20261222.md) §5 / §9。下一步（P1/P2）：真实 token usage / 成本与配额、每用户限流与持久 run 队列 / 跨副本取消、服务端上下文压缩、MCP 租户管理界面与凭据加密 / OAuth、更多 subagent 与并行、写工具 + auto_review 人工审批（当前全部只读）；仍不直接引入 Claude Agent SDK。

## 9. 关键文件索引

| 文件 | 用途 |
| --- | --- |
| [项目开发计划书.md](../项目开发计划书.md) | 设计依据：范围、架构、排期、验收 |
| [决策与外部阻塞推进.md](../决策与外部阻塞推进.md) | B1–B6 推进包：决策对比与建议、排期重排草案、顾问入职材料、仓库治理步骤 |
| [design/DESIGN.md](../design/DESIGN.md) | 设计规范：token、组件规则、验收清单 |
| [design/logo/logo_direction_a.py](../design/logo/logo_direction_a.py) | Logo 方向 A 生成脚本（matplotlib，输出 PNG/SVG 到同目录，CR-344） |
| [changelog/README.md](README.md) | 变更规则、条目模板、索引表 |
| [src/idca/api/main.py](../../src/idca/api/main.py) | FastAPI 入口、CORS、中间件 |
| [src/idca/api/deps.py](../../src/idca/api/deps.py) | 认证与权限依赖；客户端 IP 解析（受信代理 IP/CIDR 网段匹配、转发值非法回落直连、IPv6 归一，CR-212） |
| [src/idca/api/routers/audit.py](../../src/idca/api/routers/audit.py) | 审计日志查询接口：租户隔离、过滤与分页、CSV 导出（含 IP / 追踪 ID 精确过滤，CR-181） |
| [src/idca/platform/models.py](../../src/idca/platform/models.py) | 全部数据模型 |
| [src/idca/platform/db.py](../../src/idca/platform/db.py) | 引擎与会话工厂、库结构前置校验（缺表指引与 SQLite 父目录兜底） |
| [src/idca/platform/audit.py](../../src/idca/platform/audit.py) | 审计日志写入与查询：上下文与 best-effort 落库（留存清理见 audit_retention） |
| [src/idca/platform/audit_retention.py](../../src/idca/platform/audit_retention.py) | 审计日志归档式清理：过期流水先按租户归档（gzip → 密钥环加密 → SHA-256 清单 → HMAC → S3/HTTP 投递，复用 `IDCA_REVIEW_ARCHIVE_*`；无租户流水归 `_platform`）再删除，失败不删，审计按租户（CR-216） |
| [tests/test_audit_archive.py](../../tests/test_audit_archive.py) | 审计归档清理：全字段入档、多租户与 `_platform` 拆分、加密/签名/密钥环、投递记录、失败不删、dry-run 与按租户审计用例（CR-216） |
| [scripts/purge_audit_logs.py](../../scripts/purge_audit_logs.py) | 审计留存清理脚本（删除前先归档；`--days` / `--dry-run` / `--archive-dir` / `--no-archive`，审计 `audit_logs_purged`，CR-216） |
| [scripts/full_sync_after_matrix.py](../../scripts/full_sync_after_matrix.py) | 矩阵切换后批量全量同步（`--tenant` / `--source` / `--dry-run`） |
| [src/idca/domains/auth/service.py](../../src/idca/domains/auth/service.py) | 登录校验、锁定、吊销与审计落点 |
| [src/idca/rules/builtin](../../src/idca/rules/builtin) | 33 条规则，9 个义务域 |
| [rules/规则DSL语法.md](../rules/规则DSL语法.md) | 规则谓词、否定口径、句内/跨句窗口、改规则流程 |
| [src/idca/knowledge/classification.py](../../src/idca/knowledge/classification.py) | 分级矩阵加载、模板注册与字段识别 |
| [src/idca/knowledge/matrices](../../src/idca/knowledge/matrices) | 三套内置分级矩阵（个人信息 / GB/T 43697 / 金融 JR/T 0197） |
| [src/idca/domains/law/service.py](../../src/idca/domains/law/service.py) | 法规语料导入（幂等 / dry-run）、条文检索打分、法规汇总 |
| [src/idca/domains/law/updates.py](../../src/idca/domains/law/updates.py) | 法规更新单：差异比对、会签、快照回滚（配置会签人时回滚走会签申请与决策，CR-173）、条文引用解析与影响规则、应用/弃用；法规会签人键归一化与创建时按租户配置自动带出（CR-172） |
| [src/idca/domains/law/watch.py](../../src/idca/domains/law/watch.py) | 法规来源监听：抓取、整页与逐段指纹比对、受影响条号、状态与失败累计、失败退避（含确定性抖动）、进程内巡检、变化后自动建待审更新单（默认关闭；跨来源合并与建单失败告警；自动草稿按默认租户会签人配置带出，CR-172） |
| [tests/test_law_watch.py](../../tests/test_law_watch.py) | 来源监听：基线/变化/确认、自动建单去重、跨来源合并、条号冲突保留与人工单不合并、来源变化款/项结构化对齐（无换行断行、单条号截断、总载荷预算）用例 |
| [tests/test_law_watch_alerts.py](../../tests/test_law_watch_alerts.py) | 退避告警：阈值跨越与恢复、双通道投递记录、自动建单失败告警用例 |
| [src/idca/domains/law/qa_history.py](../../src/idca/domains/law/qa_history.py) | 法规问答历史：快照落库、分页查询、反馈统计（时间范围 / Prompt 版本 / 差评原因分组，`FEEDBACK_REASONS` 枚举）、单条删除（`delete_record`，CR-213）与 Markdown 报告 |
| [src/idca/domains/law/qa_retention.py](../../src/idca/domains/law/qa_retention.py) | 法规问答记录归档式清理：过期记录先按租户归档（gzip → 密钥环加密 → SHA-256 清单 → HMAC → S3/HTTP 投递，复用 `IDCA_REVIEW_ARCHIVE_*`）再删除，失败不删，审计按租户（CR-211） |
| [tests/test_law_qa.py](../../tests/test_law_qa.py) | 法规问答、引用核验、拒答、审计与历史/导出用例 |
| [tests/test_law_qa_archive.py](../../tests/test_law_qa_archive.py) | 问答归档清理：归档内容/多租户清单、加密与签名、投递记录、失败不删、dry-run 与非法天数、按租户审计用例（CR-211） |
| [src/idca/domains/law/alerts.py](../../src/idca/domains/law/alerts.py) | 法规来源失败告警：跨阈值判定、失败与自动建单失败 payload 构造、收件人解析与 Webhook / 邮件推送 |
| [tests/test_law_source_changes.py](../../tests/test_law_source_changes.py) | 来源变化历史：留档条件、确认留痕、批量确认、接口分页与确认人回显、筛选与待确认计数、结构化对齐响应字段用例 |
| [src/idca/domains/law/retention.py](../../src/idca/domains/law/retention.py) | 法规留存清理：来源变化历史只删过期且已确认记录；更新单只删过期且终结的记录（pending 保留、监听引用跳过、会签行级联，CR-217） |
| [scripts/purge_law_corpus_updates.py](../../scripts/purge_law_corpus_updates.py) | 语料更新单留存清理脚本（`--days` 默认取 `IDCA_LAW_UPDATE_RETENTION_DAYS`，默认 0 关闭 / `--dry-run`，审计 `law_corpus_updates_purged`，CR-217） |
| [tests/test_law_corpus_updates_purge.py](../../tests/test_law_corpus_updates_purge.py) | 更新单留存清理：终结态范围、监听引用跳过、会签级联、预演、边界与非法天数用例（CR-217） |
| [scripts/purge_law_source_changes.py](../../scripts/purge_law_source_changes.py) | 来源变化历史清理脚本（`--days` / `--dry-run`，写审计） |
| [tests/test_law_source_changes_purge.py](../../tests/test_law_source_changes_purge.py) | 留存清理范围、预演、保留期边界与非法天数用例 |
| [scripts/check_law_sources.py](../../scripts/check_law_sources.py) | 法规来源检查脚本（`--force` / `--source` / `--dry-run`） |
| [scripts/diff_law_corpus.py](../../scripts/diff_law_corpus.py) | 法规语料差异预演 / 提交 / 应用 / 弃用 |
| [src/idca/domains/compliance/dpia.py](../../src/idca/domains/compliance/dpia.py) | DPIA 评分、风险等级、结论、再评估版本链（`previous_id` / `version` 与一致性校验）、版本对比（`compare_assessments`）与 Markdown / Word / PDF 报告（Word 封面与页脚复用 `reviews.report` 共享助手；PDF 复用 `platform/pdf.py` 基建并带封面） |
| [src/idca/domains/compliance/incidents.py](../../src/idca/domains/compliance/incidents.py) | 事件通知义务判定、72 小时时限、报送草稿与租户看板聚合（`stats`，CR-220） |
| [src/idca/domains/compliance/incident_alerts.py](../../src/idca/domains/compliance/incident_alerts.py) | 事件通知：Webhook（httpx）与邮件（`platform/email.py`）双通道、事件载荷与邮件正文、逐通道落 `alert_deliveries`（`incident_notification`），未配置通道抛 `ValueError`（CR-289） |
| [src/idca/domains/compliance/remediation.py](../../src/idca/domains/compliance/remediation.py) | 整改状态机、会签阈值、按严重程度自动会签（租户覆盖优先）、逾期统计、转派/期限、重开（计数与上限校验，CR-169；审批开关、待审批申请与通过/驳回，CR-170）、附件上传/下载/删除、附件上限的租户覆盖解析与用量聚合（`attachment_usage`，CR-214） |
| [src/idca/api/routers/remediation.py](../../src/idca/api/routers/remediation.py) | 整改任务、流转、转派（含转派通知钩子）、批量转派、重开（含上限校验）、重开申请通过与驳回、会签与附件接口（含用量 `GET /attachments/usage`，CR-214）及审计落点 |
| [tests/test_remediation_transfer.py](../../tests/test_remediation_transfer.py) | 整改转派与期限调整、状态锁定、权限与审计用例 |
| [tests/test_remediation_reopen.py](../../tests/test_remediation_reopen.py) | 整改重开、理由校验、非关闭状态拒绝与审计用例 |
| [tests/test_remediation_attachments.py](../../tests/test_remediation_attachments.py) | 整改附件上传/下载/删除、格式与大小限制、租户隔离用例 |
| [tests/test_attachment_limits.py](../../tests/test_attachment_limits.py) | 租户级附件上限：回落、持久化、逐字段覆盖、隔离、校验、权限、审计与上传生效用例 |
| [tests/test_attachment_usage.py](../../tests/test_attachment_usage.py) | 附件用量：上传增量、生效上限、配额占比、不限制时为空、租户隔离与权限用例（CR-214） |
| [tests/test_remediation_approver_settings.py](../../tests/test_remediation_approver_settings.py) | 租户级自动会签人：回落、归一化、整表替换、显式关闭、隔离、校验、权限、审计与创建任务生效用例 |
| [tests/test_settings_remediation_alert_recipients.py](../../tests/test_settings_remediation_alert_recipients.py) | 按严重度配置整改告警接收人：回落、归一化、整表替换、隔离、校验、权限、审计，巡检与转派通知的接收人解析集成用例 |
| [tests/test_remediation_transfer_notify.py](../../tests/test_remediation_transfer_notify.py) | 转派通知：Webhook/邮件载荷、邮件收件人固定新责任人、投递记录、失败留痕可重投与未配置静默用例 |
| [tests/test_remediation_batch_transfer.py](../../tests/test_remediation_batch_transfer.py) | 批量转派：全部成功、三种跳过原因与去重、通知载荷与投递记录、通知失败不阻塞、校验、权限与租户隔离用例 |
| [tests/test_remediation_reopen_limit.py](../../tests/test_remediation_reopen_limit.py) | 重开次数上限：默认回落全局、保存/清除覆盖、校验、权限、审计、租户隔离、计数累计与统计、上限拦截与租户 0 关闭全局上限用例 |
| [tests/test_remediation_reopen_approval.py](../../tests/test_remediation_reopen_approval.py) | 重开审批：租户开关三值覆盖、待审批申请、申请人自审限制、通过与驳回、审批时上限复检与全局回落用例 |
| [tests/test_settings_remediation_email_templates.py](../../tests/test_settings_remediation_email_templates.py) | 整改通知邮件模板：默认回落、按事件部分覆盖、隔离、占位符/长度校验、权限、审计、默认与自定义渲染、巡检与转派邮件的模板生效用例 |
| [tests/test_settings_law_approvers.py](../../tests/test_settings_law_approvers.py) | 租户级法规更新会签人：键归一化、精确法规代码与 `*` 默认组、显式关闭、整表替换与清除、隔离、校验、权限、审计与创建更新单自动带出用例 |
| [tests/test_law_rollback_approval.py](../../tests/test_law_rollback_approval.py) | 回滚走会签：无会签人立即回滚、申请与重复申请、达阈值执行与重复通过、驳回后可重新申请、无申请/非会签人拦截、撤回、更晚应用生效与快照缺失的复检、接口 403 与撤回用例 |
| [tests/test_approval_groups.py](../../tests/test_approval_groups.py) | 审批组：归一化规则、设置往返与校验 422、脏数据逐组跳过、租户隔离、创建法规更新单/整改任务按组带出会签人与互斥/未知组 422 用例 |
| [tests/test_law_structured_diff.py](../../tests/test_law_structured_diff.py) | 结构化款/项 diff：款/项拆分规则、同类型配对与类型切换、三重上限截断、接口全链路与历史单据空对象回落用例 |
| [src/idca/domains/compliance/remediation_watch.py](../../src/idca/domains/compliance/remediation_watch.py) | 整改到期提醒与超期升级巡检（投递记录复用 `remediation_notify.record_delivery_safely`） |
| [src/idca/domains/compliance/remediation_alerts.py](../../src/idca/domains/compliance/remediation_alerts.py) | 整改提醒/升级通知：接收人解析、载荷构造（支持转派来源字段）、Webhook 与邮件发送 |
| [src/idca/domains/compliance/remediation_notify.py](../../src/idca/domains/compliance/remediation_notify.py) | 整改转派通知：新责任人 Webhook/邮件发送、投递记录（共享 best-effort 写入）与通知审计 |
| [src/idca/platform/email.py](../../src/idca/platform/email.py) | SMTP 邮件通道：配置校验、邮件构造、异步发送与载荷转邮件；整改提醒/升级/转派邮件模板（三事件、内置中文默认、占位符白名单、渲染与校验，CR-171） |
| [src/idca/platform/pacing.py](../../src/idca/platform/pacing.py) | 多副本巡检错峰：按副本序号计算首轮巡检的启动偏移 |
| [tests/test_watch_stagger.py](../../tests/test_watch_stagger.py) | 错峰偏移计算、配置成对校验与 worker 首轮延迟用例 |
| [src/idca/platform/alert_delivery.py](../../src/idca/platform/alert_delivery.py) | 通知投递记录：落库、指数退避、到期查询、批量与单条重投、租户分页、留存清理 |
| [src/idca/api/routers/alert_deliveries.py](../../src/idca/api/routers/alert_deliveries.py) | 投递记录查询、详情（载荷）与单条 / 批量重投接口及审计 |
| [tests/test_alert_deliveries_api.py](../../tests/test_alert_deliveries_api.py) | 投递记录列表过滤、租户隔离、详情载荷、批量重投校验与权限用例 |
| [tests/test_alert_delivery_purge.py](../../tests/test_alert_delivery_purge.py) | 留存清理范围、预演与非法天数用例 |
| [scripts/retry_alert_deliveries.py](../../scripts/retry_alert_deliveries.py) | 通知投递重投脚本（`--limit` / `--dry-run`） |
| [scripts/purge_alert_deliveries.py](../../scripts/purge_alert_deliveries.py) | 投递留存清理脚本（`--days` / `--dry-run`，写审计） |
| [scripts/purge_open_api_request_logs.py](../../scripts/purge_open_api_request_logs.py) | 开放接口请求流水留存清理脚本（`--days` 默认取 `IDCA_OPEN_API_REQUEST_LOG_DAYS` 30 / `--dry-run`，写审计） |
| [scripts/purge_api_key_usage.py](../../scripts/purge_api_key_usage.py) | API Key 每日用量留存清理脚本（`--days` 默认取 `IDCA_OPEN_API_USAGE_RETENTION_DAYS` 90 / `--dry-run`，写审计 `api_key_usage_purged`） |
| [tests/test_api_key_usage.py](../../tests/test_api_key_usage.py) | Key 列表当日用量与生效配额、租户隔离、吊销后用量保留与用量留存清理用例；按日用量趋势（缺日补 0、窗口边界 422、跨租户 404 与权限）用例（CR-186） |
| [scripts/purge_law_qa_records.py](../../scripts/purge_law_qa_records.py) | 法规问答记录留存清理脚本（删除前先归档，加密/签名/投递复用 `IDCA_REVIEW_ARCHIVE_*`；`--days` 默认 180 / `--dry-run` / `--archive-dir` / `--no-archive`，审计按租户，CR-211） |
| [src/idca/domains/assistant/runtime.py](../../src/idca/domains/assistant/runtime.py) | 助手运行时：本地确定性规划器 / 模型 tool-calling loop / 回落 / SDK 形状事件 / RunContext / 取消 / hooks 调用（CR-368 / CR-369） |
| [src/idca/domains/assistant/preferences.py](../../src/idca/domains/assistant/preferences.py) | 服务端运行配置：权限四档枚举与如实说明、模型目录、MCP 连接器选项、偏好校验（CR-369） |
| [src/idca/domains/assistant/sessions.py](../../src/idca/domains/assistant/sessions.py) | 服务端会话 / 运行 / 事件持久化、历史组装、fork / delete、留存清理（CR-369） |
| [src/idca/domains/assistant/run_service.py](../../src/idca/domains/assistant/run_service.py) | 运行编排：prepare_run、事件流落库与 trace 累积、取消登记、收尾（CR-369） |
| [src/idca/domains/assistant/hooks.py](../../src/idca/domains/assistant/hooks.py) | hooks 注册表与内置 mode_gate / tool_budget / result_limit（CR-369） |
| [src/idca/domains/assistant/mcp.py](../../src/idca/domains/assistant/mcp.py) | 自研 MCP Streamable HTTP 客户端、配置解析、只读工具发现与包装（CR-369） |
| [src/idca/domains/assistant/subagents.py](../../src/idca/domains/assistant/subagents.py) | 受限于工具白名单的子 agent（law_researcher）与 delegate_law_research 工具（CR-369） |
| [scripts/purge_assistant_sessions.py](../../scripts/purge_assistant_sessions.py) | 助手会话 / runs / events 留存清理（按会话 updated_at，写审计，CR-369） |
| [tests/test_assistant_v2.py](../../tests/test_assistant_v2.py) | 助手 v2：服务端配置 / 会话 / MCP / hooks / subagent / 清理用例（CR-369） |
| [src/idca/knowledge/dpia/questions.yaml](../../src/idca/knowledge/dpia/questions.yaml) | DPIA 5 场景 11 题问卷与阈值 |
| [src/idca/knowledge/laws](../../src/idca/knowledge/laws) | 内置三部法规全文语料（个保法 74 / 数安法 55 / 网安法 81 条；文件名即法规代码，含要点、原文、施行日期与官方链接） |
| [scripts/import_law_articles.py](../../scripts/import_law_articles.py) | 法规语料导入脚本：默认导入全部内置语料（`--file` 单文件 / `--dry-run`，逐文件写审计） |
| [src/idca/llm/prompts/semantic_review_v4.md](../../src/idca/llm/prompts/semantic_review_v4.md) | 语义判断 Prompt v4：条件规则适用性 + 动作/业务对象具体性判据 |
| [src/idca/domains/assets/scheduler.py](../../src/idca/domains/assets/scheduler.py) | 数据源定时同步巡检：到期判断、批量执行与自动同步审计 |
| [src/idca/domains/assets/backoff.py](../../src/idca/domains/assets/backoff.py) | 失败退避：重试等待计算（含确定性抖动）与下次尝试时间 |
| [src/idca/domains/assets/alerts.py](../../src/idca/domains/assets/alerts.py) | 同步告警通知：跨阈值判定、payload 构造与 Webhook 推送 |
| [src/idca/domains/assets/retention.py](../../src/idca/domains/assets/retention.py) | 同步历史留存清理：按 `started_at` 删除过期记录 |
| [scripts/purge_sync_history.py](../../scripts/purge_sync_history.py) | 同步历史清理脚本（`--days` / `--dry-run`） |
| [src/idca/domains/assets/remask.py](../../src/idca/domains/assets/remask.py) | 历史样例重掩码：未掩码片段按当前规则处理，可重复执行 |
| [scripts/remask_field_samples.py](../../scripts/remask_field_samples.py) | 历史样例一次性脱敏脚本（`--tenant` / `--dry-run`） |
| [src/idca/domains/assets/service.py](../../src/idca/domains/assets/service.py) | 资产/字段分级、连接器同步、同步历史与失败计数；跨阈值告警落投递记录 |
| [src/idca/domains/assets/connectors.py](../../src/idca/domains/assets/connectors.py) | 连接器：DSN 解析、内省、表结构指纹与限量采样 |
| [src/idca/domains/reviews/service.py](../../src/idca/domains/reviews/service.py) | 审查创建、执行、复核与统计 |
| [src/idca/domains/reviews/worker.py](../../src/idca/domains/reviews/worker.py) | 任务领取、执行、超时与中断回收 |
| [src/idca/domains/reviews/report.py](../../src/idca/domains/reviews/report.py) | Markdown / DOCX / PDF 报告生成（三种格式逐条字段同构，CR-162 / CR-163）；共享 DOCX 封面、页脚页码与抬头助手（DPIA 复用）；三套 Word 版式注册表与 `apply_docx_layout`（CR-177） |
| [tests/test_report_templates.py](../../tests/test_report_templates.py) | 报告模板：Markdown/DOCX 模板差异与 DOCX 字段同构（判定来源/复核人/通道冲突）用例 |
| [src/idca/platform/pdf.py](../../src/idca/platform/pdf.py) | PDF 共享基建：中文字体定位（`IDCA_PDF_FONT_PATH` + 候选表，缺失抛 503）、带页码页脚的文档与封面页助手 |
| [tests/test_report_pdf.py](../../tests/test_report_pdf.py) | 审查报告 PDF：文件头/文本提取、封面首页无页脚、页码、审计、缺字体 503、三模板差异用例 |
| [tests/test_report_word_layout.py](../../tests/test_report_word_layout.py) | Word 报告版式：注册表/回落、设置往返与权限/422、脏数据回落、审查与 DPIA DOCX 版式套用用例 |
| [src/idca/domains/reviews/archive.py](../../src/idca/domains/reviews/archive.py) | 归档链路：按租户 gzip NDJSON + SHA-256 清单，临时文件 + fsync + 原子替换；共享助手 `stamp` / `tenant_of` / `resolve_key_ring` / `s3_target` / `record_deliveries`（审查与法规问答留存共用，CR-211） |
| [src/idca/domains/reviews/archive_retention.py](../../src/idca/domains/reviews/archive_retention.py) | 归档文件/投递记录留存清理与失败投递重试 |
| [scripts/purge_archives.py](../../scripts/purge_archives.py) | 本地归档留存清理（`--days` / `--dry-run` / `--archive-dir`） |
| [scripts/purge_archive_deliveries.py](../../scripts/purge_archive_deliveries.py) | 投递记录留存清理（`--days` / `--dry-run`） |
| [scripts/retry_archive_deliveries.py](../../scripts/retry_archive_deliveries.py) | 失败投递重试（`--limit` / `--dry-run`） |
| [scripts/purge_reviews.py](../../scripts/purge_reviews.py) | 审查留存清理：默认先归档，失败不删（`--archive-dir` / `--no-archive` / `--dry-run`） |
| [src/idca/domains/settings/service.py](../../src/idca/domains/settings/service.py) | 报告抬头/默认模板、附件上限、自动会签人、整改告警接收人、整改重开次数上限与重开审批开关、法规更新会签人（按法规代码，无全局回落，CR-172）、整改邮件模板、审批组（组名 + 成员模板，CR-174）：租户覆盖与生效值解析 |
| [src/idca/api/routers/settings.py](../../src/idca/api/routers/settings.py) | 报告配置、分级矩阵、附件上限、自动会签人、告警接收人、重开次数上限与重开审批开关、法规更新会签人、整改邮件模板、审批组的读写接口及审计落点 |
| [apps/web/src/app/settings/page.tsx](../../apps/web/src/app/settings/page.tsx) | 平台设置页（报告配置、分级规则、附件上限与用量展示（CR-214）、自动会签人、重开次数上限、重开审批、法规更新会签人、整改邮件模板、审批组） |
| [apps/web/src/app](../../apps/web/src/app) | 前端页面（登录/工作台/审查详情/审计日志/开放接口管理） |
| [apps/web/scripts/shoot.mjs](../../apps/web/scripts/shoot.mjs) | 多视口截图与溢出检测 |
| [apps/web/scripts/scan-authed.mjs](../../apps/web/scripts/scan-authed.mjs) | 登录态 CDP 设计扫描（工作台 + 审查详情） |
| [deploy/api.Dockerfile](../../deploy/api.Dockerfile) | API 镜像：uv 依赖 + 启动自动迁移 + 中文字体（fonts-wqy-microhei，供 PDF 报告） |
| [apps/web/Dockerfile](../../apps/web/Dockerfile) | 前端镜像：Next standalone 三阶段构建 |
| [deploy/compose/docker-compose.yml](../../deploy/compose/docker-compose.yml) | postgres / api / web 一键启动 |
| [tests/test_rls_postgres.py](../../tests/test_rls_postgres.py) | PostgreSQL RLS 越权用例（需 `IDCA_TEST_POSTGRES_URL`） |
| [scripts/seed_demo_review.py](../../scripts/seed_demo_review.py) | CI 现场造审查样本 |
| [eval](../../eval) | 金标集、标注与评测脚本 |
| [alembic/versions](../../alembic/versions) | 迁移链 0001–0060 |
| [alembic/env.py](../../alembic/env.py) | 迁移入口：PostgreSQL 上预建/加宽版本表到 VARCHAR(255) 后再执行迁移（CR-146） |
| [scripts/check_compose.py](../../scripts/check_compose.py) | compose 编排静态校验：context/dockerfile、端口 vs EXPOSE、健康依赖、命名卷、NEXT_PUBLIC_* 构建参数 |
| [deploy/vllm/docker-compose.vllm.yml](../../deploy/vllm/docker-compose.vllm.yml) | vLLM 私有化推理叠加编排：GPU 预留、权重只读挂载、`/health` 健康检查与 api 接入（`service_healthy` 依赖） |
| [deploy/vllm/README.md](../../deploy/vllm/README.md) | vLLM 部署手册：14B/32B 档位、模型获取、启动验证、D2 回归流程与排障 |
| [src/idca/llm/probe.py](../../src/idca/llm/probe.py) | 端点自检逻辑：模型列表、首条语义规则、semantic-v4 单规则判定 |
| [scripts/check_vllm_endpoint.py](../../scripts/check_vllm_endpoint.py) | vLLM 端点自检 CLI（模型名核对 + 语义冒烟，退出码 0/1/2） |
| [apps/web/src/app/law/page.tsx](../../apps/web/src/app/law/page.tsx) | 法规页：检索、问答与反馈统计（时间范围 / Prompt 版本 / 差评原因）、问答记录单条删除（CR-213）、更新单（删除条文引用检查；会签人留空按租户配置自动带出、可从审批组填入；正文差异按款/项结构化展示并排视图，CR-175）、来源监听与变化历史（逐字差异展开、修订条号款/项对齐列表（CR-178）、分页与批量确认） |
| [src/idca/domains/open_api/service.py](../../src/idca/domains/open_api/service.py) | 开放接口 API Key：签发、哈希校验、只读范围白名单、上限、吊销、使用时间节流回填与限流覆盖维护（CR-179） |
| [src/idca/domains/open_api/ratelimit.py](../../src/idca/domains/open_api/ratelimit.py) | 按 Key 限流：进程内 1 秒滑动窗口 QPS、库内每日配额（`api_key_usage`，UTC 日界）、429 + `Retry-After`（CR-179）；`daily_usage_map` 批量读当日用量与 `purge_usage` 留存清理（CR-184）；`usage_history` 按日趋势读取（缺日补 0、上限 90 天，CR-186） |
| [src/idca/domains/open_api/request_log.py](../../src/idca/domains/open_api/request_log.py) | 请求级审计：/open/v1 每请求旁路落库（独立会话、失败只记日志）、租户内查询过滤与留存清理（CR-180） |
| [src/idca/api/routers/api_keys.py](../../src/idca/api/routers/api_keys.py) | API Key 管理接口（签发/列表/吊销/限流调整）与审计落点；按日用量趋势端点（`/usage-history`，CR-186） |
| [src/idca/api/routers/open_api.py](../../src/idca/api/routers/open_api.py) | 开放只读接口（`/open/v1`）：审查列表/详情、统计、归档投递状态；公开版本元信息 `/meta` 与集成方子集 `/openapi.json`（CR-182） |
| [src/idca/domains/open_api/version.py](../../src/idca/domains/open_api/version.py) | 版本标识与弃用头：`X-API-Version` 恒带，`Deprecation`/`Sunset` 由 `IDCA_OPEN_API_*` 配置驱动（CR-182） |
| [src/idca/domains/open_api/openapi_subset.py](../../src/idca/domains/open_api/openapi_subset.py) | 集成方 OpenAPI 子集：路径过滤 + `$ref` 闭包裁剪 + `ApiKeyAuth` 注入（CR-182） |
| [src/idca/api/routers/open_api_logs.py](../../src/idca/api/routers/open_api_logs.py) | 开放接口请求流水查询（`GET /api/v1/open-api-request-logs`，`audit:read`）与读留痕审计（CR-180）；按筛选导出 CSV 端点（`/export`，上限 5000 条、带 BOM、审计 `open_api_request_logs_exported`，CR-185） |
| [src/idca/api/presenters.py](../../src/idca/api/presenters.py) | 审查读模型装配：内部与开放接口同源（含覆盖缺口标注） |
| [tests/test_open_api.py](../../tests/test_open_api.py) | 开放接口与 Key 管理：权限、泄露防护、吊销/过期、租户隔离、范围与上限用例 |
| [tests/test_open_api_rate_limit.py](../../tests/test_open_api_rate_limit.py) | 按 Key 限流：窗口滑动与恢复、QPS 429 与响应头、配额落库与 Retry-After、Key 级覆盖与 limits 管理端点（CR-179） |
| [tests/test_open_api_request_logs.py](../../tests/test_open_api_request_logs.py) | 请求级审计：成功/401/429 落库、过滤分页与租户隔离、开关与留存清理用例（CR-180）；CSV 导出（内容/BOM/筛选/审计留痕）与导出权限/租户隔离用例（CR-185） |
| [tests/test_audit_filters.py](../../tests/test_audit_filters.py) | 审计检索：按 IP / 追踪 ID 精确过滤、导出「追踪ID」列、查询留痕记录过滤条件且不覆盖请求 trace_id 用例（CR-181） |
| [docs/开放接口接入.md](../开放接口接入.md) | 开放接口接入说明：鉴权、接口清单、限流与配额、错误码、数据边界与 GA 前限制 |
| [docs/报告占位符与可配置项清单.md](../报告占位符与可配置项清单.md) | 试点交付包附件（D4）：三套报告模板、可配置项与回落链、占位符矩阵、法务验收核对表与已知限制 |

## 10. 协作约定摘要

- 改动前：读本文件 → 读索引表末 5 行 → 读最近 CR。
- 改动后：新建 CR → 追加索引 → 重写本文件 → commit 带 CR 号。
- 提交前自检：`uv run ruff check .`、`uv run pytest -q`、`alembic check`、前端 `npm run build`。
- UI 改动额外跑 DESIGN.md §7 八项验收；CI 会用 Impeccable 扫描登录页，命中即失败。
- 版本递增：破坏性 MAJOR，新增能力 MINOR，修复与文档 PATCH。
