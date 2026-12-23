# CR-20261223-408 · 今日额度 hover 提示缩小并右对齐，避免被侧栏裁切

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-408 |
| 项目版本 | v0.313.0 → v0.313.1 |
| 变更类型 | fix（额度悬浮提示字号 / 裁切） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 今日额度 |
| 关联 CR | CR-407（∞ 光柱 QuotaBalance / 独立额度组件）、CR-405/402（侧栏紧凑化） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户截图：quota 分量的 hover 提示「今日剩余优化额度 39/50」字体偏大且右侧被盖住（只显示到 39/50，`· 额度充足` 状态被侧栏右缘裁掉）。

根因：`QuotaBalance` 复用共用的 `TooltipHint`，其样式为 `left-1/2 -translate-x-1/2 text-xs`（居中、12px）；新额度组件位于侧栏最右侧，居中提示超出侧栏宽度，被 aside 的 `overflow-hidden` 裁切。CR-407 新增状态后缀后提示更长。

## 2. 变更内容（`apps/web/src/components/AppShell.tsx`）

- `QuotaBalance` 里不再使用 `TooltipHint`；改成专属的 hover/focus 提示 span：
  - 位置：`absolute right-0 bottom-full mb-1.5`（**右对齐**到 quota 组件右缘，向上展开；整体在侧栏内，不再被右缘裁切）；
  - 字号：`text-[10px]`（原 TooltipHint 的 text-xs 12px），高度 h-5、px-2、rounded-full、黑底白字、`whitespace-nowrap`；
  - 内容保留完整：`今日剩余优化额度 {remaining}/{limit} · {status}`（status = 额度充足 / 额度已过三分之二 / 即将用完）；
  - 仍由父级 `.group` 的 hover / focus-visible 控制显示；`pointer-events-none` 不遮挡。
- 移除 `AppShell.tsx` 不再使用的 `TooltipHint` import（该文件已无其它调用）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 仅 `AppShell.tsx` 的 QuotaBalance 提示 + import |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 其它组件 | 否 | TooltipHint 仍供页面其它使用（仅移除此文件 import） |
| 可访问性 | 是 | aria-label 仍包含完整状态文本；hover 提示文字缩到 10px，仍可点击焦点查看？额度 span 无 tabindex（原实现一样） |

## 4. 兼容性与迁移

- 无迁移。提示文案、颜色阈值、速度动画不变；仅提示尺寸 / 位置变化。
- 仍在侧栏 aside 的 overflow-hidden 内；右对齐后提示宽度约 130–160px，小于最小侧栏宽度 200px，不会左右被裁；若侧栏缩到 200px，右对齐也从右缘向左展开。
- 通用 `TooltipHint`（如账号 popover 等）未改字号，避免影响其它地方。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过。
- 本轮未重跑后端测试（纯前端提示样式）；最近一次后端全量 **927 passed, 6 skipped**。
- `python scripts/check_changelog.py --mode all`：通过。
- 未做 CDP / 截图验证；建议实际 hover 额度组件确认提示完整显示且字号合适。

## 6. 回滚方案

`git revert <本次提交>`；或把专属 span 换回 `<TooltipHint label={...} />` 并恢复 `TooltipHint` import。

## 7. 遗留与下一步

- 额度 span 仍不可通过 Tab 聚焦（无 tabIndex）；如需键盘查看提示可后续加 `tabIndex=0` 与 focus 样式。
- 10px 为经验字号；如仍偏大/偏小可微调为 9/11px。
- 窄侧栏（<提示宽度 + 左右 padding）极端情况下仍可能超出；当前最小 200px 足够。

## 8. 决策记录

- **专属右对齐提示，而不是改全局 TooltipHint**：额度组件贴在侧栏右缘，居中 tooltip 会溢出；只改这一处最小、稳妥。
- **字号 12→10**：用户反馈偏大；保留完整状态文案，不用缩短替代。
