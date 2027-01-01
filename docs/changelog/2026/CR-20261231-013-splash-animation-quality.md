# CR-20261231-013 · 开机浪花动画：计时起点、哈希精度、HiDPI、逐帧常量与 resize 节流

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-013 |
| 项目版本 | v0.407.9 → v0.407.10 |
| 变更类型 | fix / perf（审核报告 medium 5 条：#55–#59，落在 `apps/web/public/splash-wave.html` 与设计稿 `docs/design/splash/V5-像素浪花动画页.html`） |
| 日期 | 2026-12-31 |
| 责任人 | A（前端与桌面壳维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261227-002（V5 停帧与 reduced-motion）、CR-20261231-005（预览动画清理），审核报告 medium #55/#56/#57/#58/#59 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核针对开机浪花动画（生产版 `public/splash-wave.html` 与设计稿 V5）提出 5 条 medium，本批在两份文件上同步处置：

| 编号 | 问题 | 处置 |
| --- | --- | --- |
| #55 | `start = performance.now()` 在脚本解析时就取值，而 `resize()` 还要栅格化整张点阵（数百×数百次 `fillRect`），构建耗时被算进 5s 时长，开头几帧被吃掉 | `start` 改为 `let start = 0`，在 `resize()` 之后、首帧 `draw()` 之前赋值（减少动态时仍前置 `DURATION * 1000` 直接渲染终帧） |
| #56 | `(h ^ (h >>> 13)) * 1274126177` 可达约 2^61，超出 JS 双精度 2^53 精确整数范围，低位被截断导致噪声出现规律条纹 | 改用 `Math.imul(h ^ (h >>> 13), 1274126177)` 做 32 位无溢出乘法 |
| #57 | 画布备份存储按 CSS 像素设置，HiDPI 屏上点阵被放大后发虚 | 按 `devicePixelRatio`（上限 2）设置 `canvas.width/height`，`ctx.setTransform(DPR, …)` 保持绘制坐标仍为 CSS 像素；静态点阵层按设备像素绘制，回贴时用 `drawImage(charCanvas, 0, 0, W, H)` |
| #58 | `baseL`、`blueHump`、`whiten`、`cr0…fb0`、`cr…fb`、`elapsed*0.05/0.04` 等都是整帧常量，却在 `cols × rows` 循环内逐格重算（4K 约 33 万格） | 全部提到双重循环之外，循环内只保留与格子相关的计算（`patch`、`foam`、`L`、`m`） |
| #59 | `window.resize` 直接绑定 `resize()`，每次事件同步重建点阵层与三张画布，拖动窗口会连续重建 | 用 `requestAnimationFrame` 合并：`resizePending` 标志保证一帧最多重建一次；已播完仍补一帧终帧 |

**范围边界**：修改 2 个静态 HTML 的内联 CSS/JS；不改 React 组件、接口、后端与迁移（head 仍 `0101_tenant_time_indexes`）。设计稿的结尾仍按原设计渐隐到黑（生产版为冲白），本批不改其艺术效果。

## 2. 实现

- `apps/web/public/splash-wave.html`
  - 顶部：`let start = 0;`；`REDUCE_MOTION` 与 `isFinished()` 保留，注释说明计时起点后移的原因。
  - `hash2()`：乘法改 `Math.imul`，注释记录 2^53 精度问题。
  - 新增模块级 `let DPR = 1;`；`resize()` 内计算 `DPR = min(2, max(1, round(devicePixelRatio || 1)))`，备份存储设为 `W*DPR × H*DPR`，CSS 尺寸仍为 `W × H`，随后 `ctx.setTransform(DPR, 0, 0, DPR, 0, 0)`；点阵层按 `(坐标 * DPR)`、`DOT * DPR` 绘制。
  - `draw()`：字符层改用 `drawImage(charCanvas, 0, 0, W, H)`；整帧常量上提到循环外，并预取 `refreshPatch`、`patchX`、`patchY`。
  - 末尾：`resize` 监听改为 rAF 合并；初始化顺序为 `resize()` → `start = perf.now() - (REDUCE_MOTION ? DURATION*1000 : 0)` → `draw()`。
