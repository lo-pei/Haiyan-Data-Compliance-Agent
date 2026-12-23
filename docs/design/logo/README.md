# IDCA Logo 资产

## 当前生效：莫比乌斯环（用户提供，CR-20261223-432）

| 文件 / 位置 | 说明 |
| --- | --- |
| `mobius_logo_vector.svg` | 用户提供的原始矢量文件（1254×1254，透明底，黑色路径），作为唯一源文件保存 |
| `mobius_logo_icon_1024.png` | 由 `apps/web/src/app/icon.svg` 渲染并去除背景后的 1024×1024 透明底图标母版 |
| `apps/web/public/logo.svg` | 侧栏 / 登录页 / 移动端顶栏品牌标：按图形外接框紧裁切（viewBox `263 267 729 652`），深色主题由 `.brand-logo` 反相为白色 |
| `apps/web/src/app/icon.svg` | Next.js App Icon 矢量版：512×512 透明画布，图形宽 440px 居中 |
| `apps/web/src/app/icon.png` | Next.js App Icon 位图：512×512 透明底 |
| `apps/web/public/favicon.ico` | 网页 favicon：16 / 32 / 48 / 64 多尺寸 |
| `desktop/icon.ico` | Electron 窗口与托盘图标：16 / 32 / 48 / 64 / 128 / 256 多尺寸 |

原始图形边界（路径坐标）为 `x 271..984`、`y 275..911`；品牌标四周保留 8px 安全边距，应用图标在 512 画布内左右各留 36px、上下约 60px。

## 历史方案：方向 A（校验通过 + 数据流线）

> 以下为早期设计探索，保留用于追溯，不再用于当前应用品牌位。

| 文件 | 说明 |
| --- | --- |
| `logo_direction_a.py` | matplotlib 生成脚本（三次贝塞尔勾形流线 + 转折处负空间圆 + 末端两节点） |
| `logo_direction_a.png` | 300 dpi 位图（脚本生成） |
| `logo_direction_a.svg` | 矢量版（脚本生成） |
| `logo_direction_a_ref.jpg` | 设计参考图（用户提供） |

重新生成（matplotlib 不列入项目依赖，用 uv 临时环境）：

```powershell
uv run --with matplotlib python docs/design/logo/logo_direction_a.py
```

输出固定写到本脚本所在目录。无显示器环境可先设 `$env:MPLBACKEND = "Agg"`。
