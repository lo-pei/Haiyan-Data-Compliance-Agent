# CR-20261231-020 · openai-docs 内置 skill 脚本健壮性（围栏解析、hash 回退、参数校验、缓存目录）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-020 |
| 项目版本 | v0.407.16 → v0.407.17 |
| 变更类型 | fix（审核报告 medium #69 / #70 / #72 / #73 / #74 / #75 / #77，顺带 low #113） |
| 日期 | 2026-12-31 |
| 责任人 | A（后端与内置 skill 维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261228-001（同两个脚本的 curl `--` / 原子写 / fetch 超时），审核报告 medium #69/#70/#72/#73/#74/#75/#77、low #113 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

`src/idca/domains/assistant/builtin_skills/openai-docs/` 是内置 skill「OpenAI 文档」的随包 CLI，两个脚本此前已在 [CR-20261228-001](CR-20261228-001-scripts-hardening.md) 修过参数注入（curl `--`）、缓存原子写与 fetch 超时。本批处理该目录剩余 7 条 medium，逐条核验后确认**全部真实存在**：

| # | 位置 | 问题 | 实际影响 |
| --- | --- | --- | --- |
| #70 | `buildOutline`（原 337 行） | 任何 ` ``` ` 或 `~~~` 行都无条件翻转 `inFence`，不区分围栏字符与长度 | 文档混用两种围栏、或围栏内再出现更短的围栏（` ```` ` 包 `` ``` ``）时，围栏内的 `##` 会被当成真标题写进大纲 |
| #72 | `readHeaderSha` / `fetchCodexManual` | 远端没有 `x-content-sha256` 时直接抛错；HEAD 被 CDN 拒绝（405/501）同样直接失败 | 不支持该头的镜像或 CDN 下整个 CLI 不可用，无回退路径 |
| #73 | `parseArgs` | `argv[++index]` 盲取下一个 token | `--cache-dir --status-json` 会把 `--status-json` 当成目录名静默创建；缺 `--manual-url` 值时报错信息不指向根因 |
| #74 | `isCliEntrypoint` | 直接比较 `pathToFileURL(argv[1])` 与 `import.meta.url` | 通过符号链接调用（`node_modules/.bin/`、软链安装）时 CLI 静默不执行、退出码 0 |
| #69 | `defaultCacheDirCandidates` | 共享临时目录下用固定目录名 | POSIX 上其他本机用户可抢先创建同名目录或预置缓存文件（缓存投毒 / 占位） |
| #75 | `resolve-latest-model-info.cjs` `parseArgs` | `--source` / `--url` / `--base-url` 盲取 `argv[i + 1]` | `--source --base-url x` 会把 `--base-url` 当作 source，随后 `source.startsWith` 抛 TypeError |
| #77 | `absoluteUrl` | `new URL(value, baseUrl)` 接受任意 scheme | 远端 markdown 里的 `javascript:` / `data:` 链接会被原样输出给下游 |
| #113 | `main().catch` | 直接打印 `error.message` | 非 Error 拒绝（`throw "..."`）打印 `undefined`，丢失原因 |

目标：让这两个 CLI 在「CDN 不给 hash」「符号链接安装」「参数写错」这几类真实环境下都给出确定行为（要么成功并如实标注校验方式，要么报出可执行的错误），而不是静默走偏。

**范围边界**：只改上述两个脚本与其 `references/codex-self-knowledge.md` 的缓存路径说明；不改 skill 的 `SKILL.md` 契约、不改 CLI 的参数集合、不引入新依赖。

## 2. 实现

### 2.1 `fetch-codex-manual.mjs`

**围栏解析（#70）**：`inFence` 布尔量改为 `fence: { char, length } | null`；用 `/^ {0,3}(\`{3,}|~{3,})/` 取标记，只有**同字符且长度 ≥ 开启长度**才关闭，其他围栏行在围栏内被忽略。缩进限制同时从 `^\s*` 收紧为 `^ {0,3}`（CommonMark 中 4 空格缩进是代码块）。

**hash 回退（#72）**：`readHeaderSha` 在头缺失或格式非法时返回 `null` 而不是抛错；HEAD 请求整体包进 `try/catch`（405/501、超时、CDN 拒绝都只让 `headSha256 = null`）。取 hash 的优先级变为 HEAD header → GET header → 仅正文，`status.hashSource` 如实标注 `header` / `get-header` / `unverified`：
- `headerSha256` 只反映 HEAD 声明的 hash，没拿到就是 `null`，不再用 GET 的值冒充；
- `fetchedManualSha256` 始终是本地正文的真实 hash；
- `manualHashMatches` 表示「是否与远端声明比对过」，无声明时为 `false`；
- 无 HEAD hash 时**不读缓存**（无法判断新鲜度），直接重新 GET 并覆盖缓存。

