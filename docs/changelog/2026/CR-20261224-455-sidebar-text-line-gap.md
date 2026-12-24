# CR-20261224-455 · 侧边栏文字与边线保留间距

## 元信息

| CR 编号 | CR-20261224-455 |
| --- | --- |
| 项目版本 | v0.355.0 → v0.356.0 |
| 变更类型 | style（法规侧栏留白） |
| 日期 | 2026-12-24 |
| 责任人 | A（前端） |
| 关联 CR | CR-453/454 |
| Git commit | 见包含此文件的提交 |

## 用户反馈

「字与边线保留一定距离」（截图：历史沿革「未修改」及说明文字贴近侧栏右侧竖向分隔线）。

## 改动

- `LawLibraryView` 两个侧栏滚动容器统一加 `pr-3`（12px）：
  - 检索页筛选侧栏：`law-scroll-none … pr-3`；
  - 法条页 目录/历史沿革/相关法规侧栏：`law-scroll-none … pr-3 pt-4`；
- 结合侧栏外层 `lg:pr-1`（4px），所有文字、目录下划线、相关法规划线、历史沿革说明与「未修改/共 N 次修改」计数、以及筛选法域文字，距右侧竖向分隔线统一保留 **16px**；
- 目录/相关法规每项底部细线同步止于内容右边界（与文字同宽），不顶到分隔线。

## 实测（Headless Chrome，1366×804）

- 检索页：aside right=464；`[data-law-jurisdictions]` right=448 → 距边线 **16px**；滚动内容 right=460（12px 内边距 + 4px 侧栏右 padding）；
- 法条页：aside right=464 = section left（竖线 464）；「未修改」right=448、目录项 right=448、相关法规项 right=448、历史说明 right=448 → 距边线均 **16px**；
- 截图复核：「未修改」与历史沿革说明从竖线前移开，文字与线条均有清晰留白。

## 验证

`npx tsc --noEmit` 通过；`pytest tests/test_knowledge_workspace.py tests/test_health.py` 13 passed；check_changelog 通过；应用已重启为 `v0.356.0`。
