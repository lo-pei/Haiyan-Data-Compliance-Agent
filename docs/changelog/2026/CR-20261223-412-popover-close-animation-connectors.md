# CR-20261223-412 · 上下文用量弹窗不截断 + 额度提示居中对齐 + 黑洞→光点关闭动画 + 连接器三列与新增飞书/Obsidian 等 7 个

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-412 |
| 项目版本 | v0.316.0 → v0.317.0 |
| 变更类型 | feat/fix（浮层定位、提示对齐、程序退场动画、MCP 连接器目录） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 交互） |
| 关联里程碑 | M1 内测 · 对话底栏 / 程序生命周期 / 插件连接器 |
| 关联 CR | CR-359/373/390（上下文用量弹窗 / 0.8 缩放）、CR-395（开屏/退场动画）、CR-407（∞ 额度提示）、CR-408（额度提示右对齐）、CR-411（插件/技能页） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户附 4 张截图提出：

1. 「上下文已用」弹窗右侧被盖住（`~15.3K / 128.0…` 被裁切）。
2. 额度提示（`今日剩余优化额度 · 额度充足`）文字应水平、垂直居中对齐。
3. 关闭程序动画有点快、不够丝滑；想要**黑洞收缩 → 化为光点消失**的效果。
4. MCP 连接器一行放三个，并增加 Obsidian 等办公常用工具（如飞书）。

## 2. 变更内容

### 2.1 上下文使用情况弹窗（`apps/web/src/app/page.tsx`）

- 根因：弹窗绝对定位使用 `left: contextPanelOffset` 且自身 `zoom: 0.8`；CSS `zoom` 会同时缩放 `left` 偏移，导致为避让右边缘而计算的负偏移只生效 80%，实际右缘超出视口被裁切。
- 修复：样式改为 `left: contextPanelOffset / 0.8`（把按 272px 可视宽度算出的负偏移换算回 zoom 前坐标），保留 `zoom: 0.8` / 原宽度 340 / 原 `max-w-[calc(100vw-2rem)]` 与全部内容。
- CDP 在 904px CSS 视口实测：弹窗 `getBoundingClientRect()` 为 left=577, right=763, top=254, bottom=424（宽 185 为 zoom 后），`right < innerWidth`，完全在视口内。

### 2.2 额度提示 / Tooltip 对齐（`AppShell.tsx`、`TooltipHint.tsx`）

- QuotaBalance 的专属 hover 提示 span 增加 `justify-center text-center`（原 `inline-flex h-5 items-center` 只保证垂直居中，没有水平居中；已同时保留 h-5、text-[10px]、右对齐定位）。
- 通用 `TooltipHint` 同步加 `justify-center text-center`，保证所有短提示/快捷键提示文字居中对齐。
- CDP 实测 quota tooltip computed `justifyContent=center`、`textAlign=center`。

### 2.3 关闭程序：黑洞收缩 → 奇点化光 → 光点消失（`AppSplash.tsx`、`globals.css`）

- 旧动画：`CLOSE_SHRINK_MS=380` + `CLOSE_FLASH_MS=260` (总 640ms)，整页 scale→0.012，黑点 easing `cubic-bezier(0.55,0,0.85,0.36)`，再 96px 白闪 260ms；节奏过快、层次少。
- 新时间线：**1000ms 黑洞收缩 + 560ms 光点消散 = 1.56s**（旧 0.64s 的约 2.4 倍）；`prefers-reduced-motion` 时仍直接 closed 并立即关闭（无动画）。
- 阶段 1 `closing`：
  - `#idca-page-root` animation `program-page-condense 1000ms cubic-bezier(0.33,0.02,0.22,1)`：0% scale1 → 28% 0.93（微微失速）→ 55% 0.67 + 圆角 64px → 78% 0.28 + blur → 100% scale0.012 + brightness0 + blur1.6px（整页被吸入中心，`will-change: transform, filter`）。
  - 新 `.app-closing-singularity` 覆盖层：`app-closing-halo` 420px 蓝黑暗晕（径向渐变，blur 4px，缩放并淡出）；`app-closing-accretion` 168px 吸积盘环（conic-gradient + radial mask 镂空，旋转 0→320deg，scale 1.1→0.02）；`app-closing-void` 72px 黑核（径向渐变核心 + 内阴影 + 外黑晕，先放大 1.25 再缩到 0.04）。
  - 对应 keyframes：`program-blackhole-halo`、`program-blackhole-accretion`、`program-blackhole-void`。
