# CR-20261204-140 · 数据源同步失败退避加入确定性抖动

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-140 |
| 项目版本 | v0.102.0 → v0.103.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（数据源同步） |
| 关联里程碑 | M2 试点准备（多源长期同步稳定性） |
| 关联 CR | CR-20261204-139（法规来源退避抖动，同一套算法） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

数据源定时同步失败后按 `interval × 2^(n-1)` 退避（CR-94）。与 CR-139 前的法规来源一样，
退避是纯函数：同一间隔、同一失败次数的数据源算出的下次同步时间完全相同。实际部署里常见：

1. 数据库维护窗口或网络抖动会让一批数据源在同一轮巡检中同时失败，之后每次都按相同间隔
   一起重试，对远端数据库形成周期性突发；
2. 多副本并行时，同一批数据源在每个副本上的到期时刻也完全一致，重复同步更集中。

本条把 CR-139 的确定性抖动同步到数据源同步退避：同一源、同一失败次数始终得到同一偏移，
既能打散时间，又保持「可复现、可对账」——接口展示的 `next_attempt_at` 不会每次刷新就变。

## 2. 变更内容

- `domains/assets/backoff.py`：
  - 新增常量 `MAX_JITTER_RATIO = 1/3`（取自 `platform.config.MAX_BACKOFF_JITTER_RATIO`）：
    再大时相邻失败次数的等待可能反而变短（最坏比值 `2×(1-r)/(1+r) < 1`），
    破坏「越失败越慢」的倍增退避；
  - 新增 `_jitter_offset(seed)` 与 `_jitter_factor(seed, ratio)`：用 SHA-256(seed) 前 8 字节
    映射到 `[0,1)`，换算为 `[1-ratio, 1+ratio]` 的倍率；
  - `retry_delay_minutes` 新增关键字参数 `jitter_ratio`（默认 0，保持旧行为）与 `seed`（默认空）：
    抖动只作用于 `failures > 0` 的等待；未到封顶时上下浮动，到封顶后改为自封顶值向下偏移
    （`[cap×(1-r), cap]`），全程不低于源间隔、不突破封顶；开启抖动但不给 `seed` 直接
    `ValueError`，避免所有源静默得到同一偏移；
  - `next_attempt_at` 读取 `IDCA_ASSET_SYNC_BACKOFF_JITTER_RATIO`，种子取
    `f"{source.id or ''}:{failures}"`——同一源同一失败次数恒定，`is_due` 与接口反复读取结果一致；
  - 模块 docstring 补抖动说明。
- `platform/config.py`：新增
  `asset_sync_backoff_jitter_ratio: float = Field(default=0.1, ge=0, le=MAX_BACKOFF_JITTER_RATIO)`，
  越界配置在启动时直接报错。
- `.env.example`：新增 `IDCA_ASSET_SYNC_BACKOFF_JITTER_RATIO=0.1` 及注释。
- `tests/test_sync_backoff.py`：
  - 新增 `test_retry_delay_jitter_is_deterministic_and_bounded`：同种子结果一致且落在
    108~132（基准 120）；未失败不抖动；封顶 120 时 8 个种子落在 108~120 且至少 2 个不同值；
  - 新增 `test_next_attempt_at_jitter_is_stable`：反复计算得到同一时间，等待分钟数落在区间内；
  - `test_is_due_waits_for_backoff_after_repeated_failures` 显式把抖动置 0，继续验证纯倍增与封顶。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/assets/backoff.py`、`platform/config.py` |
| 前端页面 | 否 | 「下次重试」直接展示接口返回值，格式不变 |
| 接口 API | 否 | 字段与签名不变，仅 `next_attempt_at` 的数值带偏移 |
| 数据模型/迁移 | 否 | 不落库，无新迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_ASSET_SYNC_BACKOFF_JITTER_RATIO`（默认 0.1，合法 0~1/3，0 关闭，越界启动报错） |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 无新增依赖与脚本 |
| 权限/安全 | 否 | 不涉权限与数据可见性 |

