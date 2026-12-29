# CR-20261225-004 · 用户自定义应用背景板（纯色 / 图片 / 遮罩）

## 元信息

| CR 编号 | CR-20261225-004 |
| --- | --- |
| 项目版本 | v0.367.3 → v0.368.0 |
| 变更类型 | feat（个性化设置 / 应用外观） |
| 日期 | 2026-12-25 |
| 责任人 | A（前端/后端） |
| 关联 CR | CR-384（个人设置中心）、CR-464（README） |
| Git commit | 见包含此文件的提交 |

## 用户要求

「用户可以自定义应用的背景板，增加该功能。」

## 1. 交互与视觉

- 入口：**个性化 → 外观 → 应用背景板**；账号设置 → 个性化 同步提供同一组件（`AppBackgroundSettings`）；
- 支持三种背景板模式：
  1. **跟随主题**：默认纸色（浅色 / 深色自动跟随）；
  2. **纯色**：7 个预设（暖纸 `#f3efe8`、雾蓝 `#e9f1f7`、浅绿 `#eaf1ea`、淡紫 `#f1edf6`、米杏 `#f5f0e7`、浅樱 `#f7eeee`、跟随主题）+ 取色器自定义任意 `#RRGGBB`；
  3. **图片**：上传 PNG / JPG / WebP / GIF；自动压缩为 JPEG（最长边 1600px，data URL ≤ 1.3MB），可更换 / 移除；
- 图片模式提供 **遮罩深浅** 滑块（0–90%，默认 55%，步进 5%）；遮罩颜色自动适配主题——浅色主题用白色遮罩，深色主题用 `rgb(15,19,24)` 深色遮罩，保证正文可读；
- 组件内实时「背景板预览」；选择/上传/拖动遮罩后立即应用到当前页面并保存；
- 生效范围：主内容区（`#idca-page-root` 背景板）；应用侧栏、顶栏保持中性色，避免影响导航可读性；
- 建议提示：浅色背景/图片优先；深色背景配合深色主题使用（界面内已提示）。

## 2. 数据与接口

- 新表字段 `user_ui_preferences`（Alembic `0091_ui_background`，接在 `0090_remediation_finding_link` 后）：
  - `background_mode`：`default | color | image`，默认 `default`；
  - `background_color`：`#RRGGBB`，默认 `#f5f7f9`；
  - `background_image`：压缩后的 `data:image/...;base64,...`（Text，默认空）；
  - `background_dim`：0–90 整数，默认 55；
- `GET /api/v1/me/ui-preferences` 返回新字段 + `options.background_presets` / `options.background_modes`；
- `PUT` 校验：
  - 颜色必须 `#RRGGBB`（大小写归一为小写）；
  - 图片仅允许 `data:image/(png|jpe?g|webp|gif);base64,...`，≤ 2,000,000 字符；拒绝外链/非图片 data URL；
  - 遮罩 0–90；非法枚举 422；
  - 旧客户端 payload 不带背景字段时回落默认值（向后兼容）；
- 审计 `ui_preferences_updated` 记录 `background_mode / background_color / background_has_image / background_dim`，**不记录图片 data URL 内容**；
- 首屏无闪烁：`layout.tsx` BOOT_SCRIPT 从 `localStorage.idca.uiPrefs` 缓存读取背景字段，首帧前设置 `data-app-bg`、`--app-bg-color/image/dim`；AppShell 挂载后再以服务端偏好覆盖；
- `uiPreferences.ts` 新增 `applyBackgroundPreferences()`；缓存读写、AccountSettings / 个性化页 payload 均包含背景字段。

## 3. 实现位置

- 后端：`src/idca/platform/models.py`、`src/idca/domains/user_ui_preferences.py`、`src/idca/api/routers/ui_preferences.py`、`alembic/versions/0091_ui_background.py`；
- 前端：`apps/web/src/components/AppBackgroundSettings.tsx`（新增）、`apps/web/src/lib/uiPreferences.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/lib/...` 调用方、`apps/web/src/app/preferences/page.tsx`、`apps/web/src/components/AccountSettings.tsx`、`apps/web/src/app/layout.tsx`、`apps/web/src/app/globals.css`；
- 背景板 CSS：`#idca-page-root` 使用 `background-color + 遮罩渐变 + 图片`（`background-attachment: fixed`），`.app-bg-preview` 复用同一组变量。

## 4. 实测

- API：GET 默认 `background_mode=default`、7 个预设；PUT 暖纸 → 返回小写 `#e9f1f7`；PUT 图片合法 data URL → 200；非法颜色、外链图片、`data:text/html`、遮罩 91、枚举 `gradient` → 422；旧 payload 无背景字段 → 200 且回落 default；审计含 `background_has_image` 且不含图片内容；
- Headless Chrome（1440×900）：
  - 外观页出现 7 个预设、取色器、上传按钮、预览；点击暖纸 → `#idca-page-root` 背景 `rgb(243,239,232)`、缓存 `mode=color/#f3efe8`；
  - 取色器 `#dbeafe` → 背景 `rgb(219,234,254)`；
  - 上传 1600×1000 测试图（31KB）→ 压缩为 20,099 字符 data URL；背景 `linear-gradient(rgba(255,255,255,0.55)…), url("data:image/jpeg;base64,…")`；出现滑块与「更换/移除」；
  - 遮罩调到 35% → `--app-bg-dim=0.35`、渐变 0.35；刷新后保持；
  - 深色主题下遮罩自动切为 `rgba(15,19,24,0.35)`、`--app-bg-veil=15, 19, 24`；
  - 设置页、知识库首页截图复核：背景可见且卡片/正文清晰；
- 测试：`pytest tests/test_user_ui_preferences.py` 5 passed（新增背景校验/持久化/审计用例）；`test_ui_preferences_defaults_roundtrip_and_audit` 等旧用例通过；`npx tsc --noEmit` 通过。

## 5. 说明

- 测试完成后已把 kent 的背景恢复为 `default`（移除测试图片/颜色），其他偏好保持原值；
- 背景图片保存在用户偏好中（随账号）；建议使用浅色/低对比图片；遮罩可调；侧栏与顶栏不参与背景板，保持导航层级稳定。
