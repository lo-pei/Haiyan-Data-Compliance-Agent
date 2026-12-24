# CR-20261224-454 · 侧边栏目录项改宋体，选中加粗

## 元信息

| CR 编号 | CR-20261224-454 |
| --- | --- |
| 项目版本 | v0.354.0 → v0.355.0 |
| 变更类型 | style（侧边栏导航字体） |
| 日期 | 2026-12-24 |
| 责任人 | A（前端） |
| 关联 CR | CR-453 |
| Git commit | 见包含此文件的提交 |

## 用户反馈

侧边栏目录这些（新对话、工作台、文档夹、知识库、拓展坞）用宋体，选中加粗。

## 改动

- `AppShell.tsx` 的 `SideRow`（侧边栏主导航目录项）：
  - 链接增加 `font-serif`：字体栈 `"Times New Roman", Times, "Noto Serif SC", "Songti SC", SimSun, serif` → 中文走宋体（SimSun），数字/字母仍 Times New Roman；
  - 激活态由 `font-medium`（500）改为 **`font-bold`（700）**，同时保留原有浅灰激活背景；
  - 非激活态保持常规字重；图标仍为线性图标不变。
- 仅作用于侧边栏主导航目录 5 项；项目/最近列表、正文与其它按钮字体不变。

## 实测（Headless Chrome，1366×804 `/knowledge`）

- 5 项目录（新对话 / 工作台 / 文档夹 / 知识库 / 拓展坞）computed font-family 均为 `"Times New Roman", Times, "Noto Serif SC", "Songti SC", SimSun, serif`；`document.fonts.check('13px SimSun')=true`；
- 当前页「知识库」：`fontWeight=700`、浅灰激活背景 `rgba(0,0,0,0.07)`；
- 其它 4 项：`fontWeight=400`、无背景；
- 截图复核：目录为宋体衬线字形，当前项明显加粗。

## 验证

`npx tsc --noEmit` 通过；`pytest tests/test_knowledge_workspace.py tests/test_health.py` 13 passed；`check_changelog` 通过；应用已重启为 `v0.355.0`。
