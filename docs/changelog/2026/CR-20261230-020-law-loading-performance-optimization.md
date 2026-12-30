# CR-20261230-020 · Phase 5：法规库加载/检索性能优化（缓存、摘要、单库降级）

## 元信息

| CR 编号 | CR-20261230-020 |
| --- | --- |
| 项目版本 | v0.397.0 → v0.398.0 |
| 变更类型 | perf / fix（本地知识库扫描/摘要/短语检索缓存；前端去重请求与单分库失败降级；无迁移） |
| 日期 | 2026-12-30 |
| 责任人 | A（真实 API/浏览器复测、整合与交付；协作者 perf-cache-backend、perf-law-ui） |
| 关联 CR | CR-20261230-019（加载基线）、CR-20261230-017、CR-20261230-018，计划 Phase 5「加载性能优化」 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

针对 CR-019 基线暴露的明显问题，做第一轮性能与韧性优化：
- 消除 `local_store.scan_base` 每请求全量扫描/解析 Markdown 的重复成本；为 phrase 检索预计算压缩字段；缓存 `list_notes` 反复计算的链接表与摘要。
- 消除直达 `/knowledge#law` 的重复 `/bases` 请求；单分库 notes/search 失败时保留其余可用分库并显示警告/重试，全部失败才整屏错误。
- 用同一基准脚本与浏览器协议复测，明确哪些旧目标达到、哪些仍未达到（进程冷启动首次请求）。

**范围边界**：不改变 API/响应字段/排序/过滤/搜索语义；不新增数据库迁移或持久化索引；不改 CI、不运行 `next build`；不处理 5 人试点/模块拆分。缓存仅进程内；进程重启后的首次请求仍会重新扫描/构建（见结果）。

## 1. 实现

### 1.1 后端（`src/idca/domains/knowledge/local_store.py`）

- `scan_base` 保持公开签名与输出语义，内部拆出 `_scan_base_fresh`；`_scan_signature` 轻量遍历 `.md`/`.markdown` 候选（跳过 `.` 开头/`IGNORED_DIR_NAMES`/符号链接，深度 ≤ MAX_SCAN_DEPTH），签名含根目录存在性 + 根目录 mtime_ns + 排序后的 `(rel_path, mtime_ns, size)`。
- `_SCAN_CACHE`：key=(resolve 后路径, base_id)，LRU 上限 128；`RLock`；条目为不可变 notes 元组 + 可派生缓存；完整 fresh 扫描结束后一次性替换条目；`clear_scan_cache` 递增 generation 防止清空前已开始的扫描回填旧条目；签名遍历 OSError 时本次退回无缓存 fresh-scan。
- **写操作主动失效**：`_atomic_write_text`（os.replace 成功后）、`_write_local_note`、`_align_path_casing`（发生过改名）、`_remove_old_note_path`、`_remove_note_file`、`_prune_empty_dirs`，以及建目录/迁移/rename/delete→`.trash`/DB 回滚等文件/目录变更点均清缓存；内部同 mtime/size 快速重写也不会读旧缓存。外部直接改文件由签名变化感知。
- **短语检索预计算**：`LocalNote` 增加 `_phrase_title/_phrase_tags/_phrase_folder/_phrase_content`（fresh-scan 用 `_phrase_compact` 预计算）；`_phrase_match_type` 优先使用预计算字段，无字段（手工对象/旧缓存）时回退旧逻辑；title→tag→body、同义简称、大小写/空白、多 token AND、空查询语义不变；fuzzy 搜索与输出不变。
- **摘要/链接派生缓存**：`_ScanCacheEntry` 增加 `sorted_notes`、`link_targets`、`summaries_by_id`（条目级 `RLock`，懒构建；`link_targets` 按排序后 notes 构建以保持别名先到先得；摘要按需逐篇构建，folder/tag 过滤只构建命中项）；`list_notes` 与 `get_note_detail` 使用条目缓存；`_detail` 反链仍按当前笔记重算，输出字段不变。缓存元素为 `KnowledgeNoteSummary` 实例，HTTP 层只读序列化，调用方不得修改（约定）。
- 写操作/签名变化/LRU/清缓存都会换新条目，摘要不会跨快照复用。缓存是进程内内存，非持久化。

