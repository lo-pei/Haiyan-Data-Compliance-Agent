# CR-20261230-019 · Phase 5：法规库加载与检索性能基线

## 元信息

| CR 编号 | CR-20261230-019 |
| --- | --- |
| 项目版本 | v0.396.0 → v0.397.0 |
| 变更类型 | perf / tool / docs（新增可复现基准脚本、单元测试、真实基线 JSON 与报告；无业务代码与迁移） |
| 日期 | 2026-12-30 |
| 责任人 | A（真实 API/浏览器测量、根因核实、报告与集成；协作者 perf-baseline） |
| 关联 CR | CR-20261230-017（数据清单/单源统计）、CR-20261230-018（核心路径回归），计划 Phase 5「法规库加载基线」，[下一阶段计划书-20261224.md](../../下一阶段计划书-20261224.md) 本机性能目标 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

按 Phase 5「先测基线，发现明显问题再单独立项」：在 10 个法规分库、1106 篇法规（≥1000）的本机数据上，测出法规库冷加载、切换、跨库检索、详情以及工作台/法规收件箱等高成本读取路径的真实耗时，并记录环境、样本、口径与单分库不可用时的降级现状。

**范围边界**：不修复性能、不改业务代码、数据库、迁移、前端或 API；不做并发压测、不清空操作系统文件缓存；不将性能阈值接入 CI（避免环境波动造成假失败）。新增基准工具与真实基线结果，供后续独立优化 CR 复测。实测服务版本为 **0.396.0**，本 CR 交付版本升为 **0.397.0**（仅工具/文档与版本号变化）。

## 1. 交付

### 1.1 基准脚本与测试

- 新增 `scripts/benchmark_loading_baseline.py`（仅标准库 + httpx）：
  - CLI：`--base-url`、`--runs`（默认 7）、`--warmup`（默认 1）、`--timeout`、`--search-query`（默认 `个人信息`）、`--search-limit`（默认 30）、`--json-out`、`--token`/`--token-file`（env `IDCA_BENCH_TOKEN`/`IDCA_BENCH_TOKEN_FILE`）、`--email`/`--password`（env `IDCA_BENCH_EMAIL`/`IDCA_BENCH_PASSWORD`，无 token 时走登录）。认证优先级 token > 文件 > 登录；任何输出/JSON/错误均不包含 token、密码、邮箱、笔记正文、搜索摘录。
  - 分组：`law_library_load`（`/bases` + 10 个 `法条查询 · ` 分库 `/notes` 并发，复刻法规库前端冷加载）、`law_library_search`（10 分库 `search?q=...&limit=30&mode=phrase` 并发）、`law_note_detail`（“法条查询 · 中国”首个笔记详情，回退首个有笔记法规库）、`single_endpoints`（healthz、law/laws、law/articles、articles 检索、workbench/continue、law/impact-notices、law/updates、law/sources、law/qa-records、knowledge/workspace/bases）。
  - 统计：每组先 warmup 再计时；保留原始每次毫秒、首轮值、min/median/P95/max；P95 为 nearest-rank（`ceil(0.95*n)-1`，脚本与输出注明口径）。
  - 健壮性：非 2xx/坏 JSON/结构不符（空 bases、无法规分库、缺字段等）立即失败退出 1；`--json-out` 仅在全部成功后原子写入，不写半成品；失败报告输出 stderr 且脱敏。
  - JSON schema `idca-loading-baseline/1`：environment、service_health、params、dataset、measurements；含 base_id/title 但不含正文/email/token。
- 新增 `tests/test_benchmark_loading_baseline.py` **35 项**（纯函数 + `httpx.MockTransport`，不触网、不读 DB）：P95 nearest-rank 边界与已知样本、参数默认/校验、token 优先级与脱敏、登录与 Cookie 清理、完整 happy path（bases→notes 并发、search、detail、10 个 single、JSON 原子写与结构）、认证头/路径编码、并发 barrier、缺失认证零请求失败、7 类 HTTP/结构错误与失败不覆盖已有文件等。

### 1.2 真实测量

