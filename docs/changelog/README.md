# IDCA 变更日志（Change Log）

> 本目录是项目的**唯一变更事实来源**。任何接手本项目的团队成员或 AI Agent，必须从此处开始恢复上下文。

---

## 1. 为什么存在

团队与 AI Agent 会交替作业，上下文窗口会被清空、人员会轮换。口头交接不可靠，聊天记录不可检索。

因此约定：**每一次对项目的改动，都落成一个独立、不可修改的日志文件，并附带版本号。** 任何人只要读完本目录，就能知道项目改过什么、现在处于什么状态、下一步该做什么。

## 2. 目录与文件

```
docs/changelog/
├─ README.md     本文件：规则说明 + 变更索引表（只追加）
├─ STATE.md      当前基线快照（每次改动后重写，冷启动第一入口）
└─ <年份>/
   └─ CR-YYYYMMDD-NNN-<slug>.md   单次改动日志（只新增，永不修改）
```

三者分工：

| 文件 | 性质 | 回答什么问题 |
| --- | --- | --- |
| `STATE.md` | 可重写 | 现在在哪、下一步做什么 |
| `README.md` 索引表 | 只追加 | 项目改动的完整时间线 |
| `CR-*.md` | 不可变 | 这次改动具体改了什么、为什么、怎么回滚 |

## 3. 编号规则

| 轨道 | 格式 | 规则 |
| --- | --- | --- |
| CR 编号 | `CR-YYYYMMDD-NNN` | 取实际改动日期，当日从 `001` 递增，永不复用 |
| 文件名 | `CR-YYYYMMDD-NNN-<slug>.md` | slug 为 2~4 个英文单词，小写连字符，便于检索 |
| 项目版本 | SemVer `MAJOR.MINOR.PATCH` | 与里程碑对齐：M0=`0.1.0`，M1=`0.5.0`，M2=`0.8.0`，M3=`0.9.0`，M4=`1.0.0` |

版本位判定：

- **MAJOR**：数据模型不兼容、API 不兼容、部署形态改变、需客户侧迁移
- **MINOR**：新增模块/接口/能力域/连接器（向后兼容）
- **PATCH**：缺陷修复、文档修订、配置/规则/Prompt 调整、性能优化

## 4. 强制约束

1. 一次改动 = 一个独立 CR 文件，只新增不修改。
2. 历史 CR 禁止编辑或删除；勘误以新 CR 追补，并在 `关联 CR` 字段回指。
3. 每次改动后必须同步：新建 CR → 追加索引表 → 重写 `STATE.md`。三者缺一视为未完成。
4. commit message 末尾附 CR 号：`feat(review): 新增条款冲突检测 [CR-20261205-003]`。
5. 影响代码、接口、数据模型、配置、规则 DSL、Prompt、部署清单、权限安全的改动，一律不得跳过记录。
6. 纯文案/注释/错别字类改动可用「轻量条目」，但仍须独立文件与 PATCH 版本号。

## 5. 条目模板

### 5.1 完整条目

````markdown
# CR-YYYYMMDD-NNN · <一句话摘要>

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-YYYYMMDD-NNN |
| 项目版本 | v0.1.0 → v0.1.1 |
| 变更类型 | feat / fix / refactor / perf / docs / chore / breaking |
| 日期 | YYYY-MM-DD |
| 责任人 | |
| 关联里程碑 | M0 / M1 / M2 / M3 / M4 |
| 关联 CR | 无 |
| Git commit | <hash>（仓库未初始化时填「待补」） |

## 1. 背景与动机

为什么必须做这次改动，不做会有什么问题。

## 2. 变更内容

- 逐条列出实际改动，精确到文件或符号

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是/否 | |
| 接口 API | 是/否 | |
| 数据模型/迁移 | 是/否 | |
| 配置/环境变量 | 是/否 | |
| 规则 DSL | 是/否 | |
| Prompt | 是/否 | |
| 部署清单 | 是/否 | |
| 权限/安全 | 是/否 | |

## 4. 兼容性与迁移

是否需要数据迁移、是否破坏既有接口与已存结论。

## 5. 验证方式与结果

怎么验证的（命令、用例、评测集），结果如何。

## 6. 回滚方案

具体到命令或操作步骤，不允许写「回滚代码」四个字。

## 7. 遗留与下一步

给下一位接手者：还有什么没做完、有什么已知问题、建议先做哪件事。

## 8. 决策记录（可选）

若本次引入了架构或方案选择，记录选项、理由与被否方案。
````

### 5.2 轻量条目

````markdown
# CR-YYYYMMDD-NNN · <一句话摘要>

- 项目版本：v0.1.0 → v0.1.1
- 变更类型：docs
- 日期：YYYY-MM-DD
- 责任人：
- 关联 CR：无

## 改动
- 逐条列出

## 验证
- 如何确认改对了

## 回滚
- 具体操作

## 下一步
- 留给接手者的事项
````

## 6. 变更索引

> 按时间正序追加，**最新一条在最后一行**。状态取值：`生效` / `已回滚` / `已废弃`。