### 1.2 前端

- `apps/web/src/components/KnowledgeExperience.tsx`：新增 `viewRestored`；hash/保存视图恢复完成前不执行 view=home 的 `/bases` 加载/prefetch；直达 `/knowledge#law` 只由法规视图发起一次 `/bases`；真正进入 home 仍正常加载/预取；初始 SSR 仍 home，不读 window 初始化，hydration 输出不变。
- `apps/web/src/components/LawLibraryView.tsx`：
  - notes 加载改 `Promise.allSettled`；部分成功返回可用 docs + `failures`；失败分库记录名称/错误；部分失败结果不写模块缓存并清旧缓存；全部失败或无法规分库抛整页错误。
  - 正常页面显示失败数/库名/摘要/“重试”非阻塞警告（`data-law-load-warning`、`data-law-load-failure-count`、`data-law-load-failure-bases`、`data-law-load-retry`），不影响筛选/搜索/结果；既有加载中与整页错误界面保留。
  - 跨库检索同样 `Promise.allSettled`：成功分库原顺序合并/dedupe/score/matchType 不变；失败分库显示检索警告与重试（`data-law-search-warning` 等）；全部失败显示“检索失败，请重试”；清空查询清理警告/错误；260ms 防抖/取消守卫/排序/筛选不变。
  - 未改接口/依赖/LawDoc 字段/排序去重与使用说明过滤。

### 1.3 测试

- `tests/test_local_scan_cache.py` 从 17 项扩展到 **23 项**：新增摘要/链接缓存与旧路径逐字段一致（含别名遮蔽、日期、links）、folder/tag 过滤与增量构建、并发首建每篇只算一次、签名/写操作/`clear_scan_cache` 后刷新、外部编辑更新、API 更新/删除/外部改写后的刷新、详情复用与反链刷新等。
- 基准脚本与 35 项基准单元测试保持；前端无现成单测，真实无头 Chrome 复核（见 §2）。
- 新增报告 [法规库加载性能优化-20261230.md](../../法规库加载性能优化-20261230.md)；原始复测 JSON `docs/法规库加载复测-20261230.json`，基准仍为 `docs/法规库加载基线-20261230.json`。

## 2. 验证结果

### 2.1 HTTP 基准（同脚本/机器；v0.396.0 基线 vs v0.397.0 复测；均 10 次无预热、后端重启后立即测）

| 分组 | 基线中位 / P95 | 优化后中位 / P95 | 后续 9 次（热）中位 / P95 | 说明 |
| --- | --- | --- | --- | --- |
| 法规库完整加载 | 10,942 / 11,476 ms | **361 / 8,122 ms** | **351 / 394 ms** | 首轮冷态 8,122ms（bases 4,857 + notes 3,265）拉高 10 次 P95；稳态约 30× |
| 跨库检索 | 4,723 / 4,823 ms | **268 / 307 ms** | 272 / 307 ms | 目标 P95 <500ms 达标；约 16× |
| 法规详情 | 1,467 / 1,535 ms | **93 / 97 ms** | 93 / 97 ms | 约 15.7× |
| `/knowledge/workspace/bases` | 4,013 / 4,422 ms | **79 / 80 ms** | — | 约 51× |

首轮其他端点因冷态争用出现 97–205ms 首样本延迟（law/laws、workbench/continue），稳态仍在约 10–21ms；未发现新瓶颈。

### 2.2 浏览器（无头 Chrome 1440×900 + Next dev；后端热缓存、禁用浏览器缓存重载）

