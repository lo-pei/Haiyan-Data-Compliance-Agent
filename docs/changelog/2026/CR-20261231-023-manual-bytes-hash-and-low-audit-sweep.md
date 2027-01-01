# CR-20261231-023 · 手册 SHA-256 按字节校验与 low 余量盘点

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-023 |
| 项目版本 | v0.407.19 → v0.407.20 |
| 变更类型 | fix（审核 low #112）+ 复核（low #89–#100、#104、#101） |
| 日期 | 2026-12-31 |
| 责任人 | A（内置 skill 与脚本维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261228-001（cookies 过滤 / ask 响应校验）、CR-20261227-008（E2E 死代码）、CR-20261231-015（IPC 通道常量）、CR-20261231-020（同脚本 hash 回退），审核报告 low #89–#104、#112 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

本批做两件事：修掉最后一条有实质缺陷的 low（#112），并把 low 余量逐条点名核对（此前只记「约 14」，实际多数已被前置 CR 覆盖）。

### #112 · SHA-256 对解码后的字符串再哈希

`fetch-codex-manual.mjs` 原来：

```js
body: await response.text(),            // fetch 路径：先解码
manualText = await getResponse.text();
if (sha256(manualText) !== expectedSha256) throw ...   // 对字符串哈希
```

远端 `x-content-sha256` 是对**响应字节**计算的，而 `Response.text()` 按 WHATWG 规范会**剥离 UTF-8 BOM**。正文若带 BOM（不少静态站点会在 Markdown 前写 BOM），本地算出的 hash 与 header 必然不同，CLI 直接报 `x-content-sha256 did not match the fetched manual body` 而无法使用；缓存文件同样存的是解码后文本，二次启动也校验不过。

### 盘点结论：这些 low 已有结论，不重复修改

| # | 位置 | 现状证据 |
| --- | --- | --- |
| #89 | `apps/web/public/shutdown-preview.html` | 已有 `<meta name="viewport">`（第 5 行）、`<title>正在关闭海晏</title>`（第 6 行）、`@media (prefers-reduced-motion: reduce)`（第 121 行） |
| #90 | `knowledge-hub-e2e.mjs` `waitForTextGone` | 全文件已无该标识符（死代码已删） |
| #91 | `knowledge-hub-e2e.mjs` Cookie 全量转发（security） | 已由 CR-20261228-001 修复：`cookieHeaderForUrl()`（301–312 行）按目标 hostname 过滤 `.domain` 后再拼接 |
| #92 | `knowledge-hub-e2e.mjs` `selectBaseById` | 全文件已无该标识符（与 `selectBase` 的重复实现已删） |
| #93 | `knowledge-hub-e2e.mjs` `askEnvelope.data` | 1260–1266 行已先判 `!askEnvelope \|\| askEnvelope.code !== 0 \|\| !askEnvelope.data`，缺失时抛出带 status 与 body 前 300 字的错误 |
| #94 | `scan-authed.mjs` `spawnSync` 阻塞 | 第 99 行注释与实现均改为异步 `execFile`（避免阻塞 CDP WebSocket） |
| #95 | `scan-authed.mjs` `process.exit` 截断 stdout | 264 行改用 `process.exitCode = 1`，注释写明「保证 stdout 管道在退出前写完」 |
| #96 | `test-knowledge-lib.mjs` `stats` 死记账 | 全文件已无 `stats` 标识符 |
| #97 | `test-knowledge-lib.mjs` `rootA` 重复赋值 | 现存的 `rootA = vaultRoot`（1458 行）位于 `rebuildLocalFixture()` 内，是失败后重建 fixture 的必需赋值，不属于重复赋值 |
| #99 | `globals.css` `.app-bg-preview` 与 `#idca-page-root` 重复 | 365–377 行已合并为 `#idca-page-root, .app-bg-preview { background-color/linear-gradient/background-image }` 共享规则 |
| #100 | `desktop/package.json` Electron caret 范围 | 已是精确版本 `"electron": "45.8.2"` |
| #104 | V5 浪花动画无障碍 | `splash-wave.html` 第 22 行已有 `REDUCE_MOTION = matchMedia('(prefers-reduced-motion: reduce)').matches` |
| #101 | `desktop/preload.cjs` `send` 与 `invoke` 混用 | 复核为**有意设计**：`minimize`/`close`/`quit` 用 `ipcRenderer.send`，与 `main.cjs` 的 `ipcMain.on(CHANNELS.windowMinimize/windowClose/appQuit)` 一一对应（三条均已注册）；关闭/退出在窗口销毁后无法 resolve promise，用 `invoke` 反而会产生未处理 rejection。本批补注释固化该约定 |

## 2. 实现

### 2.1 `fetch-codex-manual.mjs`（#112）

- `makeResponse` 新增 `bytes()`（返回 `Buffer`），`text()` 支持 `Buffer` 与字符串两种 body。
- fetch 传输：`body: Buffer.from(await response.arrayBuffer())`，不再走 `response.text()`。
- curl 传输：`readFile(bodyPath)` 不带编码，保留原始字节。
- `readCachedManual` 改为按字节校验 `sha256(bytes) === expectedSha256`，返回 `{ text, bytes }`。
- 新增 `decodeManual(bytes)`：`toString("utf8")` 后只剥掉**行首** `\uFEFF`（供大纲解析），哈希仍按带 BOM 的原始字节计算。
- `writeFileAtomically` 去掉强制的 `"utf8"` 编码（Buffer 与字符串都接受），缓存文件成为远端正文的**原样副本**。
- `status.fetchedManualSha256` 改为 `sha256(manualBytes)`，与 `headerSha256` 同基准。

