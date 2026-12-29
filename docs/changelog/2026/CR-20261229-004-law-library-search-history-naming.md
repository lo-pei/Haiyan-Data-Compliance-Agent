# CR-20261229-004 · 法规库 13 项修复：短语检索 / 日期与状态色标 / 版本命名 / 历史沿革 / 导航回退 / 维护规范

## 元信息

| CR 编号 | CR-20261229-004 |
| --- | --- |
| 项目版本 | v0.369.1 → v0.370.0 |
| 变更类型 | feat/fix/data/docs（法规库检索、阅读、历史版本、维护体系） |
| 日期 | 2026-12-29 |
| 责任人 | A（前端/后端/数据） |
| 关联 CR | CR-445/449/452/453（阅读排版、原件、历史沿革）、CR-20261229-001/002/003（目录、快照、版录入） |
| Git commit | 见包含此文件的提交 |

## 用户 13 项要求与落地

| # | 要求 | 落地 |
| --- | --- | --- |
| 1 | 检索页显示公布日期 / 施行日期；现行绿、修改蓝、废止红 | 检索行两行布局：标题 + 状态胶囊 + `公布日期` / `施行日期` / 法域·层级；状态色：现行有效 `#e8f5ec/#1f7a3d`（绿）、已修改 `#e8f0fb/#1f5fa8`（蓝）、已废止 `#fdeceb/#b42318`（红）；即将实施/待生效琥珀，其他中性灰；笔记摘要新增 `publish_date / effective_date`（从元数据表解析） |
| 2 | 检索「网络安全法」结果不对，核对检索规则 | 新增**短语检索模式** `mode=phrase`：整段查询去空格标点后按完整短语匹配（英文按空格 AND），修复原二元切词 OR（网络/安全）命中 158 条（危险化学品安全法等）问题；标题命中 > 标签/别名 > 正文提及，分组展示；旧模糊模式仍供知识库问答/助手使用（`mode=fuzzy` 默认，旧测试保持）；新增 `test_law_phrase_search_dates_and_phrase_mode` |
| 3 | 检索到历史版本且要区分，用（某某年修正）不用「2025 年版」 | 201 个原件版本笔记改名：`法律名（YYYY年制定 / YYYY年修订 / YYYY年第N次修正）`；删除全部「年版」；如 `网络安全法（2016年制定）`、`（2025年第一次修正）`、`仲裁法（2017年第二次修正）`、`（2025年修订）`、`档案法（2020年修订）`；检索结果直接显示版本后缀；同名最新原件与主笔记去重，避免重复 |
| 4 | 鼠标宏上一步/下一步不能跨越太大，应回上一个点击 | 法规库内点击（结果/标签/关闭/返回/版本/相关/筛选）用 `pushState` 记录完整视图（activeTab/openedIds/query/filters/scrollTop）；`popstate` 还原；知识库首页→法规库也改用 `pushState` 并监听 `popstate`；Back/Forward 逐次回放上一个点击，不再跳回别的目录 |
| 5 | 历史沿革仅展示历史法律及公布日期，点击可跳对应法律 | 左侧历史沿革重写：仅「公布日期 + 版本标题」；已入库版本可点击互跳；缺失版本标「待补原件」不可点；移除会议细节、修正次数、「查看该版本→」、「当前版本」等冗余文字；当前版本也以版本标题展示（如 `中华人民共和国网络安全法（2025年第一次修正）`）；无原件法律回退为当前法律+公布日期 |
| 6 | 在顶部不要出现回到顶部，向下滚动一定距离才渐显 | 新增 `showBackTop`（滚动 >220px 才显示）；回顶按钮 opacity/translate 200ms 渐显，顶部时 `opacity-0 pointer-events-none`、aria-hidden、tabIndex -1；点击平滑回顶后隐藏 |
| 7 | 下载提示应在按钮下方、不要挡回顶；两按钮上移 | `TooltipHint` 新增 `placement="bottom"`；下载提示改到按钮下方；回顶提示仍在上方；两按钮容器由 `bottom-1.5 right-1.5` 上移到 `bottom-14 right-2.5`（36px 圆钮+8px 间距）；实测 tooltip top 782 > button bottom 774，且不与回顶（704–740）重叠 |
| 8 | 根据公布说明制作历史沿革；首次施行在文末；后续修正施行日检索不到做表单；食品安全法同理；缺失名单 | 升级 `parse_history_events`：支持「YYYY年…第一次修订/第二次修订」「刑法修正案多次修正」「公司法 2005 修订 + 2013/2018 修正」等，修正了 19 条原解析漏事件；全量重算 378 原件、830 事件并共享；网络安全法：2016 制定(2017-06-01 施行) → 2025 第一次修正(2026-01-01)；食品安全法：按用户文本补 5 事件（2009 制定/2015 修订/2018 第一次修正/2021 第二次修正/2025 第三次修正），2021 原件改名 `（2021年第二次修正）` 并标已修改；施行日期推导（原件元数据/正文文末/主笔记）填 318 条，513 条待补进表单；历史版本缺失 453 条 / 182 部法律（高优先 109）与现行法原件缺失 632 条进表单；无编造 |
| 9 | 建立法规数据库维护/命名/储存规范与表单，供后续 Agent 使用 | 新增 [法规数据库维护规范.md](../法规数据库维护规范.md)（数据分层、中国法/标准/外国法命名、历史沿革/施行日期、检索规则、阅读导航、10 步维护流程、禁止事项）；新增 `scripts/export_law_maintenance.py` 生成 `法规数据库维护表单.xlsx`（填写说明/待补历史版本原件/待补现行法原件/待补施行日期/版本登记）+ 3 个 CSV；`export_law_catalog.py` 增加维护链接与版本命名/待补统计 |
| 10 | 打开法条时公布/修正说明应与法条同一文本、第一时间显示、不弹动 | 公布/修正说明**写入笔记正文** `## 条文全文` 第一段（547 篇有全文笔记：369 原件库、2 同名原件、176 元数据生成）；新增 `scripts/embed_law_promulgation.py`（幂等）；`LawBody` 识别首段并渲染 `data-law-promulgation`（仿宋/缩进/两端对齐）；删除前端异步 `promulgationDisplay` 拼接；正文与说明由同一个 `detail.content` 一次渲染，消除异步插入造成的跳动 |
| 11 | 返回/关闭法条后检索页回顶；检索结果 A–Z | 打开法条/切到版本时保存视图滚动；`返回`/关闭标签/浏览器 Back 恢复检索词、筛选、滚动位置（实测 300→打开→Back 300；`返回` 也 300；切版本 Back 恢复 450）；打开新法条从顶部开始；检索结果按中文拼音 A–Z 排序（去版本后缀的法律名，再主笔记优先/版本日期新→旧）；正文提及组内同样 A–Z |
| 12 | 全部解决并检查修复效果 | 见 §验证 |
| 13 | 统一外国法命名（一国或一州内统一即可） | 新增 `apps/web/src/lib/lawNaming.ts`：外国法显示名统一——中文译名（原文名/英文简称，有则附）；美国州/市全称（加州→加利福尼亚州、纽约→纽约州、伊利诺伊→伊利诺伊州、科罗拉多→科罗拉多州）；英国/澳/加去掉《》年份式；英文与中文间统一空格；明确映射 outliers（UK GDPR、Online Safety Act、DUAA、PIPEDA、Bill C-27、纽约 RAISE、Local Law 144、FTC 第 5 条、韩国位置信息法等）；同法域别名（加州↔加利福尼亚州、纽约↔纽约州等）在短语检索中互通；规则写入维护规范 §2.3；实测 `加州数据经纪商删除` 与 `加利福尼亚州数据经纪商` 均可命中，显示 `加利福尼亚州数据经纪商删除法（Delete Act）` |

