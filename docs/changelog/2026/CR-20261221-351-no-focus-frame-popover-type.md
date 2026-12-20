# CR-20261221-351 · 点击按钮去焦点黑框、默认权限弹窗字号小于触发按钮

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-351 |
| 项目版本 | v0.288.9 → v0.288.10 |
| 变更类型 | fix（前端：焦点描边与弹窗字号） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-346（默认权限弹窗）；用户反馈：所有点击按钮都不要有黑白/黑框线；弹窗的字一定比原按钮的字小 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

- **按钮点击不再出现黑框线**（`apps/web/src/app/globals.css`）：在既有全局 `:focus-visible { outline: 2px solid var(--accent) }` 之后追加
  `button:focus-visible, summary:focus-visible, a:focus-visible, [role="button"]:focus-visible, [role="option"]:focus-visible { outline: none; }`。
  表单控件（input/textarea/select）仍保留 `:focus-visible` 轮廓，聊天输入框原本就有 `outline: none` 不受影响。
- **默认权限弹窗字号整体小于触发按钮**（`apps/web/src/app/page.tsx`）：触发按钮「默认权限」为 13px；弹窗内顶行「应如何批准 IDCA 操作？」与「了解更多」13→12px，三档标题 15→12px，说明文字 13→11px，「了解更多」展开的帮助段 13→11px。弹窗随之变矮（实测 214 → 195px 高）。

## 2. 影响范围

- `globals.css` 的焦点规则作用于全站按钮/链接/summary/role=button/option（不止首页）；
- `page.tsx` 仅默认权限弹窗的文字尺寸。无后端、接口、迁移改动。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；控制台无报错；
- 实机：CSSOM 中已生成 `button:focus-visible, … { outline: none; }` 规则（特异性高于全局 `:focus-visible`）；点击「默认权限」后按钮无描边方框（截图核对）；弹窗计算字号：顶行/了解更多 12px、选项标题 12px、说明 11px、触发按钮 13px，均小于原按钮字号。

## 4. 回滚方案

revert 本 CR。

## 5. 遗留与下一步

- 按用户要求按钮类控件不再显示键盘焦点描边（纯键盘用户失去可见焦点提示；表单输入仍保留）；如后续要做无障碍可换成极浅的品牌色底而非黑框；
- 模型选择列表触发按钮为纯图标（无文字），不套用「弹窗字号小于按钮文字」规则，维持 13px。

## 6. 决策记录

- 在全局规则后追加高特异性覆盖而非删除 `:focus-visible`：保留输入框的键盘焦点可见性；
- 弹窗字号取 12/11px 两档（下限 11px 符合 DESIGN「不得再用 11px 以下小字」），与 13px 触发按钮形成层级。