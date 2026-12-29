# CR-20261227-005 · PowerShell 启动器与分支保护脚本健壮性（引号、Add-Type、restrictions、stderr、校验）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261227-005 |
| 项目版本 | v0.368.5 → v0.368.6 |
| 变更类型 | fix |
| 日期 | 2026-12-27 |
| 责任人 | A（代码质量） |
| 关联里程碑 | 阶段三「工程与交付」 |
| 关联 CR | CR-20261227-001（审核报告 medium 脚本簇）、CR-20261227-004（上一批前端） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审核报告 medium 中 PowerShell 脚本 5 条：

1. `launch_desktop.ps1`：`Add-Type` 在 try/catch 之外，受限语言模式或 C# 编译失败会直接终止启动，窗口描边本应是可选项；
2. `launch_desktop.ps1`：`Start-Process -ArgumentList` 在 PowerShell 5.1 不会自动补引号，`--user-data-dir=$ProfileDir` 遇到用户名/目录含空格会被拆成两个参数；
3. `setup_branch_protection.ps1`：请求体固定 `restrictions = $null`，每次执行都会清空仓库已有的推送限制，与「幂等、可重复执行」相反；
4. `setup_branch_protection.ps1`：`Resolve-Token` 重定向了 stderr 却从不读取，且 `WaitForExit()` 无超时，git 输出较多或卡住时会死锁；
5. `setup_branch_protection.ps1`：应用成功后的校验 GET 在 try/catch 之外，网络抖动会把已成功的结果变成非零退出。

## 2. 变更内容

`scripts/launch_desktop.ps1`：

- `Add-Type` 包进 try/catch：失败只写日志并置 `$DwmWindowReady = $false`；`Set-AppWindowWhite` 在未就绪时立即返回，不再空等 20 秒。
- 浏览器启动参数 `--user-data-dir=` 显式加引号，含空格路径不再被拆分。

`scripts/setup_branch_protection.ps1`：

- 新增 `-ClearRestrictions` 开关；默认先 GET 现有保护并把 `restrictions` 原样带回 PUT，只有显式开关才置 `null`。读取失败（如尚未配置保护）按无限制处理，不阻断应用。
- `Resolve-Token` 改为同时异步读取 stdout / stderr，`WaitForExit(10000)` 超时后 `Kill` 并抛出可执行提示，消除管道写满导致的死锁与无限等待。
- 应用成功后的校验 GET 包进 try/catch：失败只打印黄色告警并正常返回（退出码 0），提示可重跑或到仓库设置页查看。
- 帮助文档补充 `-ClearRestrictions` 示例。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `scripts/launch_desktop.ps1`、`scripts/setup_branch_protection.ps1` |
| 接口 API | 否 | 仅调用 GitHub 分支保护 API 的请求体语义收紧 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无新增环境变量；新增脚本参数 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是 | 不再意外清空推送限制（restrictions），避免仓库保护被脚本弱化 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 已配置过推送限制的仓库：重跑脚本会保留现有 `users / teams / apps`；需要清空时显式加 `-ClearRestrictions`。
- `-DryRun` 无法读取线上现状，输出里会注明「实际执行时沿用现有 restrictions」。
- 启动器行为不变；仅在 DWM 辅助类型不可用时跳过窗口描边（日志可见）。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 语法 | `Parser::ParseFile` 两个脚本 | 均 `syntax OK` |
| DryRun | `setup_branch_protection.ps1 -Repo lo-pei/Haiyan-Data-Compliance-Agent -DryRun` | 输出完整 JSON，含保留 restrictions 的提示 |
| 保留限制 | mock `Invoke-RestMethod`：GET 返回 `users=[octocat] teams=[compliance]` | PUT 体为 `users: octocat`、`teams: compliance` |
| 清空限制 | 同上 + `-ClearRestrictions` | PUT 体 `restrictions` 为 `null` |
| 校验失败 | mock：PUT 成功后第二次 GET 抛异常，子进程运行 | 打印「保护规则已应用，但校验读取失败」，输出 `SCRIPT-RETURNED`，退出码 **0** |
| 启动器 | 仅静态解析，未实际启动（会拉起 8000/3000 服务） | 解析通过；`Add-Type` 失败分支未在受限语言模式下实测 |
| 凭据读取 | `Resolve-Token` 的超时/双流读取未单独跑（需要真实 git 凭据交互） | 代码复核 |

## 6. 回滚方案

1. `git checkout -- scripts/launch_desktop.ps1 scripts/setup_branch_protection.ps1`。
2. 版本与记录：三处版本号回退到 `0.368.5`，删除本 CR，回退 `docs/changelog/README.md` 索引行与 `STATE.md` 对应段落。
3. 无数据/接口回滚步骤；已应用的仓库保护不受脚本代码回退影响。

## 7. 遗留与下一步

- 审核余下 medium 52 / low 36。建议下一批：E2E / 扫描脚本（按域转发 Cookie、只清理本次创建的数据、错误不吞、CDP 等待）与内置 skill CLI（curl `--`、`fetch` 超时、缓存竞态）。
- `launch_desktop.ps1` 仍建议在真实 Windows 双击场景回归一次（含含空格用户名、无 Electron 回退 Edge）。
- RLS 覆盖面与事务级租户上下文仍待单独 CR。

## 8. 决策记录

1. **restrictions 默认保留而不是默认清空**：脚本定位是「幂等应用严格档」，清空推送限制属于额外意图，必须显式开关；同时避免了免费账号/团队仓库误删限制的风险。
2. **校验失败返回 0**：PUT 已成功，校验只是附加可观测动作；网络抖动不应让 CI 误判为失败。
3. **超时用 `WaitForExit(10000)` + 双流异步读取**：既解决 stderr 写满死锁，也给「凭据管理器弹窗卡住」一个明确上限与可执行提示。
