# CR-20261223-425 · 设置分组/页内编辑/皮肤与主题预览 + 法律文本 + 关机动画 + 托盘关闭

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-425 |
| 项目版本 | v0.325.0 → v0.326.0 |
| 变更类型 | feat/fix（设置中心、个性化皮肤、法律文档、关机动画、桌面托盘） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 桌面壳） |
| 关联 CR | CR-395/397（启动/关机动画）、CR-421（回答区）、CR-422/423/424（侧栏与预览） |
| Git commit | 见包含此文件的提交 |

## 1. 用户反馈

1. 设置左侧分组「账号 / 偏好与能力 / 法律与隐私」不应加粗，且字号应比目录项大；
2. 点击修改按钮不要弹出额外组件/页面，直接在原内容上修改；
3. 去掉左下角账号菜单里的「个性化」，账号设置内已有；
4. 删除「文档库文件类型配色」自定义功能，固定不可改；对话中产出内容也按固定配色显示；
5. 开机动画归入「个性化 → 皮肤」，皮肤分「开机 / 使用中 / 关机」；开机、关机动画默认关闭；关机动画重做（黑洞收缩时全页扭曲、黑洞高亮白、不留大块白底）；
6. 使用中主题模式选项下展示对应主页截图；
7. 主页「今天我们要创造什么？」字号调小；
8. 使用条款分段修正、减少加粗（仅关键处），隐私政策同理，标题不加粗；
9. 去掉所有标题下的解释句（设置页与侧边栏内容页）；
10. 右上角关闭默认隐藏到托盘；只有「文件 → 退出程序」或托盘右键「退出」才真正退出。

## 2. 设置中心与账号

- 左侧分组标题（账号 / 偏好与能力 / 法律与隐私）：`11px` 加粗观感 → **`15px`、字体权重 400**、弱化色；目录项仍为 14px。
- 删除各设置页标题下的说明句（`TAB_DESCRIPTIONS` 不再显示与参与搜索）；`/account`、`/settings` 等页面同步去掉。
- 账号菜单（左下角）移除「个性化」项；只保留「账号设置 / 模型与用量 / 退出登录」；个性化仍可从账号设置进入。
- 账号资料改为**原内容内直接修改**：
  - 点击「编辑」/铅笔后，姓名/邮箱/手机/微信四行原地变为输入框，不弹出新表单/页面；顶部出现「取消 / 保存修改」；
  - 取消恢复原值；保存调用原 `updateProfile`；错误/成功提示保留在列表下方；
  - CDP 实测：编辑时仅账号设置弹窗一个 dialog，四个输入框位于原行位置（`aria-label` 姓名/电子邮箱/绑定手机号/绑定微信），未新增弹窗。

## 3. 个性化：皮肤、主题与配色

- 删除 `PersonalizeModal`（旧弹窗与内联配色组件），移除 `idca.docColors` 读取/保存逻辑；文件类型配色固定为 `DEFAULT_DOC_COLORS`（Word `#2563eb` / PDF `#dc2626` / 表格 `#16a34a` / Markdown `#7c3aed`）。
- `DocLibrary` 直接使用固定配色；对话回答「本次产出」文件卡片改用对应配色图标 + 同色浅边框，预览面板标题与全局预览标题也显示同色小色块。
  - CDP 实测：`回答文档.md` 产出卡图标背景 `rgb(124,58,237)`。
- 个性化页重排为：
  - **皮肤**：`开机`（开机动画开关）、`使用中 · 主题模式`（浅色/深色/跟随系统 + 每个选项下的主页缩略预览 + 强调色）、`关机`（关机动画开关）；
  - **界面**：字号、链接打开方式、工具内容注入防护；
  - 原文档类型配色区已删除。
- 开机/关机动画默认关闭：状态初始均为 `false`；读取 localStorage 采用 `=== "1"` 才开启；`AppSplash` 开机判断同步改为 `=== "1"`。
- 主题模式选项下新增 `ThemeModePreview`（主页侧栏 + 标题 + 输入框 + 卡片缩略图；跟随系统为浅/深各半）。CDP 实测 3 个 `主页预览`；开关默认 `aria-checked=false`。