## 数据变更与备份

- 原件版本：201 个原件 Markdown 重命名（H1 + 文件名 + `law_originals.note_id` 同步）；378/378 原件↔笔记链接有效；17 个历史版本状态改 `已修改`（标签与元数据同步），361 个现行；
- 历史沿革：`normalize_law_versions.py` 更新全部 378 行 `history_json`；830 个事件（含食品安全法 2025 新增、网络安全法第一次修正、律师法/注册会计师法 2026 合成事件待核对、澳门基本法无说明）；每事件增加 `effective_date/effective_source`；
- 公布说明：`embed_law_promulgation.py` 更新 547 篇本地 Markdown；7 个源分库同步云端；`knowledge_chunks` 22,931；原件 BLOB 378 行 11,783,873 bytes 不变；
- 备份：`var/backups/idca-before-law-normalize-<stamp>.db`、`knowledge-law-originals-before-normalize/`、`knowledge-law-before-promulgation-<stamp>.zip`、`idca-before-csw-2025-20261229.db` 等；旧源分库在 `knowledge/.../.trash`。

## 新增/修改文件

- 前端：`apps/web/src/components/LawLibraryView.tsx`（检索/结果/历史沿革/导航/滚动/回顶/提示/去重/外国法显示）、`LawBody.tsx`（正文说明段样式）、`TooltipHint.tsx`（placement）、`KnowledgeExperience.tsx`（hash pushState/popstate）、`lib/lawNaming.ts`（新增）、`lib/knowledge.ts` / `lib/knowledgeWorkspaceApi.ts`（日期/匹配类型）；
- 后端：`domains/knowledge/contracts.py`（summary 日期字段、search match_type）、`domains/knowledge/local_store.py`（`law_dates_from_content`、`mode=phrase`、法域别名）、`api/routers/knowledge_workspace.py`（mode 参数）；旧 `/api/v1/knowledge` 模糊检索保持兼容；
- 数据/脚本：`scripts/import_law_originals.py`（新历史解析）、`scripts/normalize_law_versions.py`（新增）、`scripts/embed_law_promulgation.py`（新增）、`scripts/export_law_catalog.py`（动态统计/维护链接）、`scripts/export_law_maintenance.py`（新增）；
- 文档：`docs/法规数据库维护规范.md`（新增）、`docs/法规数据目录.md`/`法规数据目录.xlsx`/CSV（重新生成）、`docs/data/law-catalog/法规数据库维护表单.xlsx` + 3 CSV（新增）、`docs/changelog/2026/CR-20261229-004-*.md`；
- 测试：`tests/test_knowledge_workspace.py` 新增短语检索/日期元数据用例；`tests/test_knowledge_api.py` 保持旧行为。

