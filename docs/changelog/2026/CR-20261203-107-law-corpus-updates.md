# CR-20261203-107 · 法规语料更新流水线

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-107 |
| 项目版本 | v0.69.0 → v0.70.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（知识库 / 后端） |
| 关联里程碑 | C2 知识更新流水线（计划书 §4.2 法规变更监听、差异比对、影响条款提示、重建索引） |
| 关联 CR | CR-20261203-099/100（法规库与问答）；CR-20261203-104（`/law` 页面） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

C2 已有法规条文检索与单轮问答，但语料只能靠 `scripts/import_law_articles.py` 整份重导：
没有「新语料 → 与现行条文比对 → 哪些规则会受影响 → 人工确认 → 重建索引」的流程，
外部法规修订时既看不出改了哪几条，也无法评估会波及哪些审查规则。

本条把更新做成**提交与生效分离**的更新单：比对结果、受影响规则在提交时固化，
人工确认后才重写条文表（检索索引即条文表本身）并递增语料版本。

## 2. 变更内容

**2.1 数据模型（迁移 0032）**

`law_corpus_updates`：法规代码/名称、提交版本与现行版本、状态（pending/applied/discarded）、
备注、规范化语料 `payload`、差异快照 `diff`、受影响规则 `affected_rules`、创建人、
应用人/时间、创建时间；按 `(law_code, status)` 与 `created_at` 建索引。
与 `law_articles` 一致全租户共享，不带 `tenant_id`。

**2.2 服务层（`domains/law/updates.py`）**

| 能力 | 说明 |
| --- | --- |
| `diff_corpus` | 按条文号比对，输出 added / updated / removed / unchanged；`updated` 记录变化字段（topic/content/law_name/effective_date/source_url），语料版本单独处理，避免版本号一改就全表「变化」 |
| `referenced_numbers` | 解析规则 `article` 文本：中文数字转阿拉伯数字（四十四→44、一百零五→105），支持「第X条」「第X条、第Y条」与「第X条至第Y条」区间 |
| `affected_rules` | 把变更条文号与每条规则的引用集合求交集，返回规则 ID、名称、条文引用与命中的具体条号；仅对 `PIPL` 生效（内置规则只覆盖个保法） |
| `preview_update` | 只比对不落库，供脚本预演 |
| `create_update` | 校验 `corpus_version`，无差异直接拒绝，生成 pending 更新单 |
| `apply_update` | 仅 pending 可应用；按应用时的库状态**重算差异**，增改删条文、重写版本，回写 diff/affected_rules，记 applied_by/at |
| `discard_update` | 仅 pending 可弃用，可追写原因，不动条文表 |

**2.3 接口与权限**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/law/updates` | `law:write` | 提交新语料（结构化 `payload` 或整份 `yaml`，二选一），生成待审更新单并返回差异与影响规则 |
| GET | `/api/v1/law/updates` | `law:read` | 分页，可按 `status` / `law` 过滤，时间倒序 |
| GET | `/api/v1/law/updates/{id}` | `law:read` | 更新单详情（差异、影响规则、备注、应用信息） |
| POST | `/api/v1/law/updates/{id}/apply` | `law:write` | 应用：重写条文表并递增语料版本，返回重算后的差异计数与条文数 |
| POST | `/api/v1/law/updates/{id}/discard` | `law:write` | 弃用待审更新单 |

新增权限码 `law:write`：`platform_admin` / `tenant_admin` 通过角色预设自动获得，
`reviewer` / `auditor` 仍只有 `law:read`；启动时角色同步把新权限补到已有租户。

审计：`law_corpus_update_created`（版本、差异计数、受影响规则 ID）、
`law_corpus_update_applied`（新增/变化/删除/条文数与版本）、
`law_corpus_update_discarded`（备注前 100 字）。

**2.4 运维脚本（`scripts/diff_law_corpus.py`）**

- `--file new.yaml`：只比对并打印差异与影响规则，不写库；
- `--submit`：生成 pending 更新单并写审计；
- `--apply <id>` / `--discard <id>`：应用或弃用，操作者记为 `ops-script`；
- 缺表校验与语料格式错误均给中文提示，退出码 2。

**2.5 前端（`/law` 页「语料更新」区块）**

仅 `platform_admin` / `tenant_admin` 可见：粘贴语料 YAML + 备注 → 提交更新单；
展示最近 5 条更新单的版本变化、状态、差异计数、影响规则与备注，
pending 条目提供服务端确认的「应用 / 弃用」；应用后同步刷新法规清单与条文列表。
审计页补「语料更新提交 / 应用 / 弃用」三个筛选项。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`platform/permissions.py`、`api/deps.py`、`api/schemas.py`、`api/routers/law.py`、`domains/law/service.py`（`_normalize` 公开为 `normalize_corpus`）、新增 `domains/law/updates.py` |
| 前端页面 | 是 | `/law` 页新增语料更新区块；审计页补 3 个事件筛选；`lib/api.ts`、`lib/types.ts` 补 4 个方法与 5 个类型 |
| 数据模型/迁移 | 是 | 迁移 0032 新建 `law_corpus_updates` |
| 配置/环境变量 | 否 | — |
| 规则 DSL / Prompt | 否 | 只读取规则的 `article` 字段做影响提示，不改规则 |
| 部署清单 | 是 | 执行 `alembic upgrade head`；前端随常规构建发布 |

## 4. 兼容性与迁移

- 新增表与接口，不改既有表；`_normalize` 改名 `normalize_corpus` 属内部重构，行为不变；
- 应用更新单会**删除**新语料中不再存在的该法规条文（`law_articles` 无外键引用，删除安全）；
  已引用旧条号的历史问答结果保存在审查/审计之外，不做回溯改写；
- 更新单为全局数据：任一租户管理员应用后，所有租户的检索与问答立即使用新语料；
- 回滚：`alembic downgrade 0031_remediation_tasks` 删除更新单表，移除路由、脚本与页面区块；
  已应用的语料内容需重新导入旧版 YAML 才能回到原状（更新单不保存可一键回滚的旧快照）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**337 passed + 6 skipped**（新增 9 项法规更新用例）；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：无漂移；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖**

| 场景 | 断言 |
| --- | --- |
| 中文数字与条文引用 | 四十四→44、一百零五→105；区间展开 {44,45,46,47}、顿号列举 {17,23}；非条文文本返回空 |
| 三态差异 | 同一语料增 1、改 1、删 1，`updated` 记录 `content` 字段 |
| 影响规则 | 改第四十五条同时命中 44-001（区间）与 45-001（单条）；第九十九条与非 PIPL 返回空 |
| 空更新单 | 与现行一致、缺 `corpus_version` 均 422 |
| 应用 | 增改删落库、版本整体更新、`applied_by/at` 记录；对同一单再次应用 422 |
| 弃用 | 状态 discarded、备注追加原因、弃用后不可应用 |
| API 与权限 | `reviewer` 提交 403（提示 `law:write`）；`admin` 提交 201、列表/详情可读、应用 200、重复应用 422；不存在 404 |
| YAML 入口 | 整份 YAML 提交 201；非对象 YAML 422；弃用 200 |

**5.3 真机验证**

- 脚本预演（dev 库真实 30 条个保法语料）：把版本改为 `2026.12.9` 并在第四十五条追加一句，
  输出「新增 0、变化 1、未变 29」，影响规则命中 `CN-PIPL-44-001` 与 `CN-PIPL-45-001`；
- 浏览器实测（真实接口，临时管理员账号，验证后已删除）：登录 → `/law`，
  「语料更新」区块正常渲染，最近更新单加载成功，后端日志出现 `GET /api/v1/law/updates?limit=5&offset=0 200`；
  1024 宽度下无横向溢出，控制台无 error。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0031_remediation_tasks`（删除 `law_corpus_updates`）；
3. 重启 API，前端回滚构建；
4. 若已应用过新语料，按变更前的 YAML 重新走一次导入或更新单，逐条恢复条文内容。

## 7. 遗留与下一步

- 无自动监听：法规站点抓取、变更订阅与定时比对未实现，仍需人工下载语料后提交（可由 cron 调 `diff_law_corpus.py` 做定期预演）；
- 无审批人会签：只有 `law:write` 单角色校验，提交人与应用人可以是同一人；
- 无版本回滚快照：更新单只存新语料，应用后想回退需重新提交旧语料；
- 删除条文不做引用检查（当前没有表引用 `law_articles`，但问答历史中的条号不会同步标注失效）；
- 差异只到条文号与变化字段，不展示正文逐行 diff；
- 更新单与语料均全租户共享，无租户私有制度库；
- 更新单无留存清理策略。

## 8. 决策记录

- **提交与生效分离**：法规变更影响面大，先固化差异与影响规则、人工确认后再写库，避免误传直接污染全租户检索；
- **应用时重算差异**：提交到应用之间库可能被别的更新单改过，以应用时状态为准，并把重算结果回写更新单；
- **报文版本不计入内容字段**：否则一次版本递增会把所有条文标成「变化」，掩盖真实改动；
- **按规则 `article` 文本解析而不是新增规则元数据**：33 条规则已有人工维护的条文引用，直接解析可零迁移接入，区间写法也能覆盖；
- **全租户共享**：与 `law_articles` 的公共参考数据定位一致，避免每个租户重复导入同一部法律；
- **应用时删除多余条文**：把「法规修订删除某条」也纳入闭环，否则旧条会一直留在检索结果里。
