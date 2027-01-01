# CR-20261231-007 · 代码审核余量清理：knowledge-hub-e2e 契约常量同源、空态断言与上传 File 隔离

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-007 |
| 项目版本 | v0.407.3 → v0.407.4 |
| 变更类型 | test / fix（审核报告 medium 3 条：#22 契约常量、#23 空断言、#24 原型污染；同批复核 #25 并收紧旧 IndexedDB 清理为精确 id；无接口/数据模型/迁移变化） |
| 日期 | 2026-12-31 |
| 责任人 | A（前端与桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261228-001（E2E 清理范围与 Cookie 过滤）、CR-20261231-006（测试脚本保真度），审核报告 medium #22/#23/#24/#25 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

`apps/web/scripts/knowledge-hub-e2e.mjs` 是知识库本地优先工作区的真实浏览器端到端验收脚本（129 项）。审核报告余下 3 条 medium 位于其中，本批处理并复核第 4 条：

| 编号 | 位置 | 原问题 | 处置 |
| --- | --- | --- | --- |
| medium #22 | 导入上限 100、`engine === "local-extractive"`、`prompt_version === "local-rag-v1"`、降级文案 | E2E 脚本手写一份与应用源码重复的契约常量，源码改动后测试仍按旧值断言、无法发现漂移 | E2E 启动时用 TypeScript 将 `src/lib/knowledge.ts` 转译为 CJS 并在隔离函数内求值，使用其中的 `MAX_IMPORT_NOTES`、`LOCAL_ASK_ENGINE`、`LOCAL_ASK_PROMPT_VERSION`、`LOCAL_ASK_DEGRADED_REASON`；`knowledge.ts` 新增导出 `LOCAL_ASK_ENGINE` 并用于本地问答结果，`KnowledgeHub.tsx` 改用该常量与 `LOCAL_ASK_PROMPT_VERSION` |
| medium #23 | 别名搜索 `check(..., true)`、无匹配搜索 `check(..., true)` | 真正的断言在上一行 `waitForFunction` 里，`check` 恒真；结果报告里无法区分实际条件是否成立 | 在 `waitForFunction` 后分别采集搜索结果行与笔记面板文本，把真实条件写入 `check` 并在失败时输出截断详情 |
| medium #24 | 文件夹导入的 `File.prototype.webkitRelativePath` 补丁 + `window.__idcaE2eRel` | 修改原型链并在页面全局挂映射，违反原型链安全并可能污染后续测试 | 只在每个新建 `File` 实例上 `Object.defineProperty(file, "webkitRelativePath", { value: item.rel })`；不改 `File.prototype`、不写 `window` 全局；DataTransfer 仍直接构造文件夹上传 FileList |
| medium #25（复核） | `cleanupTestData` 删除范围与错误处理 | 旧版按名称含 `STAMP` 删除分知识库并静默吞错 | 已在 CR-20261228-001 改为按 `createdBaseIds`/`createdBaseDirs` 清理并汇总失败；本批复核通过，并进一步把旧 IndexedDB 清理从「按 STAMP 匹配 id/name/folder_name」收紧为精确 `createdIdbIds` 集合（`LEGACY_OLD_ID` + 本次从浏览器读取到的旧登记 id） |

**范围边界**：修改 E2E 脚本与前端共享常量（`knowledge.ts`、`KnowledgeHub.tsx`），不改接口/后端/数据模型/迁移（head 仍 `0099`）；不新增前端依赖（复用已有 `typescript` devDependency）。

## 2. 实现

