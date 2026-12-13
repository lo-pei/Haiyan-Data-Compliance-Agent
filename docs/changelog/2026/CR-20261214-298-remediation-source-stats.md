# CR-20261214-298 · 整改统计新增按来源计数

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261214-298 |
| 项目版本 | v0.257.0 → v0.258.0 |
| 变更类型 | feat（整改工作台：来源观测） |
| 日期 | 2026-12-14 |
| 责任人 | A（整改工作台） |
| 关联里程碑 | M1 内测 · C4 事件响应 |
| 关联 CR | CR-20261203-105（整改闭环）；CR-20261213-295（来源筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-293 / CR-295 让事件可以一键转整改任务，并支持按来源筛选列表与导出，但顶部指标只有状态与逾期计数，看不到「有多少任务来自安全事件」。本条在 `stats` 增加按来源计数，并在整改工作台指标条展示事件来源数量，便于核对事件整改覆盖率。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/compliance/remediation.py`：
  - 新增模块常量 `SOURCES = ("manual", "review", "dpia", "incident")`；
  - `stats` 增加按 `source` 分组的计数，返回 `by_source`（固定四键、缺省 0，历史空来源归入 `manual`）。
- `src/idca/api/schemas.py`：`RemediationStatsRead` 增加 `by_source: dict[str, int]`（默认空字典，向后兼容）。
- `src/idca/api/routers/remediation.py`：来源筛选校验改用 `service.SOURCES`，避免与领域层常量漂移。
- `tests/test_remediation.py`：`test_list_filters_and_permissions` 断言 `by_source.incident >= 1`。

**2.2 前端**

- `apps/web/src/lib/types.ts`：`RemediationStats` 增加 `by_source`。
- `apps/web/src/app/remediation/page.tsx`：指标条新增「事件来源 N」。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 整改领域统计、schema、整改工作台指标条 |
| 接口 API | 是 | `GET /remediation/tasks/stats` 响应增加 `by_source`（只增） |
| 数据模型/迁移 | 否 | 读时聚合，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本部署 |
| 权限/安全 | 否 | 仍为 `workflow:read`、租户内聚合 |
| 审计 | 否 | 只读统计 |

## 4. 兼容性与迁移

- 旧客户端忽略 `by_source` 即可，不影响既有字段；
- 统计口径为全量任务（不按列表筛选变化），历史空来源归入 `manual`；
- 回滚：revert 本 CR 提交并重新部署，无数据影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_remediation.py -q`：13 passed（27.82s）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：786 passed, 6 skipped（565.75s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/remediation` 9.11 kB / First Load 121 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 创建一条 `source=incident` 任务 | `stats.by_source.incident >= 1` |
| 其他来源 | 四键齐全，缺省为 0 |
| 页面指标条 | 显示「事件来源 N」 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；
- 统计不区分任务状态，也不按来源展示逾期/完成率；
- 未知历史来源值会作为额外键出现在 `by_source`（页面只读取 `incident`）。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更。

## 7. 遗留与下一步

- 事件与整改的联动仍为单向：整改完成不回写事件状态；
- 无事件整改覆盖率报表；
- 下一步可做整改完成回写事件状态、事件通知模板配置等。

## 8. 决策记录

1. **读时聚合而非新增统计表**：任务量级与既有 stats 一致，避免额外写入；
2. **固定四键 + 未知来源保留**：页面可稳定读取，历史脏数据仍可观测；
3. **指标条只展示事件来源**：当前联动的唯一来源是事件，其余来源保持列表筛选即可。
