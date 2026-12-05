# CR-20261205-178 · 来源变化历史的款/项结构化对齐

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261205-178 |
| 项目版本 | v0.137.0 → v0.138.0 |
| 变更类型 | feat（法规来源变化历史的逐字差异之上附款/项结构化对齐；无迁移，复用 `law_source_changes.diff` JSON 列） |
| 日期 | 2026-12-05 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M1 内测 · C2 法规库与更新监听 |
| 关联 CR | CR-20261204-175（更新单的结构化款/项 diff 与并排视图）、CR-20261204-126 系列（来源变化逐字差异，CR-144 / 145 / 147 分页与批量确认）、CR-20261204-177（上一 CR） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规来源监听在判定变化时，会把每个受影响条号的逐字差异写入 `law_source_changes.diff`（CR-144）：条号级字符片段、`delete` / `insert` / `equal`，受条数（10）、段数（60）、单段字符（300）与总载荷（12 000 字符）上限约束。更新单侧在 CR-175 已有按款/项对齐的结构化差异（`structured_content_diff`：按行拆款/项、SequenceMatcher 配对、同类型下标一一配对），但来源变化历史一直只有逐字差异——读者要自己从字符片段里还原「哪一款、哪一项改了什么」。

STATE §8 第 3 条把「来源变化历史的款/项对齐（更新单侧已完成，CR-175）」列为来源监听最后一项可选开发项。本 CR 为每个 **修订（updated）条号** 附上紧凑的款/项结构化差异（摘要 + 变化配对），随变化记录一起落库（同一 `diff` JSON 列，**无迁移**），并在 `/law` 来源变化历史中展示。

一个关键约束决定了实现方式：来源快照经 `normalize_source_text` 折叠空白后**没有换行**，而 CR-175 的款/项拆分按行进行（`_content_units` 用 `splitlines()`）——直接复用只会把每篇文章拆成一个「第 1 款」。因此本 CR 给 `structured_content_diff` 增加 `inline_items` 选项：在「（一）（二）…」项标记前断行，把项恢复成行首形态后再拆分。快照与指纹完全不变（否则既有来源升级后会被误判为变化）。

## 2. 变更内容

### 2.1 结构化拆分支持无换行文本（`domains/law/updates.py`）

- 新增 `_INLINE_ITEM = re.compile(r"(?=（[零〇一二两三四五六七八九十百千]+）)")`——零宽前瞻，在任意位置的项标记前插入换行；
- 新增 `_split_inline_items(text)`；`_content_units(text, *, inline_items=False)` 在 `inline_items=True` 时先断行再拆款/项；
- `structured_content_diff(old, new, *, inline_items=False)` 透传该选项。**默认 False**，更新单侧行为与输出完全不变（CR-175 回归用例原样通过）。

### 2.2 修订条号的紧凑结构化差异（`domains/law/watch.py`）

- 新增常量：`SOURCE_STRUCTURED_MAX_CHANGES = 20`（单条号变化条数上限）、`SOURCE_STRUCTURED_MAX_CHARS = 8_000`（结构化总载荷上限）；
- 新增 `_compact_structured_diff(old_text, new_text)`：调用 `structured_content_diff(..., inline_items=True)`，只保留 `summary` / `changes` / `truncated` 三键——不带 `old_units` / `new_units` 并排单元列表（历史面板空间小、载荷大，变化列表本身已带两侧文本）；变化条数超过 20 时截断并置 `truncated`，摘要仍按全量计数；
- `build_section_diff`：修订条号在循环内先收集结构化结果；**逐字差异的总载荷兜底（`DIFF_MAX_CHARS`）裁剪完成后**，再为保留下来的修订条号附加 `structured`；随后按 `SOURCE_STRUCTURED_MAX_CHARS` 从后往前摘除结构化数据，任一被摘除即置顶层 `structured_truncated: true`。逐字差异与结构化各自有独立预算，互不挤占；
- 新增（added）/ 删除（removed）条号不附结构化差异：整条插入或删除没有对齐可比，逐字差异已足够；
- 无旧快照（`previous` 为空）时仍返回 `{}`，行为不变。