| CR | 日期 | 版本 | 类型 | 摘要 | 影响模块 | 责任人 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [CR-20261201-001](2026/CR-20261201-001-changelog-system.md) | 2026-12-01 | v0.1.0 → v0.1.1 | docs | 建立变更日志与版本存证机制 | 全项目 | PM | 生效 |
| [CR-20261201-002](2026/CR-20261201-002-git-ci-init.md) | 2026-12-01 | v0.1.1 → v0.1.2 | chore | 初始化 Git 仓库并落地日志 CI 校验 | 全项目、scripts、CI | PM | 生效 |
| [CR-20261201-003](2026/CR-20261201-003-github-branch-protection.md) | 2026-12-01 | v0.1.2 → v0.1.3 | chore | 创建 GitHub 私有仓库并配置 main 严格保护 | 远端、scripts | PM | 生效 |
| [CR-20261201-004](2026/CR-20261201-004-branch-protection-blocked.md) | 2026-12-01 | v0.1.3 → v0.1.4 | fix | 保护受账号计划限制未生效，修正脚本并记录处置 | scripts | PM | 生效 |
| [CR-20261201-005](2026/CR-20261201-005-backend-skeleton.md) | 2026-12-01 | v0.1.4 → v0.2.0 | feat | 落地后端骨架与文档解析最小闭环 | src、tests、CI | A | 生效 |
| [CR-20261201-006](2026/CR-20261201-006-auth-rbac-rules.md) | 2026-12-01 | v0.2.0 → v0.3.0 | feat | 认证与 RBAC、Alembic、PG/RLS、规则引擎 | src、alembic、deploy、tests | A | 生效 |
| [CR-20261201-007](2026/CR-20261201-007-web-console.md) | 2026-12-01 | v0.3.0 → v0.4.0 | feat | 前端控制台三页与设计规范落地 | apps/web、docs/design、src | C | 生效 |
| [CR-20261201-008](2026/CR-20261201-008-impeccable-gate.md) | 2026-12-01 | v0.4.0 → v0.4.1 | fix | 接入 Impeccable 设计规则门禁并修复检出项 | apps/web、CI、DESIGN.md | C | 生效 |
| [CR-20261201-009](2026/CR-20261201-009-rules-review-report.md) | 2026-12-01 | v0.4.1 → v0.5.0 | feat | 规则库扩至 33 条、风险复核与报告导出 | src/idca、apps/web、alembic | A、C | 生效 |
| [CR-20261201-010](2026/CR-20261201-010-semantic-channel.md) | 2026-12-01 | v0.5.0 → v0.6.0 | feat | LLM 语义通道与双通道冲突处理 | src/idca/llm、reviews、apps/web | A | 生效 |
| [CR-20261201-011](2026/CR-20261201-011-eval-plan.md) | 2026-12-01 | v0.6.0 → v0.6.1 | docs | 金标集评测方案：数据集、指标与发布门槛 | docs/eval | A | 生效 |
| [CR-20261201-012](2026/CR-20261201-012-dev-eval.md) | 2026-12-01 | v0.6.1 → v0.7.0 | feat | dev 金标集最小闭环，首轮 P=0.80 / R=0.87 | eval | A | 生效 |
| [CR-20261201-013](2026/CR-20261201-013-document-profile.md) | 2026-12-01 | v0.7.0 → v0.8.0 | feat | 文档画像与规则适用性收敛，输出量降 6% | src/idca、alembic | A | 生效 |
| [CR-20261201-014](2026/CR-20261201-014-vocabulary.md) | 2026-12-01 | v0.8.0 → v0.8.1 | fix | 规则词表同义扩展，dev 复测 P=1.0 / R=0.957 | src/idca/rules | A | 生效 |
| [CR-20261201-015](2026/CR-20261201-015-sealed-test.md) | 2026-12-01 | v0.8.1 → v0.8.2 | test | 封存 test 集，泛化验证 P=0.762 / R=0.80 | eval | A | 生效 |
| [CR-20261201-016](2026/CR-20261201-016-matching-engine.md) | 2026-12-01 | v0.8.2 → v0.9.0 | feat | 匹配引擎升级：邻近匹配与正则匹配 | src/idca/rules | A | 生效 |
| [CR-20261201-017](2026/CR-20261201-017-test-v2.md) | 2026-12-01 | v0.9.0 → v0.9.1 | test | test-v2 封存验证 P=0.833，暴露画像与规则失配 | eval | A | 生效 |
| [CR-20261201-018](2026/CR-20261201-018-trait-derivation.md) | 2026-12-01 | v0.9.1 → v0.10.0 | refactor | 画像词表由规则反向推导，消除两侧漂移 | src/idca、tests | A | 生效 |
| [CR-20261201-019](2026/CR-20261201-019-next-steps.md) | 2026-12-01 | v0.10.0 → v0.10.1 | docs | 下一步执行清单（P0–P2 与验收标准） | docs | A | 生效 |
| [CR-20261201-020](2026/CR-20261201-020-p0-fixes.md) | 2026-12-01 | v0.10.1 → v0.10.2 | fix | P0 三项缺陷修复：词表统一、漏词、目的具体性 | src/idca/rules | A | 生效 |
| [CR-20261201-021](2026/CR-20261201-021-test-v3-sealed-eval.md) | 2026-12-01 | v0.10.2 → v0.11.0 | test | test-v3 封存评测：P=0.935 / R=0.915，高风险 0.857 未达标 | eval | A | 生效 |
| [CR-20261201-022](2026/CR-20261201-022-high-risk-calibration.md) | 2026-12-01 | v0.11.0 → v0.11.1 | fix | 高风险校准：敏感信息同义词门控、权利条款删除歧义，test-v4 高风险召回 1.0 | src/idca/rules、eval | A | 生效 |
| [CR-20261201-023](2026/CR-20261201-023-fragment-scope.md) | 2026-12-01 | v0.11.1 → v0.12.0 | feat | 文档完整性判定与片段审查拆分，dev 主清单 155→43 条 | src/idca/knowledge、domains/reviews、eval | A | 生效 |
| [CR-20261201-024](2026/CR-20261201-024-ci-lint-fix.md) | 2026-12-01 | v0.12.0 → v0.12.1 | fix | 修正评测报告长行触发 CI E501 | eval | A | 生效 |
| [CR-20261201-025](2026/CR-20261201-025-negation-scope.md) | 2026-12-01 | v0.12.1 → v0.13.0 | feat | DSL 新增 negated 谓词，23-001 不再依赖否定短语枚举 | src/idca/rules | A | 生效 |
| [CR-20261201-026](2026/CR-20261201-026-test-v5-benchmark.md) | 2026-12-01 | v0.13.0 → v0.13.1 | test | test-v5 完整基准：P=0.955 / R=0.955，高风险 0.938 未达标 | eval | A | 生效 |
| [CR-20261201-027](2026/CR-20261201-027-purpose-specificity.md) | 2026-12-01 | v0.13.1 → v0.13.2 | fix | 17-001 增加目的空泛判据，test-v6 定向召回 0.75 | src/idca/rules | A | 生效 |
| [CR-20261201-028](2026/CR-20261201-028-synonyms.md) | 2026-12-01 | v0.13.2 → v0.13.3 | fix | 补齐 test-v5 暴露的 4 处同义词（19/23/38/24-003） | src/idca/rules | A | 生效 |
| [CR-20261201-029](2026/CR-20261201-029-contact-criterion.md) | 2026-12-01 | v0.13.3 → v0.13.4 | fix | 17-002 收紧「客服」关键词，改为词表 + 真实号码双条件 | src/idca/rules | A | 生效 |
| [CR-20261201-030](2026/CR-20261201-030-test-v7-benchmark.md) | 2026-12-01 | v0.13.4 → v0.13.5 | test | test-v7 完整基准：P=1.000 / R=0.972，高风险 0.947 仍差 1 条 | eval | A | 生效 |
| [CR-20261201-031](2026/CR-20261201-031-idcard-synonym.md) | 2026-12-01 | v0.13.5 → v0.13.6 | fix | 30-001 触发词补「身份证」 | src/idca/rules | A | 生效 |
| [CR-20261201-032](2026/CR-20261201-032-review-list-ui.md) | 2026-12-01 | v0.13.6 → v0.14.0 | feat | 工作台补审查记录列表，规则集版本改为实时读取 | apps/web | A | 生效 |
| [CR-20261201-033](2026/CR-20261201-033-review-list-pagination.md) | 2026-12-01 | v0.14.0 → v0.15.0 | feat | 审查列表改轻量接口 + 分页，响应结构破坏性变更 | src/idca、apps/web | A | 生效 |
| [CR-20261202-034](2026/CR-20261202-034-evidence-gap-grouping.md) | 2026-12-02 | v0.15.0 → v0.16.0 | feat | 审查结论按证据类与覆盖缺口分组，口径收敛到后端 | src/idca、apps/web | A | 生效 |
| [CR-20261202-035](2026/CR-20261202-035-declared-scope.md) | 2026-12-02 | v0.16.0 → v0.17.0 | feat | 上传时声明全文/片段，缺口结论区分「仅供参考」与「确实缺失」 | src/idca、alembic、apps/web | A | 生效 |
| [CR-20261202-036](2026/CR-20261202-036-review-async.md) | 2026-12-02 | v0.17.0 → v0.18.0 | feat | 审查改后台异步执行，前端轮询进度并回显失败原因 | src/idca、apps/web、eval、tests | A | 生效 |
| [CR-20261202-037](2026/CR-20261202-037-auth-cookie.md) | 2026-12-02 | v0.18.0 → v0.19.0 | feat | 令牌改 httpOnly Cookie，新增刷新与登出接口 | src/idca、apps/web | A | 生效 |
| [CR-20261202-038](2026/CR-20261202-038-login-lockout.md) | 2026-12-02 | v0.19.0 → v0.20.0 | feat | 登录失败锁定与刷新令牌吊销（jti 黑名单 + 轮换） | src/idca、alembic、tests | A | 生效 |
| [CR-20261202-039](2026/CR-20261202-039-robust-set.md) | 2026-12-02 | v0.20.0 → v0.20.1 | test | 新增 robust-1 同义改写封存集，首跑精确率 0.000 暴露关键词判定脆弱面 | eval、docs | A | 生效 |
| [CR-20261202-040](2026/CR-20261202-040-robust-fix.md) | 2026-12-02 | v0.20.1 → v0.20.2 | fix | 修 17-003/19-001/44-001/51-001 四条高频误报，robust-2 误报 30→5 | src/idca/rules、eval、tests | A | 生效 |
| [CR-20261202-041](2026/CR-20261202-041-robust3-fix.md) | 2026-12-02 | v0.20.2 → v0.20.3 | fix | 修 15-001/39-001/48-001/50-001 四条对照组误报，robust-3 误报 9→0 且违规 7/7 仍命中 | src/idca/rules、eval、tests | A | 生效 |
| [CR-20261202-042](2026/CR-20261202-042-robust4-tighten.md) | 2026-12-02 | v0.20.3 → v0.20.4 | fix | 15-001/50-001 加否决正则，robust-4 漏判 3→0（R 0.400→1.000） | src/idca/rules、eval、tests | A | 生效 |
| [CR-20261202-043](2026/CR-20261202-043-unless-dsl.md) | 2026-12-02 | v0.20.4 → v0.21.0 | feat+fix | DSL 新增 unless 否决谓词，补齐四类漏判，robust-5 召回 0.000→1.000 | src/idca/rules、eval、tests | A | 生效 |
| [CR-20261202-044](2026/CR-20261202-044-robust6-cross-sentence.md) | 2026-12-02 | v0.21.0 → v0.21.1 | fix+docs | 补跨句与后置否决，robust-6 召回 0.000→1.000；新建规则 DSL 语法文档 | src/idca/rules、docs/rules、eval、tests | A | 生效 |
| [CR-20261202-045](2026/CR-20261202-045-rules-doc-index.md) | 2026-12-02 | v0.21.1 → v0.21.2 | docs+fix | 语法文档补画像与语义章节，建 docs 索引，词表抽取补 unless 分支 | src/idca/knowledge、docs、tests | A | 生效 |
| [CR-20261202-046](2026/CR-20261202-046-audit-log.md) | 2026-12-02 | v0.21.2 → v0.22.0 | feat | 新增认证审计日志：登录成功/失败、账号锁定、登出、令牌吊销 | src/idca/platform、domains/auth、api/routers、alembic、tests | A | 生效 |
| [CR-20261202-047](2026/CR-20261202-047-review-job-queue.md) | 2026-12-02 | v0.22.0 → v0.23.0 | feat | 审查改任务表 + 进程内 worker，启动回收中断任务，单任务超时判定失败 | src/idca/domains/reviews、api、platform、alembic、tests | A | 生效 |
| [CR-20261202-048](2026/CR-20261202-048-audit-log-query.md) | 2026-12-02 | v0.23.0 → v0.24.0 | feat | 新增审计日志查询接口与只读页面，支持事件/操作者/时间范围过滤与分页 | src/idca/api、platform、apps/web、tests | A | 生效 |
| [CR-20261202-049](2026/CR-20261202-049-audit-coverage.md) | 2026-12-02 | v0.24.0 → v0.25.0 | feat | 审计覆盖面扩展：文档上传、审查创建、复核决策留痕并接入筛选 | src/idca/api、platform、apps/web、tests | A | 生效 |
| [CR-20261202-050](2026/CR-20261202-050-audit-retention.md) | 2026-12-02 | v0.25.0 → v0.26.0 | feat | 审计留存清理脚本、CSV 导出与受信代理真实客户端 IP | src/idca/platform、api、scripts、apps/web、tests | A | 生效 |
| [CR-20261202-051](2026/CR-20261202-051-container-rls-design.md) | 2026-12-02 | v0.26.0 → v0.27.0 | feat | API/前端容器化、Postgres RLS 验证与登录态 CDP 设计扫描 | deploy、apps/web、scripts、tests、CI、docs/design | A | 生效 |
| [CR-20261202-052](2026/CR-20261202-052-batch-review.md) | 2026-12-02 | v0.27.0 → v0.28.0 | feat | 审查详情按类别筛选与批量复核，新增批量决策接口与审计事件 | src/idca/api、domains/reviews、apps/web、tests | A | 生效 |
| [CR-20261202-053](2026/CR-20261202-053-report-batch-filters.md) | 2026-12-02 | v0.28.0 → v0.29.0 | feat | 三套报告模板与抬头配置、严重度/状态组合筛选、批量审查与进度看板 | src/idca/domains/reviews、api、platform、apps/web、tests | A | 生效 |
| [CR-20261202-054](2026/CR-20261202-054-rls-migration-fix.md) | 2026-12-02 | v0.29.0 → v0.29.1 | fix | 修正 RLS 策略 varchar/uuid 运算符错误与 design 任务缺迁移步骤，临时 PG 验证 4 项用例通过 | alembic、.github/workflows、docs | A | 生效 |
| [CR-20261202-055](2026/CR-20261202-055-review-retry-queue.md) | 2026-12-02 | v0.29.1 → v0.30.0 | feat | 审查任务状态透出（排队/尝试次数）与失败重试，看板新增排队深度 | src/idca/domains/reviews、api、platform、apps/web、tests | A | 生效 |
| [CR-20261202-056](2026/CR-20261202-056-review-queue-metrics.md) | 2026-12-02 | v0.30.0 → v0.31.0 | feat | 队列等待/吞吐指标与失败自动退避重排，新增 review_jobs.next_run_at | src/idca/domains/reviews、api、platform、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-057](2026/CR-20261202-057-tenant-report-settings.md) | 2026-12-02 | v0.31.0 → v0.32.0 | feat | 报告抬头与默认模板按租户配置，新增 tenant_settings 与设置页 | src/idca/domains/settings、api、platform、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-058](2026/CR-20261202-058-review-queue-lease.md) | 2026-12-02 | v0.32.0 → v0.33.0 | feat | 审查任务租约：CAS 领取、心跳续租、过期回收接入退避重排，新增清理脚本 | src/idca/domains/reviews、platform、alembic、scripts、tests | A | 生效 |
| [CR-20261202-059](2026/CR-20261202-059-report-export-audit-branding.md) | 2026-12-02 | v0.33.0 → v0.34.0 | feat | 报告导出写审计，租户可分别配置三套模板的标题与保密声明 | src/idca/domains/settings、api、platform、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-060](2026/CR-20261202-060-report-metrics-review-retention.md) | 2026-12-02 | v0.34.0 → v0.35.0 | feat | 报告导出次数/模板分布指标，审查留存清理脚本与配置（默认关闭） | src/idca/domains/reviews、platform、api、scripts、apps/web、tests | A | 生效 |
| [CR-20261202-061](2026/CR-20261202-061-data-assets-classification.md) | 2026-12-02 | v0.35.0 → v0.36.0 | feat | 数据资产分类分级起步：CSV 元数据导入、13 条敏感识别、五档分级与人工确认 | src/idca/domains/assets、knowledge、api、platform、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-062](2026/CR-20261202-062-asset-connectors-data-map.md) | 2026-12-02 | v0.36.0 → v0.37.0 | feat | 数据源连接器（PostgreSQL/SQLite，DSN 走环境变量）与数据地图两级热力视图 | src/idca/domains/assets、api、platform、alembic、apps/web、tests、CI | A | 生效 |
| [CR-20261202-063](2026/CR-20261202-063-mysql-connector.md) | 2026-12-02 | v0.37.0 → v0.38.0 | feat | 新增 MySQL 连接器（aiomysql + cryptography），CI 用 mysql:8.0 服务验证 | src/idca/domains/assets、api、apps/web、tests、CI、pyproject | A | 生效 |
| [CR-20261202-064](2026/CR-20261202-064-asset-ledger-batch-review.md) | 2026-12-02 | v0.38.0 → v0.39.0 | feat | 分级台账 CSV 导出与字段批量确认（1–100 条整批事务），补导出/批量审计 | src/idca/domains/assets、api、apps/web、tests | A | 生效 |
| [CR-20261202-065](2026/CR-20261202-065-sample-masking-excel-ledger.md) | 2026-12-02 | v0.39.0 → v0.40.0 | feat | 样例值入库前脱敏，台账导出新增 Excel（冻结表头/筛选/列宽） | src/idca/domains/assets、api、apps/web、tests、pyproject | A | 生效 |
| [CR-20261202-066](2026/CR-20261202-066-asset-ledger-pagination-heatmap.md) | 2026-12-02 | v0.40.0 → v0.41.0 | feat | 台账服务端分页与资产过滤，数据地图增加字段级热力（上限 2000） | src/idca/domains/assets、api、apps/web、tests | A | 生效 |
| [CR-20261202-067](2026/CR-20261202-067-asset-scheduled-incremental-sync.md) | 2026-12-02 | v0.41.0 → v0.42.0 | feat | 数据源按表结构指纹增量同步、远端删除清理与进程内定时同步 worker | src/idca/domains/assets、api、platform、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-068](2026/CR-20261202-068-classification-matrix-switch.md) | 2026-12-02 | v0.42.0 → v0.43.0 | feat | 三套内置分级矩阵模板、租户级切换、全量同步刷新与设置页矩阵区块 | src/idca/knowledge、domains/settings、domains/assets、api、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-069](2026/CR-20261202-069-full-sync-after-matrix-script.md) | 2026-12-02 | v0.43.0 → v0.44.0 | feat | 矩阵切换后按租户/数据源批量全量同步的运维脚本与 dry-run | src/idca/domains/assets、scripts、tests | A | 生效 |
| [CR-20261202-070](2026/CR-20261202-070-db-schema-preflight.md) | 2026-12-02 | v0.44.0 → v0.44.1 | fix | 库缺表前置校验：API 启动与运维脚本给出中文修复指引，退出码 2 | src/idca/platform、api、scripts、tests | A | 生效 |
| [CR-20261202-071](2026/CR-20261202-071-sync-history-alerts.md) | 2026-12-02 | v0.44.1 → v0.45.0 | feat | 数据源同步历史（迁移 0021）、连续失败计数、告警接口与页面提示 | src/idca/domains/assets、api、platform、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-072](2026/CR-20261202-072-sync-history-retention.md) | 2026-12-02 | v0.45.0 → v0.46.0 | feat | 同步历史保留期配置与清理脚本（默认 90 天，dry-run 与缺表前置校验） | src/idca/domains/assets、platform、scripts、tests | A | 生效 |
| [CR-20261202-073](2026/CR-20261202-073-sync-backoff-alert-threshold.md) | 2026-12-02 | v0.46.0 → v0.47.0 | feat | 连续失败按 2 倍退避并封顶，告警阈值可配并透出下次重试时间 | src/idca/domains/assets、api、platform、apps/web、tests | A | 生效 |
| [CR-20261202-074](2026/CR-20261202-074-alert-webhook-ack.md) | 2026-12-02 | v0.47.0 → v0.48.0 | feat | 告警 Webhook 跨阈值/恢复通知，确认与静默（迁移 0022） | src/idca/domains/assets、api、platform、alembic、apps/web、tests | A | 生效 |
| [CR-20261202-075](2026/CR-20261202-075-sample-remask-script.md) | 2026-12-02 | v0.48.0 → v0.49.0 | feat | 历史字段样例一次性脱敏脚本（dry-run、租户可选、幂等） | src/idca/domains/assets、scripts、tests | A | 生效 |
| [CR-20261202-076](2026/CR-20261202-076-highrisk-recheck-17-001.md) | 2026-12-02 | v0.49.0 → v0.49.1 | fix | test-v7 高风险复测 0.947，robust-7 复现并修 17-001 空泛目的近义词，规则集 2026.12.14 | src/idca/rules、eval、docs、tests | A | 生效 |
| [CR-20261202-077](2026/CR-20261202-077-semantic-model-eval.md) | 2026-12-02 | v0.49.1 → v0.49.2 | test | 语义通道真实模型评测：semantic-1 定向集召回 0→0.833，17-001 抖动与冲突率超标 | eval、docs | A | 生效 |
| [CR-20261202-078](2026/CR-20261202-078-semantic-prompt-v2.md) | 2026-12-02 | v0.49.2 → v0.49.3 | fix | 语义 Prompt v2：17-001 具体性判据，定向集 4/4 全对、dev 零误报 | src/idca/llm、eval、docs、tests | A | 生效 |
| [CR-20261202-079](2026/CR-20261202-079-semantic-v3-test-v8.md) | 2026-12-02 | v0.49.3 → v0.49.4 | fix | 语义 v3 条件规则适用性，冲突率 31.9%→5.9%；新增 test-v8 封存复核 P=0.875/R=1.0 | src/idca/llm、eval、docs、tests | A | 生效 |
| [CR-20261202-080](2026/CR-20261202-080-17-001-convergence-test-v9.md) | 2026-12-02 | v0.49.4 → v0.49.5 | fix | 17-001 对象词表与 Prompt v4 收敛误报；test-v9 扩集双遍标注 Kappa 0.954 | src/idca/rules、llm、eval、docs、tests | A | 生效 |
| [CR-20261203-081](2026/CR-20261203-081-45-001-23-001-dev-3.md) | 2026-12-03 | v0.49.5 → v0.49.6 | fix | 45-001 可携带权词表与 23-001 单独同意判据修复；新增 dev-3 开发集，规则通道 P/R 1.000 | src/idca/rules、eval、docs | A | 生效 |
| [CR-20261203-082](2026/CR-20261203-082-report-export-trend-alert.md) | 2026-12-03 | v0.49.6 → v0.50.0 | feat | 审查统计新增近 7 天导出趋势与导出量告警，工作台补趋势条与告警条 | src/idca/domains/reviews、api、platform、apps/web、tests | A | 生效 |
| [CR-20261203-083](2026/CR-20261203-083-review-archive-before-purge.md) | 2026-12-03 | v0.50.0 → v0.51.0 | feat | 审查留存清理改为先归档 NDJSON 再删除，归档失败不删任何记录 | src/idca/domains/reviews、platform、scripts、tests | A | 生效 |
| [CR-20261203-084](2026/CR-20261203-084-audit-read-export-trace.md) | 2026-12-03 | v0.51.0 → v0.52.0 | feat | 审计流水查询与 CSV 导出各新增一条留痕事件，前端补事件筛选 | src/idca/api、apps/web、tests | A | 生效 |
| [CR-20261203-085](2026/CR-20261203-085-finding-decision-history.md) | 2026-12-03 | v0.52.0 → v0.53.0 | feat | 新增复核决策历史表与审查页时间线，重跑不覆盖历史；迁移 0023 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261203-086](2026/CR-20261203-086-review-archive-gzip-manifest-audit.md) | 2026-12-03 | v0.53.0 → v0.54.0 | feat | 审查归档按租户拆 gzip、附 SHA-256 清单，清理写 `reviews_purged` 审计 | src/idca/domains/reviews、scripts、apps/web、tests | A | 生效 |
| [CR-20261203-087](2026/CR-20261203-087-classification-rules-version.md) | 2026-12-03 | v0.54.0 → v0.55.0 | feat | 分级结果记录矩阵与版本快照，租户可维护 20 条自定义识别规则；迁移 0024 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261203-088](2026/CR-20261203-088-archive-crypto-sign-deliver.md) | 2026-12-03 | v0.55.0 → v0.56.0 | feat | 归档 AES 加密、清单 HMAC 签名、HTTP 投递与进程内清理调度 | src/idca/domains/reviews、platform、api、scripts、tests | A | 生效 |
| [CR-20261203-089](2026/CR-20261203-089-decision-history-restore.md) | 2026-12-03 | v0.56.0 → v0.57.0 | feat | 复核历史服务端分页与恢复到某条历史结论，追加恢复记录并写审计；迁移 0025 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261203-090](2026/CR-20261203-090-classification-rule-form-history.md) | 2026-12-03 | v0.57.0 → v0.58.0 | feat | 自定义分级规则改表单化编辑，保存时按变更追加版本快照；迁移 0026 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261203-091](2026/CR-20261203-091-audit-same-second-order.md) | 2026-12-03 | v0.58.0 → v0.58.1 | fix | 审计流水写入补微秒时间戳，修复同一秒内排序不稳定 | src/idca/platform、tests | A | 生效 |
| [CR-20261203-092](2026/CR-20261203-092-23-001-semantic-recheck.md) | 2026-12-03 | v0.58.1 → v0.58.2 | test | 23-001 语义判据真机复测（dev-3，deepseek-v4.1-flash）：d3-06 不再误报、d3-08/09 仍判违反 | eval、docs | A | 生效 |
| [CR-20261203-093](2026/CR-20261203-093-version-sync-eval-fallback.md) | 2026-12-03 | v0.58.2 → v0.58.3 | fix | 同步 `__version__` 到 0.58.3，评测报告代码版本在无 git 时回落到包版本 | src/idca、eval | A | 生效 |
| [CR-20261203-094](2026/CR-20261203-094-classification-rule-toggle-test-restore.md) | 2026-12-03 | v0.58.3 → v0.59.0 | feat | 自定义规则单条启停、命中测试与恢复到某一版；恢复写审计并追加新版本 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261203-095](2026/CR-20261203-095-archive-kms-delivery-s3.md) | 2026-12-03 | v0.59.0 → v0.60.0 | feat | 归档密钥环/KMS 托管、逐文件投递记录表与 S3 SigV4；迁移 0027 | src/idca、alembic、scripts、tests | A | 生效 |
| [CR-20261203-096](2026/CR-20261203-096-archive-retention-retry.md) | 2026-12-03 | v0.60.0 → v0.61.0 | feat | 归档文件与投递记录留存清理、失败投递重试三个运维脚本 | src/idca/domains/reviews、scripts、tests | A | 生效 |
| [CR-20261203-097](2026/CR-20261203-097-dev3-conflict-review.md) | 2026-12-03 | v0.61.0 → v0.61.1 | fix | dev-3 冲突复核：17-001 认服务级目的、29-001 补体检；dev-4 验证 P/R 1.000 | src/idca/rules、eval | A | 生效 |
| [CR-20261203-098](2026/CR-20261203-098-dev5-44-001-partial-rights.md) | 2026-12-03 | v0.61.1 → v0.61.2 | fix | 44-001 补部分权利缺失样本，确认语义判据过严并放宽；dev-5 P/R 1.000，dev-3 冲突 2 → 1 | src/idca/rules、eval | A | 生效 |
| [CR-20261203-099](2026/CR-20261203-099-c2-law-library-search.md) | 2026-12-03 | v0.61.2 → v0.62.0 | feat | C2 法规库与条文检索：个保法 30 条语料、检索/详情/法规清单接口与导入脚本；迁移 0028 | src/idca、alembic、knowledge、scripts、tests | A | 生效 |
| [CR-20261203-100](2026/CR-20261203-100-c2-law-qa.md) | 2026-12-03 | v0.62.0 → v0.63.0 | feat | C2 单轮法规问答：检索召回 + 引用校验 + 拒答，真机冒烟通过 | src/idca、tests | A | 生效 |
| [CR-20261203-101](2026/CR-20261203-101-s3-lifecycle-object-lock-replication.md) | 2026-12-03 | v0.63.0 → v0.65.0 | feat | S3 桶生命周期、对象锁保留期与跨区复制脚本；SigV4 支持桶子资源签名 | src/idca、scripts、tests | A | 生效 |
| [CR-20261203-102](2026/CR-20261203-102-c4-dpia.md) | 2026-12-03 | v0.64.0 → v0.65.0 | feat | C4 DPIA：场景问卷、确定性评分、风险结论与 Markdown 报告；迁移 0029 | src/idca、alembic、knowledge、tests | A | 生效 |
| [CR-20261203-103](2026/CR-20261203-103-c4-incident-response.md) | 2026-12-03 | v0.65.0 → v0.66.0 | feat | C4 事件响应：登记、通知义务判定、72h 时限与报送草稿；迁移 0030 | src/idca、alembic、tests | A | 生效 |
| [CR-20261203-104](2026/CR-20261203-104-c2-law-ui.md) | 2026-12-03 | v0.66.0 → v0.67.0 | feat | C2 法规检索与问答页面；修复问句召回被高频词主导的排序缺陷 | apps/web、src/idca/domains/law、tests | A | 生效 |
| [CR-20261203-105](2026/CR-20261203-105-c4-pages.md) | 2026-12-03 | v0.67.0 → v0.68.0 | feat | C4 影响评估与安全事件页面；修复 DPIA 问卷重复选项键 | apps/web、knowledge/dpia | A | 生效 |
| [CR-20261203-106](2026/CR-20261203-106-c4-remediation.md) | 2026-12-03 | v0.68.0 → v0.69.0 | feat | C4 整改闭环：五状态流转、复验意见、逾期统计与页面；迁移 0031 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261203-107](2026/CR-20261203-107-law-corpus-updates.md) | 2026-12-03 | v0.69.0 → v0.70.0 | feat | 法规语料更新流水线：差异比对、影响规则提示、提交/应用分离与 `/law` 区块；迁移 0032 | src/idca、alembic、apps/web、scripts、tests | A | 生效 |
| [CR-20261203-108](2026/CR-20261203-108-law-source-watch.md) | 2026-12-03 | v0.70.0 → v0.71.0 | feat | 法规来源变更监听：定时抓取、指纹比对、变化/失败状态与确认，进程内巡检与脚本；迁移 0033 | src/idca、alembic、apps/web、scripts、tests | A | 生效 |
| [CR-20261203-109](2026/CR-20261203-109-remediation-approvals.md) | 2026-12-03 | v0.71.0 → v0.72.0 | feat | 整改审批会签：逐人结论与通过阈值、非会签人 403、到期提醒与超期升级巡检；迁移 0034 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261204-110](2026/CR-20261204-110-law-update-approvals.md) | 2026-12-04 | v0.72.0 → v0.73.0 | feat | 法规更新单会签、正文差异预览、应用前快照与一键回滚；迁移 0035 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261204-111](2026/CR-20261204-111-remediation-alert-webhook.md) | 2026-12-04 | v0.73.0 → v0.74.0 | feat | 整改提醒/升级接入 Webhook 通知，可配超时与接收人，成功/失败写审计 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-112](2026/CR-20261204-112-law-watch-backoff-alerts.md) | 2026-12-04 | v0.74.0 → v0.75.0 | feat | 法规来源监听失败退避与 Webhook 告警，来源响应补下次检查时间 | src/idca、apps/web、scripts、tests | A | 生效 |
| [CR-20261204-113](2026/CR-20261204-113-remediation-attachments.md) | 2026-12-04 | v0.75.0 → v0.76.0 | feat | 整改任务附件上传/下载/删除，详情回显与审计，迁移 0036 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261204-114](2026/CR-20261204-114-alert-deliveries.md) | 2026-12-04 | v0.76.0 → v0.77.0 | feat | 通知投递记录、指数退避重试与重投脚本，迁移 0037 | src/idca、alembic、scripts、apps/web、tests | A | 生效 |
| [CR-20261204-115](2026/CR-20261204-115-law-source-segments.md) | 2026-12-04 | v0.77.0 → v0.78.0 | feat | 法规来源段落级指纹与受影响条号展示，迁移 0038 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261204-116](2026/CR-20261204-116-dpia-docx-report.md) | 2026-12-04 | v0.78.0 → v0.79.0 | feat | DPIA 评估报告 Word 导出，接口补 format 与审计格式 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-117](2026/CR-20261204-117-remediation-transfer.md) | 2026-12-04 | v0.79.0 → v0.80.0 | feat | 整改任务转派与期限调整，时间线事件与审计 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-118](2026/CR-20261204-118-law-qa-history.md) | 2026-12-04 | v0.80.0 → v0.81.0 | feat | 法规问答历史持久化、列表/详情与报告导出，迁移 0039 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261204-119](2026/CR-20261204-119-remediation-reopen.md) | 2026-12-04 | v0.81.0 → v0.82.0 | feat | 整改任务重开（closed → open），理由必填并重置提醒标记 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-120](2026/CR-20261204-120-alert-delivery-console.md) | 2026-12-04 | v0.82.0 → v0.83.0 | feat | 通知投递记录查询接口与页面、单条手动重投 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-121](2026/CR-20261204-121-asset-alert-delivery.md) | 2026-12-04 | v0.83.0 → v0.84.0 | feat | 数据源同步告警接入统一投递记录与自动重试 | src/idca、tests | A | 生效 |
| [CR-20261204-122](2026/CR-20261204-122-alert-delivery-purge.md) | 2026-12-04 | v0.84.0 → v0.85.0 | feat | 投递记录留存清理脚本（只清已送达，含预演与审计） | src/idca、scripts、tests | A | 生效 |
| [CR-20261204-123](2026/CR-20261204-123-delivery-time-filter.md) | 2026-12-04 | v0.85.0 → v0.86.0 | feat | 投递记录按时间范围过滤（接口与页面日期筛选） | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-124](2026/CR-20261204-124-remediation-attachment-quota.md) | 2026-12-04 | v0.86.0 → v0.87.0 | feat | 整改附件租户总空间配额（默认 500 MB，可配置） | src/idca、tests | A | 生效 |
| [CR-20261204-125](2026/CR-20261204-125-dpia-docx-branding.md) | 2026-12-04 | v0.87.0 → v0.88.0 | feat | DPIA Word 报告接入租户抬头与保密声明页眉 | src/idca、tests | A | 生效 |
| [CR-20261204-126](2026/CR-20261204-126-law-qa-filters.md) | 2026-12-04 | v0.88.0 → v0.89.0 | feat | 法规问答记录按状态/法规/关键词筛选（接口与页面） | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-127](2026/CR-20261204-127-law-qa-purge.md) | 2026-12-04 | v0.89.0 → v0.90.0 | feat | 法规问答记录留存清理脚本（默认 180 天，含预演与审计） | src/idca、scripts、tests | A | 生效 |
| [CR-20261204-128](2026/CR-20261204-128-remediation-attachment-limit.md) | 2026-12-04 | v0.90.0 → v0.91.0 | feat | 单任务整改附件数量上限（默认 20，可配置） | src/idca、tests | A | 生效 |
| [CR-20261204-129](2026/CR-20261204-129-data-map-export.md) | 2026-12-04 | v0.91.0 → v0.92.0 | feat | 数据地图导出 CSV / Excel（含敏感占比与审计） | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-130](2026/CR-20261204-130-law-qa-feedback.md) | 2026-12-04 | v0.92.0 → v0.93.0 | feat | 法规问答记录有用/没用反馈（迁移 0040，接口与页面） | src/idca、apps/web、alembic、tests | A | 生效 |
| [CR-20261204-131](2026/CR-20261204-131-law-qa-feedback-stats.md) | 2026-12-04 | v0.93.0 → v0.94.0 | feat | 法规问答反馈统计（整体与按法规好评率，接口与页面） | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-132](2026/CR-20261204-132-remediation-auto-approvers.md) | 2026-12-04 | v0.94.0 → v0.95.0 | feat | 整改按严重程度自动带出会签人（配置 + 创建回退） | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-133](2026/CR-20261204-133-remediation-email-channel.md) | 2026-12-04 | v0.95.0 → v0.96.0 | feat | 整改告警邮件通道（SMTP，投递记录与按通道重投） | src/idca、tests、.env.example | A | 生效 |
| [CR-20261204-134](2026/CR-20261204-134-law-watch-auto-draft.md) | 2026-12-04 | v0.96.0 → v0.97.0 | feat | 法规来源变化自动生成待审更新单（默认关闭、只建单不应用、指纹去重） | src/idca、apps/web、alembic、scripts、tests、.env.example | A | 生效 |
| [CR-20261204-135](2026/CR-20261204-135-law-watch-email-channel.md) | 2026-12-04 | v0.97.0 → v0.98.0 | feat | 法规来源告警邮件通道（Webhook 与邮件并存，按通道落投递记录可重投） | src/idca、tests、.env.example | A | 生效 |
| [CR-20261204-136](2026/CR-20261204-136-law-source-changes.md) | 2026-12-04 | v0.98.0 → v0.99.0 | feat | 法规来源变化历史表与接口、确认留痕与页面展开；迁移 0042 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261204-137](2026/CR-20261204-137-law-source-changes-retention.md) | 2026-12-04 | v0.99.0 → v0.100.0 | feat | 来源变化历史留存清理（只删过期已确认记录，脚本 + 配置 + 审计） | src/idca、scripts、tests、.env.example | A | 生效 |
| [CR-20261204-138](2026/CR-20261204-138-law-source-changes-filter.md) | 2026-12-04 | v0.100.0 → v0.101.0 | feat | 来源变化历史按确认状态/时间筛选与待确认计数，页面三档筛选 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-139](2026/CR-20261204-139-law-watch-backoff-jitter.md) | 2026-12-04 | v0.101.0 → v0.102.0 | feat | 来源抓取失败退避加入确定性抖动（比例为配置，默认 0.1、0 关闭） | src/idca、tests、.env.example | A | 生效 |
| [CR-20261204-140](2026/CR-20261204-140-asset-sync-backoff-jitter.md) | 2026-12-04 | v0.102.0 → v0.103.0 | feat | 数据源同步失败退避加入确定性抖动（同一算法与默认值，默认 0.1、0 关闭） | src/idca、tests、.env.example | A | 生效 |
| [CR-20261204-141](2026/CR-20261204-141-law-source-changes-batch-ack-time-filter.md) | 2026-12-04 | v0.103.0 → v0.104.0 | feat | 来源变化历史支持按所选批量确认与页面起止日期筛选（全部清空时来源回到正常） | src/idca、tests、apps/web | A | 生效 |
| [CR-20261204-142](2026/CR-20261204-142-watch-instance-stagger.md) | 2026-12-04 | v0.104.0 → v0.105.0 | feat | 三处进程内巡检支持多副本启动错峰（共用 `IDCA_WATCH_INSTANCE_INDEX/COUNT`，单副本行为不变） | src/idca、tests、.env.example | A | 生效 |
| [CR-20261204-143](2026/CR-20261204-143-auto-draft-merge-and-failure-alert.md) | 2026-12-04 | v0.105.0 → v0.106.0 | feat | 自动建单跨来源合并为一张待审草稿（冲突保留先到版本）；建单失败推 `law_source_draft_failed` 告警并落投递记录 | src/idca、tests | A | 生效 |
| [CR-20261204-144](2026/CR-20261204-144-law-source-word-diff.md) | 2026-12-04 | v0.106.0 → v0.107.0 | feat | 来源变化逐字差异：条文正文快照、字符级 diff 与页面并排展示；迁移 0043 | src/idca、alembic、apps/web、tests | A | 生效 |
| [CR-20261204-145](2026/CR-20261204-145-law-source-changes-paging.md) | 2026-12-04 | v0.107.0 → v0.108.0 | feat | 来源变化历史分页：每页 5 条、空页自动回退一页、筛选/时间窗/重开回到第一页 | apps/web、tests | A | 生效 |
| [CR-20261204-146](2026/CR-20261204-146-postgres-rls-verification.md) | 2026-12-04 | v0.108.0 → v0.109.0 | fix | PostgreSQL RLS 本机实测；修复版本列 VARCHAR(32) 容纳不下 33 字符 revision id 的 PG 迁移断点 | alembic、tests、CI | A | 生效 |
| [CR-20261204-147](2026/CR-20261204-147-web-container-finish.md) | 2026-12-04 | v0.109.0 → v0.110.0 | fix | web 镜像 NEXT_PUBLIC_* 构建参数修正、compose 静态校验脚本与 CI 镜像构建任务 | deploy、scripts、CI | A | 生效 |
| [CR-20261204-148](2026/CR-20261204-148-law-qa-prompt-stats.md) | 2026-12-04 | v0.110.0 → v0.111.0 | feat | 问答反馈统计支持时间范围与按 Prompt 版本分组；问答记录持久化 `prompt_version`（迁移 0044） | src/idca、apps/web、alembic、tests | A | 生效 |
| [CR-20261204-149](2026/CR-20261204-149-alert-delivery-batch-retry.md) | 2026-12-04 | v0.111.0 → v0.112.0 | feat | 投递详情（原始载荷与签名）与批量重投（先整批校验再发送，上限 20 条） | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-150](2026/CR-20261204-150-law-update-removed-references.md) | 2026-12-04 | v0.112.0 → v0.113.0 | feat | 删除条文引用检查：更新单标注仍被规则引用的删除条文，详情按租户现算问答引用 | src/idca、apps/web、tests | A | 生效 |
| [CR-20261204-151](2026/CR-20261204-151-external-blockers-plan.md) | 2026-12-04 | v0.113.0 → v0.113.1 | docs | 外部阻塞推进包：B1–B6 决策建议、排期重排草案、顾问入职材料与仓库治理步骤 | docs | A | 生效 |
| [CR-20261204-152](2026/CR-20261204-152-external-blockers-decisions.md) | 2026-12-04 | v0.113.1 → v0.113.2 | docs | 外部阻塞决策拍板：D1–D7 按推荐默认落地，回执表填写与实施顺序建议 | docs | A | 生效 |
| [CR-20261204-153](2026/CR-20261204-153-pipl-full-corpus.md) | 2026-12-04 | v0.113.2 → v0.114.0 | feat | PIPL 全文语料：30 条摘录 → 官方文本 74 条（双官方源核对），修正 3 处摘录出入，corpus_version 2026.12.2 | src/idca/knowledge、scripts、tests | A | 生效 |
| [CR-20261204-154](2026/CR-20261204-154-dsl-csl-corpus.md) | 2026-12-04 | v0.114.0 → v0.115.0 | feat | 数据安全法 55 条 + 网络安全法 81 条（2025 修正版）全文入库，内置语料扩为三部 210 条；导入脚本默认导入全部内置语料 | src/idca/knowledge、src/idca/domains、scripts、tests | A | 生效 |
| [CR-20261204-155](2026/CR-20261204-155-vllm-deploy.md) | 2026-12-04 | v0.115.0 → v0.116.0 | feat | vLLM 私有化部署脚本（D6）：compose 叠加层、操作手册与 D2 回归流程、端点自检（probe + CLI）、叠加文件静态校验入 CI | deploy/vllm、src/idca/llm、scripts、tests | A | 生效 |
| [CR-20261204-156](2026/CR-20261204-156-open-api-key.md) | 2026-12-04 | v0.116.0 → v0.117.0 | feat | 开放 API Key 与只读接口（D5 · M2 步骤）：api_keys 表与迁移 0045、Key 服务（SHA-256/只读白名单/上限）、`/open/v1` 四条只读路由、管理接口与 `apikey:manage` 权限码、接入文档 | src/idca/api、src/idca/domains/open_api、src/idca/platform、alembic、tests、docs | A | 生效 |
| [CR-20261204-157](2026/CR-20261204-157-report-placeholder-inventory.md) | 2026-12-04 | v0.117.0 → v0.117.1 | docs | 报告占位符与可配置项清单（D4 交付物）：三套模板结构、四项可配置项与回落链、占位符矩阵、法务验收核对表与已知限制 | docs | A | 生效 |
| [CR-20261204-158](2026/CR-20261204-158-law-qa-feedback-reason.md) | 2026-12-04 | v0.117.1 → v0.118.0 | feat | 问答差评原因分类：`feedback_reason` 列与迁移 0046、6 类原因枚举与 422 校验、`by_reason` 统计分组、审计 reason 字段、`/law` 页面原因下拉与分布展示 | src/idca、alembic、tests、apps/web | A | 生效 |
| [CR-20261204-159](2026/CR-20261204-159-dpia-pdf-export.md) | 2026-12-04 | v0.118.0 → v0.119.0 | feat | DPIA 报告 PDF 导出：fpdf2 内嵌中文字体、`IDCA_PDF_FONT_PATH` 与系统字体探测、缺字体 503（1009）、`format=pdf` 与审计、`/dpia` 导出按钮、镜像内置文泉驿微米黑 | src/idca、deploy、tests、apps/web | A | 生效 |
| [CR-20261204-160](2026/CR-20261204-160-dpia-word-cover-footer.md) | 2026-12-04 | v0.119.0 → v0.120.0 | feat | DPIA Word 报告封面与页脚：封面页（机构名/标题/评估信息/保密声明）、首页不继承页眉页脚（titlePg）、页脚含 PAGE 页码域、`branding=None` 回落默认抬头 | src/idca、tests | A | 生效 |
| [CR-20261204-161](2026/CR-20261204-161-review-docx-cover-footer.md) | 2026-12-04 | v0.120.0 → v0.121.0 | feat | 审查报告 Word 封面与页码：共享 DOCX 助手（封面 + PAGE 页脚 + titlePg 抬头）接入三模板，DPIA 去重复用同一助手 | src/idca、tests | A | 生效 |
| [CR-20261204-162](2026/CR-20261204-162-review-pdf-export.md) | 2026-12-04 | v0.121.0 → v0.122.0 | feat | 审查报告 PDF 导出：共享 PDF 基建（字体定位/页码页脚/封面）沉淀 `platform/pdf.py`，三模板 PDF 与 Markdown 字段同构，DPIA 复用并补封面，接口 `format=pdf` + 前端导出按钮 | src/idca、apps/web、tests、docs | A | 生效 |
| [CR-20261204-163](2026/CR-20261204-163-docx-field-parity.md) | 2026-12-04 | v0.122.0 → v0.123.0 | feat | 审查报告 DOCX 字段同构：标准模板补「判定来源」，监管举证模板补「判定来源/复核人/通道冲突」，DOCX 与 Markdown/PDF 逐条字段同构；报告占位符清单同步改 ✅ | src/idca、tests、docs | A | 生效 |
| [CR-20261204-164](2026/CR-20261204-164-tenant-attachment-limits.md) | 2026-12-04 | v0.123.0 → v0.124.0 | feat | 租户级整改附件上限：tenant_settings 新增 attachment_quota_mb/attachment_limit（NULL 回落全局、0 不限制），GET/PUT /settings/attachments，上传链路租户覆盖优先，设置页「附件存储上限」区块 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-165](2026/CR-20261204-165-tenant-remediation-approvers.md) | 2026-12-04 | v0.124.0 → v0.125.0 | feat | 租户级自动会签人：tenant_settings 新增 remediation_approvers_by_severity（NULL 回落全局、非空整表替换），GET/PUT /settings/remediation-approvers，创建任务按租户覆盖优先，设置页「自动会签人」区块 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-166](2026/CR-20261204-166-remediation-transfer-notify.md) | 2026-12-04 | v0.125.0 → v0.126.0 | feat | 整改转派通知：转派成功后经 Webhook/邮件告知新责任人（邮件收件人固定新责任人），按通道落投递记录可重试，失败不影响转派 | src/idca、tests | A | 生效 |
| [CR-20261204-167](2026/CR-20261204-167-remediation-alert-recipients.md) | 2026-12-04 | v0.126.0 → v0.127.0 | feat | 按严重度配置整改告警接收人：tenant_settings 新增 remediation_alert_recipients_by_severity（NULL 回落全局、非空整表替换），GET/PUT /settings/remediation-alert-recipients，提醒/升级与转派载荷按任务严重度解析接收人，设置页「整改告警接收人」区块 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-168](2026/CR-20261204-168-remediation-batch-transfer.md) | 2026-12-04 | v0.127.0 → v0.128.0 | feat | 批量转派整改任务：POST /remediation/tasks/batch-transfer（1~50 个去重，逐项 updated/skipped 部分成功，跳过原因含不存在/已完成关闭/责任人未变化），复用转派通知与汇总审计，整改页勾选 + 批量转派工具条 | src/idca、apps/web、tests、docs | A | 生效 |
| [CR-20261204-169](2026/CR-20261204-169-remediation-reopen-limit.md) | 2026-12-04 | v0.128.0 → v0.129.0 | feat | 整改任务重开次数统计与租户级上限：remediation_tasks 新增 reopen_count 与迁移 0050、tenant_settings 新增 remediation_reopen_limit（NULL 回落全局、0 不限制、上限 100），GET/PUT /settings/remediation-reopen，重开超限 422，stats 增 reopened/reopen_total，设置页「重开次数上限」区块与整改页重开次数展示 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-170](2026/CR-20261204-170-remediation-reopen-approval.md) | 2026-12-04 | v0.129.0 → v0.130.0 | feat | 整改任务重开审批：迁移 0051 新建 remediation_reopen_requests 表、tenant_settings 新增 remediation_reopen_approval（NULL 回落全局、默认关闭），GET/PUT /settings/remediation-reopen-approval，开启后 reopen 只登记待审批申请（任务保持 closed、不计数），POST /remediation/reopen-requests/{id}/approve|reject（申请人不能自审、通过前重新校验上限、驳回必填理由），列表 reopen_pending 过滤与 stats reopen_pending，设置页三态开关与整改页待审展示/审批按钮 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-171](2026/CR-20261204-171-remediation-email-templates.md) | 2026-12-04 | v0.130.0 → v0.131.0 | feat | 租户级整改通知邮件模板：迁移 0052 给 tenant_settings 加 remediation_email_templates（JSON，NULL 回落内置中文默认）；platform/email.py 新增模板模型（三事件、占位符按事件白名单、主题≤200/正文≤4000、渲染与校验）与 email_content；GET/PUT /settings/remediation-email-templates（settings:read/write）；提醒/升级/转派邮件按租户模板渲染（主题保持旧格式、Webhook 载荷不变），顺带修复告警邮件收件人不按租户解析的缺陷；设置页「整改通知邮件模板」区块 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-172](2026/CR-20261204-172-law-approvers-by-code.md) | 2026-12-04 | v0.131.0 → v0.132.0 | feat | 法规更新会签人按法规自动带出：迁移 0053 给 tenant_settings 加 law_approvers_by_code（JSON，NULL 未配置、不自动带出；非 NULL 整表替换、`*` 为默认组）；settings 服务读写覆盖并解析「精确法规代码 → `*` 默认组」；GET/PUT /settings/law-approvers（settings:read/write，单法规 ≤10 人、≤20 个法规）；创建更新单省略 approvers 时自动带出、显式 [] 关闭、手填优先，watch 自动草稿按默认租户配置带出；设置页「法规更新会签人」区块，/law 表单留空即自动带出 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-173](2026/CR-20261204-173-law-rollback-approvals.md) | 2026-12-04 | v0.132.0 → v0.133.0 | feat | 回滚走会签：迁移 0054 给 law_corpus_updates 加 rollback_requested_by/rollback_requested_at 并新建 law_corpus_rollback_approvals；配置了会签人的更新单回滚改为登记申请（pending=true），同一批会签人按同一阈值通过后先重新校验再自动执行，驳回即取消可重新申请，新增 /rollback/approve 与 /rollback/cancel；无会签人保持立即回滚 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-174](2026/CR-20261204-174-approval-groups.md) | 2026-12-04 | v0.133.0 → v0.134.0 | feat | 审批组成员管理：迁移 0055 给 tenant_settings 加 approval_groups（JSON，NULL 未配置；最多 20 组、组名≤60 且忽略大小写唯一、每组 1~10 位成员），GET/PUT /settings/approval-groups（settings:read/write，整表替换、null 清空、脏数据逐组跳过）；创建法规更新单与整改任务新增可选 approver_group（与手填 approvers 互斥 422、未知组 422，服务端解析组名并带出成员）；设置页「审批组」区块与 /law、/remediation 表单「从审批组填入」下拉 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-175](2026/CR-20261204-175-law-structured-diff.md) | 2026-12-04 | v0.134.0 → v0.135.0 | feat | 结构化款/项 diff 与并排视图：更新单正文差异按行拆款/项单元（行首（一）…为项、其余为款并编号第N款），SequenceMatcher 对齐、同类型下标配对记修订、类型不同记增删，diff.updated[] 新增 structured_diff（summary/old_units/new_units/changes/truncated；每侧≤60 单元、变化≤60 条、单条≤500 字符，超限截断）；/law 更新单差异预览新增款/项变化列表与两列并排视图（按下标高亮），structured_diff 缺失回落统一 diff | src/idca、apps/web、tests、docs | A | 生效 |
| [CR-20261204-176](2026/CR-20261204-176-report-cover-copy.md) | 2026-12-04 | v0.135.0 → v0.136.0 | feat | 封面文案按租户配置：迁移 0056 给 tenant_settings 加 report_cover（JSON，{"recipient" ≤80 字符, "note" ≤300 字符可多行}，两项都空/None 为未配置）；SettingsService 归一并注入 ReportBranding.recipient/note，审查三模板与 DPIA 的 DOCX/PDF 封面统一生效（报送对象在日期上方、附加说明在日期后保密声明前）；GET/PUT /settings/report-cover（settings:read/write，null 或空两项清除、校验失败 422、审计只记 overridden/has_recipient/note_lines/note_chars 不记自由文本）；设置页「封面附加文案」区块 + 导出封面渲染扩展 | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261204-177](2026/CR-20261204-177-report-word-layout.md) | 2026-12-04 | v0.136.0 → v0.137.0 | feat | Word 报告版式按租户配置：迁移 0057 给 tenant_settings 加 report_word_layout（String(20)，空串未配置）；内置三套版式 WORD_LAYOUTS（classic 经典零覆盖保兼容 / formal 公文仿宋 16pt + 黑体标题 + 1.5 倍行距 + A4 公文页边距 / business 商务微软雅黑 11pt + 深蓝标题 + 1.25 倍行距），apply_docx_layout 统一套用 Normal 与 Title/Heading 1–3 样式并清理主题字体/颜色属性；GET/PUT /settings/report-word-layout（settings:read/write，null 或空串清除、非法枚举 422、脏数据告警回落 classic、审计只记枚举 key）；审查三模板与 DPIA 的 DOCX 导出统一生效（PDF/Markdown 不变）；设置页「Word 报告版式」三选一区块；顺带修复法规更新单会签行同秒排序不稳定（显式递增微秒 created_at，与回滚会签一致） | src/idca、apps/web、alembic、tests、docs | A | 生效 |
| [CR-20261205-178](2026/CR-20261205-178-source-change-structured-diff.md) | 2026-12-05 | v0.137.0 → v0.138.0 | feat | 来源变化历史的款/项结构化对齐：`structured_content_diff` 增加 `inline_items`（默认 False，更新单侧不变）——来源快照折叠空白无换行，按「（一）」项标记零宽断行后拆款/项；`build_section_diff` 为修订条号附紧凑结构化差异（summary/changes/truncated，单条号≤20 条、总载荷≤8000 字符、超限从后往前摘并置 `structured_truncated`，预算独立于逐字差异 12000 字符口径）；无迁移（复用 `law_source_changes.diff` JSON）；接口原样透出；/law 变化历史逐字差异下新增款/项对齐列表，历史记录回落原视图 | src/idca、apps/web、tests、docs | A | 生效 |
| [CR-20261205-179](2026/CR-20261205-179-open-api-key-rate-limit.md) | 2026-12-05 | v0.138.0 → v0.139.0 | feat | 开放接口按 Key 限流：全局默认 5 QPS / 每日 10000 次（0 关闭），QPS 走进程内 1 秒滑动窗口、日配额落 `api_key_usage` 表（UTC 日界、跨副本共享，检查与自增非同事务可轻微超出）；超限 429（错误码 1010）+ `Retry-After`（QPS 1 秒 / 配额到 UTC 零点），放行回写 `X-RateLimit-*` / `X-Quota-*` 头；Key 级覆盖（NULL=全局、0=关闭）可在签发时设置或经 `POST /api/v1/api-keys/{id}/limits` 调整（只改传入字段、显式 null 回落，审计 `api_key_limits_updated`）；迁移 0058 加两列与新表 | src/idca、alembic、tests、docs | A | 生效 |
| [CR-20261205-180](2026/CR-20261205-180-open-api-request-audit.md) | 2026-12-05 | v0.139.0 → v0.140.0 | feat | 开放接口请求级审计：`/open/v1` 每个请求旁路落库 `open_api_request_logs`（迁移 0059；401 也记录、key/tenant 为空；429/403 归属到 Key；独立会话提交、失败不影响响应；开关 `open_api_request_log_enabled`）；`GET /api/v1/open-api-request-logs`（`audit:read`，按 Key/状态码/时间过滤分页，读留痕 `open_api_request_logs_read`）；`scripts/purge_open_api_request_logs.py` 留存清理（默认 30 天，审计 `open_api_request_logs_purged`） | src/idca、alembic、scripts、tests、docs | A | 生效 |
| [CR-20261205-181](2026/CR-20261205-181-audit-ip-trace-search.md) | 2026-12-05 | v0.140.0 → v0.141.0 | feat | 审计检索支持 IP 与追踪 ID：`trace_id` 提升为 `audit_logs` 带索引的一等列（迁移 0060 从存量 `detail.trace_id` 分批回填）；`GET /api/v1/audit-logs` 与 `/audit-logs/export` 新增 `ip` / `trace_id` 精确过滤与响应字段；CSV 新增「追踪ID」列；查询/导出留痕记 `filter_ip` / `filter_trace_id`（不覆盖请求级 trace_id）；前端审计页新增 IP 与追踪 ID 筛选 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261206-182](2026/CR-20261206-182-open-api-versioning.md) | 2026-12-06 | v0.141.0 → v0.142.0 | feat | 开放接口版本化与弃用策略 + 集成方 OpenAPI 子集：`/open/v1` 全部响应（含 401/404/429）带 `X-API-Version: v1`；`IDCA_OPEN_API_DEPRECATED` 开启后叠加 `Deprecation` / `Sunset`（RFC 8594，`IDCA_OPEN_API_SUNSET_AT` 为 ISO 8601、非法值不输出 Sunset）；新增公开 `GET /open/v1/meta`（版本/弃用/文档入口）与 `GET /open/v1/openapi.json`（从完整 schema 裁剪、`$ref` 闭包、注入 `ApiKeyAuth`、公开端点豁免、`app.state` 缓存）；CORS 暴露三个新头；无迁移、无前端改动 | src/idca、tests、docs | A | 生效 |
| [CR-20261206-183](2026/CR-20261206-183-open-api-management-page.md) | 2026-12-06 | v0.142.0 → v0.143.0 | feat | 开放接口管理页面（`/open-api`）：接入信息卡展示 `/open/v1/meta` 的接口版本、弃用状态与 Swagger/子集入口；Key 管理（仅平台/租户管理员）列表、签发（权限/到期/QPS 与每日额度覆盖，明文一次性展示 + 复制）、吊销二次确认、限流覆盖行内编辑，403 降级为说明；请求流水按 Key/状态码/起止日期筛选、每页 20 条分页，状态码着色并展示耗时/IP/追踪 ID；导航按 `platform_admin`/`tenant_admin`/`auditor` 过滤；纯前端，无迁移、无后端接口变化 | apps/web | A | 生效 |
| [CR-20261206-184](2026/CR-20261206-184-api-key-usage-visibility.md) | 2026-12-06 | v0.143.0 → v0.144.0 | feat | API Key 今日用量可见与用量留存清理：`GET /api/v1/api-keys` 增 `usage_today` / `daily_limit`（新读模型 `ApiKeyUsageRead`，create/revoke/limits 响应不变），`/open-api` Key 列表加「今日用量」列（用尽标红、窄屏并入状态列），保存限流覆盖/吊销后重拉列表；`ratelimit.daily_usage_map` 批量读取与 `purge_usage` 留存清理、`IDCA_OPEN_API_USAGE_RETENTION_DAYS`（默认 90、0 长期保留）与 `scripts/purge_api_key_usage.py`（审计 `api_key_usage_purged`）；无迁移 | src/idca、scripts、tests、apps/web、docs | A | 生效 |
| [CR-20261206-185](2026/CR-20261206-185-open-api-request-log-export.md) | 2026-12-06 | v0.144.0 → v0.145.0 | feat | 开放接口请求流水 CSV 导出与页面自动刷新：`GET /api/v1/open-api-request-logs/export`（`audit:read`，沿用列表四项筛选与排序、上限 5000 条、带 BOM CSV、`filename*=UTF-8''` 中文文件名，导出写审计 `open_api_request_logs_exported`）；`/open-api` 请求流水区新增「导出 CSV」按钮与「自动刷新（15 秒）」开关（静默刷新不闪加载态）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261206-186](2026/CR-20261206-186-api-key-usage-history.md) | 2026-12-06 | v0.145.0 → v0.146.0 | feat | API Key 按日用量趋势：`GET /api/v1/api-keys/{key_id}/usage-history`（`apikey:manage`，`days` 默认 30 / 1–90，缺日补 0、日期升序，租户级 404；读用量不写审计）；`ratelimit.usage_history` 复用 `api_key_usage`；`/open-api` Key 行内「趋势」展开 30 天迷你柱状图（7/30/90 三档窗口切换、合计与单日峰值摘要、零值柱 `bg-line`），`useRef` 序号守竞态；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261206-187](2026/CR-20261206-187-review-view-persistence.md) | 2026-12-06 | v0.146.0 → v0.147.0 | feat | 审查详情页视图持久化：类别/严重度/状态筛选写入 URL（`category` / `severity` / `status`，`replaceState` 不产生历史栈，非法值回落「全部」，类别在结论加载后校验）；勾选按审查存 sessionStorage（同标签页刷新恢复、清空删键、重跑后剔除失效 id）；`viewRestored` 闸门恢复先于回写；无迁移、无后端变化 | apps/web、docs | A | 生效 |
| [CR-20261209-188](2026/CR-20261209-188-review-history-draft-persistence.md) | 2026-12-09 | v0.147.0 → v0.148.0 | feat | 审查详情页复核记录页码、报告模板与意见草稿持久化：页码按审查存 sessionStorage（0 不落键、越界钳制最后一页、非法值回落第 1 页，初值直接读存储修复回写先于装载的竞态）；导出模板存 localStorage（枚举校验、仅手动切换写入，租户默认回填以最新存储为准）；未提交单条/批量意见草稿存 sessionStorage（输入即写、提交成功与恢复历史结论时清除、重跑剔除失效 id）；无迁移、无后端变化 | apps/web、docs | A | 生效 |
| [CR-20261209-189](2026/CR-20261209-189-review-list-status-url.md) | 2026-12-09 | v0.148.0 → v0.149.0 | feat | 工作台审查记录状态筛选与分页入 URL：`GET /api/v1/reviews` 新增可选 `status`（pending/running/completed/failed 正则枚举、非法 422、服务端过滤且 total 与分页一致）；前端状态下拉 + `?status=&page=` 写入地址栏（非默认才写、`replaceState`、非法值回落、越界页码钳制、切换筛选重置页码、先恢复后请求、默认视图不传 status 避免 422）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261209-190](2026/CR-20261209-190-product-fetch-observations.md) | 2026-12-09 | v0.149.0 → v0.150.0 | feat | 产品审查抓取与观测基建：`platform/webfetch.py`（SSRF 加固：仅 http/https 与 80/443、公网 IP 解析校验、逐跳重定向复验、2 MB 上限、Content-Type 白名单、固定 UA 无 Cookie；快照 gzip + SHA-256）；`knowledge/html_facts.py` 静态抽取（文本/链接/脚本域名/表单/政策候选）；`product_observations.py` 7 观测项 + 三档结论（无政策入口→high，观测带误报提示，粘贴模式 DOM 观测 unknown）；新配置 4 项；无迁移、无路由 | src/idca、tests、docs | A | 生效 |
| [CR-20261209-191](2026/CR-20261209-191-product-review-backend.md) | 2026-12-09 | v0.150.0 → v0.151.0 | feat | 产品审查主链路：三张新表（迁移 0061：product_reviews / product_observations / product_reviewer_notes，快照 gzip+SHA-256+final_url）；`DocumentService.create_from_text` 纯文本建档；`domains/compliance/product.py`（抓取→政策发现与二次抓取→观测→复用审查流水线入队→阅读时惰性定稿三档结论→Markdown/Word/PDF 独立报告函数）；`/api/v1/product-reviews` 四端点（`review:read/write`，审计 created/exported）；标题文件名清洗 | src/idca、alembic、tests、docs | A | 生效 |
| [CR-20261209-192](2026/CR-20261209-192-product-reviewer-frontend.md) | 2026-12-09 | v0.151.0 → v0.152.0 | feat | 产品审查独立复核 agent 与前端页：`llm/product_reviewer.py`（prompt `product-reviewer-v1`，防注入；target/stance 白名单、quote 逐字校验、去重与上限；整份非法即失败）+ `POST /product-reviews/{id}/reviewer-notes`（`IDCA_REVIEWER_*` 六项配置，默认关闭；失败记 failed + 503；审计 triggered）；前端 `/product-review`（录入/列表/观测表/审查跳转/复核区/三格式导出/2s 轮询）与导航；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261209-193](2026/CR-20261209-193-cross-border-backend.md) | 2026-12-09 | v0.152.0 → v0.153.0 | feat | 数据出境评估后端：`knowledge/cross_border.py`（14 题问卷 + 六项豁免 + 八条法规引用 + 版本）+ `evaluate()` 确定性判定 R0–R7（CIIO/重要数据→评估；豁免→免三类程序；敏感≥1万或非敏感≥100万→评估；10万–100万→标准合同或认证；敏感<1万且<10万→边界）+ 义务清单与缺口（draft 不给路径）；新表 `cross_border_assessments`（迁移 0062，全量快照）；`/api/v1/cross-border` 四端点（`workflow:read/write`，审计 created/exported）；Markdown/Word/PDF 九章报告 | src/idca、alembic、tests、docs | A | 生效 |
| [CR-20261209-194](2026/CR-20261209-194-cross-border-frontend.md) | 2026-12-09 | v0.153.0 → v0.154.0 | feat | 数据出境评估前端页：`/cross-border` 模板动态渲染 14 题问卷（单选/多选豁免/文本）、路径标签+义务清单（状态着色）+判定依据+结论、Markdown/Word/PDF 导出、记录列表与详情；导航「数据出境」（workflow 角色）；浏览器实测五条判定路径。五 CR 计划（产品审查 190–192 + 数据出境 193–194）收官 | apps/web、docs | A | 生效 |
| [CR-20261210-195](2026/CR-20261210-195-review-semantic-snapshot.md) | 2026-12-10 | v0.154.0 → v0.155.0 | feat | 审查记录写入语义通道快照：`SemanticChannel` 暴露 `model/prompt_version`，`execute` 在调用前写入（失败也保留「尝试了什么」）；`reviews` 新增 `semantic_model` / `semantic_prompt_version` 两列（迁移 0063）；ReviewRead 与审查详情页展示（空串隐藏）；测试覆盖成功/失败两条快照断言 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261210-196](2026/CR-20261210-196-documents-search-pagination.md) | 2026-12-10 | v0.155.0 → v0.156.0 | feat | 工作台「最近文档」搜索与分页：`GET /api/v1/documents` 新增可选 `keyword`（文件名 ilike、≤100 字符），响应形状不变（兼容）；前端多取一条探测 hasMore、文件名搜索框（按钮/Enter）与清空、每页 20 的上一页/下一页、筛选态摘要与空态；勾选跨页保留、全选仅当前页；新增分页/关键词测试；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-197](2026/CR-20261210-197-review-keyword-filter.md) | 2026-12-10 | v0.156.0 → v0.157.0 | feat | 工作台审查记录按文档文件名搜索：`GET /api/v1/reviews` 新增可选 `keyword`（≤100 字符，`document_filename` ilike，与 status/document_id 并列、total 同步收紧）；前端搜索框（按钮/Enter）+ 清空、关键词写入 URL `q`（与 status/page 一并恢复与回填、搜索重置页码）、空态区分；测试覆盖精确/公共/组合/无命中；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-198](2026/CR-20261210-198-product-review-retention.md) | 2026-12-10 | v0.157.0 → v0.158.0 | feat | 产品审查留存清理：`purge_products`（按 created_at 过期整行删除，连带观测与复核意见，dry-run 计数，不动关联文档与审查）+ `scripts/purge_product_reviews.py`（`--days`/`--dry-run`，审计 `product_reviews_purged`）；配置 `IDCA_PRODUCT_REVIEW_RETENTION_DAYS`（默认 0 关闭）；3 项测试；无迁移 | src/idca、scripts、tests、docs | A | 生效 |
| [CR-20261210-199](2026/CR-20261210-199-content-view-audit.md) | 2026-12-10 | v0.158.0 → v0.159.0 | feat | 敏感读取留痕：`GET /documents/{id}/segments` 写 `document_content_viewed`（document_id、段落数）；`GET /reviews/{id}` 仅在 completed/failed 时写 `review_viewed`（状态、结论数、document_id），运行中轮询不写；审计页事件筛选新增两项；测试覆盖两类事件；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-200](2026/CR-20261210-200-reviewer-note-acknowledge.md) | 2026-12-10 | v0.159.0 → v0.160.0 | feat | 复核意见按 run 折叠与「已处理」标记：`product_reviewer_notes` 新增 `acknowledged_at`/`acknowledged_by`（迁移 0064）；`POST /product-reviews/{id}/reviewer-notes/{note}/acknowledge`（`review:write`，租户+产品双校验、幂等不覆盖、审计 `product_reviewer_note_acknowledged`）；前端复核区按 run 分组（最近展开/历史折叠）与标记按钮；测试覆盖幂等/跨租户/权限/审计 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261210-201](2026/CR-20261210-201-delivery-stats.md) | 2026-12-10 | v0.160.0 → v0.161.0 | feat | 通知投递成功率统计：`delivery_stats`（租户内按 created_at 窗口计数 total/sent/failed、success_rate、by_event 前 5）与 `GET /alert-deliveries/stats?days=1..30`；`/deliveries` 页新增概览条（近 7 天总/送达/失败/成功率/失败最多事件），随列表与重投刷新；2 项统计测试；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-202](2026/CR-20261210-202-product-review-retry.md) | 2026-12-10 | v0.161.0 → v0.162.0 | feat | 产品审查失败原单重试：取证管线抽取为创建/重试共用（`_collect_evidence`/`_assign_evidence`/`_sync_observations` 先删后插/`_ingest_and_enqueue`）；`retry` 仅 failed——文档可复用则重建审查、有 URL 则重新取证、否则 422 重新发起；`POST /product-reviews/{id}/retry`（`review:write`，审计 `product_review_retried`）；前端失败态「重试审查」；3 项重试测试；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-203](2026/CR-20261210-203-report-note-ack-status.md) | 2026-12-10 | v0.162.0 → v0.163.0 | feat | 产品审查报告的复核章节展示处理状态：摘要「意见处理：已处理 x / y 条」、逐条「已处理 · 操作者 · 时间」或「未处理」；Markdown/Word/PDF 三格式同源生效；测试在标记前后分别断言报告文本；无迁移 | src/idca、tests、docs | A | 生效 |
| [CR-20261210-204](2026/CR-20261210-204-delivery-stats-channel-daily.md) | 2026-12-10 | v0.163.0 → v0.164.0 | feat | 投递统计扩展：`delivery_stats` 新增 `by_channel`（通道 sent/failed/total）与 `daily`（逐日缺日补 0、UTC 日界、升序）；schema 只增字段；`/deliveries` 概览条新增通道明细与 7 天堆叠迷你趋势柱（失败段 danger、悬停日期/数量）；新增通道/逐日用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-205](2026/CR-20261210-205-review-job-progress.md) | 2026-12-10 | v0.164.0 → v0.165.0 | feat | 审查任务分阶段进度：`review_jobs` 新增 `progress`（迁移 0065），execute 在「尚无结论写入」的节点写入 10/25/55/85，完成同事务写 100；手动重试与失败重排归零；`ReviewJobRead` 增字段（只增）；详情页「执行中 · 进度 P%」与工作台列表行尾百分比；测试断言完成 100；浏览器实测 42% 展示 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261210-206](2026/CR-20261210-206-delivery-failure-reasons.md) | 2026-12-10 | v0.165.0 → v0.166.0 | feat | 投递失败原因归类统计：`classify_failure_reason` 固定桶（超时/域名解析/证书TLS/HTTP4xx/5xx/连接失败/其他/无错误信息）；`delivery_stats` 新增 `by_reason` 前 5；schema 只增；投递概览条展示「失败原因：…」；新增原因归类用例（含空错误桶直写）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-207](2026/CR-20261210-207-login-unlock-script.md) | 2026-12-10 | v0.166.0 → v0.167.0 | feat | 登录锁定运维解锁：`AuthService.unlock_login`（dry-run 不落库、仅真实清零写 `account_unlocked` 审计、幂等）与 `list_locked_accounts`；`scripts/unlock_login.py`（`--list-locked`/`--email`/`--dry-run`）；审计页新增「账号解锁」筛选；测试覆盖预演/清零/幂等/未知账号 + 开发库端到端脚本实测 | src/idca、scripts、tests、apps/web、docs | A | 生效 |
| [CR-20261210-208](2026/CR-20261210-208-delivery-stats-custom-window.md) | 2026-12-10 | v0.167.0 → v0.168.0 | feat | 投递统计任意起止窗口：`delivery_stats` 支持 since/until（两端必填、跨度 ≤90 天、daily 闭区间补零、回显区间），days 模式不变；stats 端点 `_as_utc` 归一与 422；前端统计跟随列表日期筛选（两端齐备才传、单边回落 7 天，修复单边 422）、区间标签本地日期；新增窗口用例（含/排除/三种非法 422）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-209](2026/CR-20261210-209-workbench-page-size.md) | 2026-12-10 | v0.168.0 → v0.169.0 | feat | 工作台两列表每页条数可选：审查记录 10/20/50（默认 10，`size` 入 URL、非默认才写、切换重置页码，limit/offset、文案与禁用条件动态化）与最近文档 10/20/50（默认 20，本地状态，多取一条探测随动）；无后端改动；浏览器实测切换与刷新保持 | apps/web、docs | A | 生效 |
| [CR-20261210-210](2026/CR-20261210-210-doc-list-url-state.md) | 2026-12-10 | v0.169.0 → v0.170.0 | feat | 最近文档搜索/页码/页大小入 URL：`dq`/`dpage`/`dsize` 非默认才写、挂载先恢复再请求（复用 listRestored）、与审查记录共用回写 effect；越界页回落第 1 页并清 `dpage`；无后端改动；浏览器实测搜索+页大小组合、直开恢复与越界回落 | apps/web、docs | A | 生效 |
| [CR-20261210-211](2026/CR-20261210-211-law-qa-archive-purge.md) | 2026-12-10 | v0.170.0 → v0.171.0 | feat | 法规问答记录归档式清理：`purge_records` 迁入 `domains/law/qa_retention.py`，删除前按租户 gzip NDJSON → 密钥环加密 → SHA-256 清单 → HMAC 签名 → S3/HTTP 投递（加密/签名/投递复用 `IDCA_REVIEW_ARCHIVE_*`，本地目录 `IDCA_LAW_QA_ARCHIVE_DIR` 默认 `var/law-qa-archives`），逐文件写 `archive_deliveries`，任一环节失败不删；共享归档助手沉淀 `reviews/archive.py`；脚本默认先归档、新增 `--archive-dir`/`--no-archive`，审计按租户；无迁移 | src/idca、scripts、tests、docs | A | 生效 |
| [CR-20261210-212](2026/CR-20261210-212-proxy-cidr-validation.md) | 2026-12-10 | v0.171.0 → v0.172.0 | feat | 受信代理白名单 CIDR 与启动校验：`parse_trusted_networks` 接受 IP/CIDR（`strict=False` 归一）、`IDCA_TRUSTED_PROXIES` 非法条目启动即报错；`client_ip` 网段匹配（IPv4/IPv6 同版本）、转发值非法（unknown/带端口）回落直连、IPv6 归一，解析结果按配置串缓存；无迁移 | src/idca、tests、docs | A | 生效 |
| [CR-20261210-213](2026/CR-20261210-213-law-qa-record-delete.md) | 2026-12-10 | v0.172.0 → v0.173.0 | feat | 法规问答记录单条删除：`DELETE /law/qa-records/{id}`（`law:write`，租户内 404、硬删除、审计 `law_qa_record_deleted` 只记 id/law_code/status/had_feedback 不记原文）；`/law` 问答记录行内「删除」按钮（`canWrite` 门控、二次确认、删除中禁用、成功后刷新列表与统计）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-214](2026/CR-20261210-214-attachment-usage.md) | 2026-12-10 | v0.173.0 → v0.174.0 | feat | 整改附件配额使用率：`attachment_usage`（件数、字节合计、生效上限、配额占比；`quota_mb=0` 时字节与占比为 None）与 `GET /remediation/attachments/usage`（`workflow:read`，新读模型 `AttachmentUsageRead`）；设置页附件区块展示「已用 / 件数 / 占用百分比」，保存或清空覆盖后刷新；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-215](2026/CR-20261210-215-selected-finding-persistence.md) | 2026-12-10 | v0.174.0 → v0.175.0 | feat | 审查详情页选中风险项持久化：sessionStorage `idca.review-selected-finding.<reviewId>`，初始值直接读存储、经 viewRestored 闸门回写、空值删键；加载与轮询统一 `preferredFinding`（上次选中的→首个证据类→首条，重跑后失效 id 自然回落）；浏览器实测刷新后选中项与高亮保持；无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261210-216](2026/CR-20261210-216-audit-archive-purge.md) | 2026-12-10 | v0.175.0 → v0.176.0 | feat | 审计日志清理前归档：`purge_audit_logs` 迁入 `platform/audit_retention.py`，删除前按租户 gzip NDJSON → 密钥环加密 → SHA-256 清单 → HMAC 签名 → S3/HTTP 投递（复用 `IDCA_REVIEW_ARCHIVE_*`，本地目录 `IDCA_AUDIT_ARCHIVE_DIR` 默认 `var/audit-archives`，无租户流水归 `_platform`），逐文件写 `archive_deliveries`，失败不删；删除按租户写审计 `audit_logs_purged`；脚本默认先归档、新增 `--archive-dir`/`--no-archive`；无迁移 | src/idca、scripts、tests、docs | A | 生效 |
| [CR-20261210-217](2026/CR-20261210-217-law-corpus-updates-purge.md) | 2026-12-10 | v0.176.0 → v0.177.0 | feat | 法规语料更新单留存清理：`purge_corpus_updates`（只删过期且终结的 applied/discarded/rolled_back 单据；pending 保留；跳过来源监听 `draft_update_id` 引用；会签与回滚会签行显式级联删除）+ `scripts/purge_law_corpus_updates.py`（`--days` 默认取 `IDCA_LAW_UPDATE_RETENTION_DAYS` 0 关闭 / `--dry-run`，审计 `law_corpus_updates_purged`）；顺带修复产品审查用例创建状态的时序竞态；无迁移 | src/idca、scripts、tests、docs | A | 生效 |
| [CR-20261210-218](2026/CR-20261210-218-decision-restore-batch.md) | 2026-12-10 | v0.177.0 → v0.178.0 | feat | 复核历史批量恢复：`restore_decisions_batch`（去重、整批校验、逐条重写并各追加 `restored_from` 恢复记录、一次提交）+ `POST /reviews/{id}/decisions/restore-batch`（`review:write`，1–100，未知/跨审查 404、重跑重建 400 整批拒绝，审计 `finding_decisions_restored_batch` 记 count）；审查详情页复核记录勾选 + 「恢复所选（n）」（翻页/加载清勾选、恢复后清草稿并选中最后恢复项）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-219](2026/CR-20261210-219-product-list-filters.md) | 2026-12-10 | v0.178.0 → v0.179.0 | feat | 产品审查列表筛选与翻页修复：`GET /product-reviews` 新增可选 `status`（pending/running/completed/failed 正则、非法 422）与 `keyword`（标题 ilike，≤100）；`list_products` 计数与查询同条件；前端筛选条（状态下拉即时生效、关键词按钮/Enter、查询/重置、筛选回第 1 页、过滤空态）；修复 `loadList` 依赖 `offset` 导致翻页被拉回第 1 页的缺陷（改用 `offsetRef`，轮询/复核/重试刷新沿用当前页）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-220](2026/CR-20261210-220-incident-stats.md) | 2026-12-10 | v0.179.0 → v0.180.0 | feat | 事件响应统计看板：`incidents.stats`（总数、状态/严重度固定键计数、应通知/已上报监管、待上报逾期按 72h 口径、近 7 个 UTC 自然日登记趋势缺日补 0）+ `GET /incidents/stats`（`workflow:read`，声明在 `/{incident_id}` 之前，新读模型 `IncidentStatsRead`）；事件页新增看板条（高严重度/逾期标红、状态分布、7 天迷你趋势柱，随列表与登记/更新刷新、失败静默）；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261210-221](2026/CR-20261210-221-delivery-quick-ranges.md) | 2026-12-10 | v0.180.0 → v0.181.0 | feat | 通知投递页日期快捷区间：筛选条新增「近 7 天 / 近 30 天 / 近 90 天 / 清除」，按本地自然日（含今天）回填既有起止日期输入，列表与统计随现有依赖自动重查；90 天与统计接口跨度上限对齐，清除后统计回落近 7 天；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-222](2026/CR-20261212-222-delivery-list-url-state.md) | 2026-12-12 | v0.181.0 → v0.182.0 | feat | 通知投递页状态/事件/日期筛选与页码写入地址栏：非默认值才写、非法值回落、越界页钳到最后一页，刷新与分享可还原；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-223](2026/CR-20261212-223-incident-stats-window.md) | 2026-12-12 | v0.182.0 → v0.183.0 | feat | 事件看板趋势窗口可选：`GET /incidents/stats` 新增 `days`（1~90，默认 7），页面 7/30/90 切换与自适应柱宽；看板与列表解耦加载；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261212-224](2026/CR-20261212-224-product-list-url-state.md) | 2026-12-12 | v0.183.0 → v0.184.0 | feat | 产品审查列表状态/标题筛选与页码写入地址栏：恢复后再首查、筛选变化仍回第 1 页、非默认值才写、越界页钳到最后一页；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-225](2026/CR-20261212-225-incident-category-stats.md) | 2026-12-12 | v0.184.0 → v0.185.0 | feat | 事件看板类别分布：`stats` 新增 `by_category`（多类别各计一次、空类别忽略、次数降序），页面展示前 5 类；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261212-226](2026/CR-20261212-226-alert-delivery-retry-jitter.md) | 2026-12-12 | v0.185.0 → v0.186.0 | feat | 通知投递重试加入确定性抖动：`retry_delay_seconds` 支持种子偏移，首次与后续重试均按记录打散；新配置默认 0.1、0 关闭；无迁移 | src/idca、tests、.env.example、docs | A | 生效 |
| [CR-20261212-227](2026/CR-20261212-227-qa-history-time-filter.md) | 2026-12-12 | v0.186.0 → v0.187.0 | feat | 法规问答记录按提问时间筛选：`list_records` 与 `GET /law/qa-records` 新增 `since` / `until`（闭区间、倒置 422），/law 页面加提问起止日期；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261212-228](2026/CR-20261212-228-qa-history-pagination.md) | 2026-12-12 | v0.187.0 → v0.188.0 | feat | 法规问答记录分页：每页 5 条、上一页/下一页与页码总数，筛选/提问回第 1 页、删除末条回上一页、越界钳制；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-229](2026/CR-20261212-229-audit-list-url-state.md) | 2026-12-12 | v0.188.0 → v0.189.0 | feat | 审计日志筛选（事件/操作者/IP/追踪 ID/时间）与页码写入地址栏：非默认才写、非法值回落、越界页钳到最后一页；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-230](2026/CR-20261212-230-incident-category-filter.md) | 2026-12-12 | v0.189.0 → v0.190.0 | feat | 事件列表按类别筛选与看板下钻：`GET /incidents` 新增 `category`（读时过滤 JSON 列），看板类别可点击、再次点击或「×」清除；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261212-231](2026/CR-20261212-231-remediation-export.md) | 2026-12-12 | v0.190.0 → v0.191.0 | feat | 整改任务导出 CSV：`GET /remediation/tasks/export` 按列表筛选与排序导出（上限 5000、BOM），写审计 `remediation_tasks_exported`；页面新增导出按钮；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261212-232](2026/CR-20261212-232-incident-list-url-state.md) | 2026-12-12 | v0.191.0 → v0.192.0 | feat | 事件列表状态/类别筛选与页码写入地址栏：非默认才写、非法值回落、越界页钳到最后一页；看板窗口与详情面板不入 URL；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-233](2026/CR-20261212-233-delivery-reason-filter.md) | 2026-12-12 | v0.192.0 → v0.193.0 | feat | 通知投递按失败原因筛选：`GET /alert-deliveries` 新增 `reason`（固定 8 桶、未知 422、只筛失败记录），页面下拉与 URL 同步；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261212-234](2026/CR-20261212-234-open-api-logs-url-state.md) | 2026-12-12 | v0.193.0 → v0.194.0 | feat | 开放接口请求流水筛选（Key ID/状态码/起止日期）与页码写入地址栏：白名单与假日期校验、非默认才写、越界页钳到最后一页；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-235](2026/CR-20261212-235-qa-history-page-size.md) | 2026-12-12 | v0.194.0 → v0.195.0 | feat | 法规问答记录页大小切换：5/10/20 三档、默认 5、切换回第 1 页，越界钳制按当前页大小；本地状态不入 URL、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261212-236](2026/CR-20261212-236-remediation-export-excel.md) | 2026-12-12 | v0.195.0 → v0.196.0 | feat | 整改任务导出支持 Excel：`GET /remediation/tasks/export` 新增 `format=csv\|xlsx`（默认 csv、其它 422），与 CSV 共用行构造、首行冻结，审计 detail 增加 `format`；页面拆成两个导出按钮；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261212-237](2026/CR-20261212-237-remediation-list-url-state.md) | 2026-12-12 | v0.196.0 → v0.197.0 | feat | 整改任务列表状态/仅看逾期/仅看重开待审与页码写入地址栏：非默认才写、非法值回落、越界页钳到最后一页、恢复完成后再首查；导出仍按已应用筛选；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-238](2026/CR-20261213-238-asset-ledger-url-state.md) | 2026-12-13 | v0.197.0 → v0.198.0 | feat | 分级台账数据源/资产/分级与页码写入地址栏：数据源按 id 匹配否则回落首个、资产仅在 source 匹配时恢复一次、非默认才写、越界页钳到最后一页；页码归零改事件内显式触发；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-239](2026/CR-20261213-239-incident-view-url-state.md) | 2026-12-13 | v0.198.0 → v0.199.0 | feat | 事件看板趋势窗口（7/30/90）与选中详情写入地址栏：非法值回落、详情不可读静默丢弃、恢复期间暂停回写避免参数被清；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-240](2026/CR-20261213-240-cross-border-list-filters.md) | 2026-12-13 | v0.199.0 → v0.200.0 | feat | 数据出境评估列表新增状态/路径筛选（`GET /cross-border?status=&route=`，白名单、非法 422、total 同条件）与页面下拉、URL 状态和越界钳制；补 `test_list_filters`；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-241](2026/CR-20261213-241-delivery-reason-drilldown.md) | 2026-12-13 | v0.200.0 → v0.201.0 | feat | 投递统计的失败原因分布改为可点击下钻：点击写入 reason 并回第 1 页、再次点击清除，下钻与原因下拉均联动状态为「失败」；非固定桶保持纯文本；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-242](2026/CR-20261213-242-remediation-page-size.md) | 2026-12-13 | v0.201.0 → v0.202.0 | feat | 整改任务列表新增 10/20/50 页大小切换：请求与越界钳制按页大小计算、切换回第 1 页并清空勾选，`size` 非默认写入地址栏并与页码一并恢复；无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-243](2026/CR-20261213-243-decision-history-filter.md) | 2026-12-13 | v0.202.0 → v0.203.0 | feat | 复核历史支持按结论筛选：`GET /reviews/{id}/decisions?decision=`（accepted/rejected、非法 422、total 同条件），审查详情加结论下拉（切换回第 1 页、清空勾选、空态区分）；补 `test_decision_history_filter`；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-244](2026/CR-20261213-244-audit-date-quick-range.md) | 2026-12-13 | v0.203.0 → v0.204.0 | feat | 审计筛选条新增近 7/30/90 天与「清除日期」快捷区间：只回填日期草稿、点「查询」才应用与写地址栏；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-245](2026/CR-20261213-245-dpia-list-url-state.md) | 2026-12-13 | v0.204.0 → v0.205.0 | feat | DPIA 评估记录分页与页大小（10/20/50）写入地址栏：非默认才写、非法值回落、越界页钳到最后一页、恢复后再首查；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-246](2026/CR-20261213-246-product-review-page-size.md) | 2026-12-13 | v0.205.0 → v0.206.0 | feat | 产品审查列表新增 10/20/50 页大小切换：请求与越界钳制按页大小计算、切换回第 1 页并归零轮询偏移，`size` 非默认写入地址栏；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-247](2026/CR-20261213-247-incident-page-size.md) | 2026-12-13 | v0.206.0 → v0.207.0 | feat | 事件列表新增 10/20/50 页大小切换：请求与越界钳制按页大小计算、切换回第 1 页，`size` 非默认写入地址栏并与筛选/趋势/详情参数共存；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-248](2026/CR-20261213-248-cross-border-page-size.md) | 2026-12-13 | v0.207.0 → v0.208.0 | feat | 出境评估列表新增 10/20/50 页大小切换：请求与越界钳制按页大小计算、切换回第 1 页，`size` 非默认写入地址栏并与状态/路径/页码共存；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-249](2026/CR-20261213-249-asset-page-size.md) | 2026-12-13 | v0.208.0 → v0.209.0 | feat | 分级台账新增 20/50/100 页大小切换：字段请求与越界钳制按页大小计算、切换回第 1 页，`size` 非默认写入地址栏并与数据源/资产/分级/页码共存；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-250](2026/CR-20261213-250-open-api-page-size.md) | 2026-12-13 | v0.209.0 → v0.210.0 | feat | 开放接口请求流水新增 20/50/100 页大小切换：请求与越界钳制按页大小计算、切换回第 1 页，`size` 非默认写入地址栏并与筛选/页码共存；自动刷新沿用当前页大小；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-251](2026/CR-20261213-251-delivery-page-size.md) | 2026-12-13 | v0.210.0 → v0.211.0 | feat | 通知投递列表新增 15/30/50 页大小切换：请求与越界钳制按页大小计算、切换回第 1 页，`size` 非默认写入地址栏并与状态/事件/原因/日期/页码共存；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-252](2026/CR-20261213-252-audit-export-limit-notice.md) | 2026-12-13 | v0.211.0 → v0.212.0 | feat | 审计导出超出 5000 条时按当前筛选总数提示「仅包含最近 5000 条」，未超限不提示；查询/重置/再次导出清空提示；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-253](2026/CR-20261213-253-open-api-export-limit-notice.md) | 2026-12-13 | v0.212.0 → v0.213.0 | feat | 开放接口流水导出超出 5000 条时按当前筛选总数提示「仅包含最近 5000 条」，未超限不提示；与审计页同口径；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-254](2026/CR-20261213-254-review-history-page-size.md) | 2026-12-13 | v0.213.0 → v0.214.0 | feat | 复核历史新增 10/20/50 页大小切换：请求与越界钳制按页大小计算、切换回第 1 页，页大小与页码一起按审查存 sessionStorage；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-255](2026/CR-20261213-255-decision-history-actor-time-filter.md) | 2026-12-13 | v0.214.0 → v0.215.0 | feat | 复核历史新增按操作者（精确邮箱）与时间范围筛选：`GET /reviews/{id}/decisions?actor=&since=&until=`（倒置 422、total 同条件），历史区加草稿+查询筛选行；补 `test_decision_history_actor_and_time_filter`；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-256](2026/CR-20261213-256-law-qa-pagination-url.md) | 2026-12-13 | v0.215.0 → v0.216.0 | feat | 法规问答记录页码与页大小写入地址栏（`qaPage` / `qaSize`）：非默认才写、非法值回落、越界页钳到最后一页、其余参数与 hash 保留；惰性初始化避免首查回写冲掉参数；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-257](2026/CR-20261213-257-law-qa-filters-url.md) | 2026-12-13 | v0.216.0 → v0.217.0 | feat | 法规问答记录筛选（状态/法规代号/关键词/起止日期）写入地址栏（`qaStatus`/`qaLaw`/`qaKeyword`/`qaSince`/`qaUntil`）：状态白名单、日期可解析校验、非法回落并在回写中清理；已应用筛选与草稿同步恢复；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-258](2026/CR-20261213-258-product-review-verdict-fetch-filter.md) | 2026-12-13 | v0.217.0 → v0.218.0 | feat | 产品审查列表新增结论与取证状态筛选：`GET /product-reviews?verdict=&fetch_status=`（枚举白名单、`pending` 映射 `verdict=""`、非法值 422、total 同条件），页面加「结论/取证」下拉并入地址栏；补 `test_list_filters_by_verdict_and_fetch`；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-259](2026/CR-20261213-259-law-qa-page-jump.md) | 2026-12-13 | v0.218.0 → v0.219.0 | feat | 法规问答记录新增页码跳转：分页区「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；页码仍经地址栏回写与加载后钳制；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-260](2026/CR-20261213-260-law-qa-feedback-window-url.md) | 2026-12-13 | v0.219.0 → v0.220.0 | feat | 法规问答反馈统计时间窗口写入地址栏（`fbSince` / `fbUntil`）：复用 `readQueryDate` 校验、非空才写、与记录筛选/页码/页大小互不影响；统计即时生效语义不变；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-261](2026/CR-20261213-261-remediation-page-jump.md) | 2026-12-13 | v0.220.0 → v0.221.0 | feat | 整改任务列表新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；页码仍经地址栏回写与加载后钳制；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-262](2026/CR-20261213-262-incident-page-jump.md) | 2026-12-13 | v0.221.0 → v0.222.0 | feat | 安全事件列表新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；不影响趋势窗口与选中详情的 URL 状态；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-263](2026/CR-20261213-263-product-review-reviewer-filter.md) | 2026-12-13 | v0.222.0 → v0.223.0 | feat | 产品审查列表新增复核状态筛选：`GET /product-reviews?reviewer_status=`（none/ok/failed 白名单、非法 422、total 同条件），页面加「复核」下拉并入地址栏（`reviewer`）；补 `test_list_filters_by_reviewer_status`；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-264](2026/CR-20261213-264-product-review-page-jump.md) | 2026-12-13 | v0.223.0 → v0.224.0 | feat | 产品审查列表新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，按当前 total/pageSize 越界钳到首/末页，跳转后清空输入；跳转换算为 offset 调既有 loadList，地址栏与轮询行为不变；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-265](2026/CR-20261213-265-delivery-page-jump.md) | 2026-12-13 | v0.224.0 → v0.225.0 | feat | 通知投递列表新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；不影响状态/事件/原因/日期筛选与统计看板；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-266](2026/CR-20261213-266-workbench-review-page-jump.md) | 2026-12-13 | v0.225.0 → v0.226.0 | feat | 工作台审查记录新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；「最近文档」无总数不在此列；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-267](2026/CR-20261213-267-open-api-logs-page-jump.md) | 2026-12-13 | v0.226.0 → v0.227.0 | feat | 开放接口请求流水新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；不影响筛选与 15 秒自动刷新；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-268](2026/CR-20261213-268-assets-page-jump.md) | 2026-12-13 | v0.227.0 → v0.228.0 | feat | 分级台账新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；页码变化仍清空勾选；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-269](2026/CR-20261213-269-dpia-page-jump.md) | 2026-12-13 | v0.228.0 → v0.229.0 | feat | DPIA 评估记录新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；不影响已展开的评估结果；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-270](2026/CR-20261213-270-cross-border-page-jump.md) | 2026-12-13 | v0.229.0 → v0.230.0 | feat | 数据出境评估列表新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；跳转换算为 offset 调既有 loadList，不影响筛选与展开结果；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-271](2026/CR-20261213-271-review-history-page-jump.md) | 2026-12-13 | v0.230.0 → v0.231.0 | feat | 审查详情「复核记录」新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；跳转走既有 loadHistory，保留筛选并清空勾选；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-272](2026/CR-20261213-272-audit-page-jump.md) | 2026-12-13 | v0.231.0 → v0.232.0 | feat | 审计日志新增页码跳转：「跳至 __ 页 + 跳转」，支持回车，空/非数字不动作，越界钳到首/末页，跳转后清空输入；导出仍按筛选不受页码影响；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-273](2026/CR-20261213-273-law-search-url-and-page-jump.md) | 2026-12-13 | v0.232.0 → v0.233.0 | feat | 法规条文检索筛选与页码写入地址栏（`searchQ`/`searchLaw`/`searchArticle`/`searchPage`）：草稿与已应用同步恢复、非默认才写；补越界页钳制；新增页码跳转；与问答区参数互不覆盖；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-274](2026/CR-20261213-274-open-api-key-dropdown.md) | 2026-12-13 | v0.233.0 → v0.234.0 | feat | 开放接口流水的 Key 筛选改为下拉下钻：能列出 Key 时显示「全部 Key」+ 名称/前缀选项（值仍为 Key ID），审计员等无权限时保留手填；选择后点查询生效；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-275](2026/CR-20261213-275-workbench-review-doc-filter.md) | 2026-12-13 | v0.234.0 → v0.235.0 | feat | 工作台审查记录新增「文档」下拉筛选（选项来自最近文档当前页）：复用后端 `document_id`，`rdoc` 非空写入地址栏并可与状态/关键词/页码共存；已选文档不在当前页时用记录文件名回显；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-276](2026/CR-20261213-276-law-change-history-page-jump.md) | 2026-12-13 | v0.235.0 → v0.236.0 | feat | 法规来源变化历史新增页码跳转：「跳至 __ 页 + 跳转」，按来源独立草稿、支持回车、非数字不动作、越界钳到首/末页；跳转复用既有 loadSourceChanges 保留筛选与时间窗；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-277](2026/CR-20261213-277-assets-map-field-search.md) | 2026-12-13 | v0.236.0 → v0.237.0 | feat | 数据地图新增「按字段名筛选热力」（大小写不敏感、纯客户端）：只显示含匹配字段的资产、方块只画匹配项并给出匹配数；无命中时提示且注明 2000 字段快照上限；导出不受筛选影响；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-278](2026/CR-20261213-278-dpia-reevaluation-compare.md) | 2026-12-13 | v0.237.0 → v0.238.0 | feat | DPIA 再评估与版本对比：`previous_id` 链 + `version` 自增（迁移 0066）、场景须一致、禁止从旧版本分叉；`GET /dpia/{id}/compare?with=` 返回得分差、风险方向与逐题新旧选项；前端「基于此版本再评估」、详情 `vN` 与版本对比面板、列表版本徽标 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261213-279](2026/CR-20261213-279-review-restore-preview.md) | 2026-12-13 | v0.238.0 → v0.239.0 | feat | 复核历史恢复差异预览：单条/批量恢复先展示「当前结论/意见 → 恢复后结论/意见」、有变化统计与「有变化/一致」标记，同一风险项多条以后选为准；确认后才调用既有恢复接口，切页/筛选自动收起；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-280](2026/CR-20261213-280-assets-map-field-export.md) | 2026-12-13 | v0.239.0 → v0.240.0 | feat | 数据地图字段级导出：`GET /assets/map/export` 新增 `granularity=field`（复用台账 16 列、`keyword` 按字段名筛选、上限 1 万条），资产汇总仍为默认；审计增 `granularity`/`fields`/`keyword`；前端地图新增「导出粒度」下拉并按当前字段名筛选 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-281](2026/CR-20261213-281-review-rerun-decision-remap.md) | 2026-12-13 | v0.240.0 → v0.241.0 | feat | 审查重跑后复核历史重映射：执行时记录旧风险项 id 与 `rule_id`，新结论落库后把 `finding_decisions.finding_id` 指到同规则的新风险项（同一审查内规则唯一），单条/批量恢复不再因重跑必然 400；规则不再命中时仍拒绝；无迁移、无接口变化 | src/idca、tests、docs | A | 生效 |
| [CR-20261213-282](2026/CR-20261213-282-review-history-select-page.md) | 2026-12-13 | v0.241.0 → v0.242.0 | feat | 审查详情「复核记录」新增「全选本页 / 取消全选本页」：只选当前页可恢复行、按页面倒序反序追加使同一风险项最新一条最后生效；与恢复预览共用勾选，翻页/筛选自动清空；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-283](2026/CR-20261213-283-cross-border-reevaluation-compare.md) | 2026-12-13 | v0.242.0 → v0.243.0 | feat | 出境评估再评估与版本对比：迁移 0067 加 `previous_id`/`version`，禁止从旧版本分叉；`GET /cross-border/{id}/compare?with=` 逐题差异与路径变化；前端「基于此版本再评估」、`vN` 与版本对比面板、列表版本徽标 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261213-284](2026/CR-20261213-284-classification-restore-preview.md) | 2026-12-13 | v0.243.0 → v0.244.0 | feat | 分级规则版本恢复预览：`GET /settings/classification/history/{version}/preview` 返回当前规则 → 目标快照的 added/changed/removed、规则数与矩阵变化，只读不写；设置页历史行先预览后确认，矩阵不同时提示不切换；补预览用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-285](2026/CR-20261213-285-product-reviewer-run-diff.md) | 2026-12-13 | v0.244.0 → v0.245.0 | feat | 产品审查详情新增「对比最近两次复核」：按目标类型:目标键对比两次 run，汇总新增、不再提出、立场变化与延续的数量与清单；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-286](2026/CR-20261213-286-delivery-channel-filter.md) | 2026-12-13 | v0.245.0 → v0.246.0 | feat | 通知投递记录新增通道筛选：`GET /alert-deliveries?channel=webhook\|email`（非法 422），`/deliveries` 筛选条加「通道」下拉并写入地址栏；补通道筛选用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-287](2026/CR-20261213-287-incident-category-expand.md) | 2026-12-13 | v0.246.0 → v0.247.0 | feat | 事件看板「类别分布」新增「展开全部（N）/ 收起」：默认仍前 5 类，展开后显示全部类别并可点击下钻筛选列表；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-288](2026/CR-20261213-288-product-reviewer-batch-ack.md) | 2026-12-13 | v0.247.0 → v0.248.0 | feat | 产品复核意见支持按 run 批量标记已处理：`POST /product-reviews/{id}/reviewer-notes/acknowledge-batch`（1–100、去重、整批校验、幂等、审计），前端每个 run 增加「全部标记已处理」；补批量用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-289](2026/CR-20261213-289-incident-notify-channels.md) | 2026-12-13 | v0.248.0 → v0.249.0 | feat | 事件响应新增 Webhook 与邮件通知：`POST /incidents/{id}/notify` 按配置逐通道发送并落 `alert_deliveries`（`incident_notification`），未配置通道 422，审计 `incident_notified`；`/incidents` 详情新增「发送通知」与通道结果提示；补双通道用例；无迁移 | src/idca、tests、apps/web、.env.example、docs | A | 生效 |
| [CR-20261213-290](2026/CR-20261213-290-audit-event-options.md) | 2026-12-13 | v0.249.0 → v0.250.0 | feat | `/audit` 事件筛选补齐 33 个既有审计事件（产品审查、出境、事件通知、整改附件、法规问答反馈、Key 管理、留存清理等）并补颜色，`settings_updated` 文案改为「平台设置更新」；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-291](2026/CR-20261213-291-product-reviewer-note-ignore.md) | 2026-12-13 | v0.250.0 → v0.251.0 | feat | 产品复核意见新增「忽略」标记：迁移 0068 加 `ignored_at`/`ignored_by`，`POST /product-reviews/{id}/reviewer-notes/ignore-batch`（1–100、去重、整批校验、幂等、审计），报告改为「已处理/已忽略/共 N 条」且忽略优先展示；`/product-review` 单条与按 run 增加忽略入口；补忽略用例 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261213-292](2026/CR-20261213-292-alert-delivery-related-filter.md) | 2026-12-13 | v0.251.0 → v0.252.0 | feat | 通知投递记录新增 `related_id` 筛选（≤64、精确匹配），事件详情内嵌最近 5 条通知记录（发送后自动刷新、失败静默）；补关联筛选与无命中用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-293](2026/CR-20261213-293-incident-to-remediation.md) | 2026-12-13 | v0.252.0 → v0.253.0 | feat | 事件详情新增「转整改任务」：复用整改创建接口，自动带入标题/严重程度/描述并写 `source=incident` + `source_id`，整改详情显示「来源事件」回链 `/incidents?incident=`；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-294](2026/CR-20261213-294-delivery-related-ui.md) | 2026-12-13 | v0.253.0 → v0.254.0 | feat | `/deliveries` 筛选条新增「关联对象」输入并写入地址栏 `related`（≤64、非空才写、输入回第 1 页），复用 `related_id` 后端筛选；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261213-295](2026/CR-20261213-295-remediation-source-filter.md) | 2026-12-13 | v0.254.0 → v0.255.0 | feat | 整改任务列表与导出新增 `source` / `source_id` 筛选（非法来源 422、导出入审计），事件详情新增「关联整改任务」列表（按来源 + ID 取 5 条，转整改后自动刷新）；补来源筛选用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261213-296](2026/CR-20261213-296-remediation-delivery-history.md) | 2026-12-13 | v0.255.0 → v0.256.0 | feat | 整改详情新增「通知记录」：按 `related_id` 取最近 5 条提醒/升级/转派投递，展示事件/通道/状态/失败摘要，任务刷新后自动重载，读取失败静默；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261214-297](2026/CR-20261214-297-delivery-retry-inline.md) | 2026-12-14 | v0.256.0 → v0.257.0 | feat | 事件与整改详情的通知记录支持失败记录一键重投：复用 `POST /alert-deliveries/{id}/retry`，成功后刷新记录/任务详情，失败展示错误；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261214-298](2026/CR-20261214-298-remediation-source-stats.md) | 2026-12-14 | v0.257.0 → v0.258.0 | feat | 整改统计新增 `by_source`（manual/review/dpia/incident，缺省 0、空来源归 manual），工作台指标条展示「事件来源 N」；来源筛选校验改用领域层常量；补统计用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261214-299](2026/CR-20261214-299-incident-email-template.md) | 2026-12-14 | v0.258.0 → v0.259.0 | feat | 安全事件通知邮件模板（租户级）：迁移 0069 加 `tenant_settings.incident_email_template`，`GET/PUT /settings/incident-email-template`（占位符白名单、未知/格式错误 422、null 清除覆盖），通知按租户模板渲染；补默认/校验/渲染用例 | src/idca、alembic、tests、docs | A | 生效 |
| [CR-20261214-300](2026/CR-20261214-300-incident-template-ui.md) | 2026-12-14 | v0.259.0 → v0.260.0 | feat | 事件通知模板改用 `{{name}}` 双花括号（单花括号按文本保留、未知占位符 422），设置页新增「安全事件通知邮件模板」编辑区块（保存/清空覆盖/返回默认）；补渲染与校验用例 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261214-301](2026/CR-20261214-301-incident-template-test-send.md) | 2026-12-14 | v0.260.0 → v0.261.0 | feat | 事件通知模板支持测试发送：`POST /settings/incident-email-template/test`（固定样例事件、当前生效模板、单个收件人、SMTP 失败返回原因），审计 `incident_template_test_sent`；设置页新增测试收件人与发送按钮，审计页补事件选项；补测试与污染清理 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261214-302](2026/CR-20261214-302-incident-remediation-stats.md) | 2026-12-14 | v0.261.0 → v0.262.0 | feat | 事件看板新增整改覆盖：`GET /incidents/stats` 增加 `remediation_tasks` / `incidents_with_remediation`（读时聚合、按事件去重），页面展示「整改覆盖 / 关联任务」；补覆盖递增与去重用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261214-303](2026/CR-20261214-303-delivery-detail-inline.md) | 2026-12-14 | v0.262.0 → v0.263.0 | feat | 事件与整改详情的通知记录新增「详情/收起」：复用 `GET /alert-deliveries/{id}` 内嵌目标、尝试次数、载荷摘要与格式化载荷，单选展开、切换选中自动收起；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261214-304](2026/CR-20261214-304-audit-ignored-event.md) | 2026-12-14 | v0.263.0 → v0.264.0 | feat | 审计页事件下拉补齐「产品复核意见批量忽略」（`product_reviewer_notes_ignored`）并配颜色；对照后端全部审计事件常量复核无其他缺口；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261214-305](2026/CR-20261214-305-incident-template-preview.md) | 2026-12-14 | v0.264.0 → v0.265.0 | feat | 事件通知模板页面内预览：`POST /settings/incident-email-template/preview` 用固定样例事件渲染草稿（未知占位符 422，不保存/不发送/不写审计），设置页新增预览按钮与预览框；补渲染、校验与权限用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261214-306](2026/CR-20261214-306-law-qa-sessions.md) | 2026-12-14 | v0.265.0 → v0.266.0 | feat | 法规问答多轮会话：迁移 0070 加 `law_qa_records.session_id` 与索引，`POST /law/ask` 同会话带入最近 4 轮、新增 `GET /law/qa-sessions/{id}` 恢复；Prompt 升 `law-qa-v2`；法规页显示会话轮次、新会话与「继续会话」；补上下文/恢复/隔离用例 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261214-307](2026/CR-20261214-307-remediation-template-preview.md) | 2026-12-14 | v0.266.0 → v0.267.0 | feat | 整改通知模板预览与测试发送：`POST /settings/remediation-email-templates/preview` 渲染草稿、`/test` 发送测试邮件（未知事件/占位符/邮箱 422），按事件使用固定样例任务，审计 `remediation_template_test_sent`；设置页三类模板各加预览与底部测试发送，审计页补事件选项；补用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261214-308](2026/CR-20261214-308-law-qa-session-url.md) | 2026-12-14 | v0.267.0 → v0.268.0 | feat | 法规问答会话写入地址栏：`qaSession` 仅接受合法编号，挂载后按会话恢复轮次/答案/法规范围，失效编号清参数并提示；新会话与恢复失败移除参数，保留其他筛选与 hash；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261215-309](2026/CR-20261215-309-delivery-view-all-link.md) | 2026-12-15 | v0.268.0 → v0.269.0 | feat | 事件与整改详情的通知记录新增「查看全部」，带 `related=<对象 ID>` 直达投递页；复用既有 `related_id` 筛选；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261215-310](2026/CR-20261215-310-law-qa-session-list.md) | 2026-12-15 | v0.269.0 → v0.270.0 | feat | 法规问答会话列表：`GET /law/qa-sessions` 按最近更新倒序返回首问标题、轮次、法规与最后状态（读时聚合、分页、租户隔离）；`/law` 新增「最近会话」区块与「继续会话」；补排序/分页/隔离用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-311](2026/CR-20261216-311-law-qa-session-export.md) | 2026-12-16 | v0.270.0 → v0.271.0 | feat | 法规问答会话整段导出：`session_report_markdown`（会话信息 + 逐轮提问/结论/依据/条件/例外/建议/记录元信息）+ `GET /law/qa-sessions/{id}/report`（`law:read`，空会话 404，审计 `law_qa_session_exported` 只记编号与轮次）；`/law` 最近会话行新增「导出会话」；顺带 `ruff --fix` 整理 3 处既有导入排序；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-312](2026/CR-20261216-312-law-qa-session-delete.md) | 2026-12-16 | v0.271.0 → v0.272.0 | feat | 删除整段问答会话：`delete_session`（按租户+会话批量硬删除、返回条数）+ `DELETE /law/qa-sessions/{id}`（`law:write`，空会话 404，审计 `law_qa_session_deleted` 只记编号与条数）；`/law` 最近会话行新增「删除会话」（`canWrite` 门控、确认显示轮数、删除当前会话时清空续问编号）；补权限/隔离/审计用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-313](2026/CR-20261216-313-product-reviewer-note-unignore.md) | 2026-12-16 | v0.272.0 → v0.273.0 | feat | 复核意见忽略撤销：`unignore_notes`（整批校验、只清已忽略行的 `ignored_at`/`ignored_by`、未忽略幂等）+ `POST /product-reviews/{id}/reviewer-notes/unignore-batch`（`review:write`，1–100，审计 `product_reviewer_notes_unignored`）；产品审查页已忽略行新增「取消忽略」，与已处理互不影响；补幂等/整批/统计/审计用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-314](2026/CR-20261216-314-workbench-batch-page-reset.md) | 2026-12-16 | v0.273.0 → v0.274.0 | fix | 工作台批量发起后回到第 1 页：`runBatchReviews` 成功即 `setPageIndex(0)` 并显式 `refresh(0)`（避免旧闭包页码），URL 的 `page` 随既有回写清除；单条重试保持当前页（排序键 `created_at` 不变，按排序语义处理）；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261216-315](2026/CR-20261216-315-product-reviewer-note-unacknowledge.md) | 2026-12-16 | v0.274.0 → v0.275.0 | feat | 复核意见已处理撤销：`unacknowledge_notes`（整批校验、只清已处理行的 `acknowledged_at`/`acknowledged_by`、未处理幂等）+ `POST /product-reviews/{id}/reviewer-notes/unacknowledge-batch`（`review:write`，1–100，审计 `product_reviewer_notes_unacknowledged`）；产品审查页已处理行新增「撤销已处理」，与忽略互不影响；补幂等/整批/统计/审计用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-316](2026/CR-20261216-316-reviewer-note-run-level-undo.md) | 2026-12-16 | v0.275.0 → v0.276.0 | feat | 复核意见 run 级撤销：run 工具栏按状态分组渲染至多四个按钮（待处理非空：全部标记已处理/全部忽略；已处理非空：全部撤销已处理（n）；已忽略非空：全部撤销忽略（n）），复用既有 batch 端点与幂等语义；新增 run 级忙状态与全局互斥禁用；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261216-317](2026/CR-20261216-317-law-qa-session-rename.md) | 2026-12-16 | v0.276.0 → v0.277.0 | feat | 法规问答会话重命名：迁移 0071 新建 `law_qa_session_titles`（租户+会话唯一、标题 ≤60、更新人/时间；会话删除连带清理）；`list_sessions` 覆盖优先并返回 `custom_title`；`PUT/DELETE /law/qa-sessions/{id}/title`（`law:write`，去空格 1–60、清除幂等，审计 `law_qa_session_renamed` 只记长度 / `law_qa_session_title_cleared`）；`/law` 行内「重命名」与「已重命名」标记；补权限/校验/隔离/连带清理用例 | src/idca、alembic、tests、apps/web、docs | A | 生效 |
| [CR-20261216-318](2026/CR-20261216-318-law-source-ack-all.md) | 2026-12-16 | v0.277.0 → v0.278.0 | feat | 变化历史「确认全部待确认」：`acknowledge_all_changes`（单条 UPDATE 跨页清空待确认、幂等、来源回 ok 并清空条号）+ `POST /law/sources/{id}/changes/ack-all`（`law:write`，404/403；返回同批量确认读模型；审计 `law_source_changes_acknowledged` 带 `mode=all`）；`/law` 变化历史面板「确认全部待确认（N）」（不可撤销二次确认，与「确认所选」并存）；补服务/接口用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-319](2026/CR-20261216-319-law-qa-session-pagination.md) | 2026-12-16 | v0.278.0 → v0.279.0 | feat | 最近会话列表分页：`loadAskSessions(pageIndex)` 按每页 10 个分页并返回结果，新增 `askSessionPage`；提问后回第 1 页、重命名/删除保持当前页（删空当前页回落上一页）；头部「共 N 个 · 每页 10 个」、底部上一页/下一页与页码；纯前端、无后端改动 | apps/web、docs | A | 生效 |
| [CR-20261216-320](2026/CR-20261216-320-audit-event-enumeration.md) | 2026-12-16 | v0.279.0 → v0.280.0 | feat | 审计事件筛选下拉后端枚举：`GET /audit-logs/events`（`audit:read`，租户内事件与次数、名称升序、不写读留痕，读模型 `AuditEventCountRead`）；`/audit` 下拉改为「全部事件 + 后端事件（已知中文标签、未知显示原名）」，失败回落内置清单；URL 事件校验改为形态校验；补枚举/隔离/权限用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-321](2026/CR-20261216-321-attachment-inline-preview.md) | 2026-12-16 | v0.280.0 → v0.281.0 | feat | 整改附件在线预览：下载端点新增 `inline=1`（按扩展名白名单内联 PDF/图片/txt/md，服务端定媒体类型不信上传声明、nosniff、PDF CSP sandbox；白名单外 422；普通下载不变）；`/remediation` 附件行「预览」+ 弹窗（图片 `<img>`、PDF/文本 `<iframe>`）；补内联白名单用例；无迁移 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261216-322](2026/CR-20261216-322-product-reviewer-note-reason.md) | 2026-12-16 | v0.281.0 → v0.282.0 | feat | 复核意见标记原因：迁移 0072 给 `product_reviewer_notes` 加 `acknowledged_reason` / `ignored_reason`；单条/批量的已处理与忽略端点新增可选 `reason`（≤200 字、strip 入库、幂等不覆盖、撤销时清空），审计 detail 记非空原因；报告复核意见区展示原因；`/product-review` 标记前展开内联原因输入（可选）；补原因/校验/审计用例 | src/idca、tests、apps/web、docs | A | 生效 |
| [CR-20261217-323](2026/CR-20261217-323-code-review-p0-fixes.md) | 2026-12-17 | v0.282.0 → v0.282.1 | fix | 代码审核 P0 修复（来源：全库 Open Code Review 审核）：`shoot.mjs` 循环变量遮蔽 `node:path` 致 C4 截图段必崩（改名 `route`）；`scan-authed.mjs` 审查详情扫描目标由列表 `/reviews` 改指详情 `/reviews/{id}`；`diff_law_corpus.py` 建单补传 `tenant_id`（会签人按租户带出，不再绕过会签）；`incidents.sla_state` 逾期仅对 `notify_regulator=true` 的事件计算（与看板口径一致）；`_observation_counts` 兼容 dict/ORM（无政策路径 `verdict_basis` 计数不再全记 info）；产品报告复核意见区去除双项目符号；补无上报义务逾期与观测计数断言 | src/idca、tests、apps/web、scripts、docs | A | 生效 |
| [CR-20261217-324](2026/CR-20261217-324-repo-cleanup-maintenance-guide.md) | 2026-12-17 | v0.282.1 → v0.282.2 | chore | 仓库清理与维护结构整理：删除根目录误建空目录×4、散落日志×5、`.screenshots/`、`apps/web/.next`（约 44 MB）与 `var/` 下 60+ 个历史评测库/探针脚本/旧存储目录（释放约 60 MB，保留 `idca.db` 与 `storage/`，805 个跟踪文件零删除）；`.gitignore` 补 `.claude/`、`data-legal-skills-review/`、本地分析产物（业务逻辑图 HTML / 审核原始 JSON）；新增《项目结构与维护.md》（目录职责、分层、命令、产物约定、周期维护、受保护区域、FAQ）；docs 索引与冷启动顺序更新 | docs、.gitignore | A | 生效 |
| [CR-20261217-325](2026/CR-20261217-325-readme-rewrite.md) | 2026-12-17 | v0.282.2 → v0.282.3 | docs | 重写根目录 README：12 节结构、当前基线（规则集 2026.12.18 / 43 表 / 72 迁移 / 175 路由 / 98 测试文件 795 测试函数 / 23 数据集 / 45 报告 / 325 CR）、快速开始、权限与数据边界、已知限制；新增 README 文件，无接口与迁移变化 | README、docs | A | 生效 |
| [CR-20261217-326](2026/CR-20261217-326-readme-template-alignment.md) | 2026-12-17 | v0.282.3 → v0.282.4 | docs | 按同账号项目 README 模板重排根目录 README：加粗标语 + shields.io badges + 锚点导航 + 核心约束引用块；12 节与 LexiNote 对齐并补 1.3 当前状态、常用命令/语义通道配置/评测数字表；`---` 分隔、`:---` 表头对齐、结尾署名句；内容同步到规则集 2026.12.18 / 43 表 / 72 迁移 / 175 路由 / 98 测试文件 795 函数 / 326 CR | README、docs | A | 生效 |
| [CR-20261220-327](2026/CR-20261220-327-remediation-watch-atomic-claim.md) | 2026-12-20 | v0.282.4 → v0.282.5 | fix | 整改巡检原子领取与状态复核（审核报告 P1）：新增 `claim_escalation` / `claim_reminder` 条件更新（`UPDATE … WHERE status IN 开放 AND 标记为空`，仅 `rowcount=1` 才写审计与通知，消除并发重复提醒/升级）；首轮扫描只取 id、领取后 `refresh` 读回、去掉死分支；补原子领取与关闭/已升级跳过用例 | src/idca、tests | A | 生效 |
| [CR-20261220-328](2026/CR-20261220-328-dpia-successor-unique.md) | 2026-12-20 | v0.282.5 → v0.282.6 | fix | DPIA 再评估版本唯一约束（审核报告 P1 #34）：迁移 0073 加部分唯一索引 `uq_dpia_assessments_successor`（`(tenant_id, previous_id)` WHERE `previous_id IS NOT NULL`，同一评估最多一个后继，首评不受限）；`create_assessment` 移除后继计数预检，改捕获 `IntegrityError` → 422「该评估已有后续版本」；模型同步索引；补唯一约束用例 | src/idca、alembic、tests | A | 生效 |
| [CR-20261220-329](2026/CR-20261220-329-remediation-reopen-pending-unique.md) | 2026-12-20 | v0.282.6 → v0.282.7 | fix | 重开申请 pending 唯一与直接重开原子领取（审核报告 P1 #9）：迁移 0074 加部分唯一索引 `uq_remediation_reopen_requests_pending`（`(tenant_id, task_id)` WHERE `status='pending'`，同任务最多一条待审申请）；待审申请提交捕获 `IntegrityError` → 422「该任务已有待审批的重开申请」；直接重开改条件更新原子领取（`status='closed'` 且未达上限才置位并自增 `reopen_count`，并发只成功一次）；补唯一约束用例 | src/idca、alembic、tests | A | 生效 |
| [CR-20261220-330](2026/CR-20261220-330-ui-theme-workbuddy.md) | 2026-12-20 | v0.282.7 → v0.283.0 | feat | UI 主题刷新（用户试用反馈：太方正、配色不适）：`globals.css` 换 WorkBuddy 色板（冷浅灰蓝底 `#f5f7f9`、藏蓝主色 `#1b3555`、金色点缀、语义色分离：警示 `#8f6212` / 危险 `#b42318`）+ 圆角令牌 `rounded-card 16px` / `rounded-control 10px` + `shadow-card` 柔影 + `color-scheme: light`；14 个页面 293 处卡片/控件 className 批量加圆角、22 处主按钮加圆角；DESIGN.md 色表/圆角/按钮规则同步 | apps/web、docs | A | 生效 |
| [CR-20261220-331](2026/CR-20261220-331-account-login-enhancement.md) | 2026-12-20 | v0.283.0 → v0.284.0 | feat | 登录与账号设置完善：后端 `PATCH /auth/me`（改显示名）、`POST /auth/change-password`（≥8 位、校验当前密码）、管理员用户管理 `/users` 五个端点（`admin:user`：列表/角色选项/新建/改角色启停/重置密码并解锁；不能停用自己或改自己角色；审计 5 个事件）；前端登录页显示密码与记住邮箱、头部用户菜单、`/account` 账号设置页、`/users` 用户管理页（搜索分页/新建/行内编辑/重置）；新增 4 项测试 | src/idca、apps/web、tests、docs | A | 生效 |
| [CR-20261220-332](2026/CR-20261220-332-appshell-codex-sidebar.md) | 2026-12-20 | v0.284.0 → v0.285.0 | feat | B 端布局重构（Codex 式侧边栏）：深色侧栏 248px（#171717）——品牌 / 对话 / 新建任务 / 「项目」模块区（9 个业务模块）/ 「历史对话」最近 5 条审查记录 / **账号固定左下角**（头像+显示名⋯菜单）；用户管理·平台设置·开放接口从主导航收纳到账号菜单与 `/account` 管理中心区；新增 `/new` 新建任务页；移动端顶栏菜单；DESIGN.md 同步 | apps/web、docs | A | 生效 |
| [CR-20261220-333](2026/CR-20261220-333-dev-indicator-hidden.md) | 2026-12-20 | v0.285.0 → v0.285.1 | chore | 隐藏开发态 Next.js DevTools 指示器（左下角圆形 N，会盖住侧栏账号区）：`next.config.ts` 加 `devIndicators: false`（试过 position: bottom-right 无效）；仅开发态，生产无变化 | apps/web、docs | A | 生效 |
| [CR-20261220-334](2026/CR-20261220-334-chat-start-window.md) | 2026-12-20 | v0.285.1 → v0.286.0 | feat | 对话页（Codex 式 agent 开始窗口）：根路径 `/` 改为居中标题 + 大输入框 + 6 个建议 chips 的开始窗口，发送后进入对话态（用户气泡 + 意图识别卡 + 入口按钮），确定性关键词意图路由（出境/DPIA/产品/事件/整改/资产/审计/法规/文档）；原工作台 `page.tsx` 迁至 `/workbench` 并在侧栏「项目」新增「文档审查」；`reviews/[id]` 返回链接与 `/new` 同步；「对话」激活态改 `chat` | apps/web、docs | A | 生效 |
| [CR-20261220-335](2026/CR-20261220-335-ui-select-none-account-compact.md) | 2026-12-20 | v0.286.0 → v0.286.1 | fix | 交互文字不可选中：`@layer base` 对 button/summary/label/nav/aside/header 设 `user-select:none`，对话页标题/提示加 `select-none`（双击不再弹翻译浮层，正文仍可选中）；账号区去掉「⋯」并改单行紧凑（24px 头像 + 仅显示名，行高 ~54→36px，邮箱移入 title）；DESIGN.md 增「文字选中规范」 | apps/web、docs | A | 生效 |
| [CR-20261220-336](2026/CR-20261220-336-chat-page-minimal.md) | 2026-12-20 | v0.286.1 → v0.286.2 | fix | 对话开始窗口极简化（奥卡姆剃刀）：去掉副标题、免责小字、6 个建议 chips、Enter 提示，只留一句标题「今天要处理什么合规任务？」+ 单行输入框 + 圆形 ↑ 发送键（placeholder「有什么合规任务需要处理？」）；意图路由与对话态不变 | apps/web、docs | A | 生效 |
| [CR-20261220-337](2026/CR-20261220-337-composer-codex-clone.md) | 2026-12-20 | v0.286.2 → v0.286.3 | fix | 对话输入框复刻 Codex：textarea 内联 outline:none 去焦点黑框（外框 focus-within 柔和聚焦态）；大圆角白框两段式布局——上部输入、底部工具条（左「选择项目文件夹」胶囊按钮 + 文件夹图标，showDirectoryPicker 优先 / webkitdirectory 回退，仅记录文件夹名不上传；右圆形 ↑ 发送键禁用浅灰） | apps/web、docs | A | 生效 |
| [CR-20261220-338](2026/CR-20261220-338-codex-desktop-clone.md) | 2026-12-20 | v0.286.3 → v0.287.0 | feat | 按 Codex 桌面版真实截图复刻：侧栏改浅色（#f7f6f4 令牌，去 text-white 硬编码）；主区居中圆形终端 logo + 「今天我们要创造什么？」；输入框顶栏「此计算机 / 选择项目」、占位「随心输入」、底栏「+ · 帮我批准（下拉三档）· 合规分派 · 麦克风（SpeechRecognition）· ↑」 | apps/web、docs | A | 生效 |
| [CR-20261220-339](2026/CR-20261220-339-composer-tabbar-inset.md) | 2026-12-20 | v0.287.0 → v0.287.1 | fix | 输入框顶栏位置对齐 Codex：顶栏移出表单——宽 94% 居中、上圆角、z-0 且 -mb-2.5；白色输入卡 relative z-10 叠压顶栏下沿（约 21px 两侧内缩、重叠 38px） | apps/web、docs | A | 生效 |
| [CR-20261220-340](2026/CR-20261220-340-custom-approval-dropdown.md) | 2026-12-20 | v0.287.1 → v0.287.2 | fix | 「帮我批准」由原生 select 换自定义圆角下拉（rounded-card 16px 列表、选中/悬停浅底、透明层点外关闭、listbox/option 语义）；原原生弹层方角灰高亮系系统绘制 | apps/web、docs | A | 生效 |
| [CR-20261220-341](2026/CR-20261220-341-composer-model-selector.md) | 2026-12-20 | v0.287.2 → v0.288.0 | feat | 输入框重排：灰条移到白卡下方（z-0 被白卡叠压），删「此计算机」，灰条两组件改为「选择项目 / 默认权限」（三档自定义圆角列表）；「合规分派」换模型选择器（9 个内置模型 + 倍率/标签 + 选中✓，底部「配置自定义模型」弹窗填名称/Base URL/API Key，存本机 localStorage） | apps/web、docs | A | 生效 |
| [CR-20261220-342](2026/CR-20261220-342-composer-buttons-tooltip-optimize.md) | 2026-12-20 | v0.288.0 → v0.288.1 | fix | 输入框底栏细化：占位符「在此输入内容…」；添加文件（选文件→文件名入输入）、听写（浅灰 32px 圆底、快捷键 Ctrl+Shift+D）、发送（浅色禁用）三按钮统一 + Codex 式深色悬停提示 TooltipHint（含 kbd 快捷键块）；星标独立为「优化提示词」魔棒按钮（本地模板扩写输入）；模型选择器去掉星标 | apps/web、docs | A | 生效 |
| [CR-20261220-343](2026/CR-20261220-343-typography-scale-sidebar-rule.md) | 2026-12-20 | v0.288.1 → v0.288.2 | fix | 字号整体抬高：`--text-xs 13px` / `--text-sm 15px`、body 15px，对话页与侧栏任意值小字统一（DESIGN.md 字号表同步，禁用 11px 以下）；对话页侧栏「对话」项不高亮（`active=false`，仅首页例外）；主区上下内边距与对话开始页纵向留白压缩 | apps/web、docs | A | 生效 |
| [CR-20261221-344](2026/CR-20261221-344-logo-asset-direction-a.md) | 2026-12-21 | v0.288.2 → v0.288.3 | docs | Logo 方向 A 入库：`docs/design/logo/` 新增 matplotlib 生成脚本（原稿去掉未用 numpy、输出定位脚本目录）+ 300dpi PNG + SVG + 参考图 + README；matplotlib 不入依赖（uv 临时环境） | docs | A | 生效 |
| [CR-20261221-345](2026/CR-20261221-345-composer-layers-model-mark.md) | 2026-12-21 | v0.288.3 → v0.288.4 | fix | 对话页输入框：去表单 `overflow-hidden` 与灰条 `z-0`、提示 z-50，修复模型列表/默认权限下拉/悬停提示被裁切遮挡；添加文件/模型/优化/听写统一 32px 圆按钮、发送换 SVG 箭头；模型选择器收起为圆形 `ModelMark` 标识、点击才展开名称；提示胶囊 h-7 居中同线；Esc 关闭弹层；徽标与快捷键 11px | apps/web、docs | A | 生效 |
| [CR-20261221-346](2026/CR-20261221-346-approval-menu-sidebar-type-composer-offset.md) | 2026-12-21 | v0.288.4 → v0.288.5 | fix | 默认权限弹窗按 Codex 重做：358px 卡「应如何批准 IDCA 操作？」+ 了解更多就地说明 + 三档（请求批准/帮我批准✓/完全访问权限暖橙警告）+ 图标与说明；侧栏行与账号 15→14px、副标与分组标签→12px；首页开始页容器 100vh-170→100vh-96，输入框下移 74px | apps/web、docs | A | 生效 |
| [CR-20261221-347](2026/CR-20261221-347-home-composer-lower.md) | 2026-12-21 | v0.288.5 → v0.288.6 | fix | 首页开始页容器桌面端 `lg:min-h-[calc(100vh-56px)]`：输入白卡再下移 39px，灰条底距视口 28px（主区底部内边距，无滚动）；移动端保持 100vh-96 | apps/web、docs | A | 生效 |
| [CR-20261221-348](2026/CR-20261221-348-drop-start-icon-green-badges.md) | 2026-12-21 | v0.288.6 → v0.288.7 | fix | 开始页标题上方 `>_` 终端图标删除；模型列表删除绿色徽标（限时免费/夜间折扣/订阅优先，含 `MODELS.badge` 字段）与绿色 ✓，选中 ✓ 改 `text-ink` | apps/web、docs | A | 生效 |
| [CR-20261221-349](2026/CR-20261221-349-model-catalog-groups.md) | 2026-12-21 | v0.288.7 → v0.288.8 | feat | 模型目录 9→26（新增 DeepSeek-V4.1、Qwen3.5×2、Kimi K2.5、豆包、文心 5.0、Step-3、GPT-5.2×2、Claude 5.5×3、Gemini 3×2、Grok 4.1、Mistral、Llama），按通用/国产/海外分组；ModelMark 补齐 11 个厂商标识；默认模型抽为 `DEFAULT_MODEL_ID` 常量 | apps/web、docs | A | 生效 |
| [CR-20261221-350](2026/CR-20261221-350-domestic-models-az-groups.md) | 2026-12-21 | v0.288.8 → v0.288.9 | feat | 模型目录仅保留国内模型并扩到 31 个，按首字母 B–Y 分组（Baichuan、DeepSeek×3、Doubao×2、GLM×3、Hy4×2、Kimi×2、LongCat、MiniMax×3、MiMo、Pangu、Qwen×4、Step/Spark/Skywork/SenseNova、文心、XVERSE、Yi×2）；移除均衡/极致与海外条目；ModelMark 新增 9 种标识 | apps/web、docs | A | 生效 |
| [CR-20261221-351](2026/CR-20261221-351-no-focus-frame-popover-type.md) | 2026-12-21 | v0.288.9 → v0.288.10 | fix | 全局按钮/链接/summary/role=button/option 的 `:focus-visible` 描边设为 none（点击不再出现黑框，表单控件保留）；默认权限弹窗字号降到 12/11px（触发按钮 13px），弹窗高 214→195 | apps/web、docs | A | 生效 |
| [CR-20261221-352](2026/CR-20261221-352-assistant-prefs.md) | 2026-12-21 | v0.288.10 → v0.289.0 | feat | 账号级「助手偏好」（通用人设提示词 ≤500 / 个性 ≤200 / 常用行为风格 ≤200）：迁移 0075 新建 `user_assistant_prefs`（每用户一行）；`GET/PUT /api/v1/auth/me/preferences`（仅本人、strip 入库、空串清空、超长 422、审计 `assistant_prefs.update` 只记字数）；`/account` 新增「助手偏好」区块；`test_assistant_prefs.py` 5 项（提示词优化按钮·阶段 1 CR-B） | src、apps/web、tests、docs | A | 生效 |
| [CR-20261221-353](2026/CR-20261221-353-prompt-optimize-api.md) | 2026-12-21 | v0.289.0 → v0.290.0 | feat | 提示词优化接口 `POST /api/v1/prompts/optimize`：元提示改写（`prompt_optimize_v1.md` / `prompt-optimize-v1` / `PromptOptimizerChannel`，输出 optimized/changes/questions/intent 并清洗）为主，未启用 / 模型失败降级模板引擎 `template-v1`（CR-342 文案、带前缀幂等）；受限上下文（当前对话 ≤6 条 / 2000 字 + 项目名 ≤100，服务端截断）+ 本人账号偏好注入；按用户限流 10 次/分；审计 `prompt.optimize` 只记元数据；6 个 `IDCA_PROMPT_OPTIMIZE_*` 配置；`test_prompt_optimize.py` 16 项（阶段 1 CR-A） | src、tests、docs | A | 生效 |
| [CR-20261221-354](2026/CR-20261221-354-composer-optimize-toggle.md) | 2026-12-21 | v0.290.0 → v0.290.1 | feat | 对话页「优化提示词」接入服务端接口：点击**就地改写**、**再次点击还原优化前原稿**（第三次点击切回缓存优化稿，不重复调用模型）、手动编辑/发送/清空即清缓存；状态条「已优化 · 模型生成/模板扩写 · 再点魔棒还原」+ 透明说明 + 按钮激活态 / loading 旋转环 / 行内错误；上送当前会话 messages 摘录（≤6 条 / 2000 字）+ 所选项目名；删除前端本地模板扩写（空输入填示例保留）；阶段 1 完成（CR-352/353/354） | apps/web、docs | A | 生效 |
| [CR-20261221-355](2026/CR-20261221-355-composer-toolbar-quick-actions.md) | 2026-12-21 | v0.290.1 → v0.290.2 | feat | 输入框底栏：圆钮 32→28px、默认无背景/悬停加深/选中加深（替换蓝色选中底）、发送按钮浅蓝底（唯一默认背景）；加号旁新增「快捷操作」菜单——Skill（5 个技能，选中填入起始提示词）与压缩上下文（折叠较早消息为摘要、保留最近 2 条）；状态条 13→12px；Esc 可关闭快捷菜单 | apps/web、docs | A | 生效 |
| [CR-20261221-356](2026/CR-20261221-356-account-profile-quota.md) | 2026-12-21 | v0.290.2 → v0.291.0 | feat | 账号资料扩展与每日优化额度：迁移 0076（`users` 加 `avatar/phone/wechat`；新表 `prompt_optimize_usage`）；`PATCH /auth/me` 可选字段（显示名/邮箱/手机号/微信）；`PUT/DELETE /auth/me/avatar`（data URL ≤200KB）；`GET /auth/me/quota` + 优化接口每日额度（默认 50，超限 429 + Retry-After）；测试 +5 | src、apps/web、tests、docs | A | 生效 |
| [CR-20261221-357](2026/CR-20261221-357-account-area-modal-settings.md) | 2026-12-21 | v0.291.0 → v0.291.1 | feat | 侧栏账号区：头像 + 账号名称 + 剩余额度环（使用 <50% 蓝 / ≥50% 橙 / ≥75% 橙红，优化后自动刷新）；账号菜单缩小去蓝、点「账号设置」打开居中弹窗（Esc 关闭）；`/account` 抽为 `AccountSettings` 组件（page/modal），新增头像上传 + 240px 圆形裁剪（拖动/滑杆缩放 → 256 JPEG）、账号名称/绑定邮箱/手机号/微信保存；`TooltipHint` 抽为共用组件 | apps/web、docs | A | 生效 |
| [CR-20261221-358](2026/CR-20261221-358-entry-splash-animation.md) | 2026-12-21 | v0.291.1 → v0.291.2 | feat | 进入程序开屏画面：`AppSplash` 挂到 RootLayout（全屏 `--paper` + 圆环旋转弧 vs 终端标记 + 「正在进入工作台…」），SSR 即渲染、约 0.5s 后淡出卸载；`prefers-reduced-motion` 不动画 | apps/web、docs | A | 生效 |
| [CR-20261221-359](2026/CR-20261221-359-composer-permissions-mcp-context.md) | 2026-12-21 | v0.291.2 → v0.291.3 | feat | 对话页底栏：圆钮回调 30px；权限四档（仅可查看/工作区内修改/完全权限/自动审查 EXP）+ 底栏文字随所选变化 + 完全权限二次确认弹窗；快捷操作菜单展开隐藏悬停提示，Skill / MCP 悬停右侧 flyout（不覆盖菜单；MCP 8 个连接器开关 + 管理连接器）、压缩上下文；模型选择器药丸显示 logo+名称、列表带 logo；灰条最右上下文使用小环 + 明细弹层（堆叠条 + 分类估算） | apps/web、docs | A | 生效 |
| [CR-20261221-360](2026/CR-20261221-360-account-card-quota-ring.md) | 2026-12-21 | v0.291.3 → v0.291.4 | fix | 侧栏左下账户改圆角卡片（白底 + 边框，展开 / 选中蓝边 `#2f6fe0`）；额度环 20→14px（颜色阈值与提示不变） | apps/web、docs | A | 生效 |
| [CR-20261221-361](2026/CR-20261221-361-sidebar-collapse-safe-triangle-mcp-logo.md) | 2026-12-21 | v0.291.4 → v0.291.5 | feat | 左上角「收起/展开侧边栏」按钮（localStorage 记忆）；快捷操作 Skill / MCP 右侧飞层加三角安全区（防斜向移动时误关）；MCP 连接器自绘彩色图标；模型选择器去字母分组、完整展示模型名称 | apps/web、docs | A | 生效 |
| [CR-20261221-362](2026/CR-20261221-362-account-row-flat-context-footnote.md) | 2026-12-21 | v0.291.5 → v0.291.6 | fix | 侧栏账号区还原侧栏原底色（悬停加深、展开加深），删除上方分隔横线；上下文使用弹层删除「估算值」脚注一行 | apps/web、docs | A | 生效 |
| [CR-20261221-363](2026/CR-20261221-363-mcp-official-logos.md) | 2026-12-21 | v0.291.6 → v0.291.7 | feat | MCP 连接器改用官网正版 logo（8 个图标本地打包在 `apps/web/public/mcp-logos/`：北大法宝 / 企查查 / 华宇元典 / ima / 腾讯文档 / 腾讯会议 / GitHub / 通达信），删除自绘 McpLogo，列表改 `<img>` 渲染 | apps/web、docs | A | 生效 |
| [CR-20261221-364](2026/CR-20261221-364-doc-library-page.md) | 2026-12-21 | v0.291.7 → v0.291.8 | feat | 新增文档库页面 `/library`（侧栏入口，非弹窗）：筛选 + 树状 历史对话（会话本地持久化、点击恢复）/ 文档产出（审查报告 docx/pdf/md 下载、上传文档、数据导出 xlsx）；文件类型配色 Word 蓝 / PDF 红 / 表格绿 / Markdown 紫；账号菜单新增「个性化」弹窗可改四类配色并即时生效 | apps/web、docs | A | 生效 |
| [CR-20261221-365](2026/CR-20261221-365-splash-condense-flash.md) | 2026-12-21 | v0.291.8 → v0.291.9 | feat | 开屏退场动画改为：整页（纸色底 + 内容）向中心凝缩成 68px 黑色圆球 → 白色闪光一下 → 黑球缩小淡出并卸载；保留 reduced-motion 直通 | apps/web、docs | A | 生效 |
| [CR-20261222-366](2026/CR-20261222-366-mcp-upward-send-feedback.md) | 2026-12-22 | v0.291.9 → v0.291.10 | fix | 对话页：MCP 连接器飞层改底边对齐、向上展开（不再被视口底部截断）；移除「已优化 · … · 再点魔棒还原」状态行及配套状态；发送按钮空输入淡蓝 `#9cc2ee`、有内容深蓝 `#4176e6`（hover `#3567d2`），清空回落 | apps/web、docs | A | 生效 |
| [CR-20261222-367](2026/CR-20261222-367-composer-fixed-expand-popovers.md) | 2026-12-22 | v0.291.10 → v0.291.11 | fix | 对话页：开始与对话共用定高 flex 列，输入框固定在初始位置、消息区内部滚动；超长输入右上角放大按钮进入全屏编辑（textarea 撑满、Esc/收起/发送退出）；上下文指示环 14→18px、浮层 320→256px 并优先右上展开（不足回落右对齐）；Skill 同 MCP 右上展开；tooltip/aria「还原优化前的提示词」→「还原」 | apps/web、docs | A | 生效 |
| [CR-20261222-368](2026/CR-20261222-368-assistant-streaming-agent-runtime.md) | 2026-12-22 | v0.291.11 → v0.292.0 | feat | 对话页合规助手 SSE 流式 agent 运行时：新增 `domains/assistant`（contracts / 只读工具注册表与权限/超时/参数闸门 / 本地规划器 / SDK 形状事件 runtime，可选模型 tool-calling loop + 失败回落）、`POST /api/v1/assistant/runs`、`openai_compat.complete_chat`、两个 `IDCA_ASSISTANT_*` 配置；前端改流式消费并展示「思考/工具调用」trace，删除前端正则路由；新增 `Agent架构审核-20261222.md` 与 7 项测试 | src、apps/web、tests、docs | A | 生效 |
| [CR-20261222-370](2026/CR-20261222-370-ui-feedback-batch.md) | 2026-12-22 | v0.292.0 → v0.292.1 | fix | UI 反馈批次：Skill 只留名称（高 249→143）；上下文浮层始终向右上并夹紧视口；侧边栏收起按钮移到左上、收起态固定定位不占流（formY 723 不变）；余额换金色莫比乌斯环（小时额度 / 剩余数字 / 周额度·总用量）与蓝色上下文环区分；账号设置改 3 个页签 + 固定头/滚动内容；字号 token 13/15→14/16、316 处小字号归并；模型目录 31→19 仅 7 家并去 ModelMark | apps/web、docs | A | 生效 |
| [CR-20261222-369](2026/CR-20261222-369-assistant-session-mcp-hooks-subagents.md) | 2026-12-22 | v0.292.1 → v0.293.0 | feat | 对话助手 v2：迁移 0077 新增 `assistant_preferences/sessions/runs/run_events`；权限四档/模型选择/MCP 开关改服务端 `preferences + options` 并校验；会话列表/恢复/fork/删除/run 事件/取消接口；真实 MCP Streamable HTTP 客户端（initialize/tools-list/tools-call、只读/HTTPS+SSRF/权限码/超时闸门）；hooks 注册表（UserPromptSubmit/PreToolUse/PostToolUse/Stop/SubagentStop，内置 mode_gate/tool_budget/result_limit）；`law_researcher` 子 agent 与 `delegate_law_research`；前端改服务端会话、模型/权限/MCP 去 localStorage、停止生成按钮；`IDCA_ASSISTANT_SESSION_RETENTION_DAYS` + 清理脚本 + 14 项测试 | src、alembic、scripts、apps/web、tests、docs | A | 生效 |

