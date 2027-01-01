# CR-20261231-022 · 桌面启动与分支保护脚本健壮性

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-022 |
| 项目版本 | v0.407.18 → v0.407.19 |
| 变更类型 | fix（审核报告 low #106 / #107 / #108 / #109 / #110 / #111） |
| 日期 | 2026-12-31 |
| 责任人 | A（运维脚本维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-005（同批 PowerShell 脚本前 5 条），审核报告 low #106–#111 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核报告对 `scripts/launch_desktop.ps1` 与 `scripts/setup_branch_protection.ps1` 共提 6 条 low。逐条核验后 **6 条全部真实存在**，其中 #106 与 #109 会直接导致脚本行为错误（不只是风格问题）：

### #106 · `Test-Url` 的就绪判断在 PS 5.1 下永远走不到

```powershell
$response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
return $response.StatusCode -ge 200 -and $response.StatusCode -lt 500
```

Windows PowerShell 5.1 中 `-ErrorAction Stop` 对**任何非 2xx** 都会抛异常，`return` 那一行只在 2xx 时执行。健康检查接口若返回 404/401（例如路由改名、反向代理前缀变化），`Test-Url` 恒为 `false`，`Wait-Url` 会白等 90–150 秒后报「API/Web 没有起来」，而服务其实早已就绪。

### #109 · 脚本含非 ASCII 字面量但没有 BOM

`launch_desktop.ps1` 里有 `'*海晏*'` 与 `"海晏 desktop launcher failed: ..."`，文件是 UTF-8 **无 BOM**。Windows PowerShell 5.1 对无 BOM 脚本按 ANSI（zh-CN 为 GBK）解码，这两处会变成乱码：窗口标题匹配失效（窗口描边不再生效）、失败提示输出乱码。

本批的验证脚本自身就现场复现了同一机制：探针 `.ps1` 无 BOM 时，`'d:\A项目\...'` 被读成 `d:\A椤圭洰\...` 直接 `DirectoryNotFoundException`；写入 BOM 后立刻通过。

### 其余四条

| # | 位置 | 问题 |
| --- | --- | --- |
| #107 | `launch_desktop.ps1` `Set-AppWindowWhite` | 窗口描边只是外观，但进程枚举（`Get-Process` 与 `MainWindowTitle` 访问）在 `$ErrorActionPreference = "Stop"` 下抛错会中断真正的启动流程 |
| #108 | `launch_desktop.ps1` 启动 API/Web | 输出全部丢弃、PID 不记录，uvicorn/next 启动失败时无从排查 |
| #110 | `setup_branch_protection.ps1` `-Approvals` | 未校验范围，`-Approvals -1` / `7` 会带着非法值请求 GitHub API |
| #111 | `setup_branch_protection.ps1` `$apiBase` | `$Branch` 原样插值进 URL 路径；分支名合法含 `/`（`feature/login`）时会拼出不存在的路径得到 404 |

**范围边界**：只改这两个脚本；不改启动流程的端口、命令与 Electron/浏览器回退策略，不改分支保护的具体规则项。

## 2. 实现

### 2.1 `scripts/launch_desktop.ps1`

- **#106** `Test-Url` 的 `catch` 分支改为从 `$_.Exception.Response.StatusCode` 取实际状态码：取到且 `< 500` 判定为「已就绪」，取不到（连接被拒、超时、DNS 失败）才判定未就绪。
- **#107** `Set-AppWindowWhite` 的进程枚举包进 `try/catch`，失败时 `Write-Log` 记录并 `return`，不再向上抛。
- **#108** 两个 `Start-Process` 改为 `-PassThru` 并带 `-RedirectStandardOutput` / `-RedirectStandardError`：
  - API → `var/api-server.out.log` / `var/api-server.err.log`
  - Web → `var/web-server.out.log` / `var/web-server.err.log`
  - 日志行记录 PID 与两个日志路径。stdout 与 stderr 必须指向不同文件（PS 5.1 会拒绝同文件）。
- **#109** 文件转为 **UTF-8 with BOM**（字节 `EF BB BF`），并在文件头加英文注释说明「本文件含非 ASCII 字面量，必须保持 UTF-8 with BOM，否则 PS 5.1 按 ANSI 解码会乱码」。

### 2.2 `scripts/setup_branch_protection.ps1`

- **#110** `-Approvals` 加 `[ValidateRange(0, 6)]`，非法值在参数绑定阶段即被拒绝（不执行脚本主体、不发起网络请求）。
- **#111** 新增 `$branchPath = [Uri]::EscapeDataString($Branch)` 并用于 URL（`/` → `%2F`）；同时对 `Resolve-Repo` 的结果加 `^[^/\s]+/[^/\s]+$` 校验，避免 `owner/name` 结构被破坏后拼出错误路径。仓库名里的 `/` 是分隔符，**不能**整体转义。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `scripts/launch_desktop.ps1`、`scripts/setup_branch_protection.ps1` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无新增变量 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 轻微 | `-Approvals` 范围校验、分支名转义减少了无效/越权 API 调用面 |
| 审计 | 否 | 无 |
| 运行产物 | 是 | 新增 `var/api-server.*.log`、`var/web-server.*.log`（`var/` 已在忽略范围内） |

## 4. 兼容性与迁移

