# CR-20261201-033 · 审查列表轻量接口与分页

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261201-033 |
| 项目版本 | v0.14.0 → v0.15.0 |
| 变更类型 | feat |
| 日期 | 2026-12-01 |
| 责任人 | A（前后端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261201-032（审查记录列表，遗留「接口偏重、无分页」） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-20261201-032 的审查记录列表直接复用了详情接口 `GET /api/v1/reviews`，该接口会为每条审查加载全部 findings 与 evidences。20 条审查约 160 条结论、每条带原文引用，响应体膨胀且没有分页元数据，前端只能固定取最近 20 条。

## 2. 变更内容

**2.1 新增轻量查询（后端）**

`ReviewService.list_review_summaries()`：

- 不再 `selectinload` findings；
- 总数与分状态计数用一条 `GROUP BY review_id, status` 聚合查询；
- 返回 `ReviewSummaryRow` 与 `total`。

**2.2 列表响应改为分页结构**

`GET /api/v1/reviews` 的 `data` 由数组改为：

```json
{ "items": [...], "total": 12, "limit": 10, "offset": 0 }
```

列表项字段与详情一致，只去掉了 `findings`。

**2.3 前端分页**

- `listReviews(limit, offset)` 适配新结构；
- 工作台审查记录每页 10 条，底部显示「共 N 条 · 每页 10 条」与「第 X / Y 页」，上一页／下一页按边界禁用；
- 顶部摘要的审查数改用 `total`，不再受分页影响。

## 3. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | 通过 |
| 后端测试 | 72 passed（新增 1 项分页用例，1 项断言列表项不含 findings） |
| 前端类型检查 | `tsc --noEmit` 通过 |
| 接口实测 | `limit=10&offset=0` → total=12、items=10、无 findings；`offset=10` → items=2 |
| 页面实拍 | 「共 12 条 · 每页 10 条 · 第 1 / 2 页」，上一页禁用、下一页可用 |

页面实拍见 `C:\Users\lenovo\AppData\Local\Temp\idca-shots\04-pagination.png`（演示环境，未入库）。

## 4. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/service.py`、`api/schemas.py`、`api/routers/reviews.py`、`apps/web` |
| 接口 API | **是，破坏性** | 列表响应由数组改为分页对象；仓库内唯一调用方已同步修改 |
| 数据模型/迁移 | 否 | — |
| 规则 DSL | 否 | — |
| 部署清单 | 否 | — |

破坏性说明：若存在外部调用方读取列表接口，需要改为读取 `data.items`。当前无外部集成，按内部接口处理。

## 5. 关键决策

**D-1 改造既有接口，不新增 `/reviews/summary`**

同一资源没有必要维护两个列表端点；本接口尚无外部调用方，直接改结构比长期并行两套更干净。

**D-2 计数走聚合查询，不加载关联**

保留 `list_reviews()` 供需完整 findings 的场景（评测、报告），列表改走新方法，两者职责分开。

## 6. 回滚方案

`git revert <本 CR 提交>`；回滚后列表恢复数组结构，前端需同步回退。

## 7. 已知限制

- 分页只支持上一页／下一页，没有页码跳转与页大小切换。
- 筛选只有 `document_id`，没有状态、时间范围。
- 未加索引优化，审查量到万级后 `count(*)` 会变慢。

## 8. 经验（开发流程）

本地同时跑 `next dev` 时执行 `next build` 会覆盖 `.next` 目录，导致开发服务器报 `Cannot find module './vendor-chunks/@swc.js'`。正确做法是先停 dev、构建完再启动，或构建后删除 `.next` 再重启 dev。

## 9. 下一步

1. 工作台按证据类／缺口分组，并支持按文档筛选。
2. 语义通道真实模型评测。
3. 审查异步化与进度反馈。
