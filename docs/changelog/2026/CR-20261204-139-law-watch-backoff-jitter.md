# CR-20261204-139 · 法规来源抓取失败退避加入抖动

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-139 |
| 项目版本 | v0.101.0 → v0.102.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源闭环） |
| 关联里程碑 | M2 试点准备（多来源长期巡检稳定性） |
| 关联 CR | CR-20261204-136（来源变化历史）；CR-20261204-137（历史留存清理）；CR-20261204-138（历史筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

来源监听在抓取失败后按 `interval × 2^(n-1)` 退避（CR 早期实现）。退避本身是纯函数，
同一间隔、同一失败次数的来源算出的下次检查时间完全相同。实际部署里常见两种情况：

1. 一次网络抖动或站点维护会让一批来源在同一轮巡检中同时失败，之后每次都按相同的间隔
   一起重试——整点「齐发」，对远端站点形成周期性突发，也把自己的巡检轮次挤在一起；
2. 多副本并行时，同一批来源在每个副本上的到期时刻也完全一致，重复抓取更集中。

本条给退避加入确定性抖动：同一来源、同一失败次数始终得到同一个偏移量，既能打散时间，
又不破坏「可复现、可对账」——接口里展示的下次检查时间不会每刷新一次就变。

## 2. 变更内容

- `domains/law/watch.py`：
  - 新增常量 `MAX_JITTER_RATIO = 1/3`（取自 `platform.config.MAX_BACKOFF_JITTER_RATIO`）：
    再大时相邻失败次数的等待可能反而变短（最坏比值 `2×(1-r)/(1+r) < 1`），
    破坏「越失败越慢」的倍增退避；
  - 新增 `_jitter_offset(seed)` 与 `_jitter_factor(seed, ratio)`：用 SHA-256(seed) 前 8 字节
    映射到 `[0,1)`，换算为 `[1-ratio, 1+ratio]` 的倍率；
  - `retry_delay_minutes` 新增关键字参数 `jitter_ratio`（默认 0，保持旧行为）与 `seed`（默认空）：
    抖动只作用于 `failures > 0` 的等待；未到封顶时上下浮动，到封顶后改为自封顶值向下偏移
    （`[cap×(1-r), cap]`），全程 `max(interval, ...)` 且不突破封顶，即「不低于来源间隔、
    不突破封顶」；开启抖动但不给 `seed` 直接 `ValueError`，避免所有来源静默得到同一偏移；
  - `next_attempt_at` 读取 `IDCA_LAW_WATCH_BACKOFF_JITTER_RATIO`，种子取
    `f"{watch.id or watch.url or ''}:{failures}"`——同一来源同一失败次数恒定，接口反复读取结果一致；
  - 模块 docstring 补抖动说明。
- `platform/config.py`：新增 `MAX_BACKOFF_JITTER_RATIO = 1/3` 与
  `law_watch_backoff_jitter_ratio: float = Field(default=0.1, ge=0, le=MAX_BACKOFF_JITTER_RATIO)`，
  越界配置在启动时直接报错，不再静默夹紧。
- `.env.example`：新增 `IDCA_LAW_WATCH_BACKOFF_JITTER_RATIO=0.1` 及注释。
- `tests/test_law_watch_alerts.py`：
  - 新增 `test_retry_delay_jitter_is_deterministic_and_bounded`：同种子结果一致、落在 ±10% 内、
    未失败不抖动、失败后不低于原间隔、封顶不可突破、不同种子能打散；
  - 新增 `test_next_attempt_at_jitter_is_stable`：接口层反复计算得到同一时间，等待分钟数落在区间内；
  - `test_next_attempt_and_is_due_follow_backoff` 显式把抖动置 0，继续验证纯倍增与封顶。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/watch.py`、`platform/config.py` |
| 前端页面 | 否 | 「下次检查」直接展示接口返回值，格式不变 |
| 接口 API | 否 | 字段与签名不变，仅 `next_attempt_at` 的数值带偏移 |
| 数据模型/迁移 | 否 | 不落库，无新迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_LAW_WATCH_BACKOFF_JITTER_RATIO`（默认 0.1，合法 0~1/3，0 关闭，越界启动报错） |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 无新增依赖与脚本 |
| 权限/安全 | 否 | 不涉权限与数据可见性 |

## 4. 兼容性与迁移

