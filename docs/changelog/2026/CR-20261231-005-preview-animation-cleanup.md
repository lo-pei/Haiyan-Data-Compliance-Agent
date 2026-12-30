# CR-20261231-005 · 代码审核余量清理：预览动画 reduced-motion、定时器清理与离屏暂停、泡沫索引拆分

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-005 |
| 项目版本 | v0.407.1 → v0.407.2 |
| 变更类型 | fix / perf（审核报告 medium 5 条：性能 2 / 可访问性与维护性 3；无 API/数据模型/迁移变化） |
| 日期 | 2026-12-31 |
| 责任人 | A（前端与桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-002（V5 设计稿停帧与 reduced-motion）、CR-20261231-004（前批审核余量），审核报告 medium #17/#18/#19/#20/#21 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核报告余量转向启动/关闭预览静态页的动画与可访问性，本批处理 5 条 medium：

| 编号 | 位置 | 原问题 | 处置 |
| --- | --- | --- | --- |
| medium #17 | `apps/web/public/shutdown-preview.html` | 常驻 iframe 中 `preview-page-warp` 等无限动画持续运行，滚出视口或标签隐藏仍耗 CPU/GPU | 新增 `.preview-paused` 暂停规则；脚本用 `visibilitychange` 与父页面 `IntersectionObserver`（观察同源 iframe 元素）切换 class |
| medium #18 | `apps/web/public/shutdown-preview.html` | 三条无限动画（warp/veil/ring/…）未处理 `prefers-reduced-motion: reduce` | 新增媒体查询：关闭全部动画，保留静态页面画面（`.page` 可见，`.veil/.ring/.spark` 透明） |
| medium #19 | `apps/web/public/splash-preview.html` | iframe `title=""`，屏幕阅读器无可访问名称 | 改为 `title="开机动画预览"` |
| medium #20 | `apps/web/public/splash-preview.html` | `setInterval` 句柄未保存/清理，预览隐藏、卸载或 reduced-motion 时仍持续重载 iframe | 改为 IIFE：保存并清理定时器（`pagehide`/`beforeunload`/标签隐藏）；`prefers-reduced-motion` 下不循环并监听偏好变化 |
| medium #21 | `apps/web/public/splash-wave.html` | 泡沫柔光缓冲用 `foamData.data[k - 4 … k - 1]` 从遮罩偏移反推，两个缓冲索引耦合 | 循环中拆出独立 `fk` 索引顺序写入 4 个通道 |

同链路补齐（非新增审核条目）：`apps/web/public/splash-wave.html` 作为预览与开屏共用的公共运行版，仍是无条件 `requestAnimationFrame(draw)` 且无 reduced-motion；本批对齐 CR-20261227-002 在 `docs/design/splash/V5-像素浪花动画页.html` 已做的处理——播完（`p===1`）停止调度、`prefers-reduced-motion` 直接渲染静态终帧、resize 清空后补一帧终帧。

**范围边界**：只改 `apps/web/public/` 下 3 个静态 HTML 的内联 CSS/JS；不改 React 组件、接口、模型、迁移（head 仍 `0099`）；不改桌面壳。

## 2. 实现

- `apps/web/public/shutdown-preview.html`：
  - CSS 新增 `@media (prefers-reduced-motion: reduce)`：`.page/.veil/.ring/.spark` `animation: none`；`.page` 固定 `opacity: 1`、`transform: none`、`filter: none`、`border-radius: 6px`；`.veil/.ring/.spark` `opacity: 0`。
  - CSS 新增 `.preview-paused` 下的 4 个选择器 `animation-play-state: paused`。
  - 脚本：`visibilitychange` 时根据 `document.hidden` 与 `inView` 切换 `html.preview-paused`；同源嵌入时用父页面 `IntersectionObserver` 观察 `window.frameElement`（滚出设置面板可视区即暂停），独立打开时观察 `.stage`；访问父页面受限时 `try/catch` 回落为仅按页面可见性暂停。
- `apps/web/public/splash-preview.html`：
  - 内层 iframe 补 `title="开机动画预览"`。
  - 内联脚本改为 IIFE：`timer` 初始 `null`，`sync()` 在 `prefers-reduced-motion: reduce` 或 `document.hidden` 时调用 `stop()`（`clearInterval` 并置空），否则仅在无定时器时创建 5300ms 定时器重载 `splash-wave.html?t=<timestamp>`；监听 `visibilitychange`、`pagehide`、`beforeunload` 及 reduced-motion `change`（含旧式 `addListener` 回退）。
