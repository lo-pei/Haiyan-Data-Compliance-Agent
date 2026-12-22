# CR-20261222-392 · 对话页快捷 Skill 菜单增加滑动开关（与插件页、AI 自动匹配状态联动）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-392 |
| 项目版本 | v0.303.3 → v0.303.4 |
| 变更类型 | feat/fix（前端：对话页快捷 Skill 菜单开关） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 插件与技能 |
| 关联 CR | CR-385（技能模型/接口、云端+本机双模式、内置启停与 AI 自动选择）、CR-386（MCP 滑动开关样式）、CR-390（上下文弹层紧凑化）；用户反馈：给这里的 skill 也增加滑动开关 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容（`apps/web/src/app/page.tsx`）

- **快捷 Skill 菜单接入真实技能状态**：对话页挂载时调用 `listAssistantSkills()`，并在菜单中合并：
  1) 服务端内置 5 个技能 + 云端自定义技能；2) 浏览器 `localStorage["idca.localSkills.v1"]` 中的本机自定义技能（按 id 保留）；3) 接口未返回 / 失败时仍用原静态 `SKILLS` 兜底，开关禁用。
- **每行右侧增加滑动开关**：复用 MCP 列表同款 28×16 开关（`role=switch`、`aria-checked`、`aria-label="启用/停用技能 <名称>"`、绿色已启用 / 灰色停用、白色滑块平移）；切换中禁用。
  - 服务端技能 → `PATCH /api/v1/assistant/skills/{id} {enabled}`，成功后更新 `assistantSkills` 状态；
  - 本机技能 → 更新 `localSkillRows` 并写回 `localStorage`；
  - 与插件页、AI 自动选择读取同一份 enabled 状态：在这里启用内置技能后，对话助手按 triggers 自动选择（CR-385 行为）；插件页刷新可见同样状态。
- **保留原行为**：点击技能名称（行左侧文字按钮）仍把起始提示词填入输入框、关闭快捷菜单并聚焦输入框；开关是独立按钮，不会误触发提示词填充。
- **布局**：Skill 飞层宽度 `w-48`（192px）→ **`w-56`（224px）** 以容纳开关和较长技能名；技能列表 `max-h-64 overflow-y-auto`，行 hover 背景保持；`aria-haspopup/expanded` 不变。
- 加载失败时沿用 `preferenceError` 在底栏展示错误；本轮不改后端/API/技能数据模型。

## 2. 验证方式与结果

- `npx tsc --noEmit` 通过；`check_changelog` 通过。
- Headless Chrome 1440×900（深色主题，真实登录）：
  - 打开「快捷操作」→ hover「Skill · 技能」：飞层显示 5 个技能，每个带 `role=switch`，标签为「启用/停用技能 文档审查」等；菜单文本仍含技能名称；
  - 首项当前为 true（测试前残留）→ 点击后 `aria-checked=false`，`GET /assistant/skills` 中 `builtin-doc-review.enabled=false`；
  - 清理后从 false 起：点击开关 → UI `aria-checked=true` 且 API `builtin-doc-review.enabled=true` → 再点 → UI/API 均恢复 false，最终 5 个内置技能全部 disabled、无测试残留；
  - 点击「文档审查」名称：textarea 填入「请以合规专员的视角审查一份隐私政策文档，…」、快捷菜单关闭（原行为保留）；
  - 页面无 console/page error（除登录前既知 401）。
- 本机技能路径：读 `idca.localSkills.v1` 合并、切换后写回（代码路径；未额外造本机测试数据）。

## 3. 影响范围

仅 `apps/web/src/app/page.tsx` + docs/版本号；无后端、迁移、接口改动。

## 4. 回滚方案

`git revert <本次提交>`：删除 `listAssistantSkills/updateAssistantSkill` 导入、`readLocalSkillRows`/`MenuSkill`/`LOCAL_SKILL_STORAGE_KEY`、技能状态与加载 effect、`toggleSkillSwitch`、`skillMenuItems` 合成逻辑；还原 Skill 飞层为原 `SKILLS.map` 的 `w-48` 纯按钮列表；同步版本号/changelog。

## 5. 遗留与下一步

- 本机技能只在当前页面加载时读取 localStorage；其他标签页修改后需刷新/重进页面才能看到。
- 兜底静态技能（接口加载中或失败）开关禁用，无法在此状态下启停。
- 开关仅同步 enabled 状态；名称/描述/提示词修改仍需在插件页后续编辑（当前插件页也无编辑 UI）。