- 阶段 2 `flash`（1000ms 后）：旧黑点/白闪替换为 `.app-closing-spark`——8px 白光点 + 多层白/蓝 box-shadow 光晕，`program-spark-collapse 560ms cubic-bezier(.16,.84,.3,1)`：0% opacity0/scale0.25 → 14% 亮起 1.65 → 36% 1 → 68% 0.55 → 100% opacity0/scale0，光点收缩消散；560ms 后删除 `data-program-closing`、切 closed 并调用既有 closeProgramWindow()。
- 移除旧 `.app-closing-dot` / `.app-closing-flash` CSS 与 JSX（保留 `.app-closed-screen` 浏览器阻止关闭的静态兜底页）；reduced-motion media 改为 `.app-closing-singularity, .app-closing-spark { display:none }`。
- CDP 实测：派发 `idca:close-program` 后 T+250ms：dataset.programClosing=true、`.app-closing-singularity` 存在、`.app-closing-void` 存在、`#idca-page-root` animationName=program-page-condense / duration=1s、spark 不存在；T+~1050ms：黑核/blackhole 已卸载、`.app-closing-spark` 存在、closing 仍 true；随后 ws closed（窗口已按 1.56s 时序关闭）。

### 2.4 MCP 连接器（`preferences.py`、`plugins/page.tsx`、`public/mcp-logos/`）

- 连接器网格由 `md:grid-cols-2` 改为 **`md:grid-cols-3`**（约 900px 窗口下 CDP 实测 3 列 `207px×3`）；卡片内边距/图标从 px-4/py-3.5/h-9 w-9 略收紧为 px-3/py-3/h-8 w-8 以适配三列窄卡。
- `MCP_CONNECTOR_PRESETS`（后端）新增 7 个（追加在原 8 个之后，共 **15 个**）：
  - **飞书** `feishu` ·「飞书消息、文档、日程与多维表格数据检索」· 权限 workflow:read
  - **Obsidian** `obsidian` ·「本地 Obsidian 笔记库与知识图谱内容检索」· document:read
  - **Notion** `notion` ·「Notion 页面、数据库与知识库内容检索」· document:read
  - **企业微信** `wecom` ·「企业微信消息、文档、日程与通讯录查询」· workflow:read
  - **钉钉** `dingtalk` ·「钉钉消息、文档、日程与审批数据查询」· workflow:read
  - **语雀** `yuque` ·「语雀知识库与文档内容检索」· document:read
  - **WPS 云文档** `wps` ·「WPS 云文档与表格内容检索」· document:read
- 前端 `PLUGIN_DESCRIPTIONS`、`PRESET_PERMISSIONS` 补齐 7 个键；添加 MCP 对话框的预设按钮自动包含。
- 新增 `public/mcp-logos/{feishu,obsidian,notion,wecom,dingtalk,yuque,wps}.svg` 7 个矢量图标（蓝/紫/黑/绿/红品牌色，均 200 可从 Next dev 获取）。
- 新连接器默认 `configured=false` / `available=false` /「未配置」；**仍只能由租户管理员在「添加 MCP」中登记服务端地址/Token 后启用；不会自动发现网络服务器，凭据仍仅在服务端加密保存、不回显、不落浏览器 localStorage。**

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `page.tsx`（context popover left 修正）、`AppShell.tsx`（quota tooltip 居中）、`TooltipHint.tsx`（全局 tooltip 居中）、`AppSplash.tsx` + `globals.css`（新退场动画）、`plugins/page.tsx`（连接器网格 3 列、descriptions/permissions、卡片紧凑） |
| 后端 | 是（静态目录） | `preferences.py` `MCP_CONNECTOR_PRESETS` + 7 项；无 API 结构变化 |
| 静态资源 | 是 | 新增 7 个 SVG 品牌占位图标（手绘/简化品牌色，不是官方商标资源） |
| API | 否 | GET /assistant/options 的 mcp_connectors 数组由 8 → 15 项；新项 configured=false / available=false |
| 数据库迁移 | 否 | 无 |
| 安全 / 凭据 | 否（保持） | 新连接器未配置前不可用、不会网络探测；凭据行为不变 |
| 测试 | 是 | 未改测试；已有 MCP registry 回归需通过 |

## 4. 兼容性与迁移

