# CR-20261223-407 · 账号菜单点击外部关闭 + 今日额度独立 ∞ 光柱组件 + 快捷键修正 + 关于邮箱

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-407 |
| 项目版本 | v0.312.0 → v0.313.0 |
| 变更类型 | feat/fix（账号菜单交互、额度可视化、快捷键、关于信息） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 交互） |
| 关联里程碑 | M1 内测 · 账号菜单 / 今日额度 / 快捷键 |
| 关联 CR | CR-372（额度环 / 用量）、CR-403（退出图标 / 预填 / 字号）、CR-405（侧栏紧凑化）、CR-406（导航 / 个性化） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户反馈：

1. 点击左下角账号后，只有点击侧边栏某一位置弹窗才隐藏；希望点击弹窗之外任意位置即隐藏。
2. 「今日额度」和头像属于不同组件，不能连在一起（原额度显示嵌在账号按钮里）。
3. 额度组件改为：以数学无穷大符号 ∞ 为基础，有一段光在里面跑；光柱三色 — 蓝色（充足）、橙黄（额度已过 2/3）、红色（即将用完）；额度越低，光在 ∞ 管道里跑得越快。
4. 确保所有快捷键都正确显示。
5. 「关于 海晏」底部增加邮箱 lopei20020126@谷歌 的邮箱，并加欢迎来信等友好内容。

## 2. 变更内容

### 2.1 账号菜单：点击外部任意位置关闭

- 根因：原 `accountOpen` 的遮罩是 `<div className="fixed inset-0 z-30">`，位于侧栏内层带 `transform` 的祖先中；`transform` 会为 fixed 后代建立新的包含块，所以遮罩只在侧栏范围生效。
- 修复：删除侧栏内 fixed 遮罩；新增 `accountMenuRef`（包住账号按钮 + 菜单）与 `useEffect`：打开时在 `document` 上监听 capture 阶段 `pointerdown`，若目标不在 `accountMenuRef.current` 内则 `setAccountOpen(false)`；另监听 `Escape` 关闭。点击账号按钮仍正常 toggle。

### 2.2 今日额度独立组件 + ∞ 光柱动画（`AppShell.tsx`、`globals.css`）

- 侧栏底部结构改为 `flex items-center gap-1 p-1.5`：左侧 `flex-1 min-w-0` 的 `accountMenuRef` 容器放账号按钮与菜单；右侧 **独立的 `<QuotaBalance quota={quota} />` 兄弟组件**。额度不再嵌在账号按钮内，不再与头像连成同一个可点击区域。
- `QuotaBalance` 重设计：
  - SVG viewBox 24×24 的无穷大（lemniscate）单连续路径 `M12 12C10 9.33 8 8 6 8a4 4 0 1 0 0 8c2 0 4-1.33 6-4 2 2.67 4 4 6 4a4 4 0 0 0 0-8c-2 0-4 1.33-6 4Z`，灰色低透明轨道 + 上面一层亮色光段（`pathLength=100`，`strokeDasharray="18 82"`，class `quota-flow-light`）。
  - 光段动画 `@keyframes quota-flow`：`stroke-dashoffset 0 → -100` 线性无限循环；时长 inline style `animationDuration` = `max(0.55, 2.8 - usedRatio * 2.2)` 秒 → 额度越少（usedRatio 越高）跑得越快。`prefers-reduced-motion` 时关闭动画。
  - 颜色阈值（`usedRatio = optimize_used_today / optimize_daily_quota`，clamp 0–1）：`< 2/3` 蓝色 `#3b82f6`（充足）；`≥ 2/3` 橙色 `#f59e0b`（额度已过三分之二）；`≥ 0.9` 红色 `#ef4444`（即将用完）。
  - 旁边保留小号 `remaining` 数字（font-mono text-[10px] text-side-muted）；`aria-label` 与 `TooltipHint` 为「今日剩余优化额度 X/Y · 状态」；`quota` 缺失或 `optimize_daily_quota<=0` 时仍不渲染（沿用原逻辑）。
  - 保留 `optimize_used_today` / `optimize_remaining` 既有数据来源，无接口 / 数据变化。

### 2.3 快捷键修正（`TopBar.tsx`）

- 补充全局快捷键实现，使所有菜单 / 快捷键列表显示都有对应处理：
  - `Ctrl+N` 新建对话（`newChat()`；原文只显示但未绑定 → 已实现）；
  - `Ctrl+,` 打开账号设置（原只显示 → 已实现）；
  - `Ctrl+/` 打开键盘快捷键弹窗（原只显示 → 已实现）；
  - `Ctrl+=`（或 `Ctrl++`）/ `Ctrl+-` / `Ctrl+0` 缩放（原菜单显示但无键盘处理 → 已实现）；
  - `F11` 切换全屏（原菜单显示 → 已实现）；
  - 原有 `Ctrl+Shift+S` 侧栏显隐保留；处理 Alt/Meta 不触发，快捷键 preventDefault。
- 显示文案修正：
  - View 菜单「放大」快捷键 `Ctrl+Shift+=` → **`Ctrl+=`**（与处理逻辑一致，避免误解需要 Shift）；
  - 快捷键弹窗列表加入账号设置、Ctrl+/、放大/缩小/实际大小、全屏，并把 Ctrl+= 写对；
  - 文件菜单「新建任务」→「工作台」；编辑菜单「设置」→「账号设置」。
- 既有页面快捷键已核对：`Ctrl+Shift+D` 听写（`page.tsx` startVoice）、`Enter` 发送 / `Shift+Enter` 换行（composer onKeyDown）、`Esc` 关闭菜单 / 弹层（各处）；编辑菜单 Ctrl+Z/Y/X/C/V/A 依赖浏览器原生编辑行为（菜单动作 execCommand 同步）。

