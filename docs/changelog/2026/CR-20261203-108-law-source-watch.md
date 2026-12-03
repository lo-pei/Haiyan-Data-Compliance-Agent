# CR-20261203-108 · 法规来源变更监听

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-108 |
| 项目版本 | v0.70.0 → v0.71.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（知识库 / 后端） |
| 关联里程碑 | C2 知识更新流水线（计划书 §4.2 法规变更自动监听、来源校验、失败告警） |
| 关联 CR | CR-20261203-099/100（法规库与问答）；CR-20261203-107（语料更新流水线） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-107 把法规更新做成「提交 → 比对 → 确认 → 应用」，但语料仍靠人工下载：外部法规
修订后没有任何机制提醒运营方「官方页面变了」，只能靠人工巡查。

本条补上监听侧：登记官方发布页与检查间隔，定时抓取正文、按归一化文本的 SHA-256
指纹判断是否变化，变化或抓取失败写状态与审计；**只提醒不自动改库**，正文内容仍走
CR-107 的更新单确认后生效。

## 2. 变更内容

**2.1 数据模型（迁移 0033）**

`law_source_watches`（全租户共享，无 `tenant_id`）：法规代码/名称、来源地址、
内容指纹 `content_hash`、状态（ok/changed/error）、错误摘要、检查间隔（默认 1440 分钟）、
连续失败次数、是否启用、最近检查时间、最近变化时间、创建时间；
`(law_code, url)` 唯一，`law_code` 与 `status` 建索引。

**2.2 服务层（`domains/law/watch.py`）**

| 能力 | 说明 |
| --- | --- |
| `normalize_source_text` / `content_hash` | 折叠所有空白后取 SHA-256：页面排版、多余换行不算内容变化 |
| `fetch_source` | httpx 抓取来源页（超时取 `IDCA_LAW_WATCH_TIMEOUT_SECONDS`），失败抛异常由调用方落状态 |
| `is_due` | 停用或间隔非法的来源不到期；从未检查过的来源立即到期；SQLite 无时区时间按 UTC 处理 |
| `create/update/list/get` | 地址只收 http(s) 绝对地址；间隔 15 分钟~7 天；同法规同地址唯一；改地址清空指纹并重置状态 |
| `check_source` | 首次只建基线；指纹变化置 `changed` 并记 `last_changed_at`；同指纹时保留 `changed` 等人工确认；异常置 `error`、累计失败、**不清空旧指纹** |
| `acknowledge_source` | 仅 `changed` 可确认，状态回到 ok |
| `audit_check_result` | 变化写 `law_source_changed`；首次进入 error 写 `law_source_check_failed`（连续失败不重复写，避免刷屏） |
| `run_due_sources` | 逐个来源独立会话检查，单源异常不影响其它源，返回检查/变化/失败计数 |
| `LawWatchWorker` | 进程内巡检，`IDCA_LAW_WATCH_INTERVAL_MINUTES` 为 0 时不启动 |