| [CR-20261222-371](2026/CR-20261222-371-vendor-model-catalog.md) | 2026-12-22 | v0.293.0 → v0.293.1 | fix | 模型选择：`VENDOR_MODEL_CATALOG` 补回七家 19 个模型目录（DeepSeek/Doubao/GLM/Hy/Kimi/MiniMax/Qwen，仅名称、无 logo）；合并服务端真实 options（auto/local/已配置可用项）与目录未配置项（available=false、disabled、原因明示），不恢复假可选；`setModelOptions(withVendorModelCatalog(options.models))` | apps/web、docs | A | 生效 |
| [CR-20261222-372](2026/CR-20261222-372-assistant-true-streaming-usage-session-lock.md) | 2026-12-22 | v0.293.1 → v0.294.0 | feat | 对话助手真流式与 usage：`OpenAICompatClient.stream_chat`（SSE text/分片 tool_calls/usage，`stream_options.include_usage`，JSON 回落）；runtime 逐 delta 发 `stream_event`、汇总多轮 usage 写 `assistant_runs.usage/result.usage/审计`；迁移 0078 给 `assistant_sessions` 加 `active_run_id/active_run_expires_at`，`acquire_session_lock` 条件 UPDATE → 同会话并发 409/1011，`renew/release` + 启动 `recover_stale_assistant_runs` 回收过期租约；前端上下文环改用最近一次服务端 usage 与 `context_window_tokens`（无 usage 才显示估算），`tool_use` 到达清空流式前言；新增 `assistant_llm_stream_enabled` / `assistant_context_window_tokens` / `assistant_run_lease_seconds` 与 5 项流式/锁测试 | src、alembic、apps/web、tests、docs | A | 生效 |
| [CR-20261222-373](2026/CR-20261222-373-assistant-server-context-compression.md) | 2026-12-22 | v0.294.0 → v0.295.0 | feat | 对话助手服务端上下文压缩：迁移 0079 加 `assistant_sessions.history_summary` / `assistant_runs.compacted`；`compaction.py` 把较早轮次（最近 keep_last 轮以外）用模型（失败/未配置回落确定性规则）折叠为 ≤2000 字摘要，原 runs 保留但 `compacted`；`load_history_messages` 摘要优先 + 跳过 compacted，`session_detail` 摘要消息 + 过滤，fork 复制摘要/标记；新增 `POST /assistant/sessions/{id}/compress`（keep_last 2–20 默认 6，运行中 409，审计 `assistant_session_compressed` 不记正文）与前端真实压缩调用；3 项压缩测试 | src、alembic、apps/web、tests、docs | A | 生效 |