## 4. 兼容性与迁移

- `retry_delay_minutes` 的 `jitter_ratio` / `seed` 均为可选关键字参数，默认 0 与旧行为一致；
  开启抖动由 `next_attempt_at` 按配置传入，纯函数仍可复现固定值；
- 默认开启 0.1：失败后的等待在 `[0.9×, 1.1×]` 内偏移，仍不低于源间隔、不突破
  `IDCA_ASSET_SYNC_BACKOFF_MAX_MINUTES`；到达封顶后自封顶值向下偏移到 `[0.9×cap, cap]`；
  希望与旧行为完全一致时设 `0`；
- 比例合法区间为 `0~1/3`：越界配置在启动时由 pydantic 校验直接报错，不会静默夹紧；
  间隔本身等于封顶的源仍不会打散（退避不允许早于源间隔）；
- 抖动是确定性的：不改数据库，升级后同一个源的「下次同步」只会平移一次，不会每次请求跳动；
- 回滚：revert 提交即可，无需数据回滚。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**438 passed + 6 skipped**（新增 2 条）；
- `tests/test_sync_backoff.py`：**5 passed**；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无新迁移）。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_retry_delay_jitter_is_deterministic_and_bounded` | 同种子两次调用相等且落在 108~132（基准 120）；封顶 120 时 8 个种子落在 108~120 且至少 2 个不同值；`failures=0` 恒为原间隔 |
| `test_next_attempt_at_jitter_is_stable` | 同一源连续两次 `next_attempt_at` 相等；等待分钟数落在 108~132 |
| `test_is_due_waits_for_backoff_after_repeated_failures` | 抖动关闭时仍为「失败 2 次 = 60 分钟、失败 3 次 = 120 分钟」，`is_due` 判定不变（回归） |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API 与 `AssetSyncWorker`；
2. `retry_delay_minutes` 恢复为无抖动版本，`next_attempt_at` 回到纯倍增结果；
3. 无需数据库操作；已存数据只有尝试时间与失败次数，与新逻辑兼容。

## 7. 遗留与下一步

- 抖动只作用于「失败后的等待」，正常同步间隔不加抖动；多副本仍会在同一时刻各跑一轮巡检
  （未做副本级错峰），长期方案仍是单副本或 cron 脚本调度；
- 抖动按源 ID 与失败次数派生，源重建（新 ID）会得到新的偏移；同一源修改 `sync_interval_minutes`
  不改变失败次数与 ID，偏移不变，属可接受行为；
- 法规来源（`domains/law/watch.py`）与数据源（`domains/assets/backoff.py`）各有一份同样的
  抖动实现，暂未抽公共模块；审查队列（`review_jobs`）与通知重投的退避仍无抖动；
- 封顶段的偏移按失败次数派生，不同失败次数之间可能有小幅回落（都落在 `[cap×(1-r), cap]`），
  不在页面展示抖动幅度。

## 8. 决策记录

- **复用 CR-139 的算法与默认值**：同一套 SHA-256 确定性偏移、同一上限 1/3、同一默认 0.1，
  两个巡检面的行为一致，运维只需理解一种退避模型；没有直接 import `domains/law/watch.py`
  的私有函数，避免资产域反向依赖法规域，先接受这份小重复；
- **默认开启 0.1**：与法规来源保持一致；10% 足以错开同批源的重试时刻，又不会把倍增退避的
  「越失败越慢」抹平；
- **封顶后向下打散而不是等满上限**：纯 `min(..., cap)` 会让所有到达封顶的源重新对齐到同一时刻，
  抖动形同虚设；改为自封顶值向下偏移，既保留打散又不突破上限；
- **开启抖动必须提供种子**：CR-139 修复时同款加固，避免未来调用方漏传 seed 导致所有源
  静默得到同一偏移；
- **比例越界启动报错**：由 pydantic `Field(ge=0, le=1/3)` 校验，比静默夹紧更容易发现配置错误。