## 4. 法律文档

- `LegalTree` 所有标题去掉 `font-semibold`/`font-medium`，统一 `font-normal`；仅保留字号层级（16 / 14 / 13px）。
- 加粗大幅收敛：
  - 隐私政策 27 处 → **5 处**（敏感信息上传授权、非法律意见、不用于广告、不出售、重大变更重新同意）；
  - 使用条款 33 处 → **8 处**（接受即同意、禁止上传侵权/涉密材料、知识产权限制、非专业意见、人工复核义务、按现状提供、责任限制、违规/第三方等免责）；
  - 顶部「重要提示」不再使用 `<strong>`，并调整使用条款提示范围与加粗项一致。
- 使用条款分段修正：
  - 「1. 接受方式」、'1. 违法或侵权内容'、'2. 破坏系统与绕过控制'、'（二）不可抗力与第三方故障' 下的空白 `（1）/（2）` 子标题合并为正文段落；
  - 隐私政策偏好描述移除「文档配色」，补充「关机动画开关」。
- CDP 实测：隐私政策 strong=5、使用条款 strong=8；所有 h2-h5 `font-weight=400`；无 `（1）/（2）` 空标题。

## 5. 页面标题说明与主页字号

- 删除 18 个内容页 `h1` 后的说明段落（文档夹、知识库、插件、工作台、文档审查、资产、审计、出境、投递、DPIA、事件、法规、开放接口、产品审查、整改、平台设置、用户、旧个性化页），并删除设置页标题说明。
- 主页标题「今天我们要创造什么？」`38px → 30px`。
- CDP 实测：主页 h1 30px；/library、/knowledge、/plugins、/workbench 等 h1 后无说明；/new 的 h1 后无说明段落（页面卡片自带说明不受影响）。

## 6. 关机动画重做

- 旧版：整页缩小 + 白色页面底板；改为：
  - `program-page-warp`：`perspective + rotateX/Y/Z + skewX/Y + scale` 让整页 3D 扭曲、暗化并吸入中心（1100ms）；
  - `html[data-program-closing="true"]` 与 body 背景切黑；新增 `.app-closing-veil` 径向暗场，消除“大白色背景板”；
  - 黑洞：新增高亮白色 `app-closing-ring`、白色/蓝色 halo、accretion、黑 void 白边强光；黑洞先扩张后收缩至奇点，再进入白色 spark 消散；
  - `CLOSE_SHRINK_MS` 1000 → 1100ms。
- 默认关闭：关机动画关闭时「文件 → 退出程序」直接调用 quit bridge 退出，不播放动画；开启时播放上述动画后退出。
- 实测：
  - 默认状态 `localStorage` 无开机/关机 key，启动无开屏遮罩；直接退出；
  - 开启关机后截取中段帧：整页透视/斜切变形、暗场、白色高亮黑洞环与黑色奇点，无白色底板；动画结束后进程退出。

## 7. 托盘与退出行为

- Electron `desktop/main.cjs`：
  - 关闭窗口（右上角 X / `idca:window-close`）且非退出流程时 `preventDefault + win.hide()`，隐藏到托盘；
  - 新增 `Tray`（icon.ico）与菜单「显示主窗口 / 退出」；托盘点击/双击恢复主窗口；
  - 托盘「退出」：窗口可见时向渲染进程发送 `idca:quit-request`，复用关机动画/退出流程；3s 无响应兜底 `app.quit()`；窗口隐藏或最小化时直接 `app.quit()`；
  - `before-quit` 统一置 `isQuitting=true`；`window-all-closed` 在未退出时不退出进程；
  - 新 IPC `idca:app-quit`：`File → 退出程序` / 关机动画结束后调用，真正退出；
  - 保留 `idca:window-close` 作为隐藏到托盘入口。
