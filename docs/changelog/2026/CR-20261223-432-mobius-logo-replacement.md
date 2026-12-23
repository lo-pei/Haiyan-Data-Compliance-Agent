# CR-20261223-432 · 替换莫比乌斯新 Logo 并同步网页/应用图标资产

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-432 |
| 项目版本 | v0.332.0 → v0.333.0 |
| 变更类型 | feat/assets（品牌标识替换） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端/品牌资产） |
| 关联 CR | CR-20261221-344（方向 A 设计稿）、CR-20261222-402（品牌 Logo 接入） |
| Git commit | 见包含此文件的提交 |

## 1. 用户输入

用户提供新的莫比乌斯环 SVG：`C:\Users\lenovo\OneDrive\Desktop\mobius_logo_vector.svg`（1254×1254，透明底，黑色路径），要求：
> 这是新的 logo 请替换，并存储在应用/项目中对应位置。

## 2. 资产落位

### 2.1 设计源文件（docs）

| 文件 | 说明 |
| --- | --- |
| `docs/design/logo/mobius_logo_vector.svg` | 用户提供的原始 SVG，原样入库，作为唯一设计源 |
| `docs/design/logo/mobius_logo_icon_1024.png` | 1024×1024 透明底图标母版（由 `app/icon.svg` 渲染并去底） |
| `docs/design/logo/README.md` | 新增「当前生效：莫比乌斯环」章节与资产落位表；原方向 A 标注为历史设计 |

### 2.2 应用/网页资产

| 位置 | 内容 | 尺寸/说明 |
| --- | --- | --- |
| `apps/web/public/logo.svg` | 侧栏、登录页、移动端顶栏品牌标 | 560B 级精简 SVG；viewBox `263 267 729 652`；图形边界 `x 271..984 / y 275..911` 外加 8px 安全边距；`brand-logo h-4 w-auto` 下实际约 17.87×16px |
| `apps/web/src/app/icon.svg` | Next App Icon（矢量） | 512×512 透明画布；图形宽 440px、上下约 60px 居中 |
| `apps/web/src/app/icon.png` | Next App Icon（位图） | 512×512 RGBA 透明底；17.7 KB |
| `apps/web/public/favicon.ico` | 网页 favicon | 16 / 32 / 48 / 64 多尺寸；4.6 KB |
| `desktop/icon.ico` | Electron 窗口/托盘图标 | 16 / 32 / 48 / 64 / 128 / 256 多尺寸；17.1 KB |

- 移除旧 `icon.svg` 的酒红色「I」图标与旧莫比乌斯横条标；原 `logo_direction_a.*` 历史设计稿保留。
- 深色主题品牌标仍由既有 `.brand-logo { filter: invert(1) }` 反相为白色；本次未改样式逻辑。
- 生成过程：
  - 由 `icon.svg` 经 Chromium 渲染 1024×1024，再将原 `#f7f6f4` 底按覆盖率转透明，生成母版；
  - 母版经 Lanczos 缩放输出 512 PNG 与多尺寸 ICO。
- 未改：Electron 窗口尺寸、路由、登录/侧栏布局、托盘逻辑、manifest 结构。

## 3. 验证

- CDP 实测：
  - `/logo.svg` 200、`image/svg+xml`，浏览器自然尺寸 729×652；侧栏可见实例渲染为 17.87×16px，与「海晏」字标对齐正常；
  - `/favicon.ico` 200、`image/x-icon`，4598 bytes；
  - `/icon.png` 200、`image/png`，17771 bytes，512×512 RGBA；
  - `/icon.svg` 200、`image/svg+xml`，1220 bytes；`app/icon.svg` 为 512 方形透明画布；
  - 侧栏截图确认新莫比乌斯标已显示，品牌位无跳变。
- 资产结构校验：
  - `favicon.ico`：16/32/48/64；
  - `desktop/icon.ico`：16/32/48/64/128/256；
  - 透明母版角像素 alpha=0，图形包围盒 `(72,119)-(952,905)`，无背景残留；
  - 32/16px favicon 可辨识（保留莫比乌斯环形）。
- `npx tsc --noEmit`：通过；changelog 校验通过。
- 重新启动桌面软件后，窗口图标、托盘图标与网页 favicon/品牌标均使用新 Logo。

## 4. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 前端资源 | 是 | `apps/web/public/logo.svg`、`favicon.ico`、`src/app/icon.svg`、`icon.png` |
| 桌面端 | 是 | `desktop/icon.ico`（窗口与托盘） |
| 设计文档 | 是 | `docs/design/logo/README.md`、新增源 SVG 与图标母版 |
| 代码逻辑 | 否 | 无 TS/TSX/Python 逻辑变更 |
| 后端/DB | 否 | 无 |

## 5. 遗留

- Windows 任务栏/资源管理器可能缓存旧图标；重启应用或重新固定快捷方式后刷新。
- 原始 SVG 的 `<desc>` 中 “Möbius” 字符在系统编码下显示为 `M枚bius`，源文件按用户提供原样保留；应用内不展示该文本。
- 若后续需要 PWA manifest icons 或打包安装器图标，可直接复用 `mobius_logo_icon_1024.png` 与 `desktop/icon.ico`。
