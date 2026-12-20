# CR-20261220-330 · UI 主题刷新：WorkBuddy 配色与圆角体系

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261220-330 |
| 项目版本 | v0.282.7 → v0.283.0 |
| 变更类型 | feat（前端主题：配色 + 圆角/投影体系） |
| 日期 | 2026-12-20 |
| 责任人 | A（前端/设计） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | 无（用户试用反馈：界面太方正、配色不舒服） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与动机

用户试用后反馈两点：① 界面元素全是直角矩形，「太方正」；② 现有「印章红 + 暖白」配色视觉上不舒服。参考 WorkBuddy 产出页面的主题（藏蓝主色 + 金色点缀 + 冷浅灰蓝底 + 大圆角卡片 + 柔和投影），对全站做一次视觉刷新。

## 2. 变更内容

**2.1 主题令牌（`apps/web/src/app/globals.css`）**

- 配色换成 WorkBuddy 色板：底色 `#f5f7f9`、面板 `#ffffff`、正文 `#141b24`、次要 `#62707f`、线 `#e3e8ee`、主色藏蓝 `#1b3555` + 浅底 `#e8eef6`、金色 `#a8823f`（仅装饰）、通过 `#2f6b3f`、警示 `#8f6212`（深金，保证 4.5:1）、危险 `#b42318`（与主色分离）；`color-scheme: light`。
- `@theme inline` 新增圆角/投影令牌：`--radius-card: 16px`（`rounded-card`）、`--radius-control: 10px`（`rounded-control`）、`--shadow-card`（双层柔和投影）。

**2.2 组件圆角批量改造（14 个 TSX，293 处 className + 22 处按钮）**

- 规则：带 `border border-line` 的卡片/面板加 `rounded-card shadow-card`（统计网格与表格容器补 `overflow-hidden`）；输入框、下拉、文本域、按钮按 `rounded-control`（高度 `h-7~h-11`、`resize-y`、小内边距判定）；主按钮（`bg-ink border-ink` / 登录 `bg-accent`）加 `rounded-control`；单边分隔线（`border-b/t/l/r`）不受影响。
- 改造脚本为一次性本地批处理（不在仓库内），改动已逐类抽查 diff。

**2.3 设计规范（`docs/design/DESIGN.md`）**

- §2 色彩表改为新色板与对比度说明（主色/语义色分离）；§4 圆角规则改为「卡片 16px + 柔影、控件 10px」；§5 主按钮描述同步。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 前端全局样式与 14 个页面 className（纯样式） |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 同前端版本部署 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 不涉及 |

## 4. 兼容性与迁移

- 纯前端样式改动，无接口/数据变化；回滚 revert 即可。
- 语义色与主色分离后，`text-danger` 高风险告警不再与品牌色共用色值（同时修掉审核报告 medium #17）。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；
- 实机验证（`next dev` 热更新，已登录工作台）：`body` 计算背景 = `rgb(245,247,249)`；`.rounded-card` 计算 `border-radius: 16px`、`.shadow-card` 计算盒影生效；`.rounded-control` 计算 `border-radius: 10px`；1440 宽无横向滚动；控制台无新增报错（仅登录前既有的 401 探测）；
- `npm run build` 未在本 CR 执行（会覆盖正在供用户试用的 dev 服务器 `.next`），停服后或下次构建时补验；CI `design`/`images` 任务覆盖构建。
- 全量后端测试未受影响（无 Python 改动；测试基线维持 809 passed + 6 skipped）。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署前端。

## 7. 遗留与下一步

- 仅改配色与圆角；布局、字体、信息架构未动；
- 登录页与头部用户菜单的交互增强在 CR-20261220-331 处理；
- 「低=灰蓝」级别色等语义映射未改色值（沿用现有工具类）；
- Impeccable 扫描门禁（仅登录页）下次 CI 运行确认无新 finding。

## 8. 决策记录

1. **以 WorkBuddy 产出页面主题为配色基准**：用户指定参考 WorkBuddy；其生成页 `:root` 的 `--bg/--navy/--gold/--radius` 即成套色板。用户最初附的参考图是空白图（无颜色可取），改用本地 WorkBuddy 页面主题。
2. **圆角走语义令牌而非全局 CSS 覆盖**：`rounded-card`/`rounded-control` 写进 className，可被 `grep` 审计、好维护；全局选择器覆盖（如 `[class*=border-line]`）隐式且难排查。
3. **阴影只给卡片，不给控件**：控件用 `border-line` 区分边界即可；阴影收敛在卡片保证层次。