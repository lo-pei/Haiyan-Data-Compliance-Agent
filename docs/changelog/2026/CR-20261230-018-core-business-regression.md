# CR-20261230-018 · Phase 5：核心业务路径回归与 CI 门禁

## 元信息

| CR 编号 | CR-20261230-018 |
| --- | --- |
| 项目版本 | v0.395.0 → v0.396.0 |
| 变更类型 | test / ci（核心业务全链路回归测试、共享测试库隔离修正、CI 显式门禁；无业务代码与迁移） |
| 日期 | 2026-12-30 |
| 责任人 | A（样本与链路口径、集成验证与交付；协作者 core-regression） |
| 关联 CR | CR-20261230-016（逐项处置与确认）、CR-20261230-017（数据清单），计划 Phase 5「核心路径回归」 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

用**真实 API 全链路**固定 Phase 5 的核心业务结果，补齐此前修订稿复查/逐项处置测试主要靠直接写库造数据、缺少上传与规则引擎贯穿验证的空缺：

- 坏附件必须诚实失败，且不能静默进入审查；
- 真实政策审查要能给出可回跳原文的证据与引用快照，人工采纳后转整改保持双向关联；
- 修订稿复验只给线索，目标问题未再次命中仍需人工逐项处置与整单确认；
- 确认不自动结案；实时报告同步结论，冻结报告在任务状态变化后保持历史字节，可回看；
- CI 显式执行该回归，同时保留完整 pytest 套件。

**范围边界**：不改业务代码、模型、接口、迁移（head 仍 0099）；不新增浏览器 UI 自动化；不做 LLM 语义、PostgreSQL/RLS、加载性能或 5 人试点。新增文件：`tests/test_core_business_regression.py`、`docs/核心路径业务回归-20261230.md`；更新 CI 与两处共享测试库隔离断言。

## 1. 实现

### 核心链路测试（新文件 3 个用例）

- **坏附件参数化（2 例）**：不支持的 `.bin`（`b"\x00\x01"`）与损坏 `.pdf`（`b"%PDF-1.4 broken bytes"`）。断言上传 `201`、`status=failed`、`error` 非空；`GET /documents/{id}/segments` 返回 `200` 且 `[]`；对其发起审查 `400` 且提示“文档未完成解析，无法发起审查”；按 document 查询审查 `total=0`，证明未静默创建审查。损坏 PDF 解析会由 pypdf 打印 `EOF marker not found` 警告，但产品正确置 failed，不影响测试。
- **全链路（1 例，LLM 关闭，真实规则引擎）**：
  1. 原稿（含“收集姓名与手机号并与第三方共享”）上传并完成审查：`completed`、`semantic_status=disabled`、规则集版本非空，核心规则 17-001/23-001/44-001 均命中。
  2. 目标 CN-PIPL-23-001：证据 quote 等于对应 segment 文本前 200 字，证据与 finding 的 `char_start/char_end` 等于该段在文档中的边界；`law_code=PIPL`、`citation_snapshot` 非空。
  3. 复核 accepted（200）→ 单条转整改（`created=1`）；任务 `source=review/source_id=原审查/finding_id=目标/status=open`；原 finding 仍 accepted 且审查详情回显任务与 open。
  4. 上传补齐告知、共享、权利、安全、期限的修订稿并完成新审查：`completed`、finding 数 > 0、CN-PIPL-23-001 不再命中；以新审查创建 revision check → `201`、`ready`，目标旧问题 `outcome=possibly_resolved`、`matched=None`，`rule_unavailable=0`，`original_total` 等于原审查 findings_count。
  5. PUT 目标旧问题 `resolved` 并附备注：`disposition_summary` 的 total=原总数、resolved=1、undisposed=total-1；POST confirm 附意见并 GET 复核持久化；确认后任务仍 open、原 finding 仍 accepted。
  6. 实时 Markdown（standard）含“修订稿复查”“逐项处置摘要”、处置备注、确认意见、免责声明/“不能自动结案”与整改跟踪表“待处理”。
  7. 冻结报告 v1：元数据 sha256/size；下载字节 SHA-256 与大小一致、含复查章节与`| 待处理 |`、不含`| 处理中 |`；随后任务 `start` → `in_progress`；再次下载旧快照**逐字节不变**，仍“待处理”；实时报告变为“处理中”；任务仍 `in_progress`、原 finding 仍 accepted；快照列表 v1 的 id/sha256 未变。
