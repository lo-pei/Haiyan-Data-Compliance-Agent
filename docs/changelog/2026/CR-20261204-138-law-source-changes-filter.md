# CR-20261204-138 · 来源变化历史筛选与待确认计数

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-138 |
| 项目版本 | v0.100.0 → v0.101.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源闭环） |
| 关联里程碑 | M2 试点准备（监管变化待办可见） |
| 关联 CR | CR-20261204-136（来源变化历史）；CR-20261204-137（历史留存清理，只删已确认，依赖「待确认可查」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

变化历史接口只支持全量倒序分页，页面固定展示最近 5 条。实际使用有两个缺口：

1. 确认动作是「确认该来源全部未确认历史」，用户想先确认「还有哪些没看过」时，只能靠颜色逐条辨认；
2. 审计问「某次监管发布之后、这次修法之前变过什么」时，没有时间范围参数，只能翻页人工比对。

留存清理（CR-137）只删已确认记录，如果待确认历史不可筛选、不可计数，用户很难发现「清理不会动的那部分」有多少。
本条补上按确认状态与发现时间筛选，并在响应里带回待确认总数。

## 2. 变更内容

- `domains/law/watch.py`：
  - `list_changes` 新增 `acknowledged: bool | None`（`True` 已确认 / `False` 待确认 / `None` 不筛）与
    `since` / `until`（按 `detected_at` 闭区间），计数与查询同一组条件；
  - 新增 `pending_change_count(session, source_id)`：该来源未确认条数，供页面提示待办。
- `api/routers/law.py`：`GET /law/sources/{source_id}/changes` 新增查询参数
  `acknowledged`（布尔）、`since` / `until`（ISO 时间），响应 `pending_total` 恒为该来源待确认数，
  不随筛选变化。
- `api/schemas.py`：`LawSourceChangePage` 新增 `pending_total: int = 0`（向后兼容，旧调用方忽略即可）。
- 前端：`lib/types.ts`、`lib/api.ts` 补参数与字段；`/law` 变化历史面板新增「全部 / 待确认 / 已确认」
  三个筛选与「待确认 N 条」计数，筛选状态按来源分别记忆，切换即重新拉取。
- `tests/test_law_source_changes.py`：新增 2 条用例，并在既有接口用例补 `pending_total` 断言。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/watch.py`、`api/routers/law.py`、`api/schemas.py` |
| 前端页面 | 是 | `/law` 变化历史面板：筛选与待确认计数 |
| 接口 API | 是 | 变化历史接口新增可选参数与 `pending_total` 字段（向后兼容） |
| 数据模型/迁移 | 否 | 复用 `law_source_changes`，无新迁移 |
| 配置/环境变量 | 否 | 无新增配置 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 前后端一起发布即可 |
| 权限/安全 | 否 | 仍为 `law:read`；只返回条号、时间与确认人，不涉正文 |

## 4. 兼容性与迁移

- 新参数均可选，缺省行为与 v0.100.0 一致（全量、时间不限）；
- 响应新增 `pending_total`，旧前端忽略；`total` 语义未变（当前筛选下的总数）；
- 无数据库变更，`alembic check` 无漂移；
- 回滚：revert 提交并重新构建前端；已读旧响应格式的调用方不受影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**434 passed + 6 skipped**（新增 2 条）；
- `tests/test_law_source_changes.py`：**4 passed**；
- `tests/test_law_watch.py` + `tests/test_law_watch_alerts.py`：**23 passed**（回归）；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_list_changes_filters_by_acknowledged_and_window` | 待确认 / 已确认各返回 1 条且条号正确；`since` 起算只剩最新一条；`until` 早于最新一秒返回 0 |
| `test_source_changes_api_filters_and_pending_total` | `acknowledged=false` 只返回待确认且 `pending_total=1`；`acknowledged=true` 返回已确认、`pending_total` 仍为 1；`until=2000-01-01` 返回空列表但 `pending_total` 不变 |

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新构建前端镜像；
2. 接口回到只有 `limit` / `offset` 的形态，页面筛选按钮随之消失；
3. 无数据变更，无需回滚数据库；已写入的 `law_source_changes` 不受影响。

## 7. 遗留与下一步

- 页面一次只拉 5 条：筛选后仍可能截断，待确认超过 5 条时只能反复确认再看，后续需要「仅未确认」分页或「全部确认」入口；
- 时间筛选只到接口层，页面尚未提供日期选择器（审计场景目前用接口/脚本）；
- 未确认历史不可批量确认（确认是全来源级别的原子动作），无法按条勾选；
- `pending_total` 每次查询多一次 COUNT，来源数量大时可考虑并入来源列表响应。

## 8. 决策记录

- **确认状态用 `acknowledged: bool | None` 而非字符串枚举**：与数据库「有确认时间 / 无确认时间」一一对应，避免
  维护第三个状态值；三态筛选在前端就是三个按钮；
- **`pending_total` 与筛选解耦**：它是「待办量」而不是「当前页量」，若随筛选变化，切到「已确认」就会显示 0，
  反而看不出还有多少没处理；
- **时间参数放接口层暂不做页面日期选择器**：审计与追溯以脚本/开放接口调用为主，页面加日期控件会引入时区与
  校验细节，先用最小可用形态验证需求；
- **筛选在服务端做**：历史可能累积数百条，前端过滤只能覆盖已拉取页，不可靠。
