# CR-20261221-364 · 文档库页面（/library）与文件类型配色个性化

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-364 |
| 项目版本 | v0.291.7 → v0.291.8 |
| 变更类型 | feat（前端：文档库页面、对话历史本地持久化、文件类型配色与个性化） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | 用户反馈：侧边增加「文档库」，记录所有历史对话及项目产出的文档型文件，树状排列便于翻阅；Word 蓝 / PDF 红 / 表格绿 / md 紫，配色可在「个性化」里修改；**文档库不要弹出，以页面形式** |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容（`apps/web`）

- **新增 `src/lib/docLibrary.ts`**：文件类型归类 `docKindByFilename`（doc/docx/wps→word，pdf→pdf，xls/xlsx/csv/et→sheet，md/markdown→md）；配色读写 `loadDocColors` / `saveDocColors`（`localStorage.idca.docColors`，默认 word `#2563eb` / pdf `#dc2626` / sheet `#16a34a` / md `#7c3aed`）；对话会话本地存储 `loadChatSessions` / `upsertChatSession`（`localStorage.idca.chatSessions`，按 updatedAt 倒序最多 20 条）。
- **新增 `src/components/DocLibrary.tsx` + `src/app/library/page.tsx`**（独立页面 `/library`，`AppShell active="library"`）：标题 + 筛选输入框（「筛选文件…」）+ 树状目录（可展开/折叠，文件夹带文件数徽标）：
  - **历史对话**：本地持久化的会话（标题取首条用户消息前 28 字）；点击 → `/?session=<id>` 恢复该对话；
  - **文档产出**：`审查报告`（已完成审查 → 每个一份子目录，含 `审查报告.docx / .pdf / .md`，点击按格式下载）、`上传文档`（`/api/v1/documents` 最近 8 条，按扩展名着色，点击去工作台）、`数据导出`（`数据资产分级台账.xlsx` / `数据地图.xlsx` / `整改任务.xlsx`，点击调用对应导出）；
  - 文件类型色块图标：Word 蓝、PDF 红、表格绿、Markdown 紫（灰色 = 对话 / 其它）；筛选关键词同时过滤文件夹与文件（无匹配显示「没有匹配的文档。」）。
- **新增 `src/components/PersonalizeModal.tsx`**：「个性化」弹窗（账号菜单新增入口）—— 文档库四类配色选择器（`input[type=color]` + 色块预览 + 十六进制值）+ 恢复默认；修改即时保存并广播 `idca:doc-colors-updated`，文档库页面实时变色。
- **`src/components/AppShell.tsx`**：侧栏顶部组新增「文档库」入口（`SideRow` → `/library`，激活高亮）；移动端顶栏菜单同步加入口；账号菜单新增「个性化」项；新增 `library` / `palette` 图标。
- **`src/app/page.tsx`**：对话历史本地持久化——`send()` 后 upsert 当前会话（首条用户消息为标题），压缩上下文后同步更新；挂载时若 URL 带 `?session=<id>` 则从本地恢复该会话消息。

## 2. 影响范围

仅 `apps/web` 前端（新增页面 / 组件 / lib，修改 AppShell 与对话页）。无后端、接口、迁移改动；对话与会话仅存本机浏览器。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；
- 实机（临时 3001 端口自起 web，未登录态；3000 被其他会话占用）：`/library` 渲染 h1「文档库」；树含 `历史对话|1`（对话页发送「测试对话标题一号」后 localStorage 写入 1 条会话、2 条消息）、`文档产出|3 → 审查报告|0 / 上传文档|0 / 数据导出|3` 与 3 个 xlsx（色块 `rgb(22,163,74)` 绿；对话项 `rgb(143,143,143)` 灰）；筛选「台账」→ 仅剩 `文档产出|1 / 数据导出|1 / 数据资产分级台账.xlsx`；折叠「文档产出」后 3 行、恢复 9 行；点击历史对话 → 跳 `/?session=smxxd2ayo1fgu` 并恢复 2 条消息；
  - 个性化：账号菜单含「个性化」；弹窗 4 个颜色输入默认 `#2563eb / #dc2626 / #16a34a / #7c3aed`；把表格改为 `#123456` → `localStorage.idca.docColors.sheet = #123456` 且文档库 xlsx 色块实时变 `rgb(18,52,86)`、提示「已保存到本机」；「恢复默认」→ 回到默认值并提示；Esc 关闭。

## 4. 回滚方案

revert 本 CR。

## 5. 遗留与下一步

- 对话历史仅保存在本机浏览器 localStorage（无服务端会话存储；换设备不可见）；
- 未登录或缺少 `review:read` / `document:read` 权限时对应文件夹显示「暂无内容」；
- 上传文档点击跳转工作台（无单独预览页）；审查报告下载走现有导出接口；
- 文档库配色存本机（未落账号级设置）。

## 6. 决策记录

- 按用户补充改为**独立页面** `/library`（先写成弹窗，收到「不要弹出，以页面形式」后改为页面组件 + 路由）；
- 文档库数据来源全部复用现有接口（审查记录、文档列表、导出接口）+ 本机会话，不新增后端；
- 文件类型图标用彩色圆角方块 + 白色小图形，颜色取自可配置的 DocColors；对话/其它固定灰色；
- 个性化入口放账号菜单（「个性化」弹窗），配色修改即时生效并本地持久化。