### 2.2 `desktop/preload.cjs`（#101）

在 `minimize` 上方补注释：说明 fire-and-forget 的 `send` 与 `main.cjs` 的 `ipcMain.on` 一一对应、为何不改成 `invoke`、以及「新增 send 通道必须同时在 main.cjs 注册对应 on」的约定。代码逻辑未变。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `openai-docs/scripts/fetch-codex-manual.mjs`、`desktop/preload.cjs`（仅注释） |
| 接口 API | 否 | CLI 参数不变；`status.*` 字段不变，值更准确 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 轻微 | 缓存文件改为原样字节，hash 校验与远端声明同基准，减少「校验通过但其实内容不同」的可能 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 已存在的缓存（旧实现写入的解码后文本）在有 BOM 的正文下与 header hash 不符，会自然判定为未命中并重新下载一次；无 BOM 正文的旧缓存继续命中。
- `status.fetchedManualSha256` 现在是字节级 hash；有 BOM 时与旧版本不同（旧值是对剥掉 BOM 的字符串算的），调用方若做过硬编码比对需注意。
- `preload.cjs` 只加注释，Electron 侧行为完全不变。
- 回滚：`git checkout -- src/idca/domains/assistant/builtin_skills/openai-docs/scripts/fetch-codex-manual.mjs desktop/preload.cjs`（见 §6）。

## 5. 验证方式与结果

本地 HTTP 服务返回带 UTF-8 BOM 的 Markdown，header 中的 `x-content-sha256` 按原始字节计算；探针脚本写在系统临时目录，运行后删除。**7 项断言全部 PASS**：

| 验证项 | 场景 | 结果 |
| --- | --- | --- |
| 复现旧缺陷 | 用 `TextDecoder('utf-8')`（默认剥离 BOM，等价 `Response.text()`）解码后再哈希 | 与 header hash **不同** |
| 修复：字节 hash | `status.fetchedManualSha256` | 等于 header hash |
| 修复：比对结论 | `status.manualHashMatches` | `true` |
| 修复：大纲解析 | 正文首行是 BOM + `# Manual` | outline 仍包含 `Alpha` / `Beta`（BOM 已在解析前剥离） |
| 修复：缓存字节 | 读回缓存文件再哈希 | 等于 header hash（文件保留 BOM，是原样副本） |
| 缓存命中 | 同目录第二次调用 | `cacheStatus = "hit"` |
| 命中后 hash | 第二次 `fetchedManualSha256` | 仍等于 header hash |
| 语法 | `node --check fetch-codex-manual.mjs` | 通过 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.20、head 0101） |

未覆盖：curl 传输路径未单独跑（本机 fetch 可用，探针走 fetch；curl 分支的 `readFile` 无编码改动已由代码审阅确认）；未请求真实 `developers.openai.com`。

## 6. 回滚方案

1. 代码：`git checkout -- src/idca/domains/assistant/builtin_skills/openai-docs/scripts/fetch-codex-manual.mjs desktop/preload.cjs`。
2. 版本与记录：四处版本号回退到 `0.407.19`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，并重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤。

## 7. 遗留与下一步

- **low 余量归零**：审核报告 36 条 low 至此全部有结论（已修 / 复核为设计 / 已由前置 CR 覆盖），本批与 CR-20261231-022 的盘点给出了逐条证据。
- **medium 余约 3 条尚未逐条点名**：此前几批只维护「约 3」这个数字，未记录具体编号。下一批应专门做一次 medium 归零核对——从审核报告 §5 表格逐条对照代码，列出这 3 条编号与结论，避免长期悬空。
- P1-B 仍余：站外通知投递、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **hash 按字节而不是「解码后重新编码」**：远端声明的就是字节 hash，任何解码/编码往返都可能改变字节（BOM 是最常见的一种）；缓存也改存原样字节，才能让「校验通过」等价于「内容一致」。
2. **解析前单独剥 BOM 而不是解码时忽略**：`TextDecoder(..., { ignoreBOM: true })` 会连内容里的 BOM 一起处理，语义更模糊；显式 `replace(/^\uFEFF/, "")` 只影响大纲解析，且意图写在函数名与注释里。
3. **`writeFileAtomically` 去掉编码参数而不是加分支**：`fs.writeFile` 对 Buffer 会忽略 encoding，对字符串默认 utf8，一个调用点即可覆盖两类内容，少一层判断。
4. **#101 用注释固化而不是改 `invoke`**：关闭/退出在窗口销毁后无法 settle，改 `invoke` 会引入未处理 rejection；`send` 在这里是正确的原语，缺的只是「为什么这样写」的说明。
5. **盘点结果写进 CR 而不是只更新计数**：此前「low 约 14」的估算与实际情况差了一倍多，根因是没有逐条留证；把每条的证据行号写下来，下次不必重新 grep。
