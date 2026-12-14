# CR-20261214-306 · 法规问答支持多轮会话

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261214-306 |
| 项目版本 | v0.265.0 → v0.266.0 |
| 变更类型 | feat（法规问答：多轮会话） |
| 日期 | 2026-12-14 |
| 责任人 | A（法规库与问答） |
| 关联里程碑 | M1 内测 · 法规库与问答 |
| 关联 CR | CR-20261203-100（单轮问答）；CR-20261204-118（问答记录持久化）；CR-20261212-227（记录时间筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规问答此前是单轮：每次提问独立检索、独立作答，追问「那这种情况呢」时无法利用上一轮结论，用户只能把背景复述一遍。本条给问答记录加会话编号，同一会话内自动带入最近 4 轮问答作为上下文，并提供会话恢复接口与页面入口。

## 2. 变更内容

**2.1 数据与领域**

- 迁移 `0070_law_qa_session`：`law_qa_records` 增加 `session_id`（VARCHAR(36)，默认空串）与 `(tenant_id, session_id, created_at)` 索引；历史记录 `session_id` 为空。
- `src/idca/platform/models.py`：`LawQaRecord.session_id` 与对应索引。
- `src/idca/domains/law/qa_history.py`：
  - `save_record` 接受 `session_id`；
  - 新增 `list_session_records`（按租户隔离、默认时间升序、可倒序取最近 N 条）。

**2.2 Prompt 与模型通道**

- 新增 `src/idca/llm/prompts/law_qa_v2.md`：在 v1 基础上补充多轮规则——历史只用于理解指代与追问，不得作为引用依据；冲突以本轮问题为准；不重复历史完整答案。
- `src/idca/llm/law_qa.py`：Prompt 版本升至 `law-qa-v2`；`ask` 与 `_build_user` 接受 `history`，按「问 / 答（或拒答原因）」渲染对话历史（问题截 200 字、结论截 300 字、拒答原因截 120 字）。

**2.3 接口**

- `POST /api/v1/law/ask`：
  - 请求新增可选 `session_id`（≤36，`[A-Za-z0-9_-]`，非法 422）；留空由后端生成；
  - 同会话追问加载最近 4 轮记录作为上下文，引用仍只允许来自本轮召回的条文；
  - 响应与问答记录新增 `session_id`；审计 `law_question_answered` 增加 `session_id` 与 `history_turns`。
- 新增 `GET /api/v1/law/qa-sessions/{session_id}`（`law:read`）：返回该会话全部记录（时间升序，最多 50 条，含每轮 `result` 快照）；会话不存在或跨租户 404。

**2.4 前端**

- `apps/web/src/lib/types.ts`、`api.ts`：`LawAskResult` / `LawQaRecord` 增加 `session_id`，新增 `LawQaSession` 类型与 `getLawQaSession`、`askLaw` 的 `sessionId` 参数。
- `apps/web/src/app/law/page.tsx`：
  - 提问区显示「多轮会话 · 已完成 N 轮」，提供「新会话」；
  - 当前答案上方展示本次会话此前轮次的问题与结论；
  - 问答记录中带 `session_id` 的记录新增「继续会话」，按会话编号恢复全部轮次并回填最近一轮答案。

**2.5 测试**

- `tests/test_law_qa.py`：Prompt 版本断言更新为 `law-qa-v2`；新增 `test_multi_turn_session_context_and_restore`，覆盖上下文注入、会话升序恢复、跨租户 404 与非法会话编号 422。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 法规问答领域、Prompt、接口、法规页 |
| 接口 API | 是 | `/law/ask` 请求与响应只增字段；新增会话读取接口 |
| 数据模型/迁移 | 是 | 迁移 0070 增加 `session_id` 与索引 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 是 | `law-qa-v1` → `law-qa-v2`，历史记录保留原版本 |
| 部署清单 | 否 | 随后端迁移与前端版本部署 |
| 权限/安全 | 否 | 仍为 `law:read`；会话按租户隔离，跨租户读取 404 |
| 审计 | 是 | `law_question_answered` 增加会话编号与历史轮数（不记问题原文） |

## 4. 兼容性与迁移

- 旧客户端不传 `session_id` 时行为与单轮一致，每次提问生成新会话并返回编号；
- 历史问答记录 `session_id` 为空，不会出现在任何会话恢复结果中；
- Prompt 版本变为 `law-qa-v2`，历史记录仍保留 `law-qa-v1`，反馈统计按版本分组可直接对比；
- 回滚：`alembic downgrade 0069_incident_email_template` 后 revert 本 CR，历史会话字段随迁移删除；无其他数据影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_law_qa.py -q`：21 passed（47.92s）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：792 passed, 6 skipped（697.22s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/law` 16.9 kB / First Load 129 kB）；
- `.venv\Scripts\python.exe -m alembic upgrade head` 与 `alembic check`：通过，无漂移；
- `ruff check`：通过（顺带修正 `tests/test_incident_email_template.py` 一处超长行，无行为变化）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 首轮提问不传会话编号 | 返回新 `session_id`，模型消息不含对话历史 |
| 同会话追问 | 模型消息含上一轮问题与结论，记录沿用同一会话编号 |
| 按会话读取 | 时间升序返回全部轮次，含每轮完整结果快照 |
| 其他租户读取会话 | 404 |
| 非法会话编号 | 422 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；
- 历史上下文只取最近 4 轮，未做 token 预算与摘要压缩；
- 会话与当前答案不写入地址栏，刷新页面需从「继续会话」恢复；
- 会话内删除单条记录会留下轮次缺口，无级联删除与整会话清理。

## 6. 回滚方案

1. `alembic downgrade 0069_incident_email_template` 删除 `session_id` 与索引；
2. `git revert <本 CR 提交>` 并重新部署后端与前端；
3. 历史问答记录本身不受影响（仅丢失会话归属）。

## 7. 遗留与下一步

- 问答仍无可信度阈值拒答、缓存、限流与流式输出；
- 会话不跨设备共享管理入口，无会话列表与标题；
- 下一步可做会话列表、上下文轮数与摘要策略可配置。

## 8. 决策记录

1. **会话编号放在记录上而非独立会话表**：现有问答记录已按租户持久化，补一列即可还原对话，避免新增表与双写一致性；
2. **上下文取最近 4 轮**：控制 Prompt 长度与成本，同时覆盖常见追问；
3. **引用校验不变**：历史中的条号不进入本轮可引用集合，避免模型借历史绕过检索；
4. **Prompt 升版而非静默改 v1**：多轮行为改变输出倾向，保留版本号便于反馈统计对比与回溯。
