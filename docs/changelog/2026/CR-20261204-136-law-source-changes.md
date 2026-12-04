# CR-20261204-136 · 法规来源变化历史

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-136 |
| 项目版本 | v0.98.0 → v0.99.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源闭环） |
| 关联里程碑 | M2 试点准备（法规变更可追溯） |
| 关联 CR | CR-20261204-97（段落级指纹）；CR-20261204-115（受影响条号展示）；CR-20261204-134（来源变化自动建单） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

来源监听只在 `law_source_watches.changed_sections` 里保留「最近一次」变化的条号，人工确认后立刻清空：
一周内同一官方页面变了两次、或巡检发现变化后又被下一次抓取覆盖，前一次变化就再无痕迹。
法规变更追溯是合规审计的常见问询，需要「什么时候、哪几条变过、谁确认的」可查。本条把每次指纹变化
落一条历史记录，确认只置确认时间不删记录。

## 2. 变更内容

- 迁移 `0042_law_source_changes`：新建 `law_source_changes`（来源 ID、法规代号、受影响条号 JSON、
  内容指纹、触发方式 `manual|auto`、发现时间、确认时间与确认人），索引
  `(source_id, detected_at)` 与 `source_id`；模型 `LawSourceChange` 同步。
- `domains/law/watch.py`：
  - `check_source` 新增 `trigger` 参数（默认 `auto`），判定变化时与来源状态同事务追加一条历史；
    首次建基线与「内容未变」不写历史；
  - `change_read` 输出条号与时间（不回传正文与整页指纹）；`list_changes` 按发现时间倒序分页；
  - `acknowledge_source` 新增 `actor_email`，确认时把该来源所有未确认历史逐条置
    `acknowledged_at` / `acknowledged_by`，记录保留。
- `api/routers/law.py`：新增 `GET /law/sources/{source_id}/changes`（`law:read`，`limit` / `offset`）；
  `POST /sources/{id}/check` 改为 `trigger="manual"`；`POST /sources/{id}/ack` 带上操作者邮箱。
- `api/schemas.py`：新增 `LawSourceChangeRead` / `LawSourceChangePage`。
- 前端：`lib/types.ts` 与 `lib/api.ts` 补类型与 `listLawSourceChanges`；`/law` 来源条新增「变化历史」，
  展开后列出最近 5 条（时间、待确认/已确认、受影响条号、触发方式、确认人），确认已阅后自动收起。
- `tests/test_law_source_changes.py`：新增 2 条用例；
- `tests/test_law_watch_segments.py`：`test_api_exposes_changed_sections` 改为按法规代号过滤来源列表，
  避免共享测试库累积的其它来源把目标记录挤出首页（本条新增用例拉长来源清单后暴露的用例脆弱点）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/watch.py`、`platform/models.py`、`api/routers/law.py`、`api/schemas.py` |
| 前端页面 | 是 | `/law` 来源监听区块的变化历史展开，`lib/types.ts`、`lib/api.ts` |
| 数据模型/迁移 | 是 | 迁移 0042 新建 `law_source_changes`；`law_source_watches` 结构不变 |
| 配置/环境变量 | 否 | 无新增配置 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 是 | 需执行 `alembic upgrade head` |
| 权限/安全 | 是 | 历史查询沿用 `law:read`，只含条号与时间，不存来源正文；无跨租户隔离（与来源监听一致，全租户共享） |

## 4. 兼容性与迁移

- 新表独立，旧数据无需回填；历史只从升级后第一次变化开始累积；
- `GET /law/sources` 响应结构不变（历史走独立接口），旧前端不受影响；
- `check_source` 新增的 `trigger` 为关键字参数且有默认值，既有调用方兼容；
- 回滚：revert 提交后执行 `alembic downgrade 0041_law_watch_drafts`（或保留空表，旧代码不读取）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**428 passed + 6 skipped**；
- `tests/test_law_source_changes.py`：**2 passed**；
- `tests/test_law_watch_segments.py`：**6 passed**（修掉按首页查找来源的用例脆弱点后回归）；
- `tests/test_law_watch.py` + `tests/test_law_watch_alerts.py`：**23 passed**（改动回归）；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic upgrade head` + `alembic check`：迁移头 `0042_law_source_changes`，无漂移。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_check_source_records_history_and_ack_marks` | 首次建基线与重复抓取不写历史；变化写一条含受影响条号与 `trigger`；确认置时间与确认人；再变化追加新记录且旧记录保持已确认 |
| `test_source_changes_api_lists_and_acknowledges` | 接口返回变化历史与 `trigger=manual`；确认后回显确认时间与确认人邮箱；未知来源 404 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API；来源检查不再写历史，页面仍可读旧接口返回的空列表；
2. 可选执行 `alembic downgrade 0041_law_watch_drafts` 删除历史表；保留亦不影响旧代码；
3. 已累积的历史可整体保留，不参与任何业务判断，删除不影响来源状态与语料。

## 7. 遗留与下一步

- 历史只存条号与指纹，不存段落正文，无法在页面做逐字 diff；
- 无「按时间范围/仅未确认」筛选，历史超过 5 条需翻页接口（页面暂只展示最近 5 条）；
- 历史无留存清理策略，长期运行会持续增长；
- 同一来源地址被 `PATCH` 改掉后旧历史仍挂在原来源记录上（来源记录本身不删除，语义可接受）。

## 8. 决策记录

- **独立表而非 JSON 列**：变化次数不可预估，JSON 列会无限膨胀且无法分页；
- **确认只置时间不删记录**：审计追溯需要「曾经变过」，删除会让历史断档；
- **不存正文**：法规正文可能较长，且来源页可能混入导航噪音，留条号与指纹足以定位，正文仍以官方文本为准；
- **每次变化各一条**：同一页面反复变化（如运维发布）也应逐次留痕，去重交给调用方按时间判断；
- **接口独立而非塞进来源响应**：列表页 20 条来源若各带历史会放大响应体，懒加载更稳。
