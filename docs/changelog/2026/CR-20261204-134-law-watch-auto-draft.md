# CR-20261204-134 · 法规来源变化自动生成待审更新单

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-134 |
| 项目版本 | v0.96.0 → v0.97.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源闭环） |
| 关联里程碑 | M2 试点准备（法规变更可追踪） |
| 关联 CR | CR-20261204-88（法规来源变更监听）；CR-20261204-92（法规更新会签与回滚）；CR-20261204-97（段落级指纹）；CR-20261204-94（来源失败退避与告警） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

来源监听发现整页指纹变化后只把来源置为 `changed`，人工还要下载官方文本、手工整理 YAML 再提交更新单，
一步都不能省。本条把「已抓到的正文」直接转成一张待审更新单：切段、与现行语料比对、算出受影响规则，
全部自动完成；但**只建 `pending` 单，绝不自动应用**，是否生效仍由人工会签决定。

## 2. 变更内容

- `platform/config.py`：新增 `law_watch_auto_draft`（`IDCA_LAW_WATCH_AUTO_DRAFT`，默认 `false`）；
  `.env.example` 同步示例。
- 迁移 `0041_law_watch_drafts`：给 `law_source_watches` 加 `draft_update_id`（36）与
  `draft_signature`（64），均非空、`server_default=''`；模型同步补两列。
- `domains/law/watch.py`：
  - `check_source` 在判定变化时额外返回本次切段正文 `segments`（条号 → 原文），不落库、不进接口响应；
  - 新增 `draft_signature`（`法规 + 变化条号 + 内容指纹` 的 SHA-256）与 `draft_articles`
    （去掉「第X条」标题、沿用同条号既有主题）；
  - 新增 `maybe_draft_corpus_update`：开关关闭、未变化、无变化条号、页面切不出条文、
    该法规在库中还没有现行语料时都跳过；同一签名只建一次；法规名称/施行日期/出处沿用现行语料，
    只让正文参与差异；语料版本用 `YYYY.MM.DD-watch-<指纹前 6 位>`；建单后回填来源记录并写审计
    `law_source_draft_created`（来源、法规、更新单号、版本、变化条号）；
  - `source_read` 输出 `draft_update_id`；`run_due_sources` 汇总新增 `drafted` 计数。
- `api/routers/law.py`：`POST /law/sources/{id}/check` 在审计与告警之后调用自动建单。
- `api/schemas.py`：`LawSourceRead` 增加 `draft_update_id`。
- 前端：`lib/types.ts` 补字段；`/law` 来源条目显示「已自动生成待审更新单」，
  手动检查后的提示改为引导到「语料更新」核对应用。
- `scripts/check_law_sources.py`：输出新增「自动建单 N 个」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/watch.py`、`platform/config.py`、`platform/models.py`、`api/routers/law.py`、`api/schemas.py`、`scripts/check_law_sources.py` |
| 前端页面 | 是 | `/law` 来源监听区块与检查提示，`lib/types.ts` |
| 数据模型/迁移 | 是 | 迁移 0041 给 `law_source_watches` 加两列；`law_corpus_updates` 结构不变 |
| 配置/环境变量 | 是 | 新增 `IDCA_LAW_WATCH_AUTO_DRAFT`，默认 `false` |
| 规则 DSL / Prompt | 否 | 仅复用 `affected_rules` 计算受影响规则 |
| 部署清单 | 是 | 需执行 `alembic upgrade head`；默认关闭，开启后才自动建单 |
| 权限/安全 | 是 | 沿用 `law:read`/`law:write`；自动建单不改变应用权限；审计不记正文 |

## 4. 兼容性与迁移

- 开关默认关闭时，检查行为与 v0.96.0 完全一致（只置 `changed`、写审计与告警）；
- 新增两列有默认值，旧数据无需回填；`GET /law/sources` 仅多返回 `draft_update_id` 字段；
- `run_due_sources` 返回值新增 `drafted` 键，原有键不变，脚本与调用方兼容；
- 回滚：revert 提交后执行 `alembic downgrade 0040_law_qa_feedback`（或保留两列，旧代码不读取）；
  已自动生成的 `pending` 更新单保留，可继续人工应用或弃用。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**421 passed + 6 skipped**；
- `tests/test_law_watch.py`：**11 passed**（新增 3 条）；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic upgrade head` + `alembic check`：迁移头 `0041_law_watch_drafts`，无漂移。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_auto_draft_creates_pending_update_and_dedupes` | 变化后生成 `pending` 更新单、回填 `draft_update_id`、正文去标题且沿用既有主题、差异只含内容变化的条文；同一变化重复调用不再建单 |
| `test_auto_draft_skips_disabled_missing_corpus_and_unstructured` | 开关关闭不建单；开关打开但库中无该法规语料不建单；页面无条文标题（`changed_sections` 为空）不建单 |
| `test_run_due_sources_drafts_update_after_change` | 巡检入口在变化后建单，`summary["drafted"] == 1`，来源记录已回填 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API；自动建单逻辑不再触发；
2. 可选执行 `alembic downgrade 0040_law_qa_feedback` 删除两列；保留亦不影响旧代码；
3. 已生成的 `pending` 更新单在 `/law`「语料更新」中逐条弃用即可，不会影响现行语料。

## 7. 遗留与下一步

- 切段只按「第X条」纯文本，无款/项结构；页面排版或页脚混入会进入正文，需人工删改；
- 自动版本号是 `YYYY.MM.DD-watch-<指纹>`，应用前必须人工改成正式语料版本；
- 同一法规登记多个来源时可能各建一张单，未做跨来源合并；
- 未自动带出会签人，沿用更新单原有的会签配置；
- 自动建单目前只由巡检/手动检查触发，无独立重试与失败告警。

## 8. 决策记录

- **默认关闭**：自动建单会往公共语料库引入未审内容，先让客户显式开启，避免升级即改变行为；
- **只建单不应用**：法规正文与版本必须人工核对，自动应用会把页面噪音写进参考库；
- **无现行语料不建单**：防止把任意网页当成新法规，新增法规仍走人工提交；
- **元信息沿用现行语料**：来源页地址与简称不适合写成全部条文的出处，只让正文参与差异，
  否则每张自动单都会把全部条文标成「变化」；
- **按签名去重**：内容指纹 + 变化条号足以区分「同一次变化」与「新的修订」，避免巡检反复建单。
