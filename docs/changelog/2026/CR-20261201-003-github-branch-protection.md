# CR-20261201-003 · 创建 GitHub 私有仓库并配置 main 分支严格保护

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261201-003 |
| 项目版本 | v0.1.2 → v0.1.3 |
| 变更类型 | chore / ci |
| 日期 | 2026-12-01 |
| 责任人 | PM |
| 关联里程碑 | M0 立项 |
| 关联 CR | CR-20261201-002（补齐其「未关联远端」的遗留项） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-20261201-002 遗留 B4：仓库无远端，分支保护、PR 流水线均无法生效。本次建立远端并启用保护，使「改动必须走 PR + CI + 评审」从约定变成强制。

## 2. 变更内容

- 创建 GitHub 私有仓库 `lo-pei/idca`（空仓库，不初始化 README）。
- 关联 origin 并推送 `main`（首次提交 `a67d49d`）。
- 新增 `scripts/setup_branch_protection.ps1`：幂等配置脚本，支持 `-Approvals`、`-Contexts`、`-NoEnforceAdmins`、`-DryRun`，令牌依次取参数、`GITHUB_TOKEN`、本机 Git 凭据。
- 应用严格档保护规则（明细见 §3）。
- 更新变更索引与 `STATE.md`。

## 3. 保护规则明细

| 规则 | 取值 |
| --- | --- |
| 禁止直接推送 | 是（必须走 PR） |
| 必需状态检查 | 是，`变更日志校验`，且要求分支与基线同步 |
| 必需评审 | 是，至少 1 人 approve，新提交会作废旧 approve |
| 禁止强推 | 是 |
| 禁止删除分支 | 是 |
| 会话必须解决 | 是 |
| 管理员同样受限 | 是 |

## 4. 网络适配（重要）

本机 `github.com:443` 不可达（TCP 超时），`api.github.com:443` 与 `ssh.github.com:443` 可达。因此：

| 用途 | 方案 |
| --- | --- |
| 仓库创建、保护规则 | `https://api.github.com` REST API |
| 代码推送 | SSH over 443，仓库级 `core.sshCommand` 指定 `id_ed25519_cedas` |

仓库级配置（不污染全局 `~/.ssh/config`）：

```
origin = ssh://git@ssh.github.com/lo-pei/idca.git
core.sshCommand = ssh -i C:/Users/lenovo/.ssh/id_ed25519_cedas -o IdentitiesOnly=yes -p 443
```

其他协作者克隆时若所在网络同样受限，需按此方式配置；否则用标准 HTTPS 即可。

## 5. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 否 | 仅新增运维脚本 |
| 接口 API | 否 | — |
| 数据模型/迁移 | 否 | — |
| 配置/环境变量 | 是 | 新增仓库级 git 配置；脚本读取可选环境变量 `GITHUB_TOKEN` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | — |
| 权限/安全 | 是 | main 由「可直推」变为「必须 PR + CI + 评审」；令牌不落盘、不写入任何文件 |

## 6. 兼容性与迁移

协作流程变更：此后所有改动必须新建分支 → 提 PR → CI 通过 → 评审通过 → 合并。`main` 上不再允许直接 push。

## 7. 验证方式与结果

| 验证项 | 方式 | 结果 |
| --- | --- | --- |
| 远端可达 | `git ls-remote --heads origin` | 返回 `refs/heads/main` |
| 推送成功 | `git push -u origin main` | 成功，跟踪 `origin/main` |
| 保护生效 | `GET /repos/lo-pei/idca/branches/main/protection` | 待应用后校验 |
| 直推被拒 | 保护生效后执行 `git push origin main` | 预期被拒 |

## 8. 回滚方案

1. 删除保护规则：`DELETE https://api.github.com/repos/lo-pei/idca/branches/main/protection`（需管理员令牌）。
2. 如需彻底撤销远端：在 GitHub 仓库 Settings → Danger Zone 删除仓库 `lo-pei/idca`。
3. 本地执行 `git remote remove origin`，回到无远端状态。

## 9. 遗留与下一步

- **单人账号下 1 人 approve 会锁死合并**：GitHub 不允许作者自审，当前仓库只有 `lo-pei` 一个账号。在邀请协作者之前，自己的 PR 无法合并。临时方案：`.\scripts\setup_branch_protection.ps1 -Approvals 0`，其余严格项保留。
- 分支保护未覆盖 `release/**`，待 M1 建立发布流程后再补。
- 仓库尚未开启 Secret Scanning / Dependabot，建议在 M1 前后开启。
- 未配置远端仓库的 Actions 权限策略，CI 默认使用 `GITHUB_TOKEN` 只读权限（已在 workflow 中声明 `contents: read`）。

## 10. 决策记录

**决策**：采用传统 Branch Protection API，而非 Rulesets API。

- 理由：传统接口字段语义直观、兼容性最广、脚本可读；Rulesets 的 bypass 语义在当前单账号场景下无额外收益。
- 被否方案：Rulesets（迁移成本高，且本项目暂无多规则集需求）。

**决策**：网络受限时用 SSH over 443，而非配置全局代理。

- 理由：只影响本仓库，不改变用户其他项目的网络行为；443 端口在受限网络下通过率最高。