| [CR-20261222-374](2026/CR-20261222-374-topbar-plugins-account-layout.md) | 2026-12-22 | v0.295.0 → v0.295.1 | feat/fix | 新增桌面顶部菜单栏（左开关/后退前进/文件编辑视图帮助/快捷键/关于）、插件页 `/plugins`（8 MCP 连接器 + 5 技能、搜索、服务端偏好开关）；账号设置弹窗及 /account 改 B 端左栏导航、弹窗宽 900px；莫比乌斯余额缩回账号行右侧 32×18（中心数字 11px）；账号名 16→14px；聊天高度扣 36px 顶栏 | apps/web、docs | A | 生效 |
| [CR-20261222-375](2026/CR-20261222-375-assistant-quota-usage-ledger.md) | 2026-12-22 | v0.295.1 → v0.296.0 | feat | 对话助手治理：迁移 0080 新建 `assistant_usage_daily`（按用户+UTC 日：runs/tool_calls/compressions/prompt/completion/total tokens，唯一 user+day）；`usage.py` `record_usage` 原子 upsert、`usage_snapshot`、`enforce_daily_token_quota`（超限 429 + Retry-After 到日界）；`ratelimit.py` 进程内 60s 滑动窗口（默认 60 次/分钟，0 关闭）；`POST /assistant/runs` 与 `/sessions/{id}/compress` 接限流与每日 token 配额；新增 `GET /assistant/usage`；`_persist_run` 与压缩成功后记账；新增 `IDCA_ASSISTANT_RATE_LIMIT_PER_MINUTE` / `IDCA_ASSISTANT_DAILY_TOKEN_QUOTA` 与 5 项用量测试 | src、alembic、tests、docs | A | 生效 |
| [CR-20261222-376](2026/CR-20261222-376-assistant-hooks-audit-usage-ui.md) | 2026-12-22 | v0.296.0 → v0.297.0 | feat | 对话助手 hooks 完备性与逐工具审计：`HookSpec` + `register_hook(..., matcher=, timeout_seconds=)`，async hook 超时（`IDCA_ASSISTANT_HOOK_TIMEOUT_SECONDS` 默认 2s；超时/异常跳过，CancelledError 上抛），`describe_hooks` 形状不变；`execute_tool` 每条路径（未知/参数错/hook 拒/权限拒/超时/异常/成功）在 `run_id` 非空时写 `assistant_tool_called` 审计（run_id/tool/ok/code/duration_ms/permission_profile/read_only/MCP server_id，经 `ToolContext.audit_context` 带 IP/UA/trace，不记参数与正文）；子 agent 继承 audit_context；前端 `getAssistantUsage` + 上下文浮层「今日助手 N 次运行 · tokens · 配额剩余/不限额」（挂载与每次发送后刷新）；3 项 hooks/审计测试 | src、apps/web、tests、docs | A | 生效 |
| [CR-20261222-377](2026/CR-20261222-377-assistant-tenant-mcp-registry.md) | 2026-12-22 | v0.297.0 → v0.298.0 | feat | 租户级 MCP 服务器注册表：迁移 0081 新建 `assistant_mcp_servers`（(tenant_id,connector) 唯一；url/token_encrypted/permission/read_only/enabled/allowed_tools/allow_private_networks/timeout_seconds）；`mcp_secrets.py` AES-256-GCM token 加密（`IDCA_ASSISTANT_MCP_SECRET_KEY` 或 JWT secret 派生，接口只回 has_token）；`mcp_registry.py` 字段校验/`config_from_row`/`load_tenant_mcp_servers`；5 个管理端点 `GET/POST /assistant/mcp-servers`、`PATCH/DELETE /{id}`、`POST /{id}/test`（settings:read / settings:write，审计不含 token）；`mcp.py` 支持并双重过滤 `allowed_tools`；options/preferences/prepare_run/runtime 合并租户服务器（同 connector 覆盖环境变量）；新增 3 项加密/CRUD/allowlist 测试 | src、alembic、tests、docs | A | 生效 |

