# CR-20261222-370 · 对话页/侧栏 UI 反馈批次：Skill 精简、上下文右上弹层、侧栏收起修复、莫比乌斯余额、账号设置页签、字号与模型目录

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-370 |
| 项目版本 | v0.292.0 → v0.292.1 |
| 变更类型 | fix（前端：对话页 / 侧栏 / 账号设置 / 字号 / 模型选择） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-359（上下文/快捷操作）、CR-360（额度环）、CR-362（账号区）、CR-366（发送按钮）、CR-367（输入框固定与右上展开）、CR-368（流式助手）；用户反馈：Skill 只留名称；上下文弹窗向右上；侧边栏收起放最左上且收起后页面偏移遮挡；余额与上下文用量区分（莫比乌斯环）；账号设置 UI 问题；字体小；模型选择去 logo 并只保留 7 家 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

- **Skill 菜单精简**（`apps/web/src/app/page.tsx`）：`SKILLS` 删除 5 个 `desc`；级联面板 `w-56 → w-48`、`p-1.5 → p-1`，每行只保留名称、`py-1` 单行；实测面板高 249 → **143px**，无说明文字。
- **上下文浮层始终向右上**：去掉 1280 以下回落的 `right-0` 方案；点击时以指示器左缘为起点（容器 `left-0`），若右侧超出视口再用 `contextPanelOffset = min(0, innerWidth - 16 - 256 - anchor.left)` 向左平移最小距离。实测 1440 / 1280 / 1024 三档弹层均 `dialogRight > anchorRight` 且 `bottom <= anchor.top`、在视口内（1280：anchorLeft 1066，dialog 1008..1264）。
- **侧边栏收起位置与偏移**（`apps/web/src/components/AppShell.tsx`）：
  - 展开态：收起按钮移到侧栏标题行最左（`px-3`，按钮 28px，位于 x=12 / y=16），IDCA 品牌随后；
  - 收起态：展开按钮从内容流移除，改 `fixed left-1 top-3 z-30` 幽灵图标（x=4 / y=12），不再占 `mb-3` 的 44px 高度；
  - 实测收起前后输入框 `formY=723` 不变，`main` 的 `clientHeight=scrollHeight=900`（不出现纵向滚动），formX 按新宽度重新居中 464→340、底部不超出视口；点击左上按钮可恢复侧栏；移动端 `<lg` 行为不变。
- **余额改用莫比乌斯环，与上下文用量区分**：删掉 14px `QuotaRing`；在侧栏账号行上方新增 `QuotaBalance`（235×31）：金色双回环 SVG（高使用率切换红棕 `#b14a28`），左「小时额度」、中为今日剩余额度数字 `optimize_remaining`、右「周额度 / 总用量」（无数字）；`aria-label` / TooltipHint 显示「今日剩余优化额度 N/limit」。仍监听 `idca:quota-updated`，不限额（limit≤0）时隐藏。**后端仅有每日优化额度，小时/周没有独立数据源：左右为按要求展示的标签，中心数字是真实的今日剩余次数，非伪造小时数。**
- **账号设置 UI 重做**（`apps/web/src/components/AccountSettings.tsx` + AppShell 弹窗壳）：
  - 由长滚动单列改为 **3 个页签**「基本资料 / 登录与安全 / 助手偏好」：`role=tablist/tab/tabpanel` + `aria-selected`；各 section 的 h2 改 `sr-only`，页签下只渲染当前面板；页签高 40px、字号 16px；
  - `/account` 页与弹窗共用同一页签组件；页态用一张圆角卡片承载页签 + 面板，管理入口保留在下方；
  - 账号设置弹窗壳改为 `max-h-[88vh]` 的 `flex-col`：标题+关闭按钮固定（`shrink-0`，有底部分隔线），内容区 `min-h-0 flex-1 overflow-y-auto`；实测基本资料面板 `scrollHeight=clientHeight=481`，不再出现「修改密码」标题被截在视口底部的现象；切换「登录与安全」可见密码表单、「助手偏好」可见人设输入。
- **字号整体抬高**（`apps/web/src/app/globals.css`）：`--text-xs 13→14px`、`--text-sm 15→16px`、`--text-xl 22→24px`、`--text-2xl 26→28px`、`body 15→16px`；并把 `apps/web/src` 下 17 个 tsx 共 **316 处**写死的 `text-[10px]`/`[11px]`/`[12px]`/`[13px]` 统一替换为 `text-xs`（现 14px）。
- **模型选择去 logo + 仅留 7 家**（`apps/web/src/app/page.tsx`）：
  - `MODELS` 31→19 条：仅 DeepSeek（3）、Doubao（2）、GLM（3）、Hy（2）、Kimi（2）、MiniMax（3）、Qwen（4）；删除 Baichuan / LongCat / MiMo / Pangu / Step / Spark / Skywork / SenseNova / 文心 / XVERSE / Yi 及对应 `letter`；
  - 选择按钮、列表项、自定义模型项均去掉 `<ModelMark>`；删除不再使用的 `ModelMark` 组件（约 4.9KB）；按钮只剩模型名称，`aria-label` 仍可读；保存过的旧模型 id 若不在新目录则加载时回落默认 `DeepSeek-V4.1-Flash`，不再出现无效选中。

