# CR-20261231-008 · 代码审核余量清理：test-knowledge-lib 本地 fixture 工厂化与失败后重建

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-008 |
| 项目版本 | v0.407.4 → v0.407.5 |
| 变更类型 | test（审核报告 medium 1 条：#42 本地适配层用例共享可变 fixture；无生产代码/接口/数据模型/迁移变化） |
| 日期 | 2026-12-31 |
| 责任人 | A（前端与桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-002（test-knowledge-lib 网络哨兵）、CR-20261231-006（同文件类型检查与替身保真度），审核报告 medium #42 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

`apps/web/scripts/test-knowledge-lib.mjs` 的本地适配层用例（`knowledgeLocal.ts`）共用一份可变 fixture：一个 fake IndexedDB、一个 `window.showDirectoryPicker`（`pickerState`）、一个预置 `vaultRoot`，以及由首个用例创建的 `baseA` / `rootA`。审核报告 medium #42 指出：任一用例中途失败，脏状态会带到后续用例，产生级联失败与执行顺序依赖，失败报告难以定位真实问题。

本批把 fixture 的构建收敛为显式入口，并让运行器在用例失败后自动重建基线：

| 处置 | 说明 |
| --- | --- |
| fixture 安装入口化 | 新增 `installFakeIndexedDb()` / `installFakeWindow()` / `resetPickerState()`，替代原先的顶层一次性赋值；`pickerState` 仍是同一对象引用，`globalThis.window` 与 `globalThis.indexedDB` 可按需重装 |
| 预置文件夹工厂化 | 12 处 `fsx.write(...)` 抽为 `seedVaultFiles(fs, root)`；`fsx` 与 `vaultRoot` 改为 `let`，可整体重建 |
| 基线重建 | 新增 `rebuildLocalFixture()`：新 fake IndexedDB + 新 fake FS + 重新 `seedVaultFiles` + 重置 picker + 重新登记 `baseA`/`rootA`，恢复到「createLocalBase 用例刚跑完」的基线 |
| 失败隔离 | 运行器记录 `fixtureDirty`，失败后在下一条用例前调用 `rebuildLocalFixture()` 并打印「已重建本地 fixture 基线」；重建自身失败只打印原因，不中断后续用例 |
| 常规防漏 | 未失败时，每条用例开始前重置 `pickerState.mode = "ok"` 与 `pickerState.calls.length = 0`（`root` 仍由各用例按需设置，避免破坏既有语义） |

**范围边界**：仅修改 `apps/web/scripts/test-knowledge-lib.mjs`；不改被测源码 `knowledge.ts` / `knowledgeLocal.ts`、页面、接口、后端与迁移（head 仍 `0099`）。未把每个本地用例改造成完全独立的建库/建目录（改动面与回归风险过大），以「失败即重建 + 常见脏状态按用例清除」实现同等隔离目标。

## 2. 实现

- 顶部安装区：`const fakeIdb` 与 `globalThis.indexedDB` 直接赋值改为 `installFakeIndexedDb()`（内部 `createFakeIndexedDB().idb`）；`window.showDirectoryPicker` 组装改为 `installFakeWindow()`；新增 `resetPickerState()` 清空 `root`/恢复 `mode = "ok"`/清空 `calls`；文件加载时调用 `installFakeIndexedDb()` + `installFakeWindow()` 完成初始安装。
- 预置数据：原 12 次 `fsx.write` 移入 `seedVaultFiles(fs, root)`；`let fsx = createFakeFs()`、`let vaultRoot = fsx.createRoot("我的合规知识库")` 后调用 `seedVaultFiles(fsx, vaultRoot)`。
- 重建：`rebuildLocalFixture()` 依序执行 `installFakeIndexedDb()` → 新 `createFakeFs()` → 新 `createRoot` → `seedVaultFiles` → `resetPickerState()` → 清空 `baseA`/`rootA` → `pickerState.root = vaultRoot` → `L.createLocalBase(USER_A, "我的合规知识库", "本地文件夹模式测试")` → `rootA = vaultRoot`。
- 运行器：`try` 块内新增 `let fixtureDirty = false`；循环开头若 `fixtureDirty` 则 `await rebuildLocalFixture()` 并复位标志，否则重置 `pickerState.mode`/`calls`；`catch` 分支置 `fixtureDirty = true` 后照常记录失败。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是（仅测试脚本） | `apps/web/scripts/test-knowledge-lib.mjs` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 网络哨兵（CR-20261227-002）仍在加载被测模块前安装；fixture 重建不触网 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 运行方式不变（`cd apps/web && node scripts/test-knowledge-lib.mjs`），用例数量与断言内容不变（仍 31 组）。
- 全部用例通过时：行为与改造前一致，仅多出每条用例前的 `pickerState.mode`/`calls` 重置（各用例本就会显式设置所需模式与计数基准）。
- 出现失败时：失败用例之后会重建 fixture，后续用例从干净基线继续，报告可区分「真实失败」与「脏状态连带失败」。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 脚本语法 | `node --check apps/web/scripts/test-knowledge-lib.mjs` | 通过 |
| 正常全量 | `cd apps/web && node scripts/test-knowledge-lib.mjs` | **31/31 组通过，0 组失败** |
| 失败隔离探针 | 复制脚本到临时文件，在 `listLocalBases` 前插入「把 `pickerState.mode` 置为 `notallowed` 后抛错」的探针用例并运行，运行后删除临时文件 | 探针 FAIL → 打印「已重建本地 fixture 基线」→ 其后 31 组全部 ok，汇总 `31/32 组测试通过，1 组失败`（仅探针失败），证明脏状态不再级联 |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.5、head 0099） |

未覆盖：未改造每个本地用例为独立建库（本批采用失败重建策略）；未跑 `knowledge-hub-e2e.mjs`（需 8000/3000 服务与登录态）。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/scripts/test-knowledge-lib.mjs`。
2. 版本与记录：三处版本号回退到 `0.407.4`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/代码审核报告-20261227.md` 进度行与 `docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 22 / low 约 24（估算值）。
- 下一批建议：迁移尾部低风险索引项（low #81/#82/#84–#87），或 `knowledge-hub-e2e.mjs` 的 `waitForTextGone` 等死代码（low #90/#92）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境；`alembic upgrade head --sql` 在 `0060_audit_log_trace_id` 的离线脚本问题仍待处理。

## 8. 决策记录

1. **失败重建而非逐用例独立建库**：31 组用例中大量断言依赖前序用例建立的登记、回收站与限额状态；逐条改为独立建库需重排约两千行用例，回归风险高于收益。失败后重建基线解决了审核的核心问题（失败级联、顺序依赖被掩盖），且不改断言。
2. **`pickerState` 保持同一对象引用**：`globalThis.window.showDirectoryPicker` 闭包与用例里 `pickerState.xxx = ...` 直接写入都依赖对象身份；重建只改字段（`resetPickerState`），不换对象，避免闭包指向旧对象。
3. **重建只重装 IDB 与 FS，不重装 window**：`installFakeWindow()` 内部闭包引用 `pickerState`，重建时 picker 行为由 `resetPickerState()` 恢复即可；`window` 整对象重装交给 `pickLocalDirectory` 用例自行临时替换。
4. **重建失败不中止运行**：重建本身出错时打印原因并继续跑后续用例，避免一个 fixture 问题吞掉整轮测试结果；失败总数仍由断言统计决定。
5. **未失败时只重置 `mode`/`calls`**：`root` 保留了「上一条用例为下一条准备目录」的既有用法，重置它会让若干用例行为变化；`mode` 与调用记录是最容易被遗忘的脏状态，按用例清除成本最低。
