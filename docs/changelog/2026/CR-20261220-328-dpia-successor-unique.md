# CR-20261220-328 · DPIA 再评估版本唯一约束

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261220-328 |
| 项目版本 | v0.282.5 → v0.282.6 |
| 变更类型 | fix（并发一致性：DPIA 再评估链防分叉） |
| 日期 | 2026-12-20 |
| 责任人 | A（合规域 · DPIA） |
| 关联里程碑 | M1 内测 · 质量加固 |
| 关联 CR | 来源 [代码审核报告-20261216](../../代码审核报告-20261216.md) P1 #34；CR-278（DPIA 再评估版本链） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

DPIA 再评估的版本号校验是典型的 check-then-act：先 `COUNT(*)` 该评估的后继数量，再插入 `version = previous.version + 1`。两个并发再评估请求（连点、客户端重试）都会读到 0 个后继，同时插入 `version=N+1` 两条，产生分叉版本链；表上没有 `(tenant_id, previous_id)` 约束兜底（审核 #34）。

## 2. 变更内容

**2.1 迁移 0073（`alembic/versions/0073_dpia_successor_unique.py`）**

- 新增部分唯一索引 `uq_dpia_assessments_successor`：`(tenant_id, previous_id)` 唯一，`WHERE previous_id IS NOT NULL`——同一评估最多一个后继版本；首评（`previous_id` 为空）不受约束，同租户可有多条首评。

**2.2 模型与领域层**

- `DpiaAssessment.__table_args__` 同步该部分唯一索引（SQLite/PostgreSQL 双侧 `where`，alembic check 零漂移）。
- `dpia.create_assessment`：移除「先查后继计数」预检；改为在 `session.commit()` 捕获 `IntegrityError` → `rollback()` → 抛 `ValueError("该评估已有后续版本，请基于最新版本再评估")`，路由沿用既有 422 映射与错误消息。检查与插入合并为一条数据库约束判定，竞态窗口消除。

**2.3 测试（`tests/test_dpia.py`）**

- 新增 `test_dpia_successor_unique_constraint`：同一 `previous_id` 第二条后继直接提交触发 `IntegrityError`（带数据清理，任意顺序可跑）；
- 既有 `test_dpia_reevaluate_and_compare` 的「已有后续版本后不允许从旧版本分叉」断言（422 + 「后续版本」文案）现在走的是 `IntegrityError` 分支，自动覆盖端到端映射。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | DPIA 领域服务、ORM 模型 |
| 接口 API | 否 | 422 错误码与文案不变 |
| 数据模型/迁移 | 是 | 迁移 0073 部分唯一索引（只增索引，不改列） |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 启动自动迁移 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 既有 `dpia_created` 仅成功路径写；失败路径本来就无审计 |

## 4. 兼容性与迁移

- 迁移只加索引：既有线性版本链满足唯一性；若历史上已有分叉数据，升级会在建索引时报错（需先人工处理）——当前无已知分叉数据。
- 行为变化：并发再评估由「可能产生两条后继」变为「一条 201、另一条 422」。
- 回滚：`alembic downgrade 0072_product_reviewer_note_reasons` 或 revert 本 CR 后迁移降级。

## 5. 验证方式与结果

- 聚焦：`uv run pytest tests/test_dpia.py -q` → 14 passed（含新增 1 项）；
- 迁移：`alembic upgrade head` / `downgrade -1` / 再 `upgrade head` 往返成功，`alembic check` 无漂移；
- `uv run ruff check src tests`：通过；
- 全量：`uv run pytest -q` → **808 passed, 6 skipped**（v0.282.5 基线 807 + 本 CR 新增 1 项）。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；2. `alembic downgrade 0072_product_reviewer_note_reasons` 移除部分唯一索引。

## 7. 遗留与下一步

- 审核报告 P1 剩余：#9 重开申请 pending 唯一、#40 会签阈值并发、#41 附件配额约束；
- DPIA 的 low 项未处理：标题纯空白（#73）、答案 strip 口径不一致（#72）；
- 版本号取自前一版本自增，约束只防「同一父节点两个后继」；父子链断裂（指向已删记录）由既有「上一次评估不存在」校验覆盖。

## 8. 决策记录

1. **用数据库约束替换预检，而非两者并存**：预检与插入之间无法原子化，保留只会多一次查询并让两条路径的错误文案来源分裂；`IntegrityError → ValueError` 映射让数据库成为唯一事实来源。
2. **部分唯一索引**：首评 `previous_id IS NULL` 不参与唯一性，保证同租户可建多条独立初评；SQLite 与 PostgreSQL 都支持带 `WHERE` 的唯一索引。
3. **捕获所有 `IntegrityError` 统一转「已有后续版本」**：该表插入时唯一可能触发的约束冲突就是这个索引（主键为随机 UUID），无需进一步区分。