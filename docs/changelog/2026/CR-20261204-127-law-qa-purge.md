# CR-20261204-127 · 法规问答记录留存清理脚本

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-127 |
| 项目版本 | v0.89.0 → v0.90.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规库 / 问答） |
| 关联里程碑 | M2 试点准备（留档可控） |
| 关联 CR | CR-20261204-126（问答记录筛选）；CR-20261204-122（投递留存清理，脚本范式） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

问答记录会长期积累问题原文、结论与召回条号，既是审计资产也是存储与合规负担。
筛选补齐后仍无清理手段，只能手工删库。本条补一个与投递 / 审计留存一致的清理入口：
按留存期删除过期记录，支持预演，实际删除写审计。

## 2. 变更内容

- `domains/law/qa_history.py`：新增常量 `PURGE_DEFAULT_DAYS = 180` 与
  `purge_records(session, *, days=PURGE_DEFAULT_DAYS, dry_run=False, now=None) -> int`：
  - 按 `created_at` 早于「当前时间 − 保留天数」删除，`answered` 与 `refused` 一视同仁；
  - `dry_run=True` 只统计条数不删除；`days<=0` 抛 `ValueError`，防误清空；
  - `now` 可注入，便于用例固定时间。
- `scripts/purge_law_qa_records.py`：新增运维脚本，`--days`（默认 180）与 `--dry-run`；
  缺表退出码 2；实际删除后写审计 `law_qa_records_purged`（保留天数、删除条数），
  不自动调度。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/qa_history.py`、新增 `scripts/purge_law_qa_records.py` |
| 前端页面 | 否 | 页面只读记录，无删除入口 |
| 数据模型/迁移 | 否 | 复用 `law_qa_records.created_at`，无索引变更 |
| 配置/环境变量 | 否 | 保留天数由 `--days` 指定，默认 180 |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 否 | 无需额外依赖，脚本按需手工执行 |
| 权限/安全 | 是 | 脚本为运维入口，不受接口权限约束；删除前可用 `--dry-run` 核对条数 |

## 4. 兼容性与迁移

- 纯新增能力，接口与页面行为不变；
- 不执行脚本则记录永久保留，与旧版一致；
- 无数据库变更，回滚只需 revert 本次提交，已删除记录不可恢复。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**409 passed + 6 skipped**；
- `tests/test_law_qa.py`：13 passed（新增 1 条清理用例）；
- `ruff check src tests scripts`：通过；
- `python scripts/purge_law_qa_records.py --dry-run`：在开发库实跑输出「删除 0 条」；
- 无模型与前端改动，迁移头仍为 0039。

**5.2 用例覆盖（`tests/test_law_qa.py::test_purge_drops_expired_records`）**

| 步骤 | 断言 |
| --- | --- |
| 提问一次生成记录，再把该租户记录时间改到 400 天前 | 记录存在且详情可取 |
| `dry_run=True, days=180` | 统计 ≥ 1，且记录仍能通过详情接口读到 |
| 正式执行 `days=180` | 删除条数等于预演条数，租户列表 `total` 归零 |
| `days=0` | 抛 `ValueError`，拒绝执行 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 删除 `scripts/purge_law_qa_records.py` 并重启 API（服务无路由变更，实际无需重启）；
3. 已被清理的记录无法恢复，需从备份还原 `law_qa_records`。

## 7. 遗留与下一步

- 硬删除无归档，未像审查留存那样先导出再删；
- 未加配置项（`IDCA_LAW_QA_RETENTION_DAYS`）与自动调度；
- 不区分租户与状态，全部按同一留存期删除；
- 页面无「清理」入口，仍由运维脚本执行。

## 8. 决策记录

- **answered 与 refused 同规则删除**：两类记录同含问题原文，留存风险一致，分开处理只会增加口径复杂度；
- **默认 180 天**：与审计留存默认值保持一致，便于统一解释留存策略；
- **不读配置项**：先在脚本上给 `--days`，等出现按租户差异化诉求再进配置；
- **不先归档**：问答记录可从报告导出重建单条证据，先保持脚本最简，归档留作后续。
