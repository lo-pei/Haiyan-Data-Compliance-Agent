# CR-20261202-036 · 审查改异步执行并支持进度查询

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-036 |
| 项目版本 | v0.17.0 → v0.18.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（前后端） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-033（列表轻量接口，前端轮询依赖该接口）、CR-20261201-010（语义通道，长耗时来源） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审查一直同步执行：`POST /api/v1/reviews` 在请求里跑完规则引擎、语义模型与证据落库才返回。规则集已扩到 33 条，接上语义通道后单次审查需要数十秒，浏览器要么长时间空转，要么网关超时；进程内事件循环也被 CPU 段占住，其他请求一起排队。这是工程遗留表里的「大文档会阻塞请求」。

本次把审查改为「创建即返回、后台执行、前端轮询」，并给审查记录加上失败原因字段。

## 2. 变更内容

**2.1 数据模型与迁移**

- `Review` 新增 `error`（`Text`，可空），记录后台执行失败的原因；
- 迁移 `0009_review_error`，纯加列，存量行 `error` 为 `NULL`。

**2.2 服务层拆分（`domains/reviews/service.py`）**

- `ReviewService.create()` 只做校验与落库：校验文档已解析、已切分出条款，写入 `status="running"`、`rule_set_version`（规则集版本仍在创建时固化）与 `created_by`，随后 commit 返回。不再计算画像、不再跑规则。
- 新增 `ReviewService.execute(tenant_id, review_id)`：加载文档 → 生成文档画像 → 跑规则 → 可选语义通道 → 双通道合并 → 写 `Finding` / `Evidence` → 置 `completed`、回填 `findings_count`。
- 规则引擎的 CPU 段改为 `asyncio.to_thread(RuleEngine(rules).run, segments, traits)`；送进线程的片段先转成纯文本 `SegmentText(index, text, char_start, char_end)`，不跨线程访问 ORM 实例。
- `_load()` 增加 `execution_options(populate_existing=True)`：同一会话内先读过空的 `findings`，若不强制刷新，提交后再查会拿到 stale 集合（本次自测暴露的缺陷，已修）。

**2.3 接口（`api/routers/reviews.py`）**

- `POST /api/v1/reviews` 改为：`ReviewService.create()` 落库 → `background.add_task(run_review_job, tenant_id, review.id)` → 立刻返回 201。
- 新增 `run_review_job(tenant_id, review_id)`：用 `get_session_factory()` 新开独立会话执行 `execute`；任何异常都另开会话把 `status="failed"`、`error=str(exc)[:500]` 写回，不允许静默丢任务。
- 响应体仍是 `ReviewRead`，新增 `error` 字段；`ReviewSummary` 同步加 `error`（列表项）。

**2.4 前端（`apps/web`）**

- 复核页：`status` 非 `completed` 时不再渲染三栏，改为状态面板——`running/pending` 显示「审查进行中」并每 1.5 秒轮询 `getReview`，完成瞬间自动装载结论并默认选中第一条证据类风险；`failed` 显示「审查失败」+ 后端 `error` + 返回工作台入口。页面顶部的「证据类风险」在未完成时显示 `—`，两个导出按钮禁用。
- 工作台：审查记录的副行补「审查中 / 审查失败」状态；列表存在未完成审查时每 4 秒自动 `refresh`，不再需要手动刷页面。上传后的提示文案由「正在执行规则审查…」改为「正在发起审查…」。
- `types.ts`：`Review.error` 补类型。

**2.5 评测脚本（`eval/run_eval.py`）**

- 新增 `wait_review()`：创建后轮询到 `completed`，超时 180 秒或 `failed` 直接抛错中断评测，避免把 `running` 快照当结论算指标。

**2.6 测试（`tests`）**

- `conftest.py` 新增 `wait_review(client, token, review_id)` 轮询 helper（最长 60 秒，50ms 间隔）；依赖「创建即完成」的用例改为先轮询再断言。
- 改造：`test_reviews.py` 4 项、`test_decisions.py` 4 项、`test_semantic.py` 3 项（改为 `create` + `execute` 两步）。
- 新增 2 项：`test_create_review_returns_running_snapshot`（创建返回 `running` / 空 findings / 无 error，轮询后 `completed`）、`test_review_job_failure_records_error`（文档不存在时 job 把记录置 `failed` 并写 `error`，接口返回该原因）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`domains/reviews/service.py`、`api/routers/reviews.py`、`api/schemas.py`、`eval/run_eval.py`、`apps/web`、`tests` |
| 接口 API | 是 | `POST /reviews` 返回值由「已完成结论」变为「running 快照」；新增 `error` 字段；需配合 `GET /reviews/{id}` 轮询 |
| 数据模型/迁移 | 是 | `0009_review_error` 新增可空列 |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | 规则内容与判定未改 |
| Prompt | 否 | 语义 Prompt 未改 |
| 部署清单 | 否 | 仍是单进程内后台任务，未引入队列 |
| 权限/安全 | 否 | 仍受 `review:write` / `review:read` 控制；后台任务按创建时的 `tenant_id` 执行 |