- `apps/web/public/splash-wave.html`：
  - 顶部新增 `REDUCE_MOTION`（`matchMedia('(prefers-reduced-motion: reduce)').matches`），`start` 在减少动态时提前 `DURATION * 1000`，并新增 `isFinished()`。
  - `draw()` 末尾由无条件 `requestAnimationFrame(draw)` 改为 `if (p < 1) requestAnimationFrame(draw);`。
  - `resize` 监听改为回调：先 `resize()`，若 `isFinished()` 再 `draw()` 补终帧。
  - 调和循环新增 `let fk = 0;`，泡沫柔光四通道改用 `foamData.data[fk++]` 写入，不再依赖遮罩索引 `k`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/public/shutdown-preview.html`、`apps/web/public/splash-preview.html`、`apps/web/public/splash-wave.html` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 仅同源父页面 `IntersectionObserver` 访问，失败静默回退；无新数据访问 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 正常（无 reduced-motion）浏览器：关机预览动画、开关与时长不变；仅在标签隐藏或滚出可视区暂停，恢复可见后从暂停处继续（`animation-play-state` 语义）。
- 开启系统「减少动态效果」：关机预览为静态页面卡片无动画；开机动画（开屏与预览）直接显示白色终帧，不逐帧播放；`splash-preview.html` 不自动循环重载，若用户在页面打开期间关闭该偏好会开始循环。
- `splash-wave.html` 播完 5s 后停在最终画面（此前仍在逐帧重算同一画面），外层 `AppSplash` 仍按既有 `BOOT_MS=5000` 卸载；预览 iframe 仍按 5.3s 间隔重载以重新播放。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 内联脚本语法 | 提取 3 个 HTML 的 `<script>` 写入临时文件后逐个 `node --check` | 3/3 通过 |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 静态核对 | 人工核对 CSS 媒体查询、`.preview-paused` 选择器、`fk` 写入次数与循环格数、`p < 1` 停帧条件 | 通过 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.2、head 0099） |

未覆盖：未在浏览器中目视验证 `prefers-reduced-motion` 模拟、标签隐藏/滚动离屏暂停与恢复、5.3s 循环重载及开屏 5s 停帧（本批仅静态检查与语法检查）；建议后续用真实浏览器 DevTools 的 Rendering → Emulate CSS media feature 抽查。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/public/shutdown-preview.html apps/web/public/splash-preview.html apps/web/public/splash-wave.html`。
2. 版本与记录：三处版本号回退到 `0.407.1`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/代码审核报告-20261227.md` 进度行与 `docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 32 / low 约 24（估算值，含 `test-knowledge-lib.mjs` Fake IndexedDB 保真度、`knowledge-hub-e2e.mjs` 契约常量/形式化断言、迁移尾部索引与模型注解等）。
- 建议下一批：`test-knowledge-lib.mjs` Fake IndexedDB 保真度（medium #36–#41）或 `knowledge-hub-e2e.mjs` 契约常量与断言（medium #22–#25）；随后迁移尾部索引 low 项。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境；`alembic upgrade head --sql` 在 `0060_audit_log_trace_id` 的离线脚本问题仍待处理。

## 8. 决策记录

1. **预览暂停采用「父页面 IntersectionObserver + visibilitychange」而非卸载 iframe**：设置页需要保留预览状态与滚动位置；暂停 CSS 动画即可避免滚出可视区后空转，且同源访问失败时自动退回可见性暂停，不依赖跨域能力。
2. **reduced-motion 静态画面选择「初始页面卡片」而非最终黑屏**：关机动画终帧为全黑/消失；停止动画后若保留终帧会只剩黑底，改为 `.page` 静态可见、光效透明，用户仍能看清预览内容。
3. **开机动画 reduced-motion 采用静态终帧以对齐既有设计稿**：CR-20261227-002 已在 V5 设计稿采用 `start` 偏移渲染终帧；公共运行版沿用同一实现，保持设计稿与运行版一致，且 `AppSplash` 对 reduced-motion 仍走 240ms 极短开屏，不会出现突兀白屏。
4. **`splash-preview.html` 在标签隐藏时停止定时器而非仅跳过 tick**：隐藏期间减少无效定时唤醒；恢复可见后重新计时 5.3s，不立即打断当前画面。
5. **`foamData` 拆分 `fk` 索引而非复用 `k - 4`**：避免两个独立缓冲的步长假设耦合，后续增加通道或调整写入顺序时不易错位；写入次数与原逻辑逐格一致（每格 4 通道）。