| 场景 | 基线 | 优化后 |
| --- | --- | --- |
| `/knowledge#law` 首屏到 1073 条结果 | 15,583 ms；`/bases` 2 次 | **1,284 ms**；`/bases` 1 次，10 个 `/notes`，14 个 API 资源 |
| 首次导航预热 | 15,638 ms | 1,522 ms |
| 首页预取完成 | 17,056 ms | 1,253 ms |
| 预取后点击切换 | 637.9 ms | 469.3 ms |
| 搜索输入到结果显示 | 5,409 ms（161 条） | **653.4 ms**（161 条；搜索 API 81–275ms） |
| 单库 notes 500 | 整屏失败 | 其余 9 库 658 条 + 警告 + 重试恢复 1073 条（1,446ms 出现部分结果） |
| 单库 search 500 | 整体搜索/整屏失败 | 87 条部分结果 + 警告；重试恢复 117 条 |
| 全部 10 库 notes 500 | 整屏失败 | 整屏错误页 + 重新加载恢复 1073 条 |
| 控制台业务异常 | — | 无 |

说明：浏览器首屏 1,284ms 与旧目标 <1,500ms 相比达标，口径是 **dev 已预热、后端缓存已热、禁用浏览器 HTTP 缓存重载**；不包含后端重启后的第一次冷请求。浏览器搜索 653ms 包含 260ms 防抖与渲染，若指标按浏览器端到端口径尚未 <500ms；其服务端搜索 P95 已达标。降级注入的 500 无 CORS 头，警告中显示 `Failed to fetch`，产品部分成功/警告/重试/整屏错误行为均验证（真实 HTTP 错误文案由正常 API 响应产生）。

### 2.3 测试/静态检查

- `tests/test_local_scan_cache.py`：**23 passed in 8.80s**（协作者）；lead 复跑该文件 + `test_knowledge_workspace.py` + `test_knowledge_qa_history.py`：**50 passed in 51.09s**；协作者同进程含 `test_knowledge_api.py` **75 passed in 66.13s**。
- `npx tsc --noEmit`：退出 0（前端两文件）；`ruff check`、`py_compile` 改动 Python 文件通过。
- 完整后端套件（v0.398.0 源码状态、后台运行）：**1227 passed, 6 skipped, 7 warnings in 619.79s**（0 失败；包含本轮 23 项缓存测试与既有 35 项基准测试）。
- 早前 CR-019 基准测试 35 项与 health/data_manifest 52 项通过保持；`build_data_manifest.py --generate/--check` 已在版本 0.398.0 后重跑（28/28）；`check_changelog.py --mode all` 通过。
- 无迁移（head 0099）；真实库/真实知识库仅只读测量，无测试数据写入；基准脚本/浏览器测试的临时 token 与 Chrome 调试数据已清理。

## 3. 仍存在的缺口与后续

1. **后端重启后的第一次请求**：首次加载 8,122ms（bases 冷扫 4,857 + 首建摘要 3,265）；进程内缓存清空后必然发生。要满足“重启后首次打开 <1.5s”，需持久化索引（元数据/摘要，按路径+mtime/size 失效，注意本地内容存储的隐私/清理）或安全的后台预热/启动策略；建议另立 CR，不把内存缓存误称为解决冷启动。
2. 浏览器端到端搜索 653ms（含防抖）若作为硬目标，需聚合服务端搜索/降低防抖/优化渲染；前端仍一次渲染 1073 行，未做虚拟列表/分页；预取从 home 进入仍发两次 `/bases`（模块列表+法规预取各一次，属功能设计）。
3. 签名缓存不感知外部同 mtime+size 改写；摘要实例跨请求复用依赖调用方只读；多 worker 每进程各自缓存；内存/并发峰值未做压测。
4. 5 人试点准备、模块拆分仍待续；P1-A/P1-B/Phase 2/Phase 4 剩余项待产品确认/排期。

## 4. 版本与口径

- 实测服务版本 v0.397.0；交付前版本升为 **v0.398.0**（仅版本/文档变更，业务代码与复测时一致）；迁移 head 仍 `0099_revision_finding_dispositions`。
- “首屏 <1.5s / 搜索 P95 <500ms”沿用 [下一阶段计划书-20261224.md](../../下一阶段计划书-20261224.md) 的本机基准（当时约 1023 篇），本次数据为 10 法规分库/1113 条 notes（显示 1073 条）；不是生产 SLA 或通用性能结论。
