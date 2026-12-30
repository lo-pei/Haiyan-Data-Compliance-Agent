# CR-20261231-006 · 代码审核余量清理：test-knowledge-lib 类型检查与 Fake IndexedDB/FS 保真度

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-006 |
| 项目版本 | v0.407.2 → v0.407.3 |
| 变更类型 | fix / test（审核报告 medium 6 条：#36 类型检查缺失、#37–#41 Fake IndexedDB/FS 保真度；无生产代码/API/数据模型/迁移变化） |
| 日期 | 2026-12-31 |
| 责任人 | A（前端与桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-002（test-knowledge-lib 隐私哨兵改造）、CR-20261231-004（审核余量低风险清理）、CR-20261231-005（前批预览动画清理），审核报告 medium #36/#37/#38/#39/#40/#41 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

`apps/web/scripts/test-knowledge-lib.mjs` 是知识库纯库与本地适配层的无浏览器自测（此前 30 组用例）。审核报告指出其测试替身与入口存在 6 条 medium 质量缺陷：

| 编号 | 位置 | 原问题 | 处置 |
| --- | --- | --- | --- |
| medium #36 | 转译入口 | `ts.transpileModule` + `isolatedModules` 只转译不做类型检查，`knowledge.ts` / `knowledgeLocal.ts` 的类型回归无法被发现 | 新增 `typeCheckSources()`：用 TypeScript Compiler API 按 `tsconfig.json` 选项对两文件执行 `getPreEmitDiagnostics`，有诊断即带 `文件:行:列` 报错退出；通过后再 `transpileModule` |
| medium #37 | `createFakeFs` 的 `createWritable().write` | 非字符串统一 `String(data)`，写入 `Uint8Array` / `ArrayBuffer` / `Blob` 会被静默损坏成 `[object ...]` | 按真实 API 支持 `string`、`Blob`、`ArrayBuffer`、`ArrayBufferView`（UTF-8 解码）；未知类型抛 `TypeError`，不再静默转换 |
| medium #38 | Fake IndexedDB `makeRequest` / `open` | `exec()` 抛错与 `onsuccess` / `onupgradeneeded` 回调抛错共用同一 `try/catch`，被测代码回调异常被误当成请求失败并转调 `onerror` | `makeRequest` 只包裹 `exec()`；`onsuccess` 回调在 `try` 外执行，异常直接暴露；`open` 的升级/成功回调同样不再被吞进 `onerror` |
| medium #39 | Fake IndexedDB `get` / `getAll` / `put` | 用 `{ ...value }` 浅拷贝，嵌套 `tags` / `links` 数组仍共享引用，修改返回值会污染存储 | 新增 `cloneRecord`（数组/普通对象深拷贝、循环引用用 `WeakMap` 兜底、`FileSystemHandle` 等非普通对象按引用保留），`put` 写入与 `get`/`getAll` 读取统一使用 |
| medium #40 | Fake IndexedDB `objectStoreNames` | `length` 硬编码 `0`，与 `contains` 矛盾，依赖 `length` 降级路径的实现会误判 | `length` 返回实际 store 数，并补 `item(index)`；`contains`/`length`/`item` 共用同一 map |
| medium #41 | Fake IndexedDB `open` | 仅数据库不存在时触发 `onupgradeneeded`；已有库以更高版本重开不升级，低于当前版本也不报错 | 记录/更新 `db.version`：更高版本更新版本号并触发 `onupgradeneeded`（事件带 `oldVersion`/`newVersion`），更低版本走 `onerror` 报 `VersionError`，同版本不重复升级 |

同时新增一组「Fake IndexedDB / File System 保真度」自测，直接断言上述深拷贝、store 数量、版本升级/Lower VersionError 与二进制写入行为；测试组数由 30 增至 31。

**范围边界**：仅修改 `apps/web/scripts/test-knowledge-lib.mjs`；不改 `knowledge.ts` / `knowledgeLocal.ts` / 页面 / 接口 / 后端 / 迁移（head 仍 `0099`）。不再本批处理 medium #42（本地适配层用例仍共享同一可变 fixture，需重排用例初始化与依赖，另行处理）。

## 2. 实现