| [CR-20261222-378](2026/CR-20261222-378-account-modal-proportion-legal-pages.md) | 2026-12-22 | v0.298.0 → v0.298.1 | fix | 账号设置弹窗固定比例 880×680（`h-[680px] max-h-[86vh] max-w-[880px]`），左侧 5 个目录（新增隐私政策/使用条款）切换时外框尺寸完全不变、内容区内部滚动并回顶；新增内置隐私政策与使用条款全文（各含更新日期、适用范围、权利义务、第三方模型/MCP、责任限制与法务审阅提示） | apps/web、docs | A | 生效 |

| [CR-20261222-379](2026/CR-20261222-379-account-settings-cleanup-scroll-divider.md) | 2026-12-22 | v0.298.1 → v0.298.2 | fix | 账号设置：删除「移除头像」按钮与角色标签（租户管理员/超级管理员）；左侧目录固定 176px + 1px 细分隔线；右侧 tabpanel 独立 `overflow-y-auto`，切换目录后回顶，弹窗仍 880×680 | apps/web、docs | A | 生效 |

| [CR-20261222-381](2026/CR-20261222-381-legal-text-linebreak.md) | 2026-12-22 | v0.298.2 → v0.298.3 | fix | 隐私政策/使用条款排版：9+10 个条款标题由行内 strong 改为块级 h3 + 正文 p 分行；隐私政策「二、我们处理的信息」5 项改为独立 li；正文内容与弹窗固定尺寸/左栏独立滚动不变 | apps/web、docs | A | 生效 |
| [CR-20261222-380](2026/CR-20261222-380-agent-trajectory-eval.md) | 2026-12-22 | v0.298.3 → v0.299.0 | feat | 对话助手 Agent 轨迹评测：新增 `eval/agent/tasks.json` 27 条任务（法规检索 6 + 流程意图 16 + fallback 2 + 工作区概览 1 + prompt injection 2；字段 expected_intent/required_tools/allowed_tools/forbidden_tools/expected_any/must_not_contain）；`domains/assistant/trajectory_eval.py` 纯函数 `score_task`（无错误/意图/工具 allowlist/文本证据四维）+ `summarize`（通过率/intent/tool/text/错误/forbidden/engine/tokens/平均耗时）+ `validate_tasks`；`eval/agent/run_agent_eval.py` 登录→逐条 SSE→JSON 报告（`--base-url/--email/--password/--dataset/--out/--limit/--timeout`，退出码 0/1/2）+ README；新增 `tests/test_agent_eval_harness.py` 6 项（数据集与 match_intent 对齐、评分、汇总、校验、HTTP 三题端到端） | eval/agent、src、tests、docs | A | 生效 |
| [CR-20261222-382](2026/CR-20261222-382-assistant-subagent-expansion.md) | 2026-12-22 | v0.299.0 → v0.300.0 | feat | 对话助手 subagent 扩展：新增第二个受限子 agent `workspace_analyst`（只允许 `workspace_overview`，`delegate_workspace_analysis` 工具、`review:read`、最大 2 轮 / 3 次工具 / 30s）；`SubagentSpec.max_tool_calls` + `hook_state.tool_budget` 覆盖 `builtin.tool_budget`（子 agent 独立预算，law 6 / workspace 3，主 run 仍用全局）；新增 `SubagentStart` hook 事件并在 `run_subagent` 派发（detail agent/allowed_tools/max_turns，Stop 对称）；runtime system prompt 增补 workspace 子 agent 提示；5 项 subagent 测试（工具白名单 / 生命周期 hook / 独立预算 / 子工具审计 run_id 继承） | src、tests、docs | A | 生效 |
| [CR-20261222-383](2026/CR-20261222-383-knowledge-base.md) | 2026-12-22 | v0.300.0 → v0.301.0 | feat | 文档库下新增个人知识库 `/knowledge`：侧栏「知识库」入口；**随账号转移**（云端 4 表 + 迁移 0083 + 16 个 `/api/v1/knowledge` 接口 + 账号隔离/审计 + 历史版本 50 条 + 导入 + 搜索 + RAG）与**不随账号转移**（File System Access + IndexedDB 本地文件夹，.md 直接读写、内容不出浏览器、本地检索/摘录问答）；Markdown 编辑/预览、frontmatter tags/aliases、`[[双链]]`/别名/反链/大纲、改名自动改写链接、关系图谱；RAG 标题感知分块（约 500 字 / 75 字重叠）+ 中文 bigram+IDF、逐条引用核验、悬空 `[n]` 与失败回退摘录式、无命中拒答；本地适配层与云端行为对齐；25 项后端测试 + 30 组前端库测试 + 48 项浏览器 E2E + 五档响应式；设计参考文档 49 个核实来源 | src、alembic、apps/web、tests、docs | A | 生效 |
| [CR-20261222-384](2026/CR-20261222-384-user-settings-center.md) | 2026-12-22 | v0.301.0 → v0.302.0 | feat | 个人设置中心 Phase 1（先文档后实现）：`docs/设置中心开发文档-20261222.md` 逐项适配 WorkBuddy 截图并明确桌面端不适用项；迁移 0084 新建 `user_ui_preferences`（theme_mode/theme_accent/font_size/link_open_mode/tool_content_guard）；`GET/PUT /api/v1/me/ui-preferences`（Literal 校验 + 审计）；`guard_tool_content` 接入 `execute_tool`（命中提示注入模式加警示 + `data.content_guard`，默认开启、由用户偏好控制）；新增 `/preferences` 页（通用/外观/对话与安全/数据与安全只读/关于与帮助 + 搜索）、`uiPreferences.ts` 主题应用（浅色/深色/系统 + 4 强调色）、对话字号 5 档与助手链接打开方式、AppShell/TopBar 偏好设置入口；4 项偏好/防护测试 | src、alembic、apps/web、tests、docs | A | 生效 |

