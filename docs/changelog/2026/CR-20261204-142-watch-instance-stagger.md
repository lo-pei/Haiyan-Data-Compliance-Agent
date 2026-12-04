# CR-20261204-142 · 多副本巡检错峰

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-142 |
| 项目版本 | v0.104.0 → v0.105.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（平台巡检） |
| 关联里程碑 | M2 试点准备（多副本部署可持续运营） |
| 关联 CR | CR-20261204-139 / 140（失败退避抖动）、CR-20261204-121 / 122（巡检遗留） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

进程内巡检已有三处：法规来源监听（`LawWatchWorker`）、数据源定时同步
（`AssetSyncWorker`）与整改到期提醒（`RemediationWatchWorker`）。三者都是「启动即查、
之后按周期轮询」，多副本部署时各副本的轮次完全同步：同一时刻一起发出抓取或同步请求，
既放大远端压力，也让到期对象在同一瞬间被多个副本争抢。

各巡检只处理「已到期」对象，一次成功检查会推进下次到期时间，因此只要把副本的启动
时刻在一个周期内均匀错开，后到的副本就看不到已处理过的对象——不需要引入分布式锁
或选主（那会带来迁移与新的故障模式），错峰即可把「同时触发」收敛为「先后触发」。

## 2. 变更内容

- `platform/pacing.py`（新增）：`instance_start_offset(period_seconds, index, count)`
  计算第 `index` 个副本（共 `count` 个）在巡检周期内的启动偏移：单副本恒为 0，
  多副本为 `period × (index % count) / count`，序号越界按取模处理避免巡检停摆。
- `platform/config.py`：新增 `IDCA_WATCH_INSTANCE_INDEX`（默认 0，≥0）与
  `IDCA_WATCH_INSTANCE_COUNT`（默认 1，≥1）；`index` 必须小于 `count`，越界启动报错
  （与退避抖动比例的校验口径一致）。默认 `(0, 1)` 下行为与旧版完全一致。
- `domains/law/watch.py`、`domains/assets/scheduler.py`、
  `domains/compliance/remediation_watch.py`：三个 worker 的 `_loop` 在首轮巡检前按
  偏移等待；`stop()` 置位停止事件会立即打断等待，不影响优雅退出。
- `tests/test_watch_stagger.py` 新增 5 项用例：偏移计算（单副本为 0、均匀分布、越界取模）、
  配置成对校验（默认值、合法组合、`index ≥ count` 与 `count < 1` 报错）、worker 首轮
  延迟与单副本立即执行。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/pacing.py`（新增）、`platform/config.py`、三个巡检 worker |
| 前端页面 | 否 | 不涉及 |
| 接口 API | 否 | 无接口变化 |
| 数据模型/迁移 | 否 | 不落库、无新迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_WATCH_INSTANCE_INDEX` / `IDCA_WATCH_INSTANCE_COUNT`，默认单副本行为不变 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 是 | 多副本部署时依次设置 `0..N-1` 与 `N`；单副本无需设置 |
| 权限/安全 | 否 | 不涉及 |

## 4. 兼容性与迁移

- 纯增量：默认 `(0, 1)` 时偏移为 0，三处巡检的启动与轮询行为与旧版一致；
- 配置只在启动时读取一次；`index ≥ count` 或 `count < 1` 在配置加载阶段报错，
  错误信息直接点名对应环境变量；
- 错峰是尽力而为：不同步副本的系统时钟、不提供分布式锁与选主，手动触发
  （接口「立即检查」与 `scripts/` 脚本）不受偏移影响；
- 无数据库变更，升级/回滚都不需要数据操作。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**446 passed + 6 skipped**（新增 5 条）；
- `tests/test_watch_stagger.py`：**5 passed**；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无新迁移）；
- 前端无变更，未跑 typecheck。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_instance_start_offset_single_instance_is_zero` | 单副本任意序号偏移均为 0 |
| `test_instance_start_offset_spreads_evenly_and_wraps` | 三副本偏移 0 / 1/3 / 2/3 周期；越界序号按取模 |
| `test_settings_validate_watch_instance_pair` | 默认 `(0, 1)`；合法 `(2, 3)`；`index ≥ count` 与 `count < 1` 抛校验错误 |
| `test_law_watch_worker_staggers_first_run` | 两副本、周期 60 秒时偏移 30 秒：worker 已启动但首轮巡检在 0.1 秒内不执行，停止后也不执行 |
| `test_law_watch_worker_runs_immediately_for_single_instance` | 单副本首轮巡检立即执行（事件在 2 秒内触发） |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API；
2. 环境变量消失后按未知配置忽略（`extra="ignore"`），三处巡检恢复启动即查；
3. 无需数据库操作。

## 7. 遗留与下一步

- 错峰只避免「同一时刻」争抢，不保证「只查一次」：系统时钟偏差、巡检周期很短或
  手动/脚本触发时仍可能重复检查（检查本身幂等，重复只浪费请求）；
- 未提供分布式锁、选主或运行记录，多副本仍各跑自己的周期；
- `ReviewRetentionWorker` 未纳入错峰：它先等满一个间隔才首跑、清理本身幂等，暂不需要；
- 通知投递重试脚本仍无并发锁（见 STATE 已知短板）。

## 8. 决策记录

- **用启动偏移而非分布式锁**：巡检对象有「到期时间」天然去重，错峰即可消除同时争抢；
  锁与选主需要迁移、心跳与故障转移，收益不足以抵消复杂度；
- **一套 `watch_instance_*` 供三处巡检共用**：部署侧只需一个口径（副本序号/总数），
  不为每个巡检各配一套；
- **配置错误启动即拒绝**：与退避抖动比例一致，避免 `index ≥ count` 被静默取模后
  运维误以为已错峰；
- **越界序号在函数内仍按取模兜底**：配置校验之外的调用方（脚本、测试）不因序号
  越界让巡检停摆；
- **清理 worker 不纳入**：先等满间隔再执行且清理幂等，多副本重复执行的代价可忽略。