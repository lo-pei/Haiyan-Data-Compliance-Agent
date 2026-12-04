# docs 文档索引

> 冷启动顺序：本文件 → [changelog/STATE.md](changelog/STATE.md) → [下一步清单](下一步清单.md) → 最近 2 个 CR。

## 1. 规划与设计

| 文档 | 用途 |
| --- | --- |
| [项目开发计划书.md](项目开发计划书.md) | 范围、架构、排期、验收标准（17 章） |
| [design/DESIGN.md](design/DESIGN.md) | 设计规范：色彩/字体/栅格 token、反 AI 味 10 条、8 项验收清单 |

## 2. 规则

| 文档 | 用途 |
| --- | --- |
| [rules/规则DSL语法.md](rules/规则DSL语法.md) | 谓词一览与短路顺序、三种否定的选择口径、句内/跨句窗口、画像与语义通道、改规则六步流程、常见坑 |
| [../src/idca/rules/builtin](../src/idca/rules/builtin) | 33 条规则，9 个义务域 YAML |

## 3. 评测

| 文档 | 用途 |
| --- | --- |
| [../eval/README.md](../eval/README.md) | 数据集状态（dev / test-v3~v7 / robust-1~6）、运行方式、标注口径 |
| [eval/金标集评测方案.md](eval/金标集评测方案.md) | 分层抽样、标注口径、9 项发布门槛 |
| [../eval/reports](../eval/reports) | 历次报告（仅 `sealed-*.md` 入库） |

## 4. 变更与进度

| 文档 | 用途 |
| --- | --- |
| [changelog/STATE.md](changelog/STATE.md) | 当前基线快照：版本、已完成、未开始、阻塞项、下一步 |
| [changelog/README.md](changelog/README.md) | 变更规则、CR 模板、索引表 |
| [下一步清单.md](下一步清单.md) | 任务清单与建议执行顺序 |
| [决策与外部阻塞推进.md](决策与外部阻塞推进.md) | B1–B6 推进包：决策对比与建议、排期重排草案、顾问与仓库治理步骤 |

## 5. 其他

| 文档 | 用途 |
| --- | --- |
| [../README.md](../README.md) | 仓库说明、快速开始 |
| [../apps/web](../apps/web) | 前端控制台（Next.js 15 + React 19） |
| [开放接口接入.md](开放接口接入.md) | 开放只读接口（/open/v1）与 API Key 接入：鉴权、接口清单、错误码、GA 前限制 |
| [报告占位符与可配置项清单.md](报告占位符与可配置项清单.md) | 试点交付包附件（D4）：三套报告模板、可配置项与回落链、占位符清单、法务验收口径 |