| [CR-20261222-385](2026/CR-20261222-385-plugins-mcp-skills.md) | 2026-12-22 | v0.302.0 → v0.302.1 | feat/fix | 插件页：MCP 自助添加（标准范式 JSON/预设/令牌加密/移除）、技能本机 localStorage/云端双模式、5 个内置技能启停、启用后按 triggers 自动选技能（本地/模型均出 thinking，模型注入 prompt）；顶栏去返回前进箭头；main `scrollbar-gutter:stable` 稳定切 tab 宽度；插件页删除只读字样；新增 assistant_skills 表/迁移 0082/4 个技能接口；同时带上并行 CR-380/382/383/384 已完成工作 | apps/web、assistant、docs | A | 生效 |

| [CR-20261222-386](2026/CR-20261222-386-typography-scrollbars-context-nav.md) | 2026-12-22 | v0.302.1 → v0.302.2 | feat/fix | 透明轨道+细圆角滚动条（去白底）；字号整体上调 WorkBuddy 尺度（xs15/sm17/base17/2xl32、侧栏16、hero38、输入17）；插件页 MCP/技能统一滑动开关；上下文弹层 340px 重排不再挤；右侧悬停对话位置导航（当前项高亮+点击平滑跳转）；侧栏收起/展开 300ms 宽度+位移+淡入淡出 | apps/web、docs | A | 生效 |
| [CR-20261222-387](2026/CR-20261222-387-assistant-knowledge-base-tools.md) | 2026-12-22 | v0.302.2 → v0.303.0 | feat | 对话助手接入云端个人知识库只读工具：`search_knowledge_base`（query 1–200，可选 kb_id，limit 1–5；按当前 tenant+user 聚合全部云端知识库，复用 CR-383 `search_kb_notes` 的 bigram/IDF 检索，返回 kb/note id/标题/目录/标签/snippet/score，明确本地文件夹知识库不在服务端）与 `read_knowledge_note`（kb_id+note_id，`get_note_detail`，正文最多 4000 字并标截断）；均 `document:read`、`read_only`；跨账号/未知 ID 统一 not_found；加入 TOOL_SPECS（模型 loop 自动发现，本地规划器不变）、runtime system prompt 增补说明；新增 4 项测试（工具注册、自有库检索/读取、账号隔离/权限、空结果） | src、tests、docs | A | 生效 |

