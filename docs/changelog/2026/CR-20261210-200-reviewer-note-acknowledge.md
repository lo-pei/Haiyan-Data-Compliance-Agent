# CR-20261210-200 · 复核意见按 run 折叠与「已处理」标记

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-200 |
| 项目版本 | v0.159.0 → v0.160.0 |
| 变更类型 | feat（独立复核意见增加人工「已处理」标记；前端按 run 折叠展示；迁移 0064） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M1 内测 · 复核闭环 |
| 关联 CR | CR-192（独立复核通道与前端页）；STATE §7「意见未按 run 折叠、无已处理标记」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

复核意见此前只能「看」：所有 run 的意见按时间倒序混排，没有分组；一条意见是否被人认领、处理过也没有状态。本 CR 补上复核闭环的最小一环：**按 run 折叠展示**（最近一次展开、历史可展开）+ **「已处理」标记**（带操作者与时间、幂等、审计）。标记不改变主结论——复核意见仍是参考，责任仍在人。

## 2. 变更内容

### 2.1 数据模型与迁移（0064）

- `product_reviewer_notes` 新增 `acknowledged_at DateTime nullable`、`acknowledged_by String(120)`（默认空串）；迁移 `0064_reviewer_note_acknowledged`（down_revision `0063_review_semantic_snapshot`，batch alter，SQLite/PG 兼容）。

### 2.2 服务与端点

- `ProductService.acknowledge_note(tenant_id, product_id, note_id, actor_email)`：同时校验租户与所属产品（跨租户/跨产品一律 404）；**幂等**——已标记的意见直接返回，不覆盖原操作者与时间。
- `POST /api/v1/product-reviews/{product_id}/reviewer-notes/{note_id}/acknowledge`（`review:write`）：返回更新后的意见；审计 `product_reviewer_note_acknowledged`（product_review_id / note_id / run_id，不记意见原文）。
- `ProductReviewerNoteRead` 暴露 `acknowledged_at` / `acknowledged_by`。

### 2.3 前端（`/product-review` 复核区）

- 按 `run_id` 归组：最近一次 run 默认展开（`<details open>`），历史 run 折叠可展开；组头显示模型、Prompt 版本、最近时间与条数。
- 未处理意见显示「标记已处理」按钮（提交中禁用）；已处理显示「已处理 · 操作者 · 时间」。

### 2.4 测试

- `tests/test_product_reviews_api.py` 新增 `test_reviewer_note_acknowledge`：标记成功（操作者=reviewer）、二次标记幂等（时间不变，按 UTC 归一比较）、详情回读持久、跨租户 404、审计员 403、审计事件落库。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | `product_reviewer_notes` 新增 2 列（迁移 0064，存量行为空/未标记） |
| 后端接口 | 新增 1 个 POST 端点；意见读模型新增 2 个字段（只增） |
| 前端 | 产品审查页复核区按 run 折叠 + 标记按钮与状态 |
| 配置与运维 | 无新增 |
| 角色 | `review:write`（与触发复核一致） |

## 4. 兼容性与迁移

- **升级**：`alembic upgrade head` 为存量意见补空值（未处理）；旧前端忽略新字段。
- **降级**：`alembic downgrade -1` 删除两列；标记信息随之丢失（不回溯）。
- 回滚代码 = 撤回本 CR 提交，无数据依赖。

## 5. 验证方式与结果

### 5.1 静态检查与迁移

- `ruff check .`：通过；`tsc --noEmit`：0 错误；`alembic upgrade head` + `check`：无漂移。

### 5.2 聚焦测试

```text
pytest tests/test_product_reviews_api.py -q
→ 11 passed in 10.46s（含新增标记用例）
```

### 5.3 浏览器实测（演示记录）

- 为「浏览器演示商城」预置一条复核意见（模型 demo-reviewer）：复核区显示「最近一次复核 · demo-reviewer · Prompt product-reviewer-v1 · … · 1 条」并默认展开；
- 点「标记已处理」→ 变为「已处理 · admin@idca.local · 2026/12/9 17:17:28」；console 无错误。

### 5.4 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 703 passed, 6 skipped in 230.11s (0:03:50)（702 项基线 + 新增 1 项复核标记用例）
```

## 6. 回滚方案

- 撤回本 CR 提交 + `alembic downgrade -1`：移除端点、字段与前端分组；无既有逻辑依赖这两列。

## 7. 遗留与下一步

- 只有「已处理」没有「忽略」与批量标记；标记维度是单条意见，不按 run 一键处理；
- run 折叠的展开状态不持久化（刷新回到默认：最近展开）；
- 报告不含「已处理」状态与操作者信息（报告仍展示意见原文）；
- 标记不写回主结论（设计如此）；复核意见仍非可编辑对象。

## 8. 决策记录

1. **只加「已处理」不加「忽略/驳回」**：复核意见不需要对抗式处置；「这条意见我处理过了」+ 操作者/时间即可闭环，避免把参考意见升级成要求回复的工单。
2. **幂等且不覆盖**：重复点击不应改写第一次的操作者与时间（审计语义）；已标记直接返回原记录。
3. **校验租户 + 所属产品**：note_id 全局唯一，但按「产品路径 + 租户」双条件校验可防枚举与跨产品误操作，404 不泄露存在性。
4. **默认展开最新 run、历史折叠**：最常看的是刚触发的复核；历史通常用于对比时机，折叠降低噪音。
5. **标记写审计但不改结论**：留痕（谁在何时处理）是合规价值；结论处置仍需人工复核决策，两者不混。
6. **时间比较按 UTC 归一（测试）**：SQLite 读出的时间不带时区、首次响应是内存带时区对象；测试按时间值而非字符串比较，避免实现细节泄漏到断言。