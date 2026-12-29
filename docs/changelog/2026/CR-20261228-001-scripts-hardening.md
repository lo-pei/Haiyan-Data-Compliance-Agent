# CR-20261228-001 · E2E 清理与 Cookie 转发、skill CLI 的 curl 参数、缓存竞态与 fetch 超时

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261228-001 |
| 项目版本 | v0.368.6 → v0.368.7 |
| 变更类型 | fix |
| 日期 | 2026-12-28 |
| 责任人 | A（代码质量） |
| 关联里程碑 | 阶段三「工程与交付」 |
| 关联 CR | CR-20261227-001（审核报告 medium 脚本簇）、CR-20261227-005（上一批 PowerShell） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审核报告 medium 中脚本类 5 条：

1. `knowledge-hub-e2e.mjs`：`cleanupTestData` 按「id 命中或名称含 STAMP」删除分知识库，且删除/`rm` 失败全部吞掉——可能误删其它运行的数据，清理失败也看不出；
2. `knowledge-hub-e2e.mjs`：`page.cookies()` 全量转发给 API 主机，浏览器里其它站点的 Cookie 也一起发出；
3. `fetch-codex-manual.mjs`：URL 作为裸参数传给 curl，`--manual-url -K/evil` 会被 curl 当成选项执行；
4. `fetch-codex-manual.mjs`：缓存写入直接 `rename` 临时文件，多个进程共享缓存目录时在 Windows 上会因目标被占用报 `EPERM`；
5. `resolve-latest-model-info.cjs`：`fetch` 无超时，上游卡住会一直等待（默认重试 3 次）。

## 2. 变更内容

`apps/web/scripts/knowledge-hub-e2e.mjs`：

- 新增 `cookieHeaderForUrl(cookies, targetUrl)`：按目标主机（含子域）过滤 `page.cookies()` 结果，`nodeApi` 只转发匹配的 Cookie。
- `cleanupTestData` 改为只处理本次记录：按 `createdBaseIds` 删除分知识库、按 `createdBaseDirs` 清理对应 `.trash` 暂存目录；删除名称模糊匹配。
- 清理失败不再吞：非 2xx/404 的删除响应、删除异常、暂存目录 `rm` 失败、旧 IndexedDB 清理失败都会汇总为 `cleanup: …` 追加到 `errors`（影响退出码）并打印。
- `finally` 中删除 `e2eTrashDirs` 失败同样追加 `errors`，不再静默。

`src/idca/domains/assistant/builtin_skills/openai-docs/scripts/fetch-codex-manual.mjs`：

- 新增 `assertHttpUrl()`：校验 URL 可解析且 scheme 为 http/https；curl 与 fetch 两条传输都使用校验后的 URL，CLI 参数解析阶段即拒绝非法值。
- curl 参数在 URL 前加 `--`，即使 URL 以 `-` 开头也不会被当作选项。
- 缓存与 outline 写入改为 `writeFileAtomically()`：唯一临时文件 + `rename` 重试（`EEXIST/EPERM/EBUSY`，Windows 目标被占用），仍冲突说明其它进程已写入完整文件，保留现有缓存；`finally` 清理临时文件。

`.../scripts/resolve-latest-model-info.cjs`：

- `fetch` 增加 `AbortSignal.timeout(15000)`；每次重试创建新 signal，避免复用已 aborted 的 signal；运行时不支持 `AbortSignal.timeout` 时退化为无 signal。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/scripts/knowledge-hub-e2e.mjs`、openai-docs 内置 skill 两个脚本 |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是 | E2E 不再跨站转发 Cookie；curl 参数注入面关闭 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- **E2E 清理范围收紧**：旧版本按名称含 STAMP 清理，可能连带删除历史残留；现在只删本次记录，遗留数据需人工处理（宁可留下并报错，也不误删）。
- `--manual-url` 现在必须是 http(s)：`file://` 与相对路径会被明确拒绝（原本 curl 也不支持 `file://`，fetch 在 Node 下同样不支持，行为一致化）。
- 并发刷新缓存时不再因 `EPERM` 让 CLI 失败，最坏情况是沿用另一进程写入的完整缓存。
- 无接口、数据与配置变更。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 语法 | `node --check` 三个脚本 | 全部通过 |
| 首次抓取 | 本地 HTTP 服务（返回 `x-content-sha256`）+ CLI `--manual-url http://127.0.0.1:PORT/...` | 退出 0，输出 `was updated`，生成 `codex-manual.outline.md` |
| 缓存命中 | 同参数第二次运行 | 退出 0，输出 `already current` |
| 选项注入 | `--manual-url -K/tmp/evil` | 退出 1，`Manual URL is not a valid URL` |
| 非 http scheme | `--manual-url file:///etc/passwd` | 退出 1，`Manual URL must use http(s)` |
| curl `--` | 用修改后的参数形态（`--request GET -- <url>`）请求本地服务 | 退出 0 |
| E2E 脚本 | 仅语法检查（完整运行需 8000/3000 + Chrome + 登录） | Cookie 过滤与清理逻辑未在真实 E2E 复跑 |
| 模型信息脚本 | 仅语法检查（超时分支需网络故障注入） | 未实跑 |

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/scripts/knowledge-hub-e2e.mjs src/idca/domains/assistant/builtin_skills/openai-docs/scripts/fetch-codex-manual.mjs src/idca/domains/assistant/builtin_skills/openai-docs/scripts/resolve-latest-model-info.cjs`。
2. 版本与记录：三处版本号回退到 `0.368.6`，删除本 CR，回退 `docs/changelog/README.md` 索引行与 `STATE.md` 对应段落。
3. 无数据/接口回滚步骤；E2E 缓存目录可随时删除。

## 7. 遗留与下一步

- 审核余下 medium 47 / low 36。建议下一批：`shoot.mjs` / `scan-authed.mjs` 的顶层 catch 与视口统一、`knowledge-hub-e2e` 顶层错误聚合、浏览器截图复核。
- E2E 与 skill CLI 的改动建议在下次完整 E2E（8000/3000 + Chrome）时顺带确认。
- RLS 覆盖面与事务级租户上下文仍待单独 CR。

## 8. 决策记录

1. **清理只认本次 id/目录**：名称包含 STAMP 的匹配在并发运行或历史残留时可能误删；宁可清理失败并报错，也不扩大删除范围。
2. **curl `--` + scheme 双保险**：`--` 阻止参数注入，scheme 校验阻止 curl 支持但业务不需要的协议；fetch 路径同样校验，保证两条传输语义一致。
3. **缓存写冲突保留旧缓存**：缓存是加速层，内容由服务端 hash 校验；并发写时让另一进程的完整文件生效，比让 CLI 报错更合理。
4. **模型信息脚本 15s 超时**：该脚本最多重试 3 次，15s 让最坏总时长可控；与 manual 抓取的 30s 超时区分（后者包含 curl 传输与大体量正文）。