### 2.3 接口与前端

- 接口无改动：`diff` 在 `LawSourceChangeRead` 中就是 `dict`，`change_read` 原样返回存储内容，新增键随响应透出；历史记录没有 `structured` 键时自然回落；
- `apps/web/src/lib/types.ts`：新增 `LawSourceStructuredChange` / `LawSourceStructuredDiff`；`LawSourceDiffSection` 增加可选 `structured`；`LawSourceChangeDiff` 增加可选 `structured_truncated`；
- `apps/web/src/app/law/page.tsx`：`LawSourceDiffView` 在每个修订条号的逐字差异下方追加「款/项对齐」区块——摘要行（修订 / 删除 / 新增计数与款、项两侧数量）、变化列表（【修订/删除/新增】款/项 标签 + 旧文红 / 新文绿），复用 CR-175 的 `STRUCTURED_CHANGE_LABELS` / `STRUCTURED_CHANGE_COLORS`；单条号截断与顶层被摘除分别显示提示文案。

### 2.4 测试

- `tests/test_law_watch.py` 新增 3 用例：
  - 无换行整段文本按项标记断行对齐：摘要 `updated=1`、变化为 `（一）` 项修订、两侧文本不含相邻项；新增/删除条号不附结构化；
  - 单条号 30 处款级变化：摘要按全量计 30，明细截断到 `SOURCE_STRUCTURED_MAX_CHANGES`（20）并置 `truncated`；
  - 10 个修订条号的大载荷：顶层 `structured_truncated=true`，逐字差异条号全保留，结构化只保留前面若干个；
- `tests/test_law_source_changes.py` 新增 1 个接口用例：两次抓取后 `GET /law/sources/{id}/changes` 的响应中 `diff.sections[0].structured` 带出 `summary.updated=1` 与 `（一）` 新旧文本。

### 2.5 顺带修复：投递重试用例的时间炸弹与顺序假设（`tests/test_alert_deliveries.py`）

全量回归时暴露 `test_retry_due_resends_and_stops` 偶发失败，根因是跨用例的时间依赖，与本 CR 功能无关，一并修复：

