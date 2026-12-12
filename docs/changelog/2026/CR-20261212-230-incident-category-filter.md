# CR-20261212-230 · 事件列表按类别筛选（看板下钻）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261212-230 |
| 项目版本 | v0.189.0 → v0.190.0 |
| 变更类型 | feat（事件响应：类别分布可下钻） |
| 日期 | 2026-12-12 |
| 责任人 | A（事件看板） |
| 关联里程碑 | M1 内测 · 安全事件运维 |
| 关联 CR | CR-225（看板类别分布）；CR-220（事件列表与状态筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-225 让看板显示类别分布，但数字不可点：看到「医疗健康 3」后想知道是哪 3 起，只能回列表逐条翻。本条把类别分布变成下钻入口，并给列表补上 `category` 筛选参数。

## 2. 变更内容

- `domains/compliance/incidents.py`：`list_incidents` 新增 `category`。
  - 无类别时沿用原 SQL 分页与 COUNT；
  - 有类别时按租户 + 状态取出后读时过滤（`category in item.categories`），再切片分页，总数取过滤后的长度。
- `api/routers/incidents.py`：`GET /incidents` 新增可选 `category`。
- `apps/web/src/lib/api.ts`：`listIncidents` 支持 `category` 查询参数。
- `apps/web/src/app/incidents/page.tsx`：
  - 看板的类别分布改为可点按钮：点击筛选列表并回第 1 页，再次点击同一类别或点「类别：X ×」清除；
  - 列表标题栏显示当前类别筛选与清除按钮；空结果文案补「类别」。
- `tests/test_incidents.py`：新增 `test_list_filters_by_category`（命中/未命中、与状态组合、空参数不过滤）。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 后端接口 | `GET /incidents` 新增可选 `category`，响应结构不变 |
| 前端 | 事件页类别分布可点击下钻，列表显示当前类别 |
| 数据库 | 无迁移（读时过滤 JSON 列） |
| 配置与运维 | 无新增 |
| 权限/安全 | 仍为 `workflow:read`；类别为登记时的用户输入 |

## 4. 兼容性与迁移

- `category` 可选，缺省与旧版一致；空串按不过滤处理；
- 类别筛选路径为读时过滤：先取该租户（可按状态收窄）的全部事件再分页，事件量级为单租户数百条时可接受；后续量级上升应改为规范化关联表；
- 无数据库变更，`alembic check` 无漂移；
- 回滚：revert 提交并重新构建前端，接口忽略 `category`。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `tests/test_incidents.py`：**15 passed**（新增 1 条）；
- 全量 `uv run pytest -q`：**771 passed + 6 skipped**；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `npm run build`：通过，`/incidents` 5.93 kB / First Load 117 kB，17 个路由静态生成正常；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_list_filters_by_category` | 含「账号信息」的事件命中、只含「金融账户」的不命中；与 `status=reported` 组合仍命中、`status=closed` 不命中；`category=` 空参数不过滤 |
| `test_stats_by_category_counts_multi_category`（回归） | 类别计数口径不变 |

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新构建前端镜像；
2. 接口忽略 `category`，看板类别恢复为纯文本；
3. 无数据变更，无需回滚数据库。

## 7. 遗留与下一步

- 读时过滤会先加载该租户全部事件，事件量很大时需要迁移为「事件-类别」关联表并在 SQL 层过滤；
- 类别是登记时的自由多选，拼写差异会分成多个筛选值；
- 只支持单选类别，无「多类别同时命中/任一命中」组合；
- 类别筛选不写入 URL（事件页现有的状态筛选也未入 URL）。

## 8. 决策记录

1. **读时过滤而非 JSON 包含查询**：SQLite 与 PostgreSQL 的 JSON 包含语法不同，项目同时支持两者；单租户事件量小，优先保证一致行为。
2. **再次点击同一类别即清除**：下钻入口只有一个维度，提供显式取消比要求用户去找清除按钮更直接；标题栏仍保留「×」入口。
3. **空串视为不过滤**：与 `status=` 的既有处理一致，避免 URL 或脚本传空值时返回空列表。