**参数解析（#73）**：新增 `takeOptionValue(argv, index, flag)`，值为 `undefined` 或以 `--` 开头即抛 `ManualFetchError('<flag> requires a value.')`；`--timeout-ms` 也走同一入口后再 `Number(...)`。

**CLI 入口判定（#74）**：`pathToFileURL(argv[1]).href === import.meta.url` 不成立时，再用 `realpathSync(argv[1]) === realpathSync(fileURLToPath(import.meta.url))` 兜底，任一成立即视为 CLI；`realpathSync` 抛错（文件不存在等）按「不是入口」处理。

**默认缓存目录（#69）**：新增 `defaultCacheDirName()`——Windows 保持 `openai-docs-cache`（`%TEMP%` 已是用户私有），POSIX 追加 uid 后缀 `openai-docs-cache-<uid>`（拿不到 `getuid` 时回退原名）。`references/codex-self-knowledge.md` 的 5 条候选路径同步更新。

### 2.2 `resolve-latest-model-info.cjs`

- 新增 `takeOptionValue`（同语义，抛 `Error`），`--source` / `--url` / `--base-url` 改用它。
- `absoluteUrl` 解析失败或 scheme 不是 http/https 时抛错，错误信息带上原值与 base；`javascript:`、`data:`、`file:` 一律拒绝。
- `main().catch` 打印 `error?.message ?? String(error)`（#113）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 内置 skill `openai-docs` 的 2 个脚本 + 1 份 references 文档 |
| 接口 API | 否 | CLI 参数集合不变；`status` 新增 `hashSource` 字段、`headerSha256` 可为 `null` |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 仍读 `TMPDIR`/`TEMP`/`TMP`，不新增变量 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无（skill 随仓分发，无镜像构建参数） |
| 权限/安全 | 是 | 关闭「共享 /tmp 固定目录被他人预置」与「远端链接 scheme 未校验」两个面 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- **CLI 行为**：正常网络与正常 CDN 下输出不变（`Manual path:` / `Outline path:` / `Manual status:`）；只有此前会直接失败或静默走偏的环境才出现差异。
- **状态字段**：`status.headerSha256` 由「必为 64 位 hex」变为「可能为 `null`」；`manualHashMatches` 由「恒为 true」变为「是否与远端声明比对过」；新增 `hashSource`。调用方若把 `headerSha256` 当无条件可信值，需要改为先判空。
- **缓存目录**：POSIX 上默认目录名从 `openai-docs-cache` 变为 `openai-docs-cache-<uid>`，旧缓存不命中会重新下载一次（缓存是加速层，无数据丢失）；显式 `--cache-dir` 不受影响。
- **参数**：缺值写法从「静默取下一个开关」变为报错，属于有意收紧。
- 回滚：`git checkout -- src/idca/domains/assistant/builtin_skills/openai-docs/`（见 §6）。

## 5. 验证方式与结果

用本地 HTTP 服务 + 子进程 CLI 做端到端探针（临时脚本写在系统临时目录，运行后删除），共 **26 项断言，25 PASS / 1 SKIP**：

| 验证项 | 场景 | 结果 |
| --- | --- | --- |
| #72 HEAD 405 | 服务端对 HEAD 返回 405、GET 带 hash | 成功；`cacheStatus=updated`、`hashSource=get-header`、`headerSha256=null`、`manualHashMatches=true` |
| #72 无 hash | HEAD/GET 都不带 `x-content-sha256` | 成功；`hashSource=unverified`、`manualHashMatches=false` |
| hash 正常 | HEAD/GET 带正确 hash | 首次 `headerSha256` 等于正文 hash；第二次同目录调用 `cacheStatus=hit`（GET 只发生 1 次） |
| hash 不一致 | HEAD 与 GET 的 hash 不同 | 抛 `ManualFetchError`，消息含 `changed between HEAD and GET` |
| #70 围栏 | 手册混用 ` ```js `/`~~~md`/` ```` `，并在长围栏内出现 ` ``` ` | 大纲含 `Section One`/`Section Two`/`Last`，**不含**四段围栏内标题（旧实现会把 `still inside longer fence` 当标题） |
| #73 | `--cache-dir --status-json`、`--manual-url`、`--timeout-ms --status-json` | 三者均 exit 1 且 stderr 含 `requires a value`；`--nope` exit 1 含 `Unknown argument` |
| #75 | `--source --base-url https://x.test`、`--base-url` | 均 exit 1 且含 `requires a value` |
| #77 | 源文件里 `migrationGuide: javascript:alert(1)` | exit 1 且含 `must use http(s)`；正常 `/docs/migrate` + `--base-url` 解析为 `https://developers.openai.com/docs/migrate` |
| #113 | 非 Error 拒绝路径 | 代码改为 `error?.message ?? String(error)`（未单独构造用例，靠代码审阅） |
| #74 | 符号链接调用 | **SKIP**：Windows 创建 symlink 报 `EPERM`（需开发者模式/管理员），本机无法验证 realpath 分支 |
| 语法 | `node --check` 两个脚本 | 2/2 通过 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.17、head 0101） |

