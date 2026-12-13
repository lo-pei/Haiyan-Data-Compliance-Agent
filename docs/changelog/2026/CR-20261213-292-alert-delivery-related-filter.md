# CR-20261213-292 · 通知记录按关联对象筛选并在事件详情展示

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-292 |
| 项目版本 | v0.251.0 → v0.252.0 |
| 变更类型 | feat（事件响应：通知记录闭环） |
| 日期 | 2026-12-13 |
| 责任人 | A（事件响应闭环） |
| 关联里程碑 | M1 内测 · C4 事件响应 |
| 关联 CR | CR-20261204-114（投递记录）；CR-20261204-120（投递控制台）；CR-20261213-286（通道筛选）；CR-20261213-289（事件通知） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-289 让事件可以一键发送 Webhook/邮件，但页面只显示当次请求的即时结果；事后想确认「这条事件到底通知过几次、是否成功」需要去 `/deliveries` 手动按事件名筛选，无法按事件 ID 定位。本条给投递记录增加 `related_id` 筛选，并在事件详情内展示该事件最近 5 条通知记录，形成发送 → 结果 → 历史的闭环。

## 2. 变更内容

**2.1 后端**

- `src/idca/platform/alert_delivery.py`：`list_records` 新增可选 `related_id`，按 `AlertDelivery.related_id` 精确过滤（与租户、状态、事件、原因、通道、时间条件并列）。
- `src/idca/api/routers/alert_deliveries.py`：`GET /alert-deliveries` 新增 `related_id`（≤64，空白视为不过滤）。
- `tests/test_alert_deliveries_api.py`：`test_lists_and_filters` 增加按事件 + 关联对象筛选的唯一命中，以及未知关联对象返回空列表与 `total=0` 的用例。

**2.2 前端**

- `apps/web/src/lib/api.ts`：`listAlertDeliveries` 参数新增 `related_id`。
- `apps/web/src/app/incidents/page.tsx`：
  - 选中事件时按 `event=incident_notification&related_id=<事件 ID>&limit=5` 读取最近通知记录，切换详情自动刷新；
  - 详情操作区新增「最近通知记录」：时间、通道（Webhook / 邮件）、状态（已送达 / 失败）与失败摘要；
  - 点击「发送通知」成功后立即刷新记录；
  - 读取失败或无权读取时静默回落为「尚未发送通知，或通知记录不可读」。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 投递记录查询、`/incidents` 页面 |
| 接口 API | 是 | `GET /alert-deliveries` 增可选 `related_id`（只增） |
| 数据模型/迁移 | 否 | 复用 `alert_deliveries.related_id`，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本部署 |
| 权限/安全 | 否 | 仍为 `workflow:read`；关联 ID 只在租户内过滤 |
| 审计 | 否 | 只读查询，不新增审计事件 |

## 4. 兼容性与迁移

- 新增查询参数缺省时行为不变；`/deliveries` 页面与其他调用方不受影响；
- 事件详情多一次只读请求，失败静默不影响详情与其他操作；
- 回滚：revert 本 CR 提交并重新部署，无数据影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_alert_deliveries_api.py -q`：12 passed（28.09s）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：786 passed, 6 skipped（694.74s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/incidents` 7.22 kB / First Load 119 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 事件 + 关联 ID 过滤 | 只返回该事件的通知记录，`total` 与列表一致 |
| 未知关联 ID | 空列表、`total=0` |
| 发送通知成功后 | 详情「最近通知记录」出现本次各通道记录 |
| 无 `workflow:read` 或查询失败 | 显示兜底文案，不阻塞详情 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据），前端以类型检查与生产构建验证；
- 详情只展示最近 5 条，更多记录仍需到 `/deliveries` 查看；
- 不展示投递载荷与重投按钮，重投仍在 `/deliveries` 操作。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更；已产生的投递记录保留，`/deliveries` 仍可查询。

## 7. 遗留与下一步

- 事件详情未提供「重投失败记录」入口；
- 其他关联对象（整改任务、法规来源、数据源）的详情页仍未内嵌投递记录，可复用本次 `related_id` 筛选逐步补齐；
- 下一步按 STATE §7 继续挑小步 CR（法规问答会话多轮、整改与事件联动等）。

## 8. 决策记录

1. **只加 `related_id` 不做通用「关联类型」**：现有投递记录只有单一 `related_id` 字段，按事件 + 关联 ID 已能唯一定位，避免过度建模；
2. **详情内嵌只读展示而非跳转**：先让用户看到结果，重投等写操作仍集中在投递控制台；
3. **失败静默**：通知记录是辅助信息，不应因权限或网络问题影响事件详情主流程。
