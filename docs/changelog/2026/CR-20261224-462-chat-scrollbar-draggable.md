# CR-20261224-462 · 对话滚动条可悬停、点击、按住拖拽

## 元信息

| CR 编号 | CR-20261224-462 |
| --- | --- |
| 项目版本 | v0.362.0 → v0.363.0 |
| 变更类型 | feat/fix（对话页滚动交互） |
| 日期 | 2026-12-24 |
| 责任人 | A（前端） |
| 关联 CR | CR-444/450 等对话布局 |
| Git commit | 见包含此文件的提交 |

## 用户反馈

「只有滚动后出现没错，但是当用户滚动并鼠标靠近滚动条时，应该可以点击并拉住拖拽。」

## 问题原因

对话区自定义滚动条原为纯视觉元素：外层 `pointer-events-none`、`aria-hidden="true"`，没有事件处理器；滚动后 700ms 自动淡出，鼠标靠近也无法保持或操作。

## 改动（`apps/web/src/app/page.tsx`）

### 可交互轨道

- 视觉滑块仍为 5px；外层新增 **16px 宽命中区**（`absolute right-0 top-2 bottom-2 w-4 z-20 touch-none select-none`），鼠标靠近右侧即可命中；
- 轨道改为 `role="scrollbar"`，`aria-orientation="vertical"`、`aria-valuemin/max/now`（`chatScrollUi.percent`）、`aria-label="对话滚动条"`、`data-chat-scrollbar="true"`；thumb 带 `data-chat-scrollbar-thumb="true"`；
- 显示逻辑：
  - 滚动时淡入；停止滚动 700ms 后淡出（原有行为保留）；
  - `mouseenter` 命中区：立即显示并取消隐藏计时器，鼠标停留期间一直可见；
  - `mouseleave`：若无拖拽，700ms 后淡出；
  - 拖拽中始终显示，拖动时滑块颜色加深、光标 `grabbing`。

### 点击 / 拖拽

- `pointerdown`（主键）：
  - 按在滑块上：记录按下点相对滑块顶部的偏移，保留抓取位置，不跳动；
  - 按在轨道其他位置：以点击位置为中心定位滑块并立即滚动到对应位置（点击即跳转）；
  - `setPointerCapture` 捕获指针，拖出轨道仍可继续拖；
- `pointermove`：按 `startTop + (clientY - startY)` 限制在轨道内，换算为 `scrollTop = top/maxTop * (scrollHeight-clientHeight)`；同步驱动原生滚动与滑块 `transform`；
- `pointerup / pointercancel`：释放捕获、结束拖拽；鼠标不在轨道上时 700ms 后淡出；
- 触屏：轨道 `touch-none`，同样支持 pointer 拖拽。

## 实测（Headless Chrome，1366×804，打开现有长对话 `smy1nzp2mnqwd`）

- 轨道：`role=scrollbar`、宽 **16px**（x 1164–1180）；视觉滑块 5px、高 272px；消息区 scrollHeight 1253 / clientHeight 592；
- 滚动后：滑块 opacity 从 0 淡入；停止约 1.1s 后回到 0；
- 鼠标移入轨道后：opacity=1；再等待 900ms 仍为 **1**（悬停保持）；
- 拖拽：滑块中心按住 → 下移 90px（分 6 步）→ 松开：`scrollTop` **0 → 196**（max 661），`aria-valuenow=30`，滑块同步下移；
- 点击轨道底部（非滑块）：`scrollTop` 直接跳到 **661/661**（底部）；
- 截图复核：滚动条显示在回复内容右侧、位置正常。

## 验证

`npx tsc --noEmit` 通过；`pytest tests/test_knowledge_workspace.py tests/test_health.py` 13 passed；check_changelog 通过；应用重启为 `v0.363.0`。