- `test_record_delivery_success_and_failure` 用硬编码日期 `2026-12-04 12:00 UTC` 创建失败记录（`next_attempt_at = now + 300s`）。在该时刻过后，这条行在进程内共享的测试库中变成「到期」行，被后续 `list_due` / `retry_due` 用例捡起；改为远期固定时间（`2099-12-04 12:00 UTC`），断言不变、行永不因真实时间流逝到期；
- `test_retry_due_resends_and_stops` 断言 `calls[0]` 是自己的目标地址，隐含「测试库中只有自己的行到期」的假设；改为按目标地址在全部调用中查找并断言载荷，不再依赖行间排序与执行顺序。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 无新端点、无字段破坏；`GET /law/sources/{id}/changes` 的 `diff` 中修订条号新增可选 `structured`，顶层新增可选 `structured_truncated` |
| 数据 | **无迁移**：结构化差异写入既有 `law_source_changes.diff` JSON 列；历史记录不受影响 |
| 配置 | 无新增环境变量 |
| 前端 | `/law` 来源变化历史：逐字差异下新增款/项对齐区块；历史记录与无快照记录保持原展示 |
| 权限 | 沿用 `law:read` / `law:write` |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- 无迁移；`diff` 是 JSON 列，新增键对旧读取方透明——旧前端不解 `structured` 时按原逐字差异展示；
- 历史变化记录没有 `structured` 键，新前端按 `section.structured` 可选处理，回落原视图；
- `structured_content_diff` 的 `inline_items` 默认 False，更新单侧输出逐字节不变（CR-175 的 `tests/test_law_structured_diff.py` 原样通过）；
- 快照（`section_texts`）、逐段指纹与整页指纹的计算口径**未改动**——升级后既有来源不会因本 CR 误报变化；
- 结构化为纯附加数据：读写两侧对总量上限按「从后往前摘除」处理，行为可预期，且失败（超限）时只是少展示结构化，原逐字差异仍在。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_law_watch.py tests/test_law_source_changes.py tests/test_law_structured_diff.py`：36 passed（含本 CR 新增 4 用例与 CR-175 的结构化回归）。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

无新迁移；`alembic upgrade head`（0001–0057）与 `alembic check`：无漂移。

### 5.4 全量回归

全量 `pytest -q`：610 passed + 6 skipped（本 CR 新增 4 用例，较上一基线 606 + 6 正好增加 4；含 §2.5 顺带修复后的复跑），无失败。

## 6. 回滚方案

- 代码回滚：还原 `domains/law/watch.py`、`domains/law/updates.py` 与前端两处文件即可；`structured_content_diff` 的 `inline_items` 参数有默认值，旧调用方不受影响；
- 数据回滚：无迁移；已写入的 `diff.structured` 只是 JSON 里多出的键，旧代码读取时忽略，无需清理；
- 前端回滚后新记录的多余键不渲染，无副作用。

## 7. 遗留与下一步

- 款边界不可恢复：来源快照折叠空白后没有换行，只有「（一）」项标记能可靠断行；一篇条文除项前导外整体算作第 1 款，跨款（无项标记的段落）变化只能体现在单款整体修订上；
- 项标记按正则启发式识别（任意位置的中文数字括号），正文中作为引用出现的「（一）」会被误断行——与 CR-175 的行首启发式同级别，属于可接受的近似；
- 结构化只覆盖修订条号；新增 / 删除条号仍只有逐字差异；
- 变化历史面板不提供并排款/项视图（更新单侧有），只列变化配对；历史记录不回溯补结构化数据；
- 单条号 20 条、全局 8 000 字符两个上限不可按租户配置。

## 8. 决策记录

1. **复用 `diff` JSON 列、不加迁移**：JSON 列天然可扩展，读写两侧对缺失键都容错；为一个纯展示性质的附加数据加列/迁移不划算。
2. **`inline_items` 选项而非修改 `split_articles` / 快照格式**：快照文本同时是逐段指纹的输入，改格式会让所有既有来源在升级后被判成变化一次；只在结构化拆分入口断行，指纹与快照口径零改动，默认 False 又保住更新单侧行为。
3. **结构化预算独立于逐字差异**：先在 12 000 字符口径内裁逐字差异，再附结构化并用自身 8 000 字符预算从后往前摘；若共用一份预算，结构化数据会反向挤掉逐字差异，属于对既有行为的回归。
4. **紧凑形态（不带 `old_units` / `new_units`）**：历史面板逐条展开，空间小；变化列表每条自带新旧文本，并排单元的索引指向与高亮价值有限，却会把载荷放大一个量级。
5. **新增/删除条号不附结构化**：整条出现或消失时不存在「对齐」，逐字差异的整段插入/删除已经是最准确的表达。
6. **摘要按全量计数、明细截断**：与 CR-175 的截断口径一致——用户先知道变化规模，再看明细；`truncated` 只表示明细不全。
7. **无换行文本只按项标记断行**：中文法规的款通常以换行分段，来源页快照丢失换行后无法区分「款」边界；按项标记断行能恢复项级对齐，款级退化为整段，已是该数据条件下可获得的最细粒度。
8. **投递重试用例顺带修复按「不依赖共享库状态」处理**：共享测试库在进程内跨用例累积，断言 `calls[0]` 与硬编码过去日期都会随执行顺序或真实日期翻转；改为远期固定时间 + 按目标地址断言，测试语义不降（仍验证重投成功与载荷），只是不再假设库里只有自己的行。