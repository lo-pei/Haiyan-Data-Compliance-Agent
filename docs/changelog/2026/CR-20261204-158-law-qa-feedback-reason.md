# CR-20261204-158 · 法规问答差评原因分类

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-158 |
| 项目版本 | v0.117.1 → v0.118.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端与前端） |
| 关联里程碑 | M1 内测 · 法规问答运营增强 |
| 关联 CR | CR-20261204-130（问答反馈）、CR-20261204-131（反馈统计）、CR-20261204-148（Prompt 版本与时间范围统计） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-148 把反馈统计做到了「按法规 / Prompt 版本 / 提问时间范围」三个维度，但差评仍只有一段自由文本：运营想知道「差评主要差在哪」，只能逐条读评论。自由文本无法聚合，也无法驱动 Prompt 与召回策略的针对性改进。

STATE §4 与《下一步清单》把「问答反馈差评原因分类」列为未开始项，本 CR 补齐：给差评一个固定的原因分类（枚举代码），落库成列，统计接口按原因聚合，页面提供下拉选择与分布展示。

## 2. 变更内容

### 2.1 数据模型与迁移

- `LawQaRecord` 新增 `feedback_reason` 列（`String(32)`，非空、默认空串）。
- 迁移 `0046_law_qa_feedback_reason`（`down_revision = 0045_api_keys`）：只加列，`server_default=""` 使旧行立即可读；`downgrade` 仅删列。
- 原因分类定义在 `qa_history.FEEDBACK_REASONS`（代码 → 中文标签）：

| 代码 | 标签 |
| --- | --- |
| `citation_issue` | 引用不准确或缺失 |
| `conclusion_wrong` | 结论不正确 |
| `incomplete` | 回答不完整 |
| `outdated` | 法规文本过期 |
| `irrelevant` | 答非所问 |
| `other` | 其他原因 |

### 2.2 反馈接口

- `POST /law/qa-records/{record_id}/feedback` 请求体新增可选 `reason`（≤32 字符）。
- 路由先校验：非空且不在 `FEEDBACK_REASONS` 内 → 422「反馈原因不在可选范围」；服务层再兜底：未知代码与好评场景一律把 `feedback_reason` 置空，避免直接调服务时写入脏值。
- 语义：原因只对差评有意义——**好评会清空原因**；同一记录仍以最后一次反馈为准（沿用既有口径）。
- 审计 `law_qa_feedback_recorded` 增加 `reason` 字段（固定枚举，可安全入审计；反馈原文依旧只记字数）。
- `LawQaRecordRead` / `LawQaRecordDetail` 返回 `feedback_reason`。

### 2.3 统计接口

- `feedback_stats` 新增 `by_reason[]`：只统计 `feedback == "unhelpful"` 的记录，按 `feedback_reason` 分组；空代码归入 `reason=""`（标签「未注明原因」）；每项为 `reason` / `label` / `count`，按计数降序、代码字典序兜底。
- 与 `by_law` / `by_prompt` 共享同一组 `tenant_id` + 提问时间窗条件，口径一致；`by_reason` 的合计等于 `unhelpful`。
- 响应 schema 新增 `LawQaFeedbackReasonStat`，`LawQaFeedbackStatsRead` 增 `by_reason`（向后兼容）。

### 2.4 前端

- `/law` 问答记录：点击「没用」后行内出现差评原因下拉（默认「未注明原因」），选择即提交并就地更新；好评仍一键提交并清空原因。反馈展示行附原因标签与备注。
- 统计区新增「差评原因」一行：按原因标签与计数展示（最多 8 项），与日期范围控件同口径刷新。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 迁移 0046 为 `law_qa_records` 加 `feedback_reason` 列；SQLite 与 PostgreSQL 均兼容 |
| 接口 | 反馈请求体新增可选 `reason`；记录与统计响应新增字段（均向后兼容） |
| 前端 | `/law` 页面问答记录区与统计区 |
| 测试 | `tests/test_law_qa.py` 新增 2 个用例（原因落库/校验/清空/统计/审计、时间窗约束） |

## 4. 兼容性与迁移

- 迁移只加列，旧记录 `feedback_reason` 为空串，统计中计入「未注明原因」。
- 旧客户端不传 `reason` 行为不变；旧前端忽略 `by_reason` 与 `feedback_reason` 字段不受影响。
- 未知代码返回 422（而非静默忽略），避免集成方拼错代码后统计口径失真。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_law_qa.py -q` → **18 passed**。新增：
- `test_qa_feedback_reason_categorized_in_stats`：原因落库与回显、非法代码 422、好评清空原因、`by_reason` 分组与「未注明」桶、标签、审计 `reason` 字段；
- `test_feedback_by_reason_respects_time_window`：窗外差评不计入 `by_reason`。

**5.2 静态检查**：`ruff check src tests scripts alembic` 全部通过；`apps/web` 下 `npx tsc --noEmit` 无错误。

**5.3 迁移**：`alembic upgrade head` 应用 0046 成功（`alembic current` → `0046_law_qa_feedback_reason (head)`）；`alembic check` 输出「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **488 passed + 6 skipped**（SQLite 基线；新增 2 例）。

## 6. 回滚方案

1. 前端回退差评原因下拉与统计行（接口向后兼容，先回滚前端不影响使用）。
2. `alembic downgrade 0045_api_keys` 删除 `feedback_reason` 列，统计回退为按法规 / Prompt 版本分组。
3. 回退 `record_feedback` 的 `reason` 参数、`feedback_stats` 的 `by_reason` 与 schema 字段；审计中已写入的 `reason` 字段随新代码不再产生，历史审计行不受影响。

## 7. 遗留与下一步

- 原因分类为固定 6 类，不可按租户配置或扩展；未做「原因 + 备注」的必填联动（备注仍可留空）。
- `by_reason` 只到全局聚合，未按法规 / Prompt 版本交叉分组；`by_law` 仍未在前端展示（CR-148 遗留）。
- 统计口径仍随 180 天问答留存清理变化，无独立趋势留存。
- 自由文本 `note` 保留，与分类并存；未做基于评论的关键词自动归类。

## 8. 决策记录

- **枚举列而非关联表**：原因是固定的运营分类，不存在租户自定义需求；一列字符串足以聚合，避免为一层字典建表。32 字符容纳全部代码并留扩展余量。
- **未知代码 422 而非静默置空**：集成方拼错代码时立即暴露，否则会以「未注明」混入统计、问题被掩盖；服务层仍兜底置空，防直接调用写入脏值。
- **好评清空原因**：原因语义上只属于差评；若保留旧原因，改评好评后 `by_reason` 的合计会大于 `unhelpful`，口径不自洽。
- **`by_reason` 由后端返回标签**：标签与代码同处 `FEEDBACK_REASONS` 一处定义，前端无需重复维护映射（页面下拉仍带一份同码表用于选择，属展示层复制，CR 内已注明同步要求）。
- **只统计差评**：未评价与好评没有原因，纳入只会制造空桶；「未注明原因」桶让「差评了但没分类」的规模可见，推动运营补分类。