### 2.4 关于 海晏 邮箱

- `TopBar.tsx` 关于弹窗底部新增分隔线 + 邮箱：
  - `lopei20020126@gmail.com`（mailto 链接，accent 下划线悬停）；
  - 「欢迎来信交流合规实践、产品想法或使用反馈。」
- 未改变关于弹窗其它尺寸 / 标题 / 关闭逻辑。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`（账号菜单 ref/监听、footer 结构、QuotaBalance 重写）、`globals.css`（quota-flow 动画 / reduced-motion）、`TopBar.tsx`（快捷键处理 / 显示 / 菜单文案 / 关于邮箱） |
| 接口 API | 否 | 无；额度仍来自既有 `getMyQuota()` |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 可访问性 | 是 | 快捷键弹窗和 aria-label 更新；quota aria-label 加状态；reduced-motion 静态（无动画） |
| 与其他组件 | 否 | 账号菜单点击外部关闭现在全局生效；删除旧遮罩 |

## 4. 兼容性与迁移

- 无迁移。`QuotaBalance` 仍在 quota 缺失 / 无限制时返回 null（不显示）；新样式仅影响侧栏底部独立位置。
- 若用户浏览器 `prefers-reduced-motion`，光段不移动（保留底色 / 数字）；颜色仍按使用比例变化。
- 新增的 Ctrl+N 会覆盖浏览器「新窗口」默认行为；Ctrl+, / Ctrl+/ / Ctrl+= / Ctrl+- / Ctrl+0 会 preventDefault；F11 走应用全屏（若 browser 不允许 requestFullscreen 会静默）。Alt/Meta 组合不触发。
- 颜色阈值以“已用比例”为准（不是剩余比例）：已用 ≥2/3 → 橙，≥90% → 红；低于 2/3 → 蓝。
- 关于邮箱是 Gmail 地址（lopei20020126@gmail.com），无后端配置。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；`python scripts/check_changelog.py --mode all`：通过。
- Electron remote debugging（CDP）实测：
  - 打开账号菜单 → 菜单项「账号设置 / 个性化 / 退出登录」；向 `document.body` 派发 `pointerdown` 后菜单项数 = 0（任意位置外部点击即隐藏）。
  - `.quota-flow-light` 存在、`closest('button')` 为 null（额度已独立于账号按钮）；当前测试额度 animationDuration `2.32s`、stroke `#3b82f6`（蓝）；quota 文本包含「39」与「今日剩余优化额度 39/50 · 额度充足」。
  - 派发 `Ctrl+/` 打开快捷键弹窗；`Ctrl+,` 打开账号设置弹窗；`Ctrl+=` 后 body.style.zoom = 1.1，`Ctrl+0` 后 = 1（缩放快捷键修复生效）。
  - 打开关于弹窗文本含 `lopei20020126@gmail.com` 和「欢迎来信」。
- 未做自动化验证：Ctrl+N（会整页跳转）、F11 全屏（需要用户手势 / Electron 全屏）、颜色阈值 2/3 与 0.9 的实际切换、`prefers-reduced-motion` 下动画停用、光柱实际运动观感；建议实际点击 / 观察验收。
- 无后端 / 数据 / 迁移变更；最近一次后端全量 **927 passed, 6 skipped**（CR-387 收尾）。

## 6. 回滚方案

`git revert <本次提交>`；手改：恢复旧 QuotaBalance SVG / 账号按钮内含额度（并恢复旧遮罩与删除 ref 监听），移除 `quota-flow` CSS，恢复 TopBar 旧快捷键 effect / SHORTCUTS / view 放大文案与文件/编辑菜单文案，删除关于弹窗邮箱块。

## 7. 遗留与下一步

- 额度组件不显示 / 无限额时仍为空白（未新增“无限额度”样式）。
- 光柱动画是线性循环，无缓动/多段光晕；颜色阈值是经验值，后续可按产品口径调整（目前 2/3 橙、0.9 红）。
- Ctrl+N 直接整页跳转（`window.location.assign("/")`），不是 SPA 重置；会触发开屏（已登录时）。
- Ctrl+, 始终打开账号设置首页（profile 或上次选择？实际初始化 profile），不直接打开个性化；要在偏好里快速打开可用账号菜单「个性化」。
- 快捷键列表未列出编辑菜单的 6 个系统编辑快捷键（撤销/重做/剪切/复制/粘贴/全选）；它们在菜单里显示走浏览器原生。需要的话可下一轮补入弹窗列表并统一文案。
- 未做键盘快捷键冲突的全局测试（输入框内 Ctrl+N / Ctrl+, 也会触发应用动作）。

## 8. 决策记录

- **用 document pointerdown capture + ref 判断外部点击**：避开带 transform 的侧栏祖先使 fixed 遮罩失效的问题；Esc 同步关闭。
- **额度独立成兄弟组件**：账号按钮只负责头像+名称+菜单；额度自己管理 aria/tooltip/动画，避免用户误将额度当作头像按钮的一部分。
- **∞ 光柱颜色按已用比例分三档、速度连续加快**：蓝→橙 2/3、红 0.9 是产品需求的三档语义；速度 formula 保证额度越低越快，同时 0.55s 下限避免视觉眩晕。
- **补齐快捷键实现而不是删除显示**：显示与实际一致；Ctrl+= 文案修正为与处理逻辑相同的按键。
- **关于邮箱用 mailto**：lopei20020126@gmail.com；保持关于弹窗其余内容不变。
