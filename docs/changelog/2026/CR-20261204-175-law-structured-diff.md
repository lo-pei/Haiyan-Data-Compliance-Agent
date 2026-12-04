# CR-20261204-175 · 结构化款/项 diff 与并排视图

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-175 |
| 项目版本 | v0.134.0 → v0.135.0 |
| 变更类型 | feat（法规更新单正文差异按款/项结构化对齐，页面提供变化列表与并排视图；无迁移） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 法规更新与整改流水线 |
| 关联 CR | CR-20261204-150（删除条文引用检查）、CR-20261204-174（审批组成员管理，本条为 STATE §8 第 5 条最后剩余项） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规更新单的正文差异此前只有两种形态：

- 字段级新旧值（`changes.content.old/new`，各截断到 2000 字符）；
- 统一行级 diff（`content_diff`，`difflib.unified_diff` 输出，最多 120 行）。

这两者在「条文正文按款、项书写」的中文法规上可读性差：

- 统一 diff 按行比较，款/项没有编号语义，读者要自己数行才能对上「哪一款被改、哪一项被删」；
- 一项变化会在 diff 里表现为若干 `+/-` 行，人工审阅时容易漏看，也无法直接做「旧版第 N 款 vs 新版第 N 款」的并排对照；
- STATE §8 第 5 条「结构化款/项 diff 与并排视图」是法规更新流水线最后一项剩余诉求。

本 CR 在更新单生成差异时，把条文正文按行拆成**款/项单元**（以 `（一）（二）…` 开头的行为项，其余非空行为款），按单元文本对齐，输出结构化变化列表与两侧单元列表，页面据此渲染「款/项变化 + 并排视图」。统一 diff 保留，作为无结构化数据时的回落。

## 2. 变更内容

### 2.1 服务层（`domains/law/updates.py`）

- 新增常量：`STRUCTURED_DIFF_UNITS = 60`（每侧单元数上限）、`STRUCTURED_DIFF_CHANGES = 60`（变化条数上限）、`STRUCTURED_UNIT_CHARS = 500`（单条文本上限）、`_ITEM_MARKER = re.compile(r"^（[零〇一二两三四五六七八九十百千]+）")`；
- 新增 `_content_units(text)`：逐行 `strip`、跳过空行；行首命中项标记（`（一）（二）…`）记为 `kind=item`、`label=标记`；其余行按出现顺序编号 `label=第N款`、`kind=paragraph`；
- 新增 `_clip_unit(text)`：超过 500 字符截断并追加 `…（已截断）`；
- 新增 `structured_content_diff(old, new)`：
  - 先按全文统计两侧款数/项数（`summary.paragraphs_old/new`、`items_old/new`），单元截到每侧 60 条；
  - `difflib.SequenceMatcher(autojunk=False)` 按单元文本对齐；`delete` / `insert` 逐条记 `removed` / `added`；`replace` 片段只把**同类型**（款↔款、项↔项）按下标一一配对记 `updated`，类型不同或多余一侧记 `removed` / `added`，避免「段落→项」被误标为修订；
  - 每条变化返回 `{kind, type, old_index, new_index, old_label, new_label, old, new}`，下标指回两侧单元列表供页面高亮；
  - 单元数、变化条数、单条字数任一超限即置 `truncated=true`（变化列表截到前 60 条，单元文本截断标记见上）；
  - 返回 `{summary, old_units, new_units, changes, truncated}`；
- `diff_corpus` 的 content 变化分支在 `content_diff` 之外附加 `item["structured_diff"] = structured_content_diff(...)`；`preview_update` / `create_update` / 来源监听自动草稿 / `apply_update` 重算差异均复用 `diff_corpus`，自动获得该字段。

### 2.2 接口（`api/schemas.py`）

- `LawCorpusDiffItem` 新增 `structured_diff: dict = Field(default_factory=dict)`；历史更新单（库中 `diff` 无该键）读取时返回空对象 `{}`，不报错。

### 2.3 前端（`apps/web`）

- `lib/types.ts`：新增 `LawCorpusDiffUnit`、`LawCorpusDiffChange`、`LawCorpusStructuredDiff`，`LawCorpusDiffItem` 增加可选 `structured_diff?: Partial<LawCorpusStructuredDiff>`；
- `app/law/page.tsx`：新增 `LawStructuredDiffView` 组件并在「正文差异预览」中优先渲染：
  - 摘要行：`款/项变化：修订 X · 删除 Y · 新增 Z（款 A→B，项 C→D）`，`truncated` 时追加「超出上限已截断」；
  - 变化列表：逐条标「【新增/删除/修订】项|款 标签」，修订给 `-旧 +新` 两行、删除/新增给单行，按类型着色（绿/红/黄）；
  - 并排视图（折叠）：两列「旧版正文 / 新版正文」，逐单元列出标签与文本，按变化下标高亮（修订两侧黄、删除旧侧红、新增新侧绿、未变化灰）；
  - `structured_diff.changes` 为空（历史单据或超出上限无变化）时回落原有统一 diff 渲染。

### 2.4 顺带修复（回滚会签行排序）

- 全量回归暴露 `tests/test_law_rollback_approval.py` 偶发失败：`request_rollback` 同批创建的多条回滚会签行依赖 `created_at` 的 SQLite 秒级 `server_default`，同一秒内并列后按随机 UUID 兜底排序，会签人展示顺序不稳定（测试约 50% 概率断言失败）；
- 修复：创建时显式写入带微秒的 `created_at`（`base + timedelta(microseconds=index)`），同一批会签行严格按名单顺序排序；与审计同秒排序修复（显式微秒时间戳）同一做法；
- 法规更新会签行（`law_corpus_update_approvals`）与整改会签行（`remediation_approvals`）存在同类同秒并列的潜在排序问题，本 CR 未改动（见 §7）。