- 设计原则：全部业务数据经真实 API 生成，不直接写库造 Finding/Review/RevisionCheck；只断言本用例创建的资源；不硬编码 16/5 等可能随规则变更的数量；用 `wait_review` 轮询，无固定 sleep；报告只覆盖 Markdown standard（DOCX/PDF 与其它模板由既有专项测试覆盖）。

### CI 门禁与测试隔离

- `.github/workflows/ci.yml` 的 `quality` 作业在“单元与集成测试”前新增「核心路径业务回归」步骤：`uv run pytest -q tests/test_core_business_regression.py`。显式门禁便于快速失败与追溯；随后完整 `uv run pytest -q` 仍执行全部套件（含本文件，约多几秒）。工作流 YAML 已用 PyYAML 解析验证。
- **共享测试库隔离修正（不降低断言强度）**：
  - `tests/test_review_remediation.py::test_create_task_from_accepted_finding`：原先断言租户 A 的 `remediation_task_created_from_review` 总数为 1，会被先运行的转整改用例污染；改为操作前读取基线、操作后断言总数 +1，并保留最新审计 finding_id 校验。
  - `tests/test_remediation.py::test_export_tasks_as_excel`：原先假设全租户 closed 无任务（其它用例会留下已关闭任务）；改为本用例唯一 `source_id=excel-export-scope` 的隔离筛选：closed 仅表头、open 仅本用例任务，并保留 Excel 可解析、表头、格式与审计断言。
- 这两处是测试数据隔离问题，非产品缺陷；修正后定向复现通过。

### 版本与数据清单

- `pyproject.toml`、`src/idca/__init__.py`、`uv.lock`、README 版本徽章升到 **0.396.0**；重新运行 `scripts/build_data_manifest.py --generate` 与 `--check`，28/28 通过，manifest/snapshot 版本同步为 0.396.0，迁移 head 仍 0099。
- 新增运行说明 [核心路径业务回归-20261230.md](../../核心路径业务回归-20261230.md)，记录覆盖矩阵、运行命令、隔离修正与限制。

## 2. 验证

- 新测试文件：协作者与 lead 分别运行 `pytest tests/test_core_business_regression.py -q -p no:cacheprovider` 均 **3 passed in 7.12s**；`ruff check` 与 `py_compile` 通过。
- 两处隔离问题定向复现：`test_law_update_impact.py::test_impact_tasks_sorting_and_active_count`（留下已关闭任务）+ `test_remediation.py::test_export_tasks_as_excel` + `test_core_business_regression.py` + `test_review_remediation.py::test_create_task_from_accepted_finding` → **6 passed in 9.46s**。
- 与相邻业务套件并跑时，第一次全量 pytest 曾为 **1168 passed, 6 skipped, 1 failed**（唯一失败即 Excel closed 全租户空表头假设，已修复）；最终定稿后的完整后端套件复跑：**1169 passed, 6 skipped, 7 warnings in 633.96s**（0 失败，含本测试文件）。
- `ruff check tests/test_core_business_regression.py tests/test_review_remediation.py tests/test_remediation.py` 通过；`scripts/build_data_manifest.py --check` 28/28；`scripts/check_changelog.py --mode all` 通过。
- 不触碰真实开发库与迁移：head 仍 `0099_revision_finding_dispositions`；本次不重启/不改业务服务行为，版本号后由 lead 重启后端使 `/healthz` 显示 0.396.0。
- UI 手工/浏览器验证沿用既有 CR-016 真实样本与用户流程；本 CR 的 CI 回归为 API 业务结果级。

## 3. 已知限制与下一步

- 无浏览器自动点击；暂无 DOCX/PDF 在该核心链路内；LLM 语义通道关闭；未验证 PostgreSQL/RLS 与对象存储；未覆盖加载性能基线与 5 人试点。
- 规则集调整导致目标样本业务事实变化时，应按新契约有意更新测试期望，不得为通过而放宽关键断言。
- Phase 5 剩余：法规库加载性能基线、5 人试点准备与模块拆分；P1-A/P1-B/Phase 2/Phase 4 剩余项仍待产品确认与排期。
