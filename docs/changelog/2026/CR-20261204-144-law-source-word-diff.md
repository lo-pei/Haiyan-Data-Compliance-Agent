# CR-20261204-144 · 法规来源逐字差异与存储口径

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-144 |
| 项目版本 | v0.106.0 → v0.107.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源监听） |
| 关联里程碑 | M2 试点准备（法规来源监听可持续运营） |
| 关联 CR | CR-20261204-097（段落级指纹）、CR-20261204-118（变化历史）、CR-20261204-143（自动建单合并） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

变化历史（CR-118）只记录「哪些条号变了」和内容指纹，不存正文。审核人看到
「受影响 第一条」仍要逐字对照新旧页面才能判断改动性质；而自动建单跨来源合并
（CR-143）也受同一限制——只能按条号先到先得，无法说明差异。

直接存旧新全文的做法会让 `law_source_watches` 与 `law_source_changes` 随来源页
大小、变化次数无界增长。因此本 CR 先定**存储口径**再做展示：

- 来源表存一份**上一次成功抓取的逐条正文快照**（整页超 200KB 时不存，退回无差异）；
- 每张变化记录只存**受影响条号的字符级差异**（条数、片段数、片段长度、总大小四重
  上限，超限截断）；
- 两者都有上限且只在内容变化时更新，存储量由「来源数 × 一页正文」与「变化次数 ×
  12KB」封顶。

## 2. 变更内容

- 数据模型（`platform/models.py`）：
  - `law_source_watches` 新增 `section_texts`（JSON，默认 `{}`）：上次成功抓取的
    逐条正文快照；整页正文合计超过 `SECTION_SNAPSHOT_MAX_CHARS`（200,000）时存
    空字典，该来源的逐字差异一并退回不可用；
  - `law_source_changes` 新增 `diff`（JSON，默认 `{}`）：受影响条号的逐字差异，
    结构为 `{sections: [{article_no, status, segments}], truncated}`，`status` 取
    `added` / `removed` / `updated`，`segments` 为
    `{op: equal|delete|insert, text}` 序列。
- 迁移 `alembic/versions/0043_law_source_diff.py`：两列均为 `sa.JSON`、
  `nullable=False`、`server_default="{}"`，存量行自动取默认值。
- `domains/law/watch.py`：
  - 新增 `_DIFF_TOKEN` 分词：`[A-Za-z0-9]+|\s+|.`——中文按字、西文按词，标点逐个，
    保证 CJK 文本的差异足够细又不至于把英文单词切碎；
  - 新增 `build_section_diff(previous, current, changed_sections)`：用
    `difflib.SequenceMatcher(autojunk=False)` 对每条受影响条号求字符级片段，
    `equal` 片段过长时折叠为「前 60 字…后 60 字」，`delete`/`insert` 片段截断到
    300 字；上限 `DIFF_MAX_SECTIONS=10` 条、`DIFF_MAX_SEGMENTS=60` 段，序列化后
    超过 `DIFF_MAX_CHARS=12,000` 时从尾部丢条并置 `truncated: true`；没有上一次
    快照（升级后首次变化）时返回 `{}`；
  - `check_source`：变化分支里先按当前抓取更新 `section_texts`（超限存 `{}`），
    再以旧快照为基准构建 `diff` 写入变化记录；`update_source` 改 URL 时清空快照，
    避免拿旧站点的正文做差异；
  - `change_read` 回传 `diff`（原始 JSON，前端自解释）。
- 接口：`GET /law/sources/{id}/changes` 的列表项新增 `diff` 字段
  （`LawSourceChangeRead.diff: dict`，默认空对象）；无新端点、无权限变化。
- 前端（`apps/web/src/app/law/page.tsx`）：
  - 变化历史每条记录加「查看差异 / 收起差异」开关（按记录 ID 记忆展开状态）；
  - `LawSourceDiffView` 组件：按条号 + 状态（新增条 / 删除条 / 修订）分组，
    `delete` 红色删除线、`insert` 绿色下划线、`equal` 原样；`truncated` 时提示
    「差异较长，已截断显示」；`sections` 为空时提示「无逐字差异（缺少上一次正文
    快照或超出存储上限）」。
