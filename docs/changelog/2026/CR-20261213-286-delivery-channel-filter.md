# CR-20261213-286 · 通知投递记录支持按通道筛选

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-286 |
| 项目版本 | v0.245.0 → v0.246.0 |
| 变更类型 | feat（通知投递：通道筛选） |
| 日期 | 2026-12-13 |
| 责任人 | A（通知运维） |
| 关联里程碑 | M1 内测 · 通知可观测性 |
| 关联 CR | CR-114 / CR-133 / CR-149（投递记录与重投）；CR-201 / CR-204 / CR-206（统计按通道分组） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

通知投递记录支持按状态、事件、失败原因与时间筛选，统计看板也能按通道分组，但列表本身无法只看 Webhook 或只看邮件；排查某一通道连续失败时只能逐页翻。本条补上通道筛选。

## 2. 变更内容

**2.1 后端**

- `src/idca/platform/alert_delivery.py`：`list_records` 新增 `channel` 参数，条件 `AlertDelivery.channel == channel`，与状态/事件/时间条件并列；失败原因分支同样叠加该条件。
- `src/idca/api/routers/alert_deliveries.py`：`GET /alert-deliveries` 新增 `channel` 查询参数（`pattern="^(webhook|email)$"`，非法值 422），透传给服务层。
- `tests/test_alert_deliveries_api.py`：`test_lists_and_filters` 增加邮件记录，校验 `channel=email` 只返回邮件记录、`channel=sms` 为 422。

**2.2 前端**

- `apps/web/src/lib/api.ts`：`listAlertDeliveries` 参数增加 `channel`。
- `apps/web/src/app/deliveries/page.tsx`：
  - 筛选条新增「通道」下拉（全部 / Webhook / 邮件），切换回第 1 页；
  - `channel` 加入地址栏状态：白名单 `webhook`/`email`、非法值回落「全部」、非默认才写、刷新与分享可还原；
  - 请求参数与 `refresh` 依赖同步，通道与状态/事件/原因/日期/页码可组合。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/alert_delivery.py`、投递路由、`/deliveries` 页面 |
| 接口 API | 是 | `GET /alert-deliveries` 增加可选 `channel` |
| 数据模型/迁移 | 否 | 复用既有 `channel` 列，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本部署 |
| 权限/安全 | 否 | 仍为 `workflow:read`，租户内过滤 |
| 审计 | 否 | 查询本身不写审计，行为不变 |

## 4. 兼容性与迁移

- 不传 `channel` 时返回全部通道，与旧版一致；
- 非法值由查询参数校验直接 422，不进入服务层；
- 回滚：revert 本 CR 提交并重新部署，页面回到无通道筛选。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_alert_deliveries_api.py -q`：12 passed；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：783 passed, 6 skipped（595.14s）；
- `.venv\Scripts\python.exe -m ruff check`（改动文件）：All checks passed；
- `npm run typecheck`：通过；`npm run build`：通过（`/deliveries` 6.06 kB / First Load 118 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| `channel=email` + 指定事件 | 只返回该事件的邮件记录 |
| 不传 channel | 各通道记录都返回（既有行为） |
| `channel=sms` | 422 |
| 页面选择「邮件」后刷新 | 地址栏 `channel=email` 恢复筛选 |
| 选择通道后再筛状态/日期 | 条件叠加，分页回第 1 页 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；前端以类型检查与生产构建验证；
- 通道筛选不影响统计看板（统计仍按所选日期窗口展示全部通道）。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更需回滚；
3. 已写入地址栏的 `channel` 参数在旧版页面会被忽略。

## 7. 遗留与下一步

- 失败记录仍长期保留、重试无并发锁等既有问题不变；
- 通道筛选不联动统计看板，也未提供按通道批量重投；
- 下一步按 STATE §7 继续挑小步 CR（事件响应通知通道、法规问答会话多轮等）。

## 8. 决策记录

1. **复用 `channel` 列直接过滤**：无需读时归类，SQL 条件即可；
2. **非法值交给 FastAPI 白名单**：与状态、失败原因口径一致，页面也按同一白名单回落；
3. **通道纳入地址栏**：与既有筛选保持一致，便于分享失败排查视图。
