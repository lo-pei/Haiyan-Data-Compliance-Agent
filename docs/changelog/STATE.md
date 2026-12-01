# 当前基线快照 STATE

> 本文件每次改动后**重写**，用于回答「现在在哪、下一步做什么」。
> 历史事实请查 [变更索引](README.md#6-变更索引) 与各 CR 文件。
> 最后更新：2026-12-01 · 对应版本 `v0.1.3` · 对应 CR [CR-20261201-003](2026/CR-20261201-003-github-branch-protection.md)

---

## 1. 项目基线

| 项 | 当前值 |
| --- | --- |
| 项目 | IDCA 智能数据合规 Agent |
| 当前版本 | `v0.1.3` |
| 当前里程碑 | M0 立项（未完成，待评审签字） |
| 阶段 | 方案设计 + 工程基建，**尚无产品代码** |
| 远端 | `ssh://git@ssh.github.com/lo-pei/idca.git`（私有） |
| 分支保护 | main 严格档：禁直推、必须 PR + `变更日志校验` + 1 人 approve、禁强推与删除、管理员受限 |
| 上一次改动 | CR-20261201-003 建仓并配置分支保护 |

## 2. 已完成

| 项 | 产物 |
| --- | --- |
| 需求澄清 | 确认四大能力域全做、双形态交付、FastAPI + LangGraph、直接生产化 |
| 项目开发计划书 v1.1 | [docs/项目开发计划书.md](../项目开发计划书.md)：17 章，含架构、Agent 设计、规则 DSL、排期、风险、成本、上线门槛 |
| 变更日志机制 | 本目录三件套（README / STATE / CR） |
| 版本控制与校验 | Git 仓库、`.gitignore`、[校验脚本](../../scripts/check_changelog.py)、[CI 流水线](../../.github/workflows/ci.yml) |
| 远端与分支保护 | GitHub 私库、[保护配置脚本](../../scripts/setup_branch_protection.ps1)、严格档规则 |

## 3. 未开始

- 代码骨架（按计划书 §5.5 目录结构）
- 技术 Spike：文档解析三方案对比、条款切分、规则引擎、私有化模型
- 法规库首批入库（8 大类，约 8000 条文）
- 金标集构建
- 后端工程质量工具（ruff / mypy / pytest）与产品代码 CI

## 4. 阻塞项 / 待确认

| # | 事项 | 影响 | 状态 |
| --- | --- | --- | --- |
| B1 | 计划书 §17.4 决策点 D1~D7 未拍板 | 知识库范围、模型档位、连接器范围、报告模板、开放 API、vLLM 交付、飞书接入 | 待用户确认 |
| B2 | 排期与范围未定 | 3 人 × 24 周恰好等于 360 人日 WBS，无余量；需在「放宽周期 / 砍范围」间选择 | 待用户确认 |
| B3 | 合规顾问未到位 | 影响规则审校与金标集标注质量 | 未启动 |
| B5 | 仓库仅 `lo-pei` 单账号，PR 至少 1 人 approve 无法自我满足 | 自己的 PR 无法合并；需邀请协作者，或临时跑 `setup_branch_protection.ps1 -Approvals 0` | 待处理 |

## 5. 网络约束（本机）

| 事项 | 现状 | 处置 |
| --- | --- | --- |
| `github.com:443` | 不可达（TCP 超时） | 推送走 `ssh.github.com:443` |
| `api.github.com:443` | 可达 | 仓库与保护规则经 REST API 操作 |
| Git 配置 | 仓库级 `core.sshCommand` 指定 `id_ed25519_cedas` 与 `-p 443` | 不修改全局 SSH 配置 |

## 6. 下一步（按优先级）

1. 用户确认 B1（D1~D7）与 B2（排期取舍）。
2. 处理 B5：邀请协作者，或先把 approve 数降为 0。
3. 按 §5.5 创建目录骨架与空模块，打通「上传文档 → 解析 → 返回文本」最小链路。
4. 启动 P0 技术 Spike，产出 `docs/spike/` 报告与 Demo0。
5. 启动法规库采集与规则清单梳理。

## 7. 关键文件索引

| 文件 | 用途 |
| --- | --- |
| [项目开发计划书.md](../项目开发计划书.md) | 唯一设计依据：范围、架构、排期、验收 |
| [changelog/README.md](README.md) | 变更规则、条目模板、索引表 |
| [changelog/STATE.md](STATE.md) | 本文件，冷启动第一入口 |
| [scripts/check_changelog.py](../../scripts/check_changelog.py) | 变更日志校验器（diff / staged / all） |
| [scripts/setup_branch_protection.ps1](../../scripts/setup_branch_protection.ps1) | 分支保护配置脚本（幂等） |
| [.github/workflows/ci.yml](../../.github/workflows/ci.yml) | CI：整体一致性 + 提交区间校验 |
| `.trae/rules/00-project-rules.md` | 项目规则，Agent 自动加载 |
| `docs/adr/` | 架构决策记录（尚未创建） |
| `docs/spike/` | 技术验证报告（尚未创建） |

## 8. 协作约定摘要

- 改动前：读本文件 → 读索引表末 5 行 → 读最近 CR。
- 改动后：新建 CR → 追加索引 → 重写本文件 → commit 带 CR 号。
- main 已受保护：必须新建分支 → 提 PR → CI 通过 → 评审通过 → 合并。
- 本地自检：`py -3 scripts/check_changelog.py --mode staged`（Linux/macOS 用 `python3`）。
- 版本递增：破坏性 MAJOR，新增能力 MINOR，修复与文档 PATCH。