- 环境：Windows 11 家庭版（10.0.26300）、i5-10200H（4 核 8 逻辑，2.40GHz）、15.87GB RAM、Python 3.12.13、Node 24.15.0、Next.js 15.5.29（dev）；后端 `uvicorn` 单进程（`127.0.0.1:8000`，`env=dev`、`edition=single`、SQLite）、迁移 head 0099。
- 数据：10 个法规分库共 **1113** 条 notes（1106 篇带 `idca-law-md-v1` 法规 + 7 篇使用说明）；前端过滤/去重后显示 **1073** 条；结构化法规 3 部/210 条。
- HTTP 实测：在重启后端后执行脚本，`--runs 10 --warmup 0 --timeout 120 --search-query 个人信息 --search-limit 30`；原始 JSON 已保存为 `docs/法规库加载基线-20261230.json`（约 84KB，已核对不含 token/邮箱/密码/笔记正文）。
- 浏览器补充：无头 Chrome（CDP，1440×900）+ 本机 Next dev；先预热，再 `Network.setCacheDisabled` + `Page.reload(ignoreCache)`；首页预取、点击切换与搜索均按真实 DOM 就绪计时；通过 `Fetch` 仅拦截一个分库的 `/notes` 返回 500 观察降级。浏览器数字为少量样本，只作体验补充，服务端数据以 HTTP 10 次样本为主。
- 详细报告：[法规库加载基线-20261230.md](../../法规库加载基线-20261230.md)。

## 2. 结果

### HTTP（10 次，重启后端后的首轮至第 10 轮）

| 分组 | 首轮 ms | 中位 ms | P95 ms | 范围 ms | 备注 |
| --- | ---: | ---: | ---: | --- | --- |
| 法规库完整加载（bases + 10 分库 notes 并发） | 11,475.543 | **10,942.360** | **11,475.543** | 10,845.555–11,475.543 | 首轮 bases 4,175.934 + notes 并行 7,299.546；1113 条 notes，约 1,046,761 bytes |
| 跨库检索（`个人信息`，每库 limit 30） | 4,746.190 | **4,722.754** | **4,822.605** | 4,649.368–4,822.605 | 各库实际返回合计 166 条，各库 `data.total` 合计 307 |
| 法规详情（“法条查询·中国”第一篇司法解释） | 1,486.733 | **1,466.930** | **1,535.470** | 1,456.981–1,535.470 | 响应约 3,532 bytes；单篇仍重扫整库 |
| `knowledge/workspace/bases` 单端点 | 3,990.760 | **4,012.542** | **4,421.639** | 3,961.904–4,421.639 | 每次扫描全部 12 个本地分库 |

其他端点中位/ P95：`healthz` 4.622/5.503ms，`law/laws` 9.976/102.951ms（首轮受争用），`law/articles` 12.009/12.931ms，`law/articles?q=个人信息` 11.645/12.669ms，`workbench/continue` 21.546/131.953ms（首轮较慢），`law/impact-notices` 11.445/13.652ms，`law/updates` 10.909/13.376ms，`law/sources` 10.803/12.944ms，`law/qa-records` 10.887/12.574ms，`workspace/bases` 4,012.542/4,421.639ms。

### 浏览器体验与降级（补充）

- **首屏**：直达 `/knowledge#law`，dev 编译预热后禁用浏览器缓存重载，到法规结果就绪 **15,583 ms**（DOMContentLoaded 149ms、load 524ms）；显示 1073 条。旧计划本机目标为 **<1,500 ms**，未达标。资源计时显示冷加载发 15 个 API 请求，`/knowledge/workspace/bases` 调用了两次（约 3.95s、7.83s），10 个 `/notes` 约 1.2–6.8s。
- **首页预取后切换**：`/knowledge#home` 卡片 5,248ms 出现；10 个 notes 预取全部完成在导航后 **17,056 ms**；此后点击法规库，结果就绪 **637.9 ms**（1073 条）。同页模块级缓存命中切换约 733ms。预取本身等待约 17s。
- **搜索**：输入“个人信息”到最终结果 **5,409 ms**（含 260ms 防抖）；10 个 `/search` 请求约 2.2–5.0s；显示 161 条。P95 目标 **<500 ms**，未达标。
- **单分库降级**：仅将 `法条查询 · 中国` 的 `/notes` 拦截为 HTTP 500、其余 9 库放行时，页面在约 10.4s 出现整屏 **“法律法规库加载失败”**，结果 0 条，无部分结果/错误分库提示。前端 `fetchLawLibraryData` 使用 `Promise.all`，任一法规分库失败即整体拒绝。