- 脚本对调用方的参数与开关完全不变（`-Approvals`、`-Branch`、`-DryRun` 等语义一致），只是非法值现在会提前失败。
- 端口已占用（`Test-Port` 为真）时不会启动新进程，因此不会产生日志文件，行为与之前一致。
- 文件编码变化：`launch_desktop.ps1` 由无 BOM 变为 UTF-8 with BOM。用编辑器另存时若选择「UTF-8 无 BOM」会重新引入 #109，文件头注释已提示。
- 回滚：`git checkout -- scripts/launch_desktop.ps1 scripts/setup_branch_protection.ps1`（见 §6）。

## 5. 验证方式与结果

验证脚本从 `launch_desktop.ps1` 里**按正则抽取真实的 `Test-Url` / `Wait-Url` 函数体**再用 `[scriptblock]::Create` 执行，确保测的是被修改的代码而不是复制品；同时用 `python -m http.server` 起一个对任意缺失路径返回 404 的本地服务。**13 项断言全部 PASS**：

| 验证项 | 场景 | 结果 |
| --- | --- | --- |
| 语法解析 | `Parser::ParseFile` 两个脚本 | 0 错误 |
| #109 编码 | 读首 3 字节 | `EF BB BF` 存在 |
| #106 复现 | 404 服务下直接 `Invoke-WebRequest -ErrorAction Stop` | 抛异常（证明旧 `return` 分支不可达） |
| #106 修复 | `Test-Url` 对 404 服务 | `true` |
| #106 修复 | `Wait-Url` 对 404 服务（超时 5s） | `true`，且耗时 < 3s（未耗尽超时） |
| 回归 | 关闭端口（18098） | `Test-Url` 仍 `false` |
| #111 | `[Uri]::EscapeDataString('feature/login')` | `feature%2Flogin`；拼出 `…/branches/feature%2Flogin/protection` |
| #111 回归 | `main` | 转义后仍为 `main` |
| #110 | `-Approvals 7 -DryRun`、`-Approvals -1 -DryRun` | 均非 0 退出并报 `Cannot validate argument on param` |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.19、head 0101） |

未覆盖：#107 的 `catch` 分支未构造真实抛错用例（只在代码层加入保护，避免为了测试去制造进程枚举异常）；未完整运行 `launch_desktop.ps1`（会拉起 uvicorn 与 next dev，副作用大）；未对真实 GitHub API 调用（`-DryRun` 只验证参数绑定，不触网）。

## 6. 回滚方案

1. 代码：`git checkout -- scripts/launch_desktop.ps1 scripts/setup_branch_protection.ps1`。
2. 版本与记录：四处版本号回退到 `0.407.18`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，并重跑 `scripts/build_data_manifest.py --generate`。
3. 运行产物：可删除 `var/api-server.*.log` 与 `var/web-server.*.log`（非版本库文件）。
4. 无数据库回滚步骤。

## 7. 遗留与下一步

- 审核余量（本批后）：medium 约 3 / low 约 14。
- 剩余 low 集中在：`knowledge-hub-e2e.mjs` 四条（#90 死代码 `waitForTextGone`、#91 cookies 未按域名过滤（security）、#92 死代码 `selectBaseById`、#93 `askEnvelope.data` 未校验）、`scan-authed.mjs` 两条（#94 `spawnSync` 阻塞事件循环、#95 `process.exit` 前 stdout 未 flush）、`test-knowledge-lib.mjs` 两条（#96 `stats` 死记账、#97 `rootA` 重复赋值）、`globals.css` 的 `.app-bg-preview` 重复（#99）、`desktop/package.json` caret 范围（#100）、`desktop/preload.cjs` 的 send/invoke 混用（#101，需先复核 CR-20261231-015 是否已覆盖回调与通道部分）、`shutdown-preview.html` 缺 viewport/title（#89）、V5 动画 `prefers-reduced-motion`（#104）、openai-docs 字节级 hash（#112）。
- 建议下一批：`knowledge-hub-e2e.mjs` + `scan-authed.mjs` 的脚本类 low（#90–#95），其中 #91 是 security 项，应优先。
- P1-B 仍余：站外通知投递、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **#106 用 `WebException.Response.StatusCode` 而不是改 `-SkipHttpErrorCheck`**：后者是 PowerShell 7+ 的参数，PS 5.1 不支持；脚本明确是 Windows PowerShell 5.1 场景（无 BOM 编码问题的背景也印证这一点）。
2. **就绪阈值保持 `< 500`**：4xx 说明「端口在服务、路由可能配错」，属于就绪但业务异常，应该让后续步骤自己报错，而不是在启动器里空等 150 秒。
3. **#109 选「加 BOM」而不是「去中文」**：`'*海晏*'` 是窗口标题匹配的一部分，改成 `[char]` 码点会显著降低可读性；加 BOM 是 PS 5.1 下保留中文的标准做法，且用文件头注释固定了约束。
4. **#108 用两个日志文件**：PS 5.1 的 `Start-Process` 明确拒绝 stdout/stderr 指向同一路径，拆成 `.out.log` / `.err.log` 最直接。
5. **#111 只转义分支名、不转义仓库名**：`owner/name` 里的 `/` 是 API 路径分隔符，整体转义会变成 `owner%2Fname` 导致 404；分支名整体是一个路径段，必须整体转义。
6. **#110 用参数特性而不是函数内判断**：`[ValidateRange]` 在绑定阶段失败，脚本主体一行都不执行，天然不会触网；函数内判断需要额外的测试覆盖才能确认「没发请求」。
7. **不把 `#107` 的 `catch` 做成静默吞异常**：仍 `Write-Log` 记录原因，保持「外观失败但启动继续」的可观测性。