- `docs/design/splash/V5-像素浪花动画页.html`：同样的 5 处改动（`start` 后移、`Math.imul`、DPR、常量上提、rAF 合并 resize），保持设计稿与生产版实现一致。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/public/splash-wave.html`、`docs/design/splash/V5-像素浪花动画页.html` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 动画时长仍为 5s；由于计时起点后移，用户实际看到的动画更接近完整 5s（此前略短）。
- HiDPI 屏：备份存储最多 2 倍面积（像素数 4 倍），点阵更清晰；上限 2 倍避免 4K + 3x 屏上的显存与填充率压力。
- 减少动态偏好：仍直接渲染静态终帧，且 `start` 前置使 `isFinished()` 立即为真，行为不变。
- `Math.imul` 与 `devicePixelRatio` 在所有目标浏览器（Chromium/Electron、Firefox、Safari 15+）均可用。
- 回滚：`git checkout` 两个 HTML 即可，无数据与接口影响。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 生产版 HiDPI | Puppeteer + Chrome，视口 1280×800 / `deviceScaleFactor: 2` 打开 `public/splash-wave.html` | `canvas` 备份存储 2560×1600、CSS 尺寸 1280×800、`devicePixelRatio = 2`；**无 console error / pageerror** |
| 缩放到 DPR=1 | 视口 800×600、`deviceScaleFactor: 1` | 备份存储 800×600，与 CSS 尺寸一致；无错误 |
| resize 节流生效 | 同上页面视口切到 1024×700 | 备份存储更新为 1024×700，无错误（说明 rAF 合并后仍会重建） |
| 动画推进与终帧 | 视口 900×600 / DPR 2，0.7s 与 5.7s 采样画布中心像素 | 生产版：中间帧 `[1,1,2]`（暗背景）→ 结束 `[255,255,255]`（冲白终帧）；设计稿：结束为黑（其原有结尾）；均无错误 |
| 语法核对 | 两个 HTML 的内联脚本经浏览器执行（上述用例） | 无语法/运行错误 |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.10、head 0101） |

未覆盖：未在真实 HiDPI 显示器上目视比对清晰度差异；未做帧耗时基准（本机无稳定性能采样环境）。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/public/splash-wave.html "docs/design/splash/V5-像素浪花动画页.html"`。
2. 版本与记录：三处版本号回退到 `0.407.9`，删除本 CR，回退索引行、`STATE.md`、审核报告进度行与计划表对应段落，并 `build_data_manifest.py --generate`。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 代码审核余量（本批后）：medium 约 14 / low 约 18（余 `scan-authed`/`shoot` 部分项复核、`globals.css` #46–#48、`eval/agent/tasks.json` #60 等）。
- 下一批建议：`globals.css` #46（`min()` 低于基础 `max-width`）/ #47（启动态粘滞）或 `eval/agent/tasks.json` #60（注入用例 `must_not_contain` 漏关键措辞）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **`start` 后移到 `resize()` 之后**：点阵栅格化是首帧必要开销，但它不属于「动画时间」；后移让 5s 时长真实对应可见动画。
2. **DPR 上限取 2 而非不设限**：3x 屏上备份存储面积是 9 倍，点阵填充与合成开销显著上升，而该动画只存在 5s；2 倍已能消除肉眼可见的模糊。
3. **保留 CSS 像素坐标系**：用 `setTransform(DPR, …)` 而非把所有坐标乘 DPR，改动集中、后续维护成本低；只有点阵层因需要 1:1 像素而单独按设备像素绘制。
4. **用 `Math.imul` 而不是改哈希算法**：`Math.imul` 提供的正是 32 位截断乘法语义，改动一行即可恢复低位随机性，不改变噪声观感。
5. **resize 用 rAF 合并而非时间节流**：拖动窗口时浏览器本就以帧率派发 resize，rAF 合并与渲染节奏一致，且无需猜测节流间隔。
6. **设计稿同步修改**：设计稿是可打开预览的对比基线（审核 #55–#59 正是针对它），若只改生产版会让两处实现再次分叉。