- `retry_delay_minutes` 的 `jitter_ratio` / `seed` 均为可选关键字参数，旧调用（含
  `domains/assets/backoff.py` 的同类实现）不受影响；
- 默认开启 0.1：失败后的等待在 `[0.9×, 1.1×]` 内偏移，仍不低于来源间隔、不突破
  `IDCA_LAW_WATCH_BACKOFF_MAX_MINUTES`；到达封顶后自封顶值向下偏移到 `[0.9×cap, cap]`，
  避免所有来源都等满上限；希望与旧行为完全一致时设 `0`；
- 比例合法区间为 `0~1/3`：越界配置（如 0.5、负数）在启动时由 pydantic 校验直接报错，
  不会静默夹紧；间隔本身等于封顶的源仍不会打散（退避不允许早于来源间隔）；
- 抖动是确定性的：不改数据库、不改指纹，升级后同一个来源的「下次检查」只会平移一次，
  不会在每次请求间跳动；
- 回滚：revert 提交即可，无需数据回滚。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**436 passed + 6 skipped**（新增 2 条）；
- `tests/test_law_watch.py` + `tests/test_law_watch_alerts.py`：**25 passed**；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_retry_delay_jitter_is_deterministic_and_bounded` | 同种子两次调用相等且落在 216~264（基准 240）；`failures=0` 恒为原间隔；`failures=1` 加 50% 抖动后仍 ≥ 60；封顶 240 时 8 个种子落在 216~240 且至少 2 个不同值；比例 0.5 与 1/3 得到同一结果（夹紧）；开启抖动但无种子抛 `ValueError`；8 个不同种子至少得到 2 个不同值 |
| `test_next_attempt_at_jitter_is_stable` | 同一来源连续两次 `next_attempt_at` 相等；等待分钟数落在 216~264 |
| `test_next_attempt_and_is_due_follow_backoff` | 抖动关闭时仍为「失败 2 次 = 120 分钟」，`is_due` 判定不变（回归） |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API 与 `LawWatchWorker`；
2. `retry_delay_minutes` 恢复为无抖动版本，`next_attempt_at` 回到纯倍增结果；
3. 无需数据库操作；已存数据只有检查时间与失败次数，与新逻辑兼容。

## 7. 遗留与下一步

- 抖动只作用于「失败后的等待」，正常巡检间隔不加抖动；多副本仍会在同一时刻各跑一轮
  巡检（本 CR 未做副本级错峰），长期方案仍是单副本或 cron 脚本调度；
- 抖动按来源 ID 与失败次数派生，来源重建（新 ID）会得到新的偏移；同一来源换地址后
  偏移不变（种子优先取 ID），属可接受行为；
- 数据源同步（`domains/assets/backoff.py`）仍是同一套无抖动实现，如需同步对齐可另开 CR；
- 页面「下次检查」仅展示时间，不显示抖动幅度；如需排查对齐问题，可看 `check_law_sources.py --dry-run`。

## 8. 决策记录

- **抖动用确定性哈希而非随机数**：接口每次请求都会重算 `next_attempt_at`，若用
  `random`，页面上的「下次检查」会在每次刷新时跳动，也无法与巡检实际判定对齐；
  用 `source_id + failures` 作种子既稳定又天然按来源打散；
- **默认 0.1 而非更大**：10% 足以错开同批来源的重试时刻，又不会把 2 的幂退避的
  「越失败越慢」抹平；上限取 1/3，保证相邻失败次数的等待最坏也只是持平
  （`2×(1-r)/(1+r) ≥ 1`），再大就可能「多失败一次反而更早重试」；
- **封顶后向下打散而不是等满上限**：纯 `min(..., cap)` 会让所有到达封顶的来源重新对齐到
  同一时刻，抖动形同虚设；改为自封顶值向下偏移，既保留打散又不突破上限。
  封顶段的偏移按失败次数派生、不同次数间可能有小幅回落，但都落在 `[cap×(1-r), cap]`；
- **保持 `retry_delay_minutes` 默认无抖动**：纯函数保持可预测，抖动由调用方按配置传入，
  测试与脚本仍可复现固定值；
- **只做退避抖动、不做副本错峰**：副本错峰需要选主或共享锁，属于部署层问题，
  与本条「打散重试时刻」的目标不同，先不引入更多状态。
