# CR-20261203-099 · C2 法规库与条文检索

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-099 |
| 项目版本 | v0.61.2 → v0.62.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（知识层 / API） |
| 关联里程碑 | M1 内测（计划书 §4.2 C2 合规问答、§14.2「平台底座 + C2 问答 + C1 单类型审查」） |
| 关联 CR | CR-20261203-098（前一版基线）；C2 问答与前端页面另立 CR |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

计划书把 C2「合规咨询问答与法规检索」列为 M1 交付内容，但此前只有规则引擎与语义审查，
没有任何法规库或检索能力，是 M1 目前最大的交付缺口。

问答的可信度取决于引用能否落到条文，因此本条先做**法规库与条文检索**：
把《个人信息保护法》条文结构化入库，提供关键词 / 条文号检索与引用字段（施行日期、官方链接、语料版本），
为下一步「检索增强的单轮问答 + 拒答」提供底座。

## 2. 变更内容

**2.1 数据模型与迁移（0028_law_articles）**

新建 `law_articles`：`law_code`、`law_name`、`article_no`、`topic`、`content`、`effective_date`、
`source_url`、`corpus_version`，唯一约束 `(law_code, article_no)`。

法规是公开参考数据，表**不带 `tenant_id`**，全租户共享；`topic` 是编者归纳的检索要点
（法条本身没有标题），只用于列表展示与排序。

**2.2 内置语料**

新增 [pipl.yaml](../../../src/idca/knowledge/laws/pipl.yaml)：个保法 30 条与现有 33 条规则直接相关的条文
（告知、同意、敏感信息、第三方提供、自动化决策、未成年人、出境、权利、安全措施、影响评估、泄露通知、罚则等），
`corpus_version=2026.12.1`，附施行日期与官方链接。

**2.3 服务层**

新增 `domains/law/service.py`：

- `import_corpus(payload, dry_run=)`：按「法规代码 + 条文号」幂等写入，只更新内容实际变化的行；
- `ensure_builtin_corpus()`：表为空时导入内置语料，已有数据不覆盖；
- `search_articles(q, law_code, article_no, limit, offset)`：SQL 按关键词做候选过滤，内存按
  「条文号精确命中 100 / 要点 8 / 法规名 4 / 正文 1」加权排序（语料是百条量级，不为 SQLite 与
  PostgreSQL 各写一套全文检索）；
- `list_laws()`、`get_article()`。

**2.4 接口与权限**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/law/articles` | 检索条文，参数 `q` / `law` / `article` / `limit` / `offset` |
| GET | `/api/v1/law/articles/{id}` | 条文详情，不存在 404 |
| GET | `/api/v1/law/laws` | 已入库法规清单、条数、语料版本与官方链接 |

新增权限码 `law:read`，加入 `tenant_admin` / `platform_admin`（全量）以及 `reviewer`、`auditor` 预设；
`submitter` / `steward` 无该权限。

**2.5 启动与导入**

- 启动时（lifespan）调用 `ensure_builtin_corpus`，空表导入内置语料，老环境不动；
- 新增 [import_law_articles.py](../../../scripts/import_law_articles.py)：`--file` 指定语料、`--dry-run` 预演，
  导入成功写审计 `law_articles_imported`（条数、语料版本、文件名）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`api/routers/law.py`、`api/schemas.py`、`api/deps.py`、`api/main.py`、`domains/law/*`、`knowledge/laws/pipl.yaml`、`scripts/import_law_articles.py` |
| 接口 API | 是 | 新增 3 个只读接口；`/rules` 等既有接口不变 |
| 数据模型/迁移 | 是 | 迁移 0028 新建 `law_articles`（不含 tenant 列） |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | — |
| Prompt | 否 | 未接入模型 |
| 部署清单 | 是 | 需执行 `alembic upgrade head`；启动自动导入语料 |
| 权限/安全 | 是 | 新增 `law:read`，随 `sync_role_presets` 同步到既有租户的预置角色；自建角色不受影响 |

## 4. 兼容性与迁移

- `alembic upgrade head` 只新增表，不改既有表；
- 启动导入只在 `law_articles` 为空时执行，已有语料（含后续运营维护的版本）不会被覆盖；
- 语料自带 `corpus_version`，检索结果可回溯语料到某一版；
- 回滚：`alembic downgrade 0027_archive_deliveries` 删表，移除路由与权限码，重启 API。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**283 passed + 6 skipped**（新增 10 项法规库用例）；
- `ruff check src tests scripts eval`：通过；
- `alembic upgrade head` + `alembic check`：无漂移。

**5.2 脚本与接口**

- `import_law_articles.py --dry-run`：预演 30 条新增；实跑写入 30 条，二次运行 0 新增 / 0 更新；
- 用例覆盖：内置语料结构与条号唯一、导入幂等与内容变更、dry-run 不落库、重复条文号拒绝、检索排序（要点 + 正文双命中优先）、
  条文号精确过滤、空查询按条号排序、法规汇总条数、空表启动导入、接口详情 404、`submitter` 无 `law:read` 返回 403。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 或 `alembic downgrade 0027_archive_deliveries` 并移除 `law` 路由与 `law:read` 权限码；
3. 重启 API；已有审查结论不受影响（法规库只读，不参与审查计算）。

## 7. 遗留与下一步

- 语料是**人工录入的条文摘录**，用于检索定位与引用溯源，正式对外引用须以官方发布文本为准，发布前应由法务校核；
- 只覆盖个保法 30 条，数据安全法、网络安全法、行政法规与国标尚未入库；
- 检索是关键词 + 权重排序，无向量检索、BM25、同义词扩展与 rerank；
- 尚无单轮问答、五段式答案、拒答与多轮对话（下一步 CR）；
- 前端法规检索 / 问答页面未做（随问答一起交付）；
- 语料为全局单版本，不能按租户定制或维护私有制度库；
- 无「法规更新监听 → 差异比对 → 影响条款提示」的流水线。

## 8. 决策记录

- **全局表而不是租户表**：法规是公开、全租户一致的数据，按租户存会带来 N 份副本与升级不一致；
  租户私有制度库留给后续单独建表；
- **内置语料随包 + 启动时仅空表导入**：新环境开箱可检索，又不覆盖运营已维护的语料，
  比「每次启动 upsert」更可控；
- **排序放内存**：语料是百条量级，先 SQL 过滤再打分，避免为两种数据库各写一套全文检索；
- **语料用 `article_no` 而不是 `no`**：YAML 1.1 会把 `no` 解析成布尔键，导入时取不到值。
