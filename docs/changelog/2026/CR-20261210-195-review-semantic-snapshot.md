# CR-20261210-195 · 审查记录写入语义通道快照（模型与 Prompt 版本）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-195 |
| 项目版本 | v0.154.0 → v0.155.0 |
| 变更类型 | feat（可追溯性：reviews 新增 semantic_model / semantic_prompt_version 快照列；迁移 0063） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M1 内测 · 结论可追溯收口 |
| 关联 CR | STATE §7 遗留「语义 Prompt 版本未写入审查记录，只能靠 commit 与 CR 追溯」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

语义通道的结论依赖「哪版 Prompt、哪个模型」：同一份文档换 Prompt 或换模型可能得到不同结论。此前审查记录只保存 `semantic_status`（disabled/ok/failed），回溯一条历史结论时必须翻提交历史才能确定当时用的是 `semantic-v4` 还是更早版本、是云端 DeepSeek 还是本地 vLLM——这与项目「三个问题始终可回答」的口径不符。

本 CR 把语义通道的模型名与 Prompt 版本在执行时写入审查记录：**先写快照再调用模型**，即使调用失败也保留「尝试了什么」。

## 2. 变更内容

### 2.1 通道暴露快照（`llm/semantic.py`）

- `SemanticChannel.__init__` 新增两个只读快照属性：`self.model = getattr(client, "model", "")`（无 `model` 属性的测试替身回落空串）与 `self.prompt_version = PROMPT_VERSION`。

### 2.2 执行时写入（`domains/reviews/service.py`）

- `ReviewService.execute` 的语义分支：在 `semantic_status="ok"` 之后、调用 `evaluate` **之前**写入 `review.semantic_model` 与 `review.semantic_prompt_version`；调用失败降级为 `failed` 时快照保留。无通道（未启用）时两列为空串。

### 2.3 数据模型与迁移（0063）

- `Review` 新增 `semantic_model String(120)`、`semantic_prompt_version String(40)`，默认空串；迁移 `0063_review_semantic_snapshot`（down_revision `0062_cross_border_assessments`，`batch_alter_table`，SQLite/PG 兼容，`server_default ""` 兼容存量行）。

### 2.4 API 与前端

- `ReviewRead` 暴露 `semantic_model`/`semantic_prompt_version`（默认空串；轻量列表摘要不含，控制体积）。
- 审查详情页头部元信息：语义状态后追加「（semantic-v4 · fake-model）」式快照，仅当版本非空时显示；`Review` 前端类型同步。

### 2.5 测试

- `tests/test_semantic.py`：FakeClient 增加 `model = "fake-model"`；成功用例断言 `semantic_model/semantic_prompt_version`；失败用例断言 Prompt 版本仍写入（失败也记录尝试项）。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | `reviews` 新增 2 列（迁移 0063），无数据回填 |
| 后端接口 | `GET /api/v1/reviews/{id}` 新增 2 个响应字段（只增不改） |
| 前端 | 审查详情页头部显示语义快照；类型补字段 |
| 配置与运维 | 无新增 |
| 角色 | 不变 |

## 4. 兼容性与迁移

- **升级**：`alembic upgrade head` 为存量行写入空串；旧前端忽略新字段不受影响。
- **降级**：`alembic downgrade -1` 删除两列；API 字段随之消失（前端按可选字段处理）。
- 存量审查为空串（当时未记录），不回溯推断；新执行一次即写入。

## 5. 验证方式与结果

### 5.1 静态检查与迁移

- `ruff check .`：通过；`tsc --noEmit`：0 错误；`alembic upgrade head` + `alembic check`：无漂移。

### 5.2 聚焦测试

```text
pytest tests/test_semantic.py tests/test_reviews.py -q
→ 21 passed in 12.22s（含成功/失败两条快照断言）
```

### 5.3 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 696 passed, 6 skipped in 225.93s (0:03:45)（本 CR 为断言增强，无新增用例；与 v0.154.0 基线一致）
```

## 6. 回滚方案

- 撤回本 CR 提交 + `alembic downgrade -1`；新列与展示移除，无既有逻辑依赖这两列。

## 7. 遗留与下一步

- 列表摘要（ReviewSummary）不含快照字段，需进入详情查看；OpenAPI 集成方子集未加入（按需再扩）；
- 存量审查记录空串，不回溯推断当时的模型/Prompt；
- 规则集版本此前已随审查固化（`rule_set_version`），本 CR 补齐了语义侧；模型侧另有独立复核 agent 的 `reviewer_model/prompt_version`（CR-192）已具备。

## 8. 决策记录

1. **先写快照再调用**：失败路径最需要「当时尝试了什么」；若调用成功后才写，失败记录将永远缺少版本信息。
2. **只加详情不加列表**：列表高频且追求轻量，快照属诊断信息，详情与报告场景足够。
3. **空串语义**：空 = 未启用或历史数据未记录；前端按空隐藏，不臆造默认版本。
4. **通道自描述而非服务层硬编码**：`SemanticChannel` 自带 model/prompt_version，未来换 Prompt 或模型无需改审查服务。