- `apps/web/src/lib/knowledge.ts`：新增 `export const LOCAL_ASK_ENGINE = "local-extractive";`（与后端 `contracts.py` 的 `LOCAL_ASK_ENGINE` 对齐）；`buildLocalAskResult` 的 insufficient/answered 两条返回改用该常量，值不变。
- `apps/web/src/components/KnowledgeHub.tsx`：从 `@/lib/knowledge` 引入 `LOCAL_ASK_ENGINE`、`LOCAL_ASK_PROMPT_VERSION`；`engineLabel` 判断与问答结果卡 `prompt_version` 默认展示改用常量，界面行为不变。
- `apps/web/scripts/knowledge-hub-e2e.mjs`：
  - 新增 `loadKnowledgeContract()`：`createRequire` 加载 `apps/web/node_modules/typescript`，`fs.readFileSync` 读取 `knowledge.ts`，`ts.transpileModule` 后通过 `new Function("exports", "require", "module", ...)` 求值并返回导出对象；`require` 桩只会在出现运行时 `require` 时抛错。脚本顶层得到 `K`。
  - `GET workspace/meta` 契约检查 `meta.limits.max_import_notes === K.MAX_IMPORT_NOTES`，详情补充 `max_import_notes`。
  - ask 契约检查全部改用 `K.LOCAL_ASK_ENGINE` / `K.LOCAL_ASK_PROMPT_VERSION` / `K.LOCAL_ASK_DEGRADED_REASON`；结果卡 DOM 检查 engine 属性、engine 标识、降级文案同样使用常量；无命中 insufficient 检查使用 `K.LOCAL_ASK_ENGINE`。
  - 别名搜索：`waitForFunction` 后读取 `[data-testid="search-result-row"]` 的 `title`/`text` 数组，断言非空且全部命中 `NOTE1`；失败详情输出截断 JSON。
  - 无匹配搜索：读取 `notes-panel` 文本并断言含「没有找到匹配」，失败详情输出前 180 字。
  - 文件夹导入：删除 `window.__idcaE2eRel` 与 `File.prototype` 补丁，改为对每个 `File` 实例定义 `webkitRelativePath` 自有属性（`configurable`/`enumerable`，值取 `item.rel`）。
  - 清理：新增 `createdIdbIds = new Set([LEGACY_OLD_ID])`，在「选择其他旧文件夹」登记后把 `legacyIndexedDbIds()` 捕获到的 id 全部加入；`cleanupTestData` 传给页面的参数由 `STAMP` 改为 `Array.from(createdIdbIds)`，`vaults` 记录仅按精确 `ids.includes(record.id)` 删除；`finalIdsLeft` 同时按该集合与 STAMP 兜底检查。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/scripts/knowledge-hub-e2e.mjs`、`apps/web/src/lib/knowledge.ts`、`apps/web/src/components/KnowledgeHub.tsx` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | E2E 不再修改 `File.prototype` 或向页面 `window` 挂全局；清理范围收紧为精确 id |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- `knowledge.ts` 导出新增常量、`buildLocalAskResult` 返回值不变；`KnowledgeHub.tsx` 仅替换等值常量引用，渲染与 API 请求不变。
- E2E 运行方式不变；启动时多读取一个 `knowledge.ts` 文件做转译（耗时毫秒级），依赖项目已有 `typescript` 包；要求该文件保持无运行时 import（当前满足，若未来引入 import，`require` 桩会明确报错提醒改 loader）。
- 清理逻辑从「STAMP 模糊匹配 IndexedDB」改为「精确记录的 id 集合」；本次 E2E 正常路径下这些记录已由应用在导入成功后移除，清理变为幂等空操作。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| E2E 语法 | `node --check apps/web/scripts/knowledge-hub-e2e.mjs` | 通过 |
| 契约加载器 | 临时 Node 脚本按同一 `ts.transpileModule` + `new Function` 方式加载 `knowledge.ts` | 输出 `{"max_import_notes":100,"engine":"local-extractive","prompt_version":"local-rag-v1","degraded_reason":"本地知识库仅在本机检索，不调用云端模型"}`，与后端/界面契约一致 |
| File 实例自有属性 | Headless Chrome 页面内用 `DataTransfer` 添加带自有 `webkitRelativePath` 的 `File` 后赋给 `<input type=file>` | `sameInstance=true`、`ownProp=true`，路径读回 `法规汇编/办法解读.md` |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 知识库自测 | `node apps/web/scripts/test-knowledge-lib.mjs` | **31/31 通过**（`knowledge.ts` 常量改动未破坏纯库/本地适配层） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.4、head 0099） |

未覆盖：未启动 8000 后端 + 3000 前端 + 登录态重跑完整 129 项 E2E（本批只做语法、加载器、浏览器 File 行为与静态类型检查）；未在真实页面验证空态文字/搜索结果行在无头浏览器中的断言稳定性。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/scripts/knowledge-hub-e2e.mjs apps/web/src/lib/knowledge.ts apps/web/src/components/KnowledgeHub.tsx`。
2. 版本与记录：三处版本号回退到 `0.407.3`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/代码审核报告-20261227.md` 进度行与 `docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 23 / low 约 24（估算值）。本文件余低风险项：`knowledge-hub-e2e.mjs` 的 `waitForTextGone` / `selectBaseById` 死代码（low #90/#92）等，可随后续清理。
- 下一批建议：`test-knowledge-lib.mjs` 本地适配层用例隔离（medium #42：当前仍共享 fake IndexedDB/`window`/`pickerState`/`vaultRoot`），或迁移尾部低风险索引项（low #81/#82/#84–#87）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境；`alembic upgrade head --sql` 在 `0060_audit_log_trace_id` 的离线脚本问题仍待处理。

## 8. 决策记录

1. **契约值从 `knowledge.ts` 转译加载而非再建 JSON 契约文件**：前端源码已经是导入上限与本地问答常量的事实来源；E2E 只加一个轻量 loader，不新建需双向维护的跨语言文件。后端值若与前端漂移，现有 E2E 对 `meta` / ask 响应的断言会直接发现。
2. **`LOCAL_ASK_ENGINE` 由前端导出并与后端同名常量对齐**：原先 engine 字符串散落在 `knowledge.ts` 返回、`KnowledgeHub.tsx` 判断与 E2E 断言三处；集中到常量后，E2E 引用源码、界面引用常量，减少再次漂移。
3. **`File` 实例自有属性代替原型补丁**：实测 Chromium 中 `DataTransfer.items.add(file)` 保留同一 `File` 实例及其自有 `webkitRelativePath`；无需改全局原型或挂 `window` 映射，测试结束也不需要恢复全局状态。
4. **空态断言改为采集后断言**：`waitForFunction` 只负责等待异步渲染，`check` 负责记录可审计的通过/失败条目；两者职责分离后，失败报告能直接看到最终 DOM 文本/结果行。
5. **IndexedDB 清理改为精确 id 集合**：与 CR-20261228-001 对分知识库的清理口径一致；`STAMP` 仅作为最终残留检查的兜底，不再作为删除依据。
