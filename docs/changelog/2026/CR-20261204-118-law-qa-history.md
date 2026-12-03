# CR-20261204-118 · 法规问答历史持久化与报告导出

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-118 |
| 项目版本 | v0.80.0 → v0.81.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（C2 法规问答） |
| 关联里程碑 | M2 试点准备（法规问答可追溯） |
| 关联 CR | CR-20261203-100（法规问答基线）；CR-20261204-116（报告导出模式参照） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规问答此前只写一条审计（问题字数、条号、状态），问题与结论本身不落库：用户刷新页面后
无法回看，评审也无法导出「当时问了什么、依据哪条、给了什么建议」。本条把每次问答的完整
结果快照按租户保存，并提供列表、详情与 Markdown 导出。

## 2. 变更内容

**2.1 数据模型与迁移**

- 迁移 `0039_law_qa_records` 新建 `law_qa_records`：
  `tenant_id` / `question` / `law_code` / `status`（answered / refused）/
  `refusal_reason` / `conclusion` / `result`（完整结果 JSON 快照）/
  `created_by` / `created_at`；索引 `tenant_id` 与 `(tenant_id, created_at)`。

**2.2 服务（`domains/law/qa_history.py`）**

| 函数 | 作用 |
| --- | --- |
| `save_record` | 保存提问与 `LawAskRead` 快照（依据、条件、例外、建议、召回条号、置信度） |
| `list_records` | 租户内分页，时间倒序，返回总数 |
| `get_record` | 按租户校验详情 |
| `report_markdown` | 生成 Markdown：提问、结论、依据、适用条件/例外/建议、元信息 |

**2.3 问答链路（`api/routers/law.py`）**

- `POST /law/ask` 在返回前统一落库：正常作答、模型拒答、未检索到条文三条路径都保存；
  返回体新增 `record_id`；
- 未配置模型（503）或模型调用异常不落库，与原行为一致；
- 新增接口（均 `law:read`）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/law/qa-records` | 分页列表，只返回摘要，不返回完整快照 |
| GET | `/law/qa-records/{id}` | 详情，含 `result` |
| GET | `/law/qa-records/{id}/report` | 导出 Markdown；审计 `law_qa_report_exported` |

**2.4 前端（`/law`）**

- 提问区下方新增「问答记录」：最近 5 条、状态、法规范围、记录人、时间、拒答理由；
- 每条可「导出记录」；提问成功或拒答后自动刷新列表；无权时随整页隐藏。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`domains/law/qa_history.py`（新增）、`api/schemas.py`、`api/routers/law.py`、`alembic/versions/0039_*` |
| 前端页面 | 是 | `/law` 新增问答记录区块与导出 |
| 数据模型/迁移 | 是 | 迁移 0039 新建 `law_qa_records` |
| 配置/环境变量 | 否 | 沿用模型与法规库配置 |
| 规则 DSL / Prompt | 否 | Prompt 版本不变 |
| 部署清单 | 是 | API 启动自动迁移到 0039 |
| 权限/安全 | 是 | `law:read`；问答按租户隔离；问题与结论明文存库（仅租户内可见），审计仍只记条号与计数 |

## 4. 兼容性与迁移

- 新增表与新增响应字段 `record_id`，旧调用方忽略即可；
- 历史问答（本 CR 之前）没有记录，无法补录；
- 回滚：`git revert <本 CR 提交>` 并 `alembic downgrade 0038_law_source_segments`
  （删除问答记录；审计保留）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**393 passed + 6 skipped**（新增 3 项问答历史用例）；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：无漂移（迁移头 0039）；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖（`tests/test_law_qa.py` 扩展）**

| 场景 | 断言 |
| --- | --- |
| 作答落库 | 返回 `record_id`；列表含该记录且摘要不含 `result`；详情含结论 |
| 导出 | Markdown 含「法规问答记录」、原问题与「第四十五条」；审计 `law_qa_report_exported` 记录 ID |
| 拒答落库 | 未检索到条文时 `status=refused`、`record_id` 非空、详情含拒答理由 |
| 租户隔离 | 其他租户列表不含该记录，详情与导出均 404 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0038_law_source_segments` 删除 `law_qa_records`；
3. 重启 API 与前端；问答接口不再返回 `record_id`，页面历史区块消失；
4. 审计与既有条文数据不受影响。

## 7. 遗留与下一步

- 问答记录无删除/留存策略，长期会无限增长；无按法规/状态/时间筛选与全文搜索；
- 问题与结论明文存库，未加密；审计仍不记原文，但库内可读，需配合租户隔离与备份策略；
- 前端只展示最近 5 条，无分页、「查看详情」与手动刷新按钮；
- 未持久化「未配置模型」与「模型调用失败」两类失败，无法统计可用性；
- 无用户反馈（有用/无用）与人工修订，导出内容即模型原始结论。

## 8. 决策记录

- **保存完整快照而非只存结论**：评审需要看到依据条号、引用原文与条件例外，重新跑模型不可复现；
- **拒答也落库**：拒答本身是合规行为证据，能说明系统没有在无依据时编造结论；
- **列表不返回 `result`**：快照含召回条文全文，列表页返回会显著放大响应，详情按需读取；
- **导出读快照不重跑**：保证「当时给的是什么」可追溯，避免法规库更新后报告内容漂移。