- 新增 `typeCheckSources()`：读取 `apps/web/tsconfig.json`（`parseJsonConfigFileContent`），对 `src/lib/knowledge.ts` 与 `src/lib/knowledgeLocal.ts` 创建 Program（继承 tsconfig 的 `strict` / `lib` / `paths` 等，`noEmit: true`、`incremental: false`），用 `ts.getPreEmitDiagnostics` 收集诊断；失败时抛出含相对路径、行列与错误信息的异常；脚本启动时先 `typeCheckSources()` 再 `compileToTmp`。
- `createFakeFs().FileHandle.createWritable().write`：按类型分支处理字符串、`Blob.text()`、`ArrayBuffer` 与 `ArrayBufferView`（`Buffer.from(buffer, offset, length).toString("utf8")`）；其他类型抛 `TypeError`。
- `createFakeIndexedDB().cloneRecord`：深拷贝数组与普通对象，非普通原型对象（Fake 目录/文件句柄）保持引用，`WeakMap` 处理循环引用；`get`/`getAll`/`put` 全部改用它。
- `makeRequest`：`exec()` 的错误仍写 `request.error` 并触发 `onerror`；`onsuccess` 在 `exec` 成功分支之外调用，回调抛错不被转为请求失败。
- `open`：按 `db.version` 比较决定新建/升级/同版本/版本过低；升级事件补充 `oldVersion`/`newVersion`；回调异常不再被包进 `onerror`。
- `FakeDb.objectStoreNames`：`length` 取 `stores.size`，新增 `item(index)`；`contains` 绑定同一 `stores` 引用。
- 新增测试「Fake IndexedDB / File System 保真度：深拷贝、store 数量、版本升级与写入类型」（独立创建 Fake IndexedDB/Fake FS，不依赖或污染本地适配层共享 fixture）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是（仅测试脚本） | `apps/web/scripts/test-knowledge-lib.mjs` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无；保留 CR-20261227-002 的网络哨兵（fetch/XHR/WebSocket/sendBeacon 在加载被测模块前安装） |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 脚本运行方式不变（`cd apps/web && node scripts/test-knowledge-lib.mjs`）；启动阶段新增一次按 tsconfig 的文件级类型检查，依赖项目已有的 `typescript` devDependency，不新增包。
- Fake File System 写入从「任意值 String 化」变为「合法类型正确写入、非法类型抛 TypeError」；当前被测适配层只写字符串，行为不变。
- Fake IndexedDB 读写从浅拷贝变为深拷贝（句柄按引用保留）；现有适配层记录为扁平/嵌套普通对象 + 目录句柄，读写语义不变；既有 30 组用例全部通过，新增 1 组保真度用例。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 知识库自测 | `cd apps/web && node scripts/test-knowledge-lib.mjs` | **31/31 组测试通过，0 组失败**（含新增保真度用例；启动阶段类型检查通过） |
| 脚本语法 | `node --check apps/web/scripts/test-knowledge-lib.mjs` | 通过 |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.3、head 0099） |

未覆盖：未做 `test-knowledge-lib.mjs` 的类型回归负向演示（如故意引入类型错误验证脚本报错）；未跑后端测试（本批无 Python 改动）。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/scripts/test-knowledge-lib.mjs`。
2. 版本与记录：三处版本号回退到 `0.407.2`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/代码审核报告-20261227.md` 进度行与 `docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 26 / low 约 24（估算值）。本文件仍余 medium #42（本地适配层用例共享同一可变 fixture：fake IndexedDB / `window` / `pickerState` / 预置 `vaultRoot`，用例失败可能污染后续状态）；如要重构需把顺序依赖改成每用例独立建库/建目录。
- 下一批建议：`apps/web/scripts/knowledge-hub-e2e.mjs` 的契约常量与形式化断言（medium #22–#25），或 `test-knowledge-lib.mjs` 用例隔离（#42）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境；`alembic upgrade head --sql` 在 `0060_audit_log_trace_id` 的离线脚本问题仍待处理。

## 8. 决策记录

1. **类型检查用 Compiler API 而非在脚本里调用 `npx tsc --noEmit`**：子进程启动慢且依赖 PATH/npx；Compiler API 直接复用项目 `typescript` 与 tsconfig 选项，仅检查这两个库文件，失败时给出行列定位，也能在 CI/本地同样运行。
2. **深拷贝保留非普通原型对象引用**：`VaultRecord` 内含 Fake 目录句柄（类实例，带方法），若用 `structuredClone` 会丢失原型与方法；按 IndexedDB 结构化克隆的语义，数组/普通数据深拷贝、宿主句柄按引用保留，既修复嵌套数组共享又不破坏适配层权限测试。
3. **`open` 低版本报 `VersionError` 而非静默成功**：与浏览器行为一致，避免未来适配层版本升级逻辑写错时被 Fake 掩盖；高版本升级事件补充 `oldVersion`/`newVersion` 便于断言迁移路径。
4. **回调异常不转成请求错误**：`onsuccess`/`onupgradeneeded` 里抛错代表被测代码或测试断言失败，若被吞进 `onerror` 会变成误导性失败或静默通过；保持请求执行错误与回调错误边界清晰。
5. **新增独立保真度用例而不改造现有 30 组用例**：本批聚焦替身保真度与类型检查指令最小化风险；#42 的共享 fixture 隔离涉及大量用例依赖重排，单独排期处理。