## 验证

- `npx tsc --noEmit` 通过；`py_compile` 全部脚本通过；`check_changelog.py --mode all` 通过；
- `pytest tests/test_knowledge_workspace.py tests/test_user_ui_preferences.py tests/test_health.py`：**19 passed**（含新短语检索测试；旧 fuzzy 检索仍命中安全法类）；另 `tests/test_knowledge_api.py -k search` 旧云检索通过；
- 浏览器（Headless Chrome，1440×900）实测：
  - 搜索「网络安全法」：37 条 = 名称匹配 5（修改决定、SG/EU 同名、2025 第一次修正、2016 制定）+ 正文提及 32；无关「安全法」不再因二元词误召回；名称组按拼音 A–Z；
  - 状态色：2025 现行有效 rgb(232,245,236) 绿；2016 已修改 rgb(232,240,251) 蓝；科罗拉多已废止 rgb(253,236,235) 红；
  - 打开 2025 版：历史沿革仅 `2016-11-07 中华人民共和国网络安全法（2016年制定）` + `2025-10-28 中华人民共和国网络安全法（2025年第一次修正）`；公布说明 `data-law-promulgation` 在 `data-law-body` 内第一段；点击 2016 可跳转；Back 回到 2025；
  - 搜索滚动 300 → 开法条 → Back：scrollTop=300；`返回` 按钮：300；切 2016 → Back：2025 scrollTop=450；知识库首页 Back→法规库：query=网络安全法、scrollTop=260、37 行；
  - 回顶：顶部 `data-law-backtop-visible=false`、opacity 0；滚动 500px 后 true/1；按钮位置：回顶 696–732、下载 740–776；悬停下载提示 782–810（在按钮下方、不重叠回顶）；
  - 食品安全法：`名称匹配 1` + `正文提及 4`，A–Z；时间线 5 条（2009/2015/2018/2021/2025），2021 当前文档标已修改，其余标待补原件；
  - 外国法：科罗拉多显示 `科罗拉多州人工智能法案（SB 24-205，已被 SB 26-189 取代）`、加州删除法显示 `加利福尼亚州数据经纪商删除法（Delete Act）`，`加州` / `加利福尼亚州` 查询均命中；
- 目录：1,035 篇 / 含原件 378；源目录 654/654 已入库、待入库 0；维护表单：待补历史版本原件 453 条（182 部法律，高优先 109 条）/ 待补现行法原件 632 条 / 待补施行日期 513 条；版本登记 831 条（已有原件 378）。

## 遗留（已表单化，等待用户提供）

- 缺失历史版本原件 453 条；缺失现行法原件 632 条；缺失施行日期 513 条（表单见 `docs/data/law-catalog/法规数据库维护表单.xlsx`，填写后按维护规范录入）。
- 律师法 2026-08-28 / 注册会计师法 2026-06-26 两份原件文件日期未体现在其公布说明中，已暂按「修订」命名并在表单备注待核对版本类型。
- 外国法显示层按规则归一，原始笔记标题/源目录仍保留；后续维护可按规范在数据层彻底统一（旧名保留 aliases）。
