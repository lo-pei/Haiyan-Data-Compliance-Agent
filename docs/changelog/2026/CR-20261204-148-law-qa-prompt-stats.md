# CR-20261204-148 · 法规问答反馈统计增强（Prompt 版本与时间范围）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-148 |
| 项目版本 | v0.110.0 → v0.111.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（后端与前端） |
| 关联里程碑 | M1 内测 · 法规问答运营增强 |
| 关联 CR | CR-20261204-130（问答反馈）、CR-20261204-131（反馈统计）、CR-20261204-127（问答记录留存） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

反馈统计此前只有整体与按法规两个维度，回答不了运营最关心的两个问题：「Prompt 改版后好评率有没有变化」「最近一段时间差评有多少」。

而 `prompt_version` 只出现在问答响应与结果快照（`result` JSON）里，`law_qa_records` 表没有对应列：统计要么逐行解析 JSON（慢，且无法按版本分组聚合），要么无从下手。时间维度则完全没有入口。

## 2. 变更内容

### 2.1 数据模型与迁移

- `LawQaRecord` 新增 `prompt_version` 列（`String(64)`，非空、默认空串）。
- `domains/law/qa_history.save_record` 落库时从结果快照取 `prompt_version` 并截断到 64 字符：正常作答、拒答、未检索到条文三条路径都经过这里。
- 迁移 `0044_law_qa_prompt_version`（`down_revision = 0043_law_source_diff`）：
  - 加列（`server_default=""`，旧行立刻可读）；
  - 历史记录回填按方言各写一条 UPDATE：PostgreSQL 用 `result ->> 'prompt_version'`，其余方言（SQLite）用 `json_extract(result, '$.prompt_version')`，缺失时 `COALESCE` 回空串。旧记录只把版本存在 result JSON 里，不回填则历史统计无法分版本。
- `downgrade` 仅删列，不动数据行。

### 2.2 统计接口

- `qa_history.feedback_stats` 新增 `since` / `until` 关键字参数，按**提问时间**（`created_at`）闭区间过滤，聚合查询与计数同条件。
- 新增 `by_prompt[]` 分组：`prompt_version`、`total`、`helpful`、`unhelpful`、`helpful_ratio`；排序为总数降序、版本号字典序兜底；好评率与 `by_law` 同口径（3 位小数，只算有反馈记录），迁移前的空版本也会单独成组。
- 路由 `GET /law/qa-records/feedback-stats` 新增 `since` / `until` 查询参数：先统一转 UTC（`_as_utc`），起止倒置返回 422「开始时间不能晚于结束时间」；路由仍声明在 `/qa-records/{record_id}` 之前，避免被路径参数吞掉。
- 响应 schema：`LawQaFeedbackStatsRead` 增 `by_prompt`，新增 `LawQaFeedbackPromptStat`。

### 2.3 前端

- `/law` 问答记录统计区新增「统计起始 / 统计截止」日期输入，按浏览器本地日界转 UTC 后调 `since` / `until`，清空即回到全量口径。
- 新增「按 Prompt 版本」明细：版本、总数、好评、差评、好评率；空版本显示说明文案。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 迁移 0044 为 `law_qa_records` 加列并按方言回填；SQLite 与 PostgreSQL 均验证 |
| 接口 | `feedback-stats` 响应新增 `by_prompt` 字段、新增可选参数（向后兼容） |
| 前端 | `/law` 页面统计区 |
| 测试 | `tests/test_law_qa.py` 新增按版本分组与时间过滤用例 |

## 4. 兼容性与迁移

- 迁移只加列不改旧列；回填尽力而为（`result` 非对象、缺键或类型异常时为空串），单条异常数据不影响迁移整体。
- 旧客户端忽略 `by_prompt`；不传 `since` / `until` 时统计结果与旧版一致。
- 旧数据升级后即可按版本统计（回填值来自问答时写入快照的 `prompt_version`，即当时实际使用的 Prompt 版本）。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_law_qa.py -q` → **16 passed**。新增 `test_feedback_stats_group_by_prompt_and_filter_time`：覆盖按版本分组计数、时间窗过滤（窗口内外记录数不同）、起止倒置 422。

**5.2 静态检查**：`ruff check src tests scripts` 全部通过；`apps/web` 下 `npx tsc --noEmit` 无错误。

**5.3 迁移**：`alembic upgrade head` 应用 0044 成功；`alembic check` 输出「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **465 passed + 6 skipped**；设 `IDCA_TEST_POSTGRES_URL`（嵌入式 PostgreSQL 16）后 **470 passed + 1 skipped**，SQLite 与 PostgreSQL 两档均为本次改动后实测。

## 6. 回滚方案

1. 前端回退统计区改动（可选，接口向后兼容，先回滚前端不影响使用）。
2. `alembic downgrade 0043_law_source_diff` 删除 `prompt_version` 列，统计回退为按法规分组。
3. 回退 `feedback_stats` 的 `by_prompt` 代码与路由参数、schema 字段；旧记录不受影响（回填值随列一起删除，不触碰 `result`）。

## 7. 遗留与下一步

- 差评原因分类（taxonomy）未做：原因仍是自由文本，无法按类别聚合。
- 时间筛选按 UTC 闭区间，页面按浏览器本地日界换算，只到天、无快捷区间。
- `by_prompt` 只到版本号粒度，不关联 Prompt 文件内容与模型名；换模型但版本号相同的统计会混在一起。
- 统计口径随 180 天问答留存清理变化，无独立趋势留存（只能看存量）。

## 8. 决策记录

- **持久化列而非每次解析 JSON**：`result` 是 JSON 列，解析无法参与分组索引；加列并一次性回填后，统计是纯 SQL 聚合。64 字符足够容纳 `law-qa-v1` 这类版本号。
- **按提问时间而非反馈时间过滤**：未评价记录没有 `feedback_at`，按反馈时间过滤会把 `unrated` 整体排除，也看不到「新增但尚未评价」的问答，时间窗会失真。
- **回填按方言写 UPDATE 而不是 Python 逐行处理**：迁移在部署时执行，数据量可能大；交给数据库一次性 UPDATE 更快，方言分支只有两条、可控可读。
- **`by_prompt` 总数降序排序**：与 `by_law` 一致，保证页面顺序稳定（版本号字典序兜底），不因新增记录跳动。