### 2.5 测试

- 新增 `tests/test_law_structured_diff.py` 6 用例：
  - 款/项拆分规则（项标记识别、款按序编号、空行跳过）；
  - 同类配对与类型切换（更新单测：修订记 updated、款/项类型不同记 removed/added、summary 计数、下标指回单元）；
  - 三重上限（单元数截到每侧 60、单条文本截断标记、变化数截到 60 条）；
  - 相同正文无变化；
  - 接口全链路（导入语料 → 创建更新单 → 响应与详情均含 `structured_diff`，新增项被识别为 `added`）；
  - 历史更新单读空对象回落。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | `GET /law/updates`、`GET /law/updates/{id}` 等的 `diff.updated[]` 新增 `structured_diff` 字段；其余接口不变 |
| 数据 | 无迁移；新更新单的 `law_corpus_updates.diff` JSON 内新增 `structured_diff` 键，历史记录不变 |
| 配置 | 无新增环境变量 |
| 前端 | `/law` 更新单「正文差异预览」增加结构化变化列表与并排视图 |
| 权限 | 无变化（沿用更新单读取权限） |
| 依赖 | 无新增第三方依赖（`difflib` 为标准库） |

## 4. 兼容性与迁移

- 纯增量字段：`structured_diff` 仅在 content 变化的更新项上出现，其它差异项与历史更新单读取时为空对象；既有客户端忽略该字段即可，无需迁移；
- 统一 diff（`content_diff`）与字段级 `changes` 保持原样，页面在无结构化变化时仍回落原渲染；
- `apply_update` 应用时重算 `diff_corpus` 并覆盖 `diff`，因此应用后的更新单详情同样带结构化 diff；
- 款/项拆分是按行的启发式（见 §7），不改变任何写库内容，只影响差异展示。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_law_structured_diff.py`：6 passed；`pytest tests/test_law_rollback_approval.py`：9 passed（顺带修复排序后稳定通过）。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

无迁移；`alembic check`：无漂移（No new upgrade operations detected）。

### 5.4 全量回归

全量 `pytest -q`：596 passed + 6 skipped（含本 CR 新增 6 用例；RLS/PG/MySQL 用例按环境跳过），无失败。

## 6. 回滚方案

- 代码回滚：还原 `domains/law/updates.py`、`api/schemas.py`、`apps/web` 两处前端文件即可；`structured_diff` 为附加字段，删除不影响其它接口；
- 数据回滚：无需处理——历史与新更新单的 `diff` JSON 中多出的 `structured_diff` 键在代码回滚后不再被读取，也不影响 `apply_update` 与回滚逻辑；
- 审计不可删，本 CR 未新增审计事件。

## 7. 遗留与下一步

- 款/项拆分是行级启发式：项只认行首中文数字标记 `（一）…`，阿拉伯数字项号（`(1)`、`1.`）、目（`1.` 下的细分）与表格不识别；款按非空行顺序编号，一段多句但未换行时视为一款；
- 对齐按单元文本做 `SequenceMatcher`，项的编号在款间可能重复，不按编号硬匹配；大幅改写时配对结果以文本相似度为准，可能出现「语义上同一款被判 removed+added」；
- 单侧 60 单元、60 条变化、单条 500 字符的上限为固定常量，不按租户配置；超限只截断并置 `truncated`，无分页；
- 并排视图为两列独立列表，不做行级对齐（修订两侧各自高亮），长文本超 500 字符在单元列表内已被截断；
- 来源变化历史（`law_source_changes`）的逐字 diff 仍无款/项结构化对齐（CR-144 的范围，本 CR 未改动）；
- 历史更新单不回填 `structured_diff`（读取为空对象回落统一 diff）；
- 法规更新会签行与整改会签行的同秒并列排序仍按随机 UUID 兜底（与本 CR 修复的回滚会签行同源），待后续统一处理。

## 8. 决策记录

1. **行级轻量解析而非语法解析器**：现有语料（内置三部法规 YAML 与人工上传）统一为「一行一款/一项」，项以 `（X）` 开头；按行拆分零依赖、对格式容忍度高，足以支撑展示。引入完整法条解析器（款项目三级、跨行项）成本远超当前收益。
2. **SequenceMatcher 对齐而非按编号匹配**：项编号在款之间会重复（每款下都可从「（一）」重新编号），按编号匹配会产生大量错配；按文本对齐能识别「同一项被修改」，编号只作为展示标签。
3. **replace 只做同类型配对**：款改写为项（或反之）在法规修订中意味着结构调整，记为「删除 + 新增」比记为「修订」更符合审阅心智；同类型按下标一一配对，避免一次替换把后续无关单元连带错配。
4. **三重上限（单元/变化/单条字数）**：结构化数据随 `diff` JSON 存库并随列表接口返回，必须限体积；60/60/500 与既有 `TEXT_DIFF_LINES=120` 同一量级，覆盖单条法规的常规修订，超出时页面明确提示截断。
5. **无迁移、复用既有 JSON 列**：`structured_diff` 是 `diff` 快照的派生数据，与 `content_diff` 同层；为它建表或加列没有查询需求，反而增加迁移与回填负担。
6. **页面回落策略**：结构化变化为空（历史单据、或变化全在 60 条截断之外）时保留统一 diff，保证任何更新单都有可读的差异展示，不因新特性缺失而出现空白。
7. **顺带修复的取舍**：回滚会签行排序是本 CR 全量回归撞见的历史缺陷，修复只有一处、三行代码，且不改表结构与接口，故并入本 CR 而不另起单据；同类问题在另外两张会签表尚未暴露，记录在 §7 统一处理，避免在此扩大改动面。