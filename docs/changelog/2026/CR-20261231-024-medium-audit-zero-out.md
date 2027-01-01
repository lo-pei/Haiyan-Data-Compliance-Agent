# CR-20261231-024 · medium 余量归零核对与非 HTTP 失败提示

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-024 |
| 项目版本 | v0.407.20 → v0.407.21 |
| 变更类型 | fix（审核 medium #66）+ 复核（medium 余量归零核对） |
| 日期 | 2026-12-31 |
| 责任人 | A（脚本与迁移维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-005（PowerShell 前 5 条）、CR-20261228-001（openai-docs 5 条）、CR-20261228-002（截图/扫描脚本 14 条）、CR-20261227-003（迁移完整性）、CR-20261231-010（RLS 幂等）、CR-20261231-022（launch/branch 脚本 6 条 low）、审核报告 medium #11–#16、#28–#33、#61–#68、#71、#76 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

前几批只维护「medium 约余 3」这个数字，从未点名具体编号——这是余量估算反复不准的根因。本批用脚本把审核报告 68 条 medium 与 `docs/changelog` 里出现过的编号做差集，得到 22 条「未被逐条提及」的候选（其余条目已在各批 CR 中被点名处理），再逐条对照代码核实。

结论：**22 条候选里 21 条已被前置 CR 修复，只有 #66 仍存在缺陷**；另有 #12/#13 两条从一开始就不是「遗漏」而是**已知阻塞的 RLS 覆盖面改造**。因此 medium 的真实剩余是 2 条阻塞项 + 本批修掉的 #66。

## 2. 实现

### 2.1 `scripts/setup_branch_protection.ps1`（#66）

原 `catch` 直接取 `$_.Exception.Response.StatusCode.value__`。DNS 失败、连接超时、TLS 握手失败时 `Response` 为 `$null`，这一行会再抛一个 `NullReferenceException`（脚本在 `$ErrorActionPreference = "Stop"` 下），把真正的失败原因盖成无关报错。

改为：

```powershell
$status = $null
try { $status = $_.Exception.Response.StatusCode.value__ } catch { $status = $null }
$detail = $_.ErrorDetails.Message
if ($status) { Write-Host "`n应用失败：HTTP $status" } 
else { Write-Host ("`n应用失败（未收到 HTTP 响应）：" + $_.Exception.Message) }
if ($detail) { Write-Host $detail }
```

后续 `403` / `404` 分支改用 `$status`，`$detail` 为空时不再打印空行。

### 2.2 逐条核对结论（21 条已修）

| # | 结论证据 |
| --- | --- |
| #11 | `segments` 已有 `(document_id, index)` 唯一约束：`alembic/versions/0092_data_integrity.py`、`src/idca/platform/models.py:246` |
| #14 | `document_filename` 已有 `nullable=False, server_default=""`：`0005_review_decisions.py:21` |
| #15 | `review_jobs.tenant_id` 已有索引：`0012_review_jobs.py:41` |
| #16 | `0021_sync_history.py:20` 已用 `op.batch_alter_table` |
| #28 | `scan-authed.mjs` 已改异步 `execFile` 且错误在 `catch` 中记录（93–94） |
| #29 | `targets` 只保留 `path`，`runScan()` 接收完整 URL，不再有 path/target 双份路由信息 |
| #30 | `shoot.mjs` 支持 `CHROME_PATH` 并多平台探测（3、17 行） |
| #31 | `--no-sandbox` 改为仅 `IDCA_CHROME_NO_SANDBOX=1` 时添加（50 行） |
| #32 | overflow 断言已列出 offenders 而不只看 document root（72–73 行） |
| #33 | 缺凭据与登录失败都有明确报错（115、145 行） |
| #61 | `Add-Type` 位于 `else` 分支的 `try`/`catch` 内（75 行） |
| #62 | 由 `powershell -File` 调用带来的编码问题已由 CR-20261231-022（UTF-8 BOM）修复 |
| #63 | `Resolve-Repo` 结果已加 `^[^/\s]+/[^/\s]+$` 校验（CR-20261231-022） |
| #64 | stdout/stderr 均 `ReadToEndAsync`（69–70 行） |
| #65 | 默认读取并沿用现有 `restrictions`，仅 `-ClearRestrictions` 时清空（139–148 行） |
| #67 | 成功后的校验 GET 已在附加动作中容错，网络抖动不改变退出码（175 行注释与实现） |
| #68 | curl 参数已加 `--`（CR-20261228-001） |
| #71 | 缓存写入改为临时文件 + 原子 rename（CR-20261228-001） |
| #76 | `fetch` 已有超时/AbortSignal（CR-20261228-001） |

### 2.3 未处置（2 条，均为已知阻塞）

| # | 内容 | 为什么不在本批 |
| --- | --- | --- |
| #12 | `0003_rls.py` 的 `TENANT_TABLES = ("documents", "segments")` 只覆盖两张表，`reviews`/`findings`/`evidences` 等租户表未启用 RLS | 启用 RLS 需先把租户上下文改为事务级自动注入（引擎 `begin` 事件 + contextvar 或连接归还前 `RESET`）、覆盖审查 worker 与 `commit()` 之后的分支，再切非超级用户做 PG 全链路实测。缺任一环都会让查询返回空集或越权，属独立排期的改造 |
| #13 | `0004_reviews.py` 为 `reviews` 建表后未启用 RLS | 与 #12 同一改造的一部分，必须一起做（表清单 + 策略） |

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `scripts/setup_branch_protection.ps1`（单个 `catch` 块） |
| 接口 API | 否 | 脚本参数不变；401/403/404 的提示文本与分支不变 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 仅错误提示更准确 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 脚本行为只在「请求根本没拿到 HTTP 响应」时变化：此前是再次抛异常（栈信息指向 `StatusCode`），现在是可读的「未收到 HTTP 响应：<真实原因>」并正常 `exit 1`。
- 拿到 HTTP 响应时输出与之前逐字一致。
- 回滚：`git checkout -- scripts/setup_branch_protection.ps1`（见 §6）。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| medium 差集 | 正则解析报告表格 68 条 medium，与 `docs/changelog/**/*.md` 中出现的 `#NN` 求差集 | 22 条未被逐条提及，逐条核对后 21 条已修、1 条（#66）待修 |
| #66 结构 | `Select-String` 确认 `$status = $null`、`try/catch` 取值、「未收到 HTTP 响应」分支、`403`/`404` 改用 `$status` | 160、161、166、173、176 行均就位 |
| 语法 | `Parser::ParseFile` | 0 错误 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.21、head 0101） |