## 2. 影响范围

仅 `apps/web/src`（`app/page.tsx`、`components/AppShell.tsx`、`components/AccountSettings.tsx`、`app/globals.css` 及字号统一涉及的 18 个前端页面/组件）与 `docs`、版本号文件。**无后端、接口、迁移、配置、规则、Prompt、部署或权限改动。** 后端当前仍为 v0.292.0 的 assistant runtime 行为。

## 3. 验证方式与结果

- `npx tsc --noEmit`：通过（删除 ModelMark、批次改字号后再次通过）。
- Headless Chrome（1440×900、真实 API 登录）实测：
  - `body font-size = 16px`；页签字号 16px；模型选择按钮 `svg=false`、列表 19 项且每项 `svg=false`；
  - Skill 面板高 143（改前 249）、5 个按钮、文本只有 5 个名称；
  - 上下文 1440/1280/1024 均向右上（`extendsRight=true`、`opensUp=true`、`inViewport=true`），宽 256；圆环 18px；
  - 收起前收起按钮 (12,16) 28×28；收起后展开按钮 (4,12) 28×28；`formY` 723→723、`mainScroll [0,900,900]`、`formBottom 833 < 900`；再次点击恢复；
  - 余额区（235×31）文本「小时额度 43 周额度 / 总用量」+ tooltip「今日剩余优化额度 43/50」，2 条金色环路径；
  - 账号设置弹窗：3 个 tab、`aria-selected` 正确、基本资料可见、`bodyScroll 481/481`、登录与安全→可见 `#current-password`、助手偏好→可见 `#persona-prompt`。
- 前一轮 CR-368 的流式对话/思考/工具调用与输入框固定逻辑未改，仍由 `npx tsc` 与页面冒烟覆盖；本次未重跑后端全量 pytest（未改后端，工作区另有并行后端变更）。

## 4. 回滚方案

`git revert <本次提交>`（父提交 `b7c268d`）。手改回退：恢复 `page.tsx` 的 SKILLS desc / `w-56` / `p-1.5`、`contextAlignLeft` 的 `right-0` 回落、31 条 MODELS 与 ModelMark 用法、44px 的 in-flow 展开按钮与右侧收起按钮、QuotaRing；恢复 AccountSettings 的 `max-w-80` 滚动单列与无页签；globals.css 字号回到 13/15/22/26 与 body 15；把 316 处 `text-xs` 中的新增处改回原值（见本 CR diff）；版本与 changelog 同步回退。

## 5. 遗留与下一步

- **额度数据源**：只有 `optimize_daily_quota/used/remaining`（每日、UTC）——莫比乌斯环左右两侧「小时额度」「周额度/总用量」只是视觉标签，没有数字也没有独立接口；若需要真实小时额度/周额度/剩余充值小时数，需要后端新增周期计数与接口（当前未做，不伪造数据）。
- 全站字号统一为 14/16 后，个别高密度表格/看板可能需按实际截图再收紧换行；本轮只做了类型检查与关键页面实测。
- 账号设置页签在切换时会卸载非当前面板的本地输入状态（未保存内容会被清空）；现有保存按钮在各自面板内，暂未做「切换前未保存提示」。
- 模型列表只做前端过滤，模型选择仍是本机偏好、未接服务端规划器；自定义模型入口保留。

## 6. 决策记录

- 字体：不逐个页面调字号，而是提高 `@theme` 的 `--text-xs/sm/xl/2xl` 与 body 基准，并把仍在写死的 ≤13px 全部归并到 `text-xs`，后续统一改 token 即可。
- 上下文弹层：不采用「小屏改右对齐」的回退（用户明确要右上方向），改为**方向保持右上 + 最小左移夹紧视口**。
- 余额：用金色莫比乌斯环的双曲线 + 横向三区替代圆形进度环，视觉上与右下蓝色上下文圆环分离；数据只复用现有真实每日额度，不造小时/周数字。
- 账号设置：用页签切分三个任务域，解决原长滚动把「修改密码」截在底部的可见问题；弹窗标题与关闭按钮固定，滚动只发生在内容区。
- 模型：`ModelMark` 彻底移除；旧 localStorage 模型 id 合法性校验后回落默认，避免过滤后出现无选中项。