**2.3 接口与权限**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/law/sources` | `law:read` | 分页清单，可按 `status` / `law` 过滤 |
| GET | `/api/v1/law/sources/{id}` | `law:read` | 详情，不存在 404 |
| POST | `/api/v1/law/sources` | `law:write` | 登记来源（不立即抓取），重复地址或非法地址 422 |
| PATCH | `/api/v1/law/sources/{id}` | `law:write` | 改名称/地址/间隔或停用；改地址重置基线 |
| POST | `/api/v1/law/sources/{id}/check` | `law:write` | 立即抓取一次，返回是否首次建基线/是否变化 |
| POST | `/api/v1/law/sources/{id}/ack` | `law:write` | 确认变化，状态回到 ok；无待确认变化 422 |

沿用 CR-107 的 `law:write`，不新增权限码。审计新增 `law_source_created` /
`law_source_updated` / `law_source_changed` / `law_source_check_failed` /
`law_source_acknowledged`，只记来源 ID、法规、地址与错误摘要，**不记正文**。

**2.4 巡检与脚本**

- 进程内 `LawWatchWorker`：启动时读 `IDCA_LAW_WATCH_INTERVAL_MINUTES`，0（默认）不启动；
  每轮调用 `run_due_sources`，单轮最多 10 个来源，停机 5 秒宽限。
- `scripts/check_law_sources.py`：`--force`（忽略间隔）、`--source`（指定来源）、
  `--dry-run`（只列到期来源）、`--limit`；抓取失败退出码 1、缺表退出码 2，供 cron 使用。

**2.5 前端（`/law` 页「来源监听」区块）**

仅管理员可见：登记来源（法规代号/名称/地址/间隔分钟）→ 列表展示状态、间隔、最近检查、
连续失败与错误；提供「立即检查」「确认已阅」（仅 changed）「停用/启用」。
审计页补 5 个事件筛选项。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`platform/config.py`、`api/schemas.py`、`api/routers/law.py`、`api/main.py`、新增 `domains/law/watch.py` |
| 前端页面 | 是 | `/law` 新增来源监听区块；审计页新增 5 个筛选；`lib/types.ts`、`lib/api.ts` 新增 5 个方法与 3 个类型 |
| 数据模型/迁移 | 是 | 迁移 0033 新建 `law_source_watches` |
| 配置/环境变量 | 是 | `IDCA_LAW_WATCH_INTERVAL_MINUTES`（默认 0 关闭）、`IDCA_LAW_WATCH_TIMEOUT_SECONDS`（默认 10） |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 执行 `alembic upgrade head`；如需自动巡检配置巡检间隔或用 cron 调脚本 |

## 4. 兼容性与迁移

- 新增表与接口，不改既有表；`law:read` / `law:write` 权限语义不变；
- 来源监听为全局配置，任一租户管理员改动对所有租户生效（与 `law_articles` 一致）；
- 抓取只读取页面文本，不执行脚本、不携带凭据；地址限制为 http(s) 绝对地址；
- 回滚：`alembic downgrade 0032_law_corpus_updates` 删除监听表，移除路由、脚本与页面区块；
  已产生的审计流水保留。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**345 passed + 6 skipped**（新增 8 项监听用例）；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：迁移到 0033，无漂移；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖**

| 场景 | 断言 |
| --- | --- |
| 指纹归一化 | 空白/换行不同但文本相同 → 同指纹；内容变化 → 指纹不同 |
| 到期判断 | 从未检查立即到期；未到间隔不到期；停用不到期 |
| 基线 / 变化 / 确认 | 首次 `first_baseline=True`；排版变化不算变化；内容变化置 `changed` 且记录时间；同内容保留 `changed`；确认后回 ok，重复确认 422 |
| 失败与恢复 | 异常置 error、连续失败自增、保留旧指纹；恢复后清零并清空错误 |
| 改地址重置 | 新地址清空指纹、状态回 ok；非 http(s) 拒绝 |
| 批量巡检 | `run_due_sources(force=True)` 建立基线，注入 fetcher 不访问外网 |
| API 权限与流程 | `reviewer` 新建 403（提示 `law:write`）；`admin` 新建 201、重复地址 422、非法地址 422、列表/详情 200、检查 200、确认 200、重复确认 422、停用 200、不存在 404 |
| 抓取失败 | 接口返回 200 且来源 `status=error`、`consecutive_failures=1`、错误摘要落库 |

**5.3 真机验证**

- 接口冒烟（dev 库、临时管理员）：新增来源 `201` → 立即检查 `200`（首次建基线、未变化）
  → 列表 `200`（total=1）→ 停用 `200` → 审计 `law_source_created` 可查；
- 浏览器实测（真实接口，临时账号验证后已删除）：登录 → `/law`，「来源监听」区块渲染，
  点击「立即检查」后状态由「正常」变为「有变化」并出现「确认已阅」，
  提示「来源内容有变化，请下载官方文本后提交语料更新单」；
  945px 内容宽无横向溢出，控制台无 error；验证后已清理临时来源与账号。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0032_law_corpus_updates`（删除 `law_source_watches`）；
3. 重启 API，前端回滚构建；
4. 若配置了 `IDCA_LAW_WATCH_INTERVAL_MINUTES`，同步移除，避免旧进程继续巡检。

## 7. 遗留与下一步

- 监听只看整页文本指纹：正文与导航混在一起，页面改版会整体判为变化，无按条文段落定位；
- 抓取无重试、无退避、无并发限制、无 robots/频率控制，失败仅累计次数与审计，无 Webhook 告警；
- 不支持 JS 渲染页面、编码识别、ETag/Last-Modified 条件请求与代理配置；
- 变化不会自动生成更新单，也不做正文 diff 与来源交叉校验（同一法规多来源各自独立）；
- 无来源删除（只能停用）、无按租户隔离、无留存清理（来源行与审计均长期保留）；
- 进程内巡检多副本会各跑一次，需要单副本或改用 cron 脚本。

## 8. 决策记录

- **只提醒不改库**：来源页变化可能只是导航调整，误判直接改条文库会污染全租户检索与问答，
  仍由人工下载官方文本走 CR-107 的更新单确认；
- **整页归一化指纹而非结构化解析**：官方页面结构各异，解析正文需要逐站适配；
  折叠空白后的指纹实现零适配、可解释，代价是改版也会报变化（宁可多提醒）；
- **失败不清空旧指纹**：否则一次超时后恢复会误判为首次检查，丢掉与历史基线的对比；
- **changed 不自动回落**：变化提醒必须人工「确认已阅」才消除，避免下一轮未变化把信号覆盖；
- **首次检查只建基线**：没有旧指纹时任何「变化」判断都不可靠，先建基线再比；
- **不新增权限码**：监听与语料同属知识库写操作，`law:write` 已限定两个管理员角色；
- **默认关闭进程内巡检**：抓取外部站点有合规与网络风险，默认只提供手动检查与脚本，
  由部署侧显式开启或 cron。