| [CR-20261222-388](2026/CR-20261222-388-dark-topbar-hover-contrast.md) | 2026-12-22 | v0.303.0 → v0.303.1 | fix | 深色主题顶栏 hover 闪白/文字不可见：TopBar 改用 `hover:bg-side-active`/`bg-side-active`/`hover:bg-side-hover` 主题 token；globals 补齐 hover 硬编码浅灰的深色兜底（eceae6/e9e8e5/e2e0db/f3f2ef/f5f5f4/white → #2d353e）；实测深浅色 hover 文字均可见、菜单项可读 | apps/web、docs | A | 生效 |

| [CR-20261222-389](2026/CR-20261222-389-permission-menu-typography.md) | 2026-12-22 | v0.303.1 → v0.303.2 | fix | 对话页底部权限菜单字号回收：标题 17→14px、说明 15→13px、图标 15px、EXP 11px；菜单宽仍 288px、高约 291px，无溢出，文案/选择逻辑不变 | apps/web、docs | A | 生效 |
| [CR-20261222-390](2026/CR-20261222-390-context-popover-compact.md) | 2026-12-22 | v0.303.2 → v0.303.3 | fix | 上下文用量浮层：删除底部「今日助手」页脚（及对话页只为该页脚做的 usage 状态 / 请求清理；`GET /assistant/usage` 保留）；浮层整体 `zoom: 0.8` 等比例缩放（基准 340px → 约 272px，字号/间距/色条一起缩），横向偏移钳制按 `340 * 0.8` 计算；不涉及后端 / 迁移 | apps/web、docs | A | 生效 |

