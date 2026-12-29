# CR-20261227-004 · 前端可访问性与布局：侧栏对比度、对话列断点、侧栏 fail-open、滚动条与链接下划线

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261227-004 |
| 项目版本 | v0.368.4 → v0.368.5 |
| 变更类型 | fix |
| 日期 | 2026-12-27 |
| 责任人 | A（代码质量） |
| 关联里程碑 | 阶段三「工程与交付」 |
| 关联 CR | CR-20261227-001（审核报告 medium 前端簇）、CR-20261227-002（焦点环）、CR-20261227-003（迁移批次） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审核报告 medium 中前端可访问性 / 布局 6 条：

1. `globals.css` 浅色主题 `--sidebar-muted: #8f8f8f` 对 `--sidebar-bg: #f7f6f4` 仅 **2.99:1**，低于 WCAG AA 正文 4.5:1；
2. 侧栏收起时 `.chat-shell` 的 `min(880px, calc(100vw - 220px))` 在 880–980px 视口反而把对话列压到 760px 以下；
3. 侧栏 `data-sidebar-ready` 未就绪时按缓存收起态隐藏；若水合失败（脚本报错 / 资源被拦截），侧栏永久 `width:0; opacity:0`；
4. `html` 上的标准 `scrollbar-color/width` 让 Chromium 改用原生滚动条并忽略 `::-webkit-scrollbar` 自定义样式；
5. `.app-drag-region` 的 `-webkit-app-region: no-drag` 豁免缺 `select / textarea / [role=button] / [contenteditable]`，这些控件在 Electron 顶栏拖拽区内可能无法点击/输入；
6. `.assistant-markdown a` 与正文同色且没有下划线，只能靠 hover 变色识别（WCAG 1.4.1）。

## 2. 变更内容

- [globals.css](../../../apps/web/src/app/globals.css)：
  - 浅色 `--sidebar-muted` 改为 `#666666`：常态对侧栏底 **5.32:1**，叠加 hover/激活底色后约 **4.56:1**，仍明显弱于 `--sidebar-ink` 的主文字层级。
  - `.chat-shell` 收起时 `max-width: max(760px, min(880px, calc(100vw - 220px)))`：880–980px 不再收窄，窗口更宽才逐步放大。
  - 标准滚动条属性收进 `@supports not selector(::-webkit-scrollbar)`：Chromium 走 5px 自定义细滚动条，Firefox 保留 `thin` 标准滚动条；`.sidebar-scroll` 的 `scrollbar-width: thin` 同样收进该分支，避免覆盖 3px 规则。
  - `.app-drag-region` 补 `select / textarea / [role="button"] / [role="menuitem"] / [contenteditable="true"]` 的 `no-drag` 豁免。
  - `.assistant-markdown a` 恢复 `text-decoration: underline` + `text-underline-offset: 2px`，保留灰黑色下划线（hover 加深）。
- [layout.tsx](../../../apps/web/src/app/layout.tsx)：`BOOT_SCRIPT` 末尾加 3 秒兜底定时器——若 `data-sidebar-ready` 仍不是 `true`（水合失败），则把 `data-sidebar-boot-collapsed` 置 `0`、`data-sidebar-collapsed` 置 `false`、`--sidebar-gutter` 恢复为缓存宽度并标记 ready，侧栏以展开态可见。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/src/app/globals.css`、`apps/web/src/app/layout.tsx` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 仅可访问性 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- **视觉变化**：侧栏次要文字变深；助手正文链接出现下划线；Chromium 滚动条回到 5px 自定义细条（此前被标准属性覆盖成原生样式）。均为可访问性修复的有意变更。
- **fail-open 只在异常路径生效**：正常水合（两帧内标记 ready）不会触发定时器里的任何修改；已收起侧栏的用户不会看到侧栏被展开。
- 无接口、数据与配置变更。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 对比度 | 本地计算 WCAG 相对亮度 | `#8f8f8f` 2.99:1 → `#666666` 5.32:1；hover 底 `#e6e5e3` 上 4.56:1；深色主题保持 5.85:1 |
| BOOT_SCRIPT 语法 | 从 `layout.tsx` 提取脚本后 `new Function(script)` | 通过（1801 字符） |
| fail-open 行为 | 假 document/localStorage 跑脚本并触发定时器 | 展开态：ready 由 false → true；收起态（缓存宽度 300px）：`boot-collapsed 1→0`、`collapsed true→false`、gutter `0→300px`、ready → true，延时 3000ms |
| TypeScript | `cd apps/web && npm run typecheck` | 通过 |
| 构建（含 Tailwind/CSS） | `cd apps/web && npm run build` | 构建成功，全部页面生成 |
| 浏览器截图 | 未执行（需同时启动 8000 / 3000 并登录） | 留待人工复核 |

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/src/app/globals.css apps/web/src/app/layout.tsx`。
2. 版本与记录：三处版本号回退到 `0.368.4`，删除本 CR，回退 `docs/changelog/README.md` 索引行与 `STATE.md` 对应段落。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- 审核余下 medium 57 / low 36。建议下一批：PowerShell 启动器与分支保护脚本（引号、`Add-Type` 位置、`restrictions=$null`、stderr 死锁）、E2E 脚本（按域转发 Cookie、只清理本次数据、错误不吞）、内置 skill CLI（curl `--`、超时、缓存竞态）。
- 本批只做了构建与行为级验证，建议起服务后用 Chrome 复核侧栏文字对比度、Chromium 滚动条宽度与折叠展开动画。
- `--sidebar-muted` 在深色主题仍为 `#8e97a3`（5.85:1），无需调整。

## 8. 决策记录

1. **选 `#666666` 而不是刚好 4.65:1 的 `#6f6f6f`**：侧栏行有 hover/激活底色叠加，`#6f6f6f` 在这些状态会跌回 4.5 以下；`#666666` 在叠加后仍 4.56:1。
2. **fail-open 放在 BOOT_SCRIPT 而不是纯 CSS**：隐藏规则带 `!important`，CSS 动画无法覆盖；定时器还能同时恢复 gutter 与 collapsed 标记，行为可预测（仅 3 秒后触发一次）。
3. **滚动条用 `@supports selector()` 分流**：直接删标准属性会丢失 Firefox 的细滚动条；用特性查询让两套样式互斥，Chromium 回到既有的 5px 自定义样式。