- 无迁移；旧连接器 id、配置行、权限映射不变；新增 7 个仅目录项。
- 原已配置的 MCP 服务器行仍按 connector id 匹配；`PRESET_PERMISSIONS` 只用于添加弹窗的初始 preselected permission。
- context popover 位置计算使用 zoom=0.8 的补偿：如以后修改弹窗宽度 / zoom 比例，需要同步 `contextPanelOffset` 公式（`340 * 0.8` 与 `/0.8`）。
- 关闭动画时长从 640ms → 1560ms；关闭按钮点击后延迟约 1.56s 才调用 Electron window.close；快速连续点击受 `phase` 检查防重入。浏览器阻止 window.close 时会保留 `.app-closed-screen` 静态提示。
- 新增 connector 图标为简化原创 SVG 占位（未使用官方受商标授权的图形）；上线前如需官方图标应替换对应 SVG/PNG。
- 三列网格在 904px CSS 视口仍为 3 列（每个约 207px），文字可能更紧凑；窄屏仍按 md 断点以下单列。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；`python scripts/check_changelog.py --mode all`：待收尾执行。
- `pytest tests/test_assistant_mcp_registry.py -q`：**3 passed**（新增 presets 未破坏既有 MCP 注册/启用/测试逻辑）。
- CDP 实测（Electron，innerWidth=904）：
  - 打开上下文弹窗：bounding rect {left:577,right:763,top:254,bottom:424,width:185}，`ctxFits=true`，不再被右缘裁切。
  - quota tooltip computed justifyContent=center, textAlign=center；关闭上下文再开无异常。
  - `/plugins`：connector 网格 computed gridTemplateColumns = `207.117px 207.128px 207.117px`（3 列），子项 15；connector 文案包含 飞书/Obsidian/Notion/企业微信/钉钉/语雀/WPS 云文档；options 返回 15 个 mcp_connectors、7 个新 id 带 logo 路径；7 个 SVG URL 均 HTTP 200。
  - 退场动画：派发 `idca:close-program` 后 T+250ms（blackhole true、void true、spark false、rootAnimation program-page-condense 1s、data-program-closing true）、T+~1050ms（blackhole false、spark true），随后 target 关闭，时序正确；未做实际人工观感验收。
- 未跑全量回归；上一轮技能测试 4 passed 仍应通过（未改技能代码）。

## 6. 回滚方案

`git revert <本次提交>`；手改：`page.tsx` left 改回 `contextPanelOffset`；tooltip 两处移除 justify-center/text-center；AppSplash 恢复旧 CLOSE_SHRINK_MS=380/FLASH=260 及旧 dot/flash JSX，globals.css 恢复旧 program-page-condense/dot/flash keyframes；去掉后端 7 presets、前端 7 descriptions/permissions、7 SVG、网格还原 `md:grid-cols-2` 与旧卡片 padding。

## 7. 遗留与下一步

- 新增 7 个 MCP 连接器只是预设目录项，**并未预置真实 MCP 服务端地址/工具**；需管理员有对应服务再通过「添加 MCP」登记后可用。
- 图标为简化 SVG 占位，不是各品牌官方商标素材；正式对外前按品牌授权规范替换。
- 动画仅用 CDP 验证了阶段/时序，未用肉眼逐帧验收丝滑度；CSS 动画没有使用 canvas/requestAnimationFrame，低端设备 blur 可能略耗性能。
- context popover 使用 zoom 缩放与手动宽度常量，后续统一用 transform scale 或 measure ref 可能更稳。
- 关闭按钮在动画期间未禁用，仅 JS phase 防重入；如用户连续点其他菜单可能无影响。

## 8. 决策记录

- **context popover**：不改 DOM 结构与缩放（保持 CR-390 的 0.8 视觉），仅对 left 偏移做 zoom 反补偿；最小改动修复裁切。
- **提示对齐**：quota 与通用 TooltipHint 都加 justify-center/text-center，统一水平垂直居中。
- **退场动画**：1000ms 收束 + 560ms 光点；黑晕/吸积盘/黑核三层 + 页面 condense 同步，用户要的「黑洞收缩 → 化为光点消失」；使用纯 CSS 关键帧，尊重 reduced-motion。
- **连接器新增 7 项**：优先常见办公协作和知识库（飞书、企业微信、钉钉、语雀、WPS、Notion、Obsidian），保留「未配置」诚实目录语义，不自动网络发现、不动服务端凭据存储。
- **三列网格**：`md:grid-cols-3` + 局部紧凑化，不改卡片信息层级。