| [CR-20261222-392](2026/CR-20261222-392-chat-skill-menu-switches.md) | 2026-12-22 | v0.303.3 → v0.303.4 | feat/fix | 对话页快捷 Skill 菜单每行增加 MCP 同款滑动开关（role=switch）：读取 `/assistant/skills` + 合并本机 localStorage 技能，服务端/本机启停分别 PATCH/写回 localStorage，与插件页及 AI 自动匹配共用状态；飞层加宽至 224px、可滚动；点击技能名仍填入提示词 | apps/web、docs | A | 生效 |
| [CR-20261222-393](2026/CR-20261222-393-sidebar-projects-recent.md) | 2026-12-22 | v0.303.4 → v0.304.0 | feat | 侧边栏「插件」下方改为「项目 / 最近」：项目标题带折叠箭头 + 筛选图标 + `+`（Tooltip「新建项目」）；项目名来自本机新建名册（localStorage 最多 30 个）+ 会话 `project` 字段去重；无项目显示「没有项目」/无匹配「没有匹配的项目」；新建弹窗（必填、≤40 字、Esc）→ 跳 `/?project=name`，对话页读取并在发送时走既有 project 字段；项目点击过滤最近会话；「最近」改用 `listAssistantSessions(30)` 最多 5 条（标题/空「未命名对话」或「无聊天」）→ `/?session=id`，运行结束派发 `idca:sessions-updated` 刷新；原业务模块收进可折叠「合规工具」；移除侧栏 listReviews/历史对话 | apps/web、docs | A | 生效 |

| [CR-20261222-394](2026/CR-20261222-394-knowledge-rag-eval-and-picker-acceptance.md) | 2026-12-22 | v0.304.0 → v0.305.0 | feat | 个人知识库 RAG 评测体系：新增 `eval/knowledge/tasks.json`（10 篇合成合规内训笔记 + 16 题：12 单笔记 / 1 多笔记 / 2 域外拒答 / 1 幻觉探针）；`src/idca/domains/knowledge/rag_eval.py` 纯函数评分（状态 / 检索命中 / 引用完整性含 quote 连续原文 + `[n]` 校验 / 事实关键词覆盖 / 禁止词 / 错误响应）；`eval/knowledge/run_knowledge_eval.py`（独立临时知识库 HTTP 评测、JSON+Markdown 报告、自动清理）；`local_llm_stub.py` 本地 OpenAI 兼容桩（仅验证 `engine=llm` 协议与引用链路，不是模型）；`tests/test_knowledge_rag_eval.py` 11 项；实测摘录式 15/16、LLM 桩 15/16（15 题 engine=llm、引用完整性 16/16、事实覆盖 100%）；发现 `unanswer-002` 弱词面误命中（仅「登记」命中 DPA 笔记，证明缺少最低相关度/覆盖率门槛）；真实外部模型因无 `IDCA_LLM_API_KEY` 未跑；真实 Windows 桌面 Chrome 158 系统文件夹选择器验收通过（原生对话框选择 + 文件编辑授权 + 扫描真实目录 2/2 篇含子目录/tags） | eval/knowledge、src、tests、docs | A | 生效 |
| [CR-20261222-395](2026/CR-20261222-395-sidebar-resizable-no-hscroll.md) | 2026-12-22 | v0.305.0 → v0.305.1 | fix | 侧边栏去横向滚动条 + 右缘拖拽调宽：内容滚动容器 `overflow-x-hidden overflow-y-auto min-w-0`；「项目」筛选 / 新建 tooltip 改右对齐向下显示（不再被滚动容器/侧栏右缘裁切，也不再撑出横向滚动）；`sidebarWidth`（默认 248、范围 200–420、`localStorage.idca.sidebarWidth`）；`<aside>` / 内层去写死 w-[248px]，拖拽时暂停 width 过渡；右缘 `role=separator` 把手（aria 值、6px、hover/active 高亮、键盘左右 ±16、双击复位、pointerdown + window pointermove/up/cancel、body col-resize/userSelect）；收起时不渲染把手 | apps/web、docs | A | 生效 |

| [CR-20261222-396](2026/CR-20261222-396-program-boot-wave-and-close-condense.md) | 2026-12-22 | v0.305.1 → v0.305.2 | feat/fix | 开启程序改用 V3 浪花字符动画（public/splash-wave.html 完整 9s，旧 logo 开屏/退场移除）；关闭程序用整页凝缩黑点+闪光：`#idca-page-root` scale/brightness 380ms + 68px 黑点 + 260ms 闪光 → window.close，失败停静态关闭页；新增 文件→退出程序 / 顶栏× / 移动菜单；退出登录与路由切换不播动画 | apps/web、docs | A | 生效 |
| [CR-20261222-397](2026/CR-20261222-397-account-settings-v5-splash-desktop.md) | 2026-12-22 | v0.305.2 → v0.306.0 | feat | 账号菜单功能并入账号设置：AccountMenu 只留「账号设置 / 退出登录」，移除偏好设置 / 用户管理 / 平台设置 / 开放接口 / 个性化五项与 AppShell 的 personalizeOpen/canManage/canOpenApi/OPEN_API_ROLES；AccountSettings 新增「更多设置」tab（偏好设置入口 `/preferences`、内联 `PersonalizeSettings` 文档配色/恢复默认、按角色显示的管理中心卡片 users/settings/open-api），新增 `onNavigate` 关弹窗，移除旧 adminSection；PersonalizeModal 拆出内联 `PersonalizeSettings` 并保留默认弹窗包装；启动动画替换为用户 V5 像素浪花 `public/splash-wave.html`（5s，原样 8220B），`AppSplash.BOOT_MS` 9000→5000，注释同步；新增 Windows 桌面试用启动器 `scripts/launch_desktop.ps1` + 根目录 `IDCA 软件版.cmd`（检测端口、按需启动 API/web、等待健康检查、Edge/Chrome app 模式独立窗口 + 独立 profile，日志 var/desktop-launch.log；README §5.1.1 说明非离线安装包）| apps/web、scripts、README、docs | A | 生效 |

| [CR-20261222-398](2026/CR-20261222-398-sidebar-memory-no-flicker.md) | 2026-12-22 | v0.306.0 → v0.306.1 | fix | 目录切换侧栏闪现/跳动：模块级 `sidebarMemory` 跨 AppShell 重建保留 user/quota/最近对话/项目/宽度/收起/滚动位置；按 user.id 隔离、退出清空；`restoreSidebarScroll` 回调 ref 绘制前恢复 scrollTop；消除 user=null 清空、默认宽度闪跳；实测 20 links 恒定、scrollTop 107 保留、宽度 318/收起 0 跨路由稳定 | apps/web、docs | A | 生效 |
| [CR-20261222-399](2026/CR-20261222-399-desktop-white-frame-electron.md) | 2026-12-22 | v0.306.1 → v0.307.0 | feat/fix | 软件版窗口边框改白色系：新增 `desktop/` Electron 原生壳（main.cjs 1320×900 / title / backgroundColor #f7f6f4 / contextIsolation+sandbox / external links 系统浏览器 / did-fail-load 重试；package.json + lock，Electron ^45.8.2）；`launch_desktop.ps1` 优先 Electron（清 `ELECTRON_RUN_AS_NODE`、quoted desktop path），未装回落 Edge/Chrome；新增 `Set-AppWindowWhite`（DWM caption=35/border=34 #F7F6F4 + text=36 #141B24，记录返回码）；layout 加 viewport.themeColor + manifest；新增 public/manifest.webmanifest；README §5.1.1 更新。实测 Electron 启动、DWM 返回 0、标题栏截图为白色系 | desktop、scripts、apps/web、README、docs | A | 生效 |

| [CR-20261222-400](2026/CR-20261222-400-local-first-knowledge-hub.md) | 2026-12-22 | v0.307.0 → v0.308.0 | feat | 知识库本地优先重构：每账号一个「总知识库」，默认根目录 `<安装根>/knowledge/<租户>/<用户>/`（`IDCA_KNOWLEDGE_ROOT` 可覆盖），其下可建若干「分知识库」（子文件夹）；笔记为真实 `.md`（frontmatter tags/aliases/extra、Windows 保留名 / 尾部点处理），本地 CRUD / 导入 / 搜索 / 摘录问答（`local-extractive`，不调模型）全部走本机服务；新增 `knowledge_local_bases`（迁移 0085）+ `local_store.py` / `local_frontmatter.py` / `knowledge_workspace.py` 15 个 `/api/v1/knowledge/workspace` 端点；每分知识库独立「同步云端」开关（默认关，本地为源按标题对账镜像到同 id 云端副本；关闭确认后删除云端副本、本地保留；立即同步 / 从云端恢复）；旧云端库自动迁移为已同步分知识库；旧浏览器本地文件夹改为一次性导入（移除旧登记、不删原文件）；新 `KnowledgeHub` 工作区 + `knowledgeWorkspaceApi.ts`；删除旧 `KnowledgeWorkspace` / `KnowledgeAskPanel` / `knowledgeApi` / `knowledge-e2e.mjs`；新增 `tests/test_knowledge_workspace.py` 12 项 + 新 E2E `knowledge-hub-e2e.mjs` 129 项（真实 8000 + 默认 knowledge 根 129/129） | src、alembic、apps/web、tests、docs | A | 生效 |

| [CR-20261222-401](2026/CR-20261222-401-desktop-frameless-custom-topbar.md) | 2026-12-22 | v0.308.0 → v0.308.1 | feat/fix | 桌面版去原生标题栏：Electron `frame:false` + preload `idcaDesktop` 桥（minimize / toggleMaximize / isMaximized / close / maximize 事件）；TopBar 仅 Electron 显示最小化/最大化/还原（保留关闭 × 及凝缩黑点动画），Header 空白/品牌区可拖动、交互元素 `no-drag`；`AppSplash` 关闭优先 `idcaDesktop.close()`；实测无原生栏、最大化/还原、自定义 X 关闭生效；普通浏览器保持原样 | desktop、apps/web、README、docs | A | 生效 |
| [CR-20261222-402](2026/CR-20261222-402-sidebar-delete-brand-font.md) | 2026-12-22 | v0.308.1 → v0.309.0 | feat | 侧边栏「项目 / 最近 / 工作台」统一折叠按钮 + 删除：最近对话用既有 `deleteAssistantSession` + 确认弹窗（删当前会话回 `/`），项目删除写入 `idca.projectsHidden.v1` 隐藏归类（会话保留，重建同名解除）；「合规工具」→「工作台」；侧栏字号整体缩小（SideRow 16→13 / 图标 18→16、标题 15→13、行/空态/输入 14→12、tooltip 11、账号 14→12+头像 24→20、菜单 w-48/text-xs→w-40/12px、brand 20→16）；复制用户 `莫比乌斯logo-黑.svg` 到 `public/logo.svg`，侧栏 / 移动顶栏 / 登录品牌改为 logo + 海晏（暗色反相），layout/manifest/TopBar/Splash 文案改海晏，删除 TopBar 最小化左侧标题文字；生成 web icon.png / favicon.ico / desktop icon.ico（512 白底圆角）；desktop main title 海晏 + icon + productName；`IDCA 软件版.cmd` 改名 `海晏.cmd`，桌面快捷方式 `海晏.lnk` + 新图标；README 更新；DWM 只用于浏览器回退 | apps/web、desktop、scripts、README、docs | A | 生效 |
| [CR-20261223-001](2026/CR-20261223-001-readme-rewrite-fact-check.md) | 2026-12-23 | v0.309.0 → v0.309.1 | docs | 重写根目录 README：12 节结构、7 个 shields.io 徽章、2 张 Mermaid 图（系统架构 / 核心审查链路）、界面截图占位、10 项状态表、贡献方式与许可证 / 第三方素材说明；修正版本（v0.308.1→v0.309.0，本次 PATCH 至 0.309.1）、迁移（0072→0001–0085）、规模统计（146 个 Python 文件 / 58 表 / 85 迁移 / 243 路由 / 116 测试模块 / 45 份封存报告）、口令散列乱码与 503 适用范围；补充 Docker 基础编排未挂载知识库警告与合规助手能力；明确无 LICENSE，第三方 Logo / 设计参考图授权待确认；PATCH 版本同步 `pyproject.toml` / `uv.lock` / `src/idca/__init__.py` | README、docs、版本号 | 文档维护 | 生效 |
| [CR-20261223-002](2026/CR-20261223-002-readme-concise.md) | 2026-12-23 | v0.309.1 → v0.309.2 | docs | 按用户反馈精简 README：382 行 / 12 节 → 148 行 / 8 节（约 33 KB → 11.5 KB），保留简介、核心特性状态表、2 张 Mermaid 图、截图占位、快速开始、使用说明、精简目录、质量与限制、贡献与许可；删除逐项 CI / 评测 / 角色 / 配置 / 第三方素材长表并改为短句 + 原始文档链接；克隆与 Issues 链接同步为仓库更名后的规范地址 `lo-pei/Haiyan-Data-Compliance-Agent`；PATCH 版本同步 `pyproject.toml` / `uv.lock` / `src/idca/__init__.py` | README、docs、版本号 | 文档维护 | 生效 |

## 7. Agent 冷启动流程

```
1. 读 docs/changelog/STATE.md                 → 当前基线、已完成、阻塞项、下一步
2. 读本文件第 6 节索引表末 5 行                → 最近发生了什么
3. 打开最近 1~2 个 CR 详情                     → 改动意图、影响面、遗留问题
4. 读 docs/项目开发计划书.md 对应章节           → 设计约束与验收标准
5. 核对代码/文件现状与上述记录是否一致          → 不一致先以新 CR 纠正，再开工
```

## 8. 自检清单

- [ ] 新 CR 文件名符合 `CR-YYYYMMDD-NNN-<slug>.md`
- [ ] 版本号已递增且符合 MAJOR/MINOR/PATCH 判定
- [ ] 影响范围六维已逐项确认
- [ ] 回滚方案可直接执行
- [ ] 索引表已追加一行
- [ ] `STATE.md` 已重写
- [ ] commit message 含 CR 号