- `apps/web/src/lib/types.ts`：新增 `LawSourceDiffSegment` /
  `LawSourceDiffSection` / `LawSourceChangeDiff`，`LawSourceChange` 增加 `diff`。
- 测试（`tests/test_law_watch.py`）新增 4 项，既有接口流用例补 diff 断言。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/watch.py`、`platform/models.py`、`api/schemas.py`、`api/routers/law.py` |
| 前端页面 | 是 | `/law` 变化历史新增差异查看 |
| 接口 API | 是 | 变化历史列表项新增 `diff`（纯增量字段） |
| 数据模型/迁移 | 是 | 迁移 0043：两列 JSON，默认 `{}` |
| 配置/环境变量 | 否 | 上限为模块常量，不需配置 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 是 | 升级需执行 `alembic upgrade head` |
| 权限/安全 | 否 | `diff` 只含受影响条文摘录，不含整页正文；读取权限沿用复核者 |

## 4. 兼容性与迁移

- 升级后存量来源 `section_texts` 为空：第一次再变化时**该次**没有 diff（变化记录
  照常产生，`diff` 为 `{}`），之后的变化起逐字差异可用；
- 接口 `diff` 为纯增量字段，旧客户端忽略即可；前端对空 diff 有明确提示，不报错；
- 整页正文超过 200KB 的来源一律不存快照（防无界增长优先于差异可用性），页面显示
  「无逐字差异」；`SECTION_SNAPSHOT_MAX_CHARS` 可在代码中按需调整；
- 回滚：`alembic downgrade` 会删除两列，回滚后数据不可恢复（如需保留先导出
  `law_source_changes.diff`）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**455 passed + 6 skipped**（新增 4 条）；
- `tests/test_law_watch.py tests/test_law_source_changes.py`：**25 passed**；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（升级 0043 后执行）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_build_section_diff_produces_inline_segments` | 修订条同时有 delete/insert 片段，按 op 还原新旧正文与原文一致；新增/删除条状态正确；无旧快照返回 `{}` |
| `test_check_source_stores_snapshot_and_section_diff` | 变化后来源快照含两条正文；变化记录 diff 为 `updated`，片段可还原出新条文全文 |
| `test_change_diff_empty_without_previous_snapshot` | 清空快照后再变化：`diff == {}` 但 `changed_sections` 照常记录 |
| `test_section_snapshot_respects_size_limit` | 快照超上限（monkeypatch 为 5 字符）时快照与 diff 同时为空 |
| 接口流（既有用例补充） | `GET .../changes` 返回的第一条变化 `diff.sections[0].article_no == "第一条"` |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API；
2. 如已执行迁移：`alembic downgrade 0042_law_source_changes` 前先备份
   `law_source_changes.diff` 与 `law_source_watches.section_texts`（如需留档）；
3. 前端回滚随代码一起生效，旧数据无兼容问题（两列为增量）。

## 7. 遗留与下一步

- 升级后首次变化无 diff（无旧快照）；整页超 200KB 的来源永远无 diff——如需覆盖，
  可改为「超限时只存受影响条号的旧正文」，但需评估存量大来源的实际比例；
- diff 不参与自动建单合并（CR-143 的冲突仍按条号先到先得）；
- 只对识别出条文标题的来源逐条比对；整页变化（未识别条号）不产生 diff，只记录为
  「整页变化」。

## 8. 决策记录

- **快照存在来源表而不是变化记录里**：每次变化复制一份全文会让存储量按变化次数
  线性增长；只保留最新一份（每条变化只引用当时的差异）即可满足审核需要；
- **字符级而非行级 diff**：条文常为单段连续文本，行级 diff 退化为「整段删除+整段
  插入」，看不出字词级改动；按 CJK 单字 + 西文按词分词后差异片段可读性最好；
- **四重上限 + 折叠而不是分页存全文**：差异是「够看」而不是「完整审计」，超限宁可
  截断并明示，也不引入分片表或对象存储；
- **超限静默退回 `{}`**：与「不存正文」的旧行为一致，前端提示原因，不阻断变化记录
  的产生与确认流；
- **改 URL 清空快照**：新旧站点正文没有可比性，强行 diff 只会产生整页差异噪音。