<!-- 自动生成，勿手工编辑。由 scripts/build_data_manifest.py --generate 生成，--check 校验。 -->

# 海晏 IDCA 数据快照

> 自动生成，勿手工编辑。数据或规则变化后运行 `python scripts/build_data_manifest.py --generate` 重新生成，并用 `python scripts/build_data_manifest.py --check` 校验与 manifest、README、版本、迁移 head 的一致性。

- 生成时间（UTC）：2026-12-30T16:46:25Z
- 项目版本：0.407.3
- 迁移 head：`0099_revision_finding_dispositions`
- 机器可读清单：`docs/data-manifest.json`（schema `idca-data-manifest/1`）

## 规则

| 指标 | 数值 | 口径 / 来源 |
| --- | ---: | --- |
| 规则 YAML 分册 | 11 | `src/idca/rules/builtin/*.yaml` |
| 义务域（obligation_domains） | 11 | 按 YAML 规则分册计，对应 README“11 个义务域”口径 |
| 规则条数 | 45 | 各分册 `rules` 合计 |
| 规则分类（category 去重） | 9 | 规则 `category` 唯一值（与义务域口径不同） |
| 核心法律/条例 | 4 | 按 `law_code`（缺省回退 `law`）去重 |
| 规则集版本 | 2026.12.24 | 各分册 `version`（须一致） |

- 口径说明：**义务域 = YAML 规则分册数（11）**；**规则分类 = `category` 去重（9 类）**。两种口径不同，分别列示，不混用。
- 规则分类（9）：个人权利、共享与委托、告知与同意、安全与留存、平台治理、敏感个人信息、数据跨境、未成年人保护、自动化决策
- 核心法律/条例（4）：CSL、DSL、NDSR、PIPL
- 规则分册（11）：01_notice.yaml、02_rights.yaml、03_sensitive.yaml、04_sharing.yaml、05_minor.yaml、06_crossborder.yaml、07_automation.yaml、08_security.yaml、09_platform.yaml、10_data_security.yaml、11_network_security.yaml

## 法规库

| 指标 | 数值 | 口径 / 来源 |
| --- | ---: | --- |
| 法规笔记 | 1106 | frontmatter 的 `law_metadata_schema` 为 `idca-law-md-v1` 的本地活动笔记 |
| 法域类目 | 39 | `jurisdiction` 按 `/` 取首段后去重 |
| 细分标签 | 98 | `jurisdiction` 完整值去重 |
| 法条分库 | 10 | 名称以“法条查询”开头的活动分库 |
| 法域分库 | 7 | 法条分库中名称不含“法律原件” |
| 法律原件库 | 3 | 法条分库中名称含“法律原件” |
| 法规原件 | 449 | 数据库 `law_originals` 行数 |
| DOCX 原件 | 441 | `ext=docx`（大小写与前导点归一） |
| DOC 原件 | 8 | `ext=doc`（大小写与前导点归一） |
| 原件总字节 | 14,540,370 | 数据库 `SUM(size_bytes)` |
| 结构化法规 | 3 | `law_articles` 中 `law_code` 去重 |
| 结构化法条 | 210 | `law_articles` 行数 |

- 法条分库（10）：法条查询 · 中国、法条查询 · 其他国际、法条查询 · 欧盟人工智能与网络安全、法条查询 · 欧盟数据与数字规则、法条查询 · 法律原件（一）、法条查询 · 法律原件（三）、法条查询 · 法律原件（二）、法条查询 · 美国各州隐私与AI法、法条查询 · 美国联邦与行业规则、法条查询 · 韩国
- 结构化法规代码（3）：CSL、DSL、PIPL
- 法规原件扩展名分布：doc 8、docx 441

## 案例

| 指标 | 数值 | 口径 / 来源 |
| --- | ---: | --- |
| 案例 | 42 | base 为 `案例查询 · 典型案例` 的案例笔记 |
| 数据与人工智能专题 | 32 | 相对 base 路径的目录中含 `数据与人工智能` |
| 判决全文 | 8 | 正文行首含 `### 本院认为` / `### 本院查明` / `### 裁判结果` 任一标题 |
| 裁判要点 | 20 | 正文行首含 `### 裁判要点` 标题 |

## 知识库

| 指标 | 数值 | 口径 / 来源 |
| --- | ---: | --- |
| 本地分库 | 12 | 活动分库目录名去重（含“默认知识库”） |
| 本地笔记 | 1155 | 活动 `.md` 总数（排除 `.trash`） |
| ├ 法规笔记 | 1106 | 见“法规库” |
| ├ 案例笔记 | 42 | 见“案例” |
| ├ 使用说明 | 7 | 文件名或 frontmatter `tags` 含“使用说明” |
| └ 未分类 | 0 | 不属于上述三类（应为 0，用于平衡校验） |
| 已登记本地分库（数据库参考） | 12 | `knowledge_local_bases` 行数；README 校验不取此值 |
| 云端分库 | 7 | `knowledge_bases` 行数 |
| 云端笔记 | 675 | `knowledge_notes` 行数 |

- 分类平衡：法规 1106 + 案例 42 + 使用说明 7 = 1155；本地笔记 1155（一致）。

## 口径与来源

- 规则：src/idca/rules/builtin/*.yaml；义务域=YAML 规则分册数；分类=规则 category 去重；核心法律/条例=按 law_code（缺省回退 law）去重；逐分册校验 version 一致、规则 id 唯一、分册非空
- 知识库：knowledge/<tenant>/<user>/<分库>/**/*.md，排除任何 .trash 目录；只读 frontmatter 与正文标题，不解析法规正文语义；本地分库=活动分库目录名去重（含“默认知识库”）；本地笔记=活动 .md 总数；分类须满足 法规+案例+使用说明=本地笔记
- 法规库：本地法规笔记=frontmatter 的 law_metadata_schema 为 idca-law-md-v1；法域类目=jurisdiction 按 / 取首段后去重；细分标签=jurisdiction 完整值去重；法条分库=名称以“法条查询”开头的分库，按名称是否含“法律原件”拆分为法域分库/法律原件库
- 案例：案例 base=案例查询 · 典型案例；数据与人工智能专题=相对 base 路径的目录含“数据与人工智能”；判决全文=正文行首含 ### 本院认为/### 本院查明/### 裁判结果 任一；裁判要点=正文行首含 ### 裁判要点
- 数据库：var/idca.db（SQLite 只读 mode=ro）；法规原件=law_originals 行数，DOCX/DOC 按 ext 归一化后计数，字节=SUM(size_bytes)；结构化法规/法条=law_articles 的 distinct law_code / 行数；云端分库/笔记=knowledge_bases / knowledge_notes 行数；registered_local_bases=knowledge_local_bases 行数（仅供参考）
- 版本：pyproject.toml 的 [project].version 为基准；校验 src/idca/__init__.py、uv.lock 中项目版本、README 版本徽章
- 迁移：alembic/ 迁移链的唯一 head（Alembic ScriptDirectory）；--check 同时校验数据库 alembic_version
- 校验：`python scripts/build_data_manifest.py --check`（对比 manifest / snapshot 时忽略 `generated_at` 与生成时间；校验 README 关键数字、版本源与数据库迁移 head）

---

自动生成文件；请勿手工编辑 `docs/data-manifest.json` 与 `docs/data-snapshot.md`。