- 前端：
  - `programLifecycle.ts`：新增 `requestHideToTray()` 与 bridge `quit?()`；
  - TopBar 右上角 X 改为 `onHideToTray`（title/aria「关闭到托盘」）；「文件 → 退出程序」仍走 `requestProgramClose` 关机流程；
  - 登录页窗口控件与移动端「隐藏到托盘」使用 `requestHideToTray`；
  - AppSplash 关机动画结束后调用 `quit()`；无 quit 能力时回退 `close()`/`window.close()`。
- 实测：
  - 右上角 X：窗口 `MainWindowHandle=0`、`IsWindowVisible=False`，Electron 进程与页面仍存活（隐藏到托盘）；
  - 「文件 → 退出程序」（默认关机关闭）：Electron 进程全部退出、9222 调试端口关闭；
  - 托盘菜单「退出」：窗口可见时经 `idca:quit-request` 复用同一关机流程；隐藏/最小化或 3s 无响应时兜底 `app.quit()`；`desktop/preload.cjs` 已暴露 `onQuitRequest`（未做鼠标级托盘点按自动化，代码路径与文件菜单退出共用）。

## 8. 验证

- `npx tsc --noEmit`：通过。
- `node --check desktop/main.cjs`、`node --check desktop/preload.cjs`：通过。
- 后端定向回归（assistant 全量定向）：`test_assistant_project_folders.py`、`test_assistant_runtime.py`、`test_assistant_v2.py`、`test_assistant_subagents.py`、`test_assistant_streaming.py`、`test_assistant_conversation_titles.py`、`test_assistant_prefs.py`、`test_assistant_usage.py`、`test_assistant_skills.py` → **54 passed**（本轮无后端业务代码变更）。
- CDP / 桌面实测：
  - 分组标题 15px/400；设置 header 无说明；账号菜单仅 3 项；资料 4 个输入框原地编辑、无新增 dialog；
  - 皮肤/主题：3 个主页预览、开机/关机开关默认 false、文档配色区域消失、产出卡图标 #7c3aed；
  - 法律：标题全部 400、加粗 5/8、无空 `（1）` 之分段；
  - 页面标题说明移除、主页标题 30px；
  - 关机动画（开启）中段截图确认全页扭曲 + 白亮黑洞 + 无白底；默认关闭下直接退出；
  - 托盘：关闭窗口隐藏但进程存活；文件菜单退出真正退出。

## 9. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端 | 是 | `AccountSettings.tsx`（分组/内联编辑/皮肤/主题预览/默认关闭）、`LegalDocuments.tsx`、`DocLibrary.tsx`、`docLibrary.ts`、`AppShell.tsx`（移除个性化菜单项/托盘隐藏）、`TopBar.tsx`、`DesktopWindowControls.tsx`、`AppSplash.tsx`、`globals.css`、`programLifecycle.ts`、`login/page.tsx` 及 18 个页面标题说明移除 |
| 桌面壳 | 是 | `desktop/main.cjs`（Tray、关闭拦截、退出 IPC）、`desktop/preload.cjs`（quit） |
| 后端/DB | 否 | 无业务/数据库变更 |
| 配置 | 否 | 新增 localStorage `idca.shutdownAnimationEnabled`（默认缺省=关闭）；`idca.splashAnimationEnabled` 缺省=关闭 |
| 依赖 | 否 | 无新增包 |

## 10. 遗留

- 托盘右键菜单未做鼠标级自动化验证，但退出逻辑与已实测的文件菜单退出共用 `idca:app-quit` / `app.quit()`。
- 主题预览为基于主页布局的 CSS 缩略图（包含侧栏、主页标题、输入框与卡片），非真实位图截图；可避免把用户真实会话数据写入静态资源。
- 设置页字段级辅助说明（如邮箱/手机号说明）仍保留；本轮移除的是页面标题下的一句解释。
- 旧 `/preferences` 路由仍存在（未从侧栏/账号菜单进入），其标题说明亦已移除；个性化统一走账号设置。