## 4. 兼容性与迁移

- 迁移为纯加列、可空，线上可直接执行，存量审查记录不受影响。
- `POST /reviews` 语义变化：响应 `status` 恒为 `running`、`findings` 为空。仓库内唯一调用方（工作台、评测脚本）已同步，但**外部若依赖 POST 直接拿结论会失效**，属于需要公告的接口行为变更。
- `GET /reviews/{id}`、`/findings`、`/report` 契约不变，只是未完成的审查在 `completed` 前不会产出结论。
- 回滚后旧代码读 `reviews` 表多出的 `error` 列无影响（SQLAlchemy 不映射该列时忽略）。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check .` 通过 |
| 后端测试 | 77 passed（新增 2 项 + 轮询 helper；原 75 项全部改造后通过） |
| 前端类型检查 | `tsc --noEmit` 通过 |
| 迁移 | `alembic upgrade head` → `0009_review_error (head)`；`alembic check` 无漂移 |
| 服务启动 | `GET /healthz` 返回 `version=0.18.0` |
| 接口行为 | 用例断言：创建响应 `status=running`、`findings=[]`、`findings_count=0`、`error=null`；轮询后 `completed` 且 `findings_count>=3` |
| 失败路径 | 用例断言：`run_review_job` 遇到文档不存在 → 记录 `status=failed`、`error` 非空，`GET` 可见 |

**未做真机浏览器验收**：本机演示账号凭据不能写进命令行，未跑登录态截图；页面状态由 `tsc` 与三态代码检查保证，需人工过一眼（工作台「审查中」、复核页「审查进行中」→ 自动出结论、失败面板）。

## 6. 回滚方案

1. `git revert <本 CR 提交>`，服务层与接口恢复同步执行；
2. 迁移可保留（多一列不参与旧逻辑），如需彻底回退执行 `alembic downgrade 0008_declared_scope`（会丢失已记录的失败原因）；
3. 前端回退后不再轮询，旧行为是「请求等到结论返回」，无数据不一致风险。

## 7. 关键决策

**D-1 用 FastAPI `BackgroundTasks`，不引入 Celery / Redis**

当前是单进程内测部署，为了异步化引入 broker、worker、监控与部署清单，成本远超收益。代价已经写进已知限制：任务随进程走，重启会丢。

**D-2 `create` 与 `execute` 拆开**

`create` 只负责「这次审查合法且已登记」，`execute` 承载全部计算。这样后台任务、测试与将来的队列 worker 都能复用同一入口，不必绕过接口造数据。

**D-3 只把 CPU 段放进线程，且先脱掉 ORM**

`RuleEngine.run` 是纯文本计算，`asyncio.to_thread` 可避免阻塞事件循环；但 SQLAlchemy 实例不保证跨线程安全，所以先转 `SegmentText`，语义调用仍留在事件循环里 await。

**D-4 响应体保持创建时快照，不改 202**

`POST` 仍返回 201 + 资源体（`status=running`），客户端用同一个 `GET` 轮询。这样不新增状态码与第二个资源路径，前端只需加轮询。

**D-5 测试里为什么看到 `running` 却查得到结论**

`httpx.ASGITransport` 会等整个 ASGI 调用（含 background）结束才返回，但响应体是发送时序列化的快照，所以断言必须落到「POST 体是 running + 随后 GET 是 completed」两点，不能直接断言 POST 体是 completed。

## 8. 已知限制

- 后台任务跑在 API 进程内：进程重启/崩溃会让该审查永远停在 `running`，没有超时回收与重试。
- 无并发上限与队列：同时提交多份大文档会互相抢占同一进程的 CPU 与连接池会话。
- 无进度百分比，只有状态轮询；轮询固定 1.5 秒 / 4 秒，没有退避与可见性暂停处理。
- 失败原因直接取 `str(exc)[:500]` 写库并回显给前端，未做脱敏与分类。
- `findings_count` 在 `completed` 前恒为 0，工作台排序与统计会短暂显示 0 条。

## 9. 下一步

1. 语义通道真实模型评测（仍被 API Key 阻塞）。
2. 构造「非标准写法但实质合规」样本，恢复精确率区分能力。
3. 令牌改 httpOnly Cookie + 刷新令牌。
4. 若并发上来，再把后台任务换成真正的队列（任务表 + worker），并补 `running` 超时回收。