## 3. 根因判断与后续

### 根因（只读核实，不在本 CR 修改）

1. `src/idca/domains/knowledge/local_store.py` 的 `list_bases` 对每个分库 `scan_base` 统计笔记数；`list_notes`、`get_note_detail`、`search_notes` 每个请求都再次全量扫描并解析 Markdown；没有按文件 mtime/size 的元数据缓存或索引，`ensure_workspace` 每次入口还做检查/迁移/登记。
2. 这些同步文件扫描位于 async 路由中，单进程事件循环上并发请求互相排队，导致并发 notes/检索的延迟都接近最慢扫描，且短暂拖慢 DB 端点（如 law/laws、continue 首轮）。
3. 前端一次加载 10 个法规分库、客户端去重/排序并渲染约 1073 条；跨库搜索每次发出 10 个分别全扫的请求；直达 `#law` 时初始 view=home 与法规视图各触发一次 `/bases`；任一 notes 失败导致 Promise 整体拒绝。

### 下一步建议（另立优化 CR，不并入本基线）

- 为本地分库列表/笔记摘要/检索建立按账号与分库的缓存或持久化索引（以路径、mtime/size、目录版本失效；写操作精确失效），并将扫描移出事件循环（线程池）或限制并发。
- `list_bases` 不重扫全部分库；为法规库提供批量摘要/聚合加载端点或服务端分页/懒加载；去掉直达 `#law` 的重复 `/bases` 请求。
- 跨库检索聚合到服务端或缓存检索索引/结果；前端结果列表虚拟化/分页。
- 单库失败使用 `Promise.allSettled`，保留可用分库并明确显示失败分库与重试。
- 优化后用同一 `benchmark_loading_baseline.py`（建议 10 次）和浏览器复测；验收目标沿用旧计划本机基准：**首屏 <1.5s、搜索 P95 <500ms**，达标前不对外宣称性能通过。

### 本 CR 未覆盖

- 未实施优化，当前性能仍不达标；未做并发多用户/大租户压测、PostgreSQL/对象存储、生产构建、清空 OS 文件缓存、其他硬件或浏览器；浏览器数字为少量样本且 Next dev 自带开发开销，不能用做通用性能/SLA 结论。

## 4. 验证

- 新增脚本测试：`tests/test_benchmark_loading_baseline.py` **35 passed in 0.70s**（协作者与 lead 均运行）；`ruff check`、`py_compile` 通过；`--help` 正常且不回显环境中的敏感值；未认证错误路径不发起请求（测试覆盖）。
- 真实 HTTP 基线：基准脚本在 v0.396.0 服务上成功运行（退出 0，JSON 84,140 bytes）；`docs/法规库加载基线-20261230.json` 已核对无 token/email/password/正文。原始结果文件中的 `service_health.version` 为 0.396.0，与实测时点一致。
- 版本定稿后：`scripts/build_data_manifest.py --check` **28/28 PASS**（manifest/snapshot 版本同步 0.397.0、head 0099）；`pytest tests/test_benchmark_loading_baseline.py tests/test_health.py tests/test_data_manifest.py` **52 passed**；`check_changelog.py --mode all` 通过。
- 未重跑完整后端测试：本轮无业务代码/迁移改动，新增脚本的 35 项测试加入完整套件；上一轮（v0.396.0）完整套件为 1169 passed、6 skipped。真实开发库只读访问，head 仍 `0099_revision_finding_dispositions`；基线测试 token 与临时 Chrome 资料已清理。