未覆盖：未对真实 `developers.openai.com` 发起请求（避免依赖外网与真实 CDN 行为）；#74 的符号链接分支仅代码审阅；未跑 Python 全量测试（本批只动 `.mjs`/`.cjs` 与文档，不涉及后端）。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/assistant/builtin_skills/openai-docs/scripts/fetch-codex-manual.mjs src/idca/domains/assistant/builtin_skills/openai-docs/scripts/resolve-latest-model-info.cjs src/idca/domains/assistant/builtin_skills/openai-docs/references/codex-self-knowledge.md`。
2. 版本与记录：四处版本号回退到 `0.407.16`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，并重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤（未改模型、迁移或接口）。

## 7. 遗留与下一步

- 审核余量（本批后）：medium 约 3 / low 约 9。
- 仍留的 low 项（本批未动）：#112（SHA-256 对解码后的字符串再哈希，遇到 BOM 或非法字节时与 header 的字节级 hash 可能不一致——建议与「缓存改为按 Buffer 读取」一起做）、#78–#81（alembic.ini 相对路径、env.py 硬编码 VARCHAR(255)、0001/0002 索引——#81/#82/#84/#85/#86 已在 CR-009/010 处置）、#89–#100（预览页 meta、E2E 死代码、`desktop` caret 范围）、#106–#111（PowerShell 脚本余项）。
- 建议下一批：low #112 与 #69 的缓存目录一起收口（读取缓存改为 Buffer、写入时保留原始字节），顺带复核 `manualHashMatches` 的调用方（当前仓内无消费方，仅 skill 文档描述）。
- P1-B 仍余：站外通知投递、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **hash 缺失时不用 GET 的值冒充 HEAD 的**：两者语义不同（HEAD 声明 vs GET 声明），混用会让「哪一步校验过」无法追溯；改为 `headerSha256` 只记 HEAD、新增 `hashSource` 说明实际校验来源。
2. **无 HEAD hash 时不读缓存**：缓存命中需要「远端当前 hash」做比对，拿不到就只能重新下载；宁可多一次请求，也不返回可能过期的正文。
3. **HEAD 失败不区分错误类型一律回退**：405/501 与网络抖动在 Node 侧难以稳定区分（curl 与 fetch 两条传输的报错形状也不同）；统一回退到 GET，GET 仍失败时抛出的错误更贴近真实原因。
4. **围栏按「字符 + 长度」配对而不是只按字符**：CommonMark 的关闭围栏必须同字符且不短于开启围栏；只按字符会让「```` 内嵌 ```」提前关闭。缩进同时收紧到 0–3 空格，与代码块语义一致。
5. **缺值即报错而不是猜默认值**：`--cache-dir --status-json` 静默创建名为 `--status-json` 的目录属于「看起来成功、实际写错位置」，比直接失败更难排查。
6. **POSIX 缓存目录加 uid 而不是改用 `mkdtemp`**：目录需要跨进程复用（缓存的意义），随机名会让每次运行都重建；uid 后缀在保留复用的同时消除了「同机他人预置同名目录」。
7. **符号链接用 realpath 兜底而不是改用 `process.argv[1]` 结尾判断**：文件名/目录名判断太脆弱；realpath 比较是 Node 生态里判定入口的常规做法。
8. **不把 `hashSource` 做成必填枚举校验**：状态字段只用于说明与排查，调用方（skill 文档）不需要强类型契约；保持 `status` 为普通 JSON 对象可降低耦合。