未覆盖：#66 的非 HTTP 失败分支未构造真实用例（脚本硬编码 `api.github.com`，要触发 DNS/TLS 失败需改注入点或断网；本批只做结构与语法验证）；#12/#13 需 PG 环境，未改动。

## 6. 回滚方案

1. 代码：`git checkout -- scripts/setup_branch_protection.ps1`。
2. 版本与记录：四处版本号回退到 `0.407.20`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，并重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤。

## 7. 遗留与下一步

- **medium 余量 = 2 条（#12、#13），均为 RLS 覆盖面改造，需独立排期**；其余 66 条已在 CR-20261227-003/005、CR-20261228-001/002、CR-20261231-010/022/023 等批中处置或复核。
- low 已于 CR-20261231-023 归零。
- **下一批建议不再按审核报告推进**，改为推进产品侧长期未决项：P1-B（站外通知投递、大租户限流、Action 按负责人限制）或 P1-A（任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点）。RLS 覆盖面改造需先具备可操作的 PG 测试环境（事务级租户上下文 + 非超级用户），否则无法验证。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **用「差集」而不是再人工扫一遍表格**：68 条表格人工比对容易漏，脚本把「未被逐条提及」筛到 22 条，再逐条看代码，成本可控且可复现。
2. **「提到范围」不等于「处置」**：前几批 CR 里写的是「迁移完整性 5 条」「PowerShell 5 条」这类范围描述，差集因此把它们全筛出来；这也说明按范围记账会掩盖漏项，以后处置应在 CR 里点名编号。
3. **#12/#13 不硬做**：RLS 覆盖面前提是事务级租户上下文，做一半会让查询返回空集，比不做更危险；明确列为阻塞项并写入 STATE，比把它算进「余 3」更诚实。
4. **#66 只加最小防护**：`$status` 为空时打印真实异常信息即可，不重构整套错误处理；提示分支（403/404/Pro）保持原样，避免行为漂移。
5. **本批不改版本语义**：纯 PATCH（脚本提示 + 文档核对），不触及接口或数据，符合 SemVer 里「修复与文档 PATCH」。
