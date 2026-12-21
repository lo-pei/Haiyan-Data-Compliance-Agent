# CR-20261221-363 · MCP 连接器改用官网正版 logo（本地打包）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-363 |
| 项目版本 | v0.291.6 → v0.291.7 |
| 变更类型 | feat（前端 + 静态资源：MCP 连接器图标改用官网正版） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-359/361（MCP 连接器与自绘图标）；用户反馈：MCP 的 logo 请直接拿官网正版 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

- **新增静态资源 `apps/web/public/mcp-logos/`（8 个，2026-12-21 从各官网抓取）**：

  | 连接器 | 文件 | 来源（官网） | 处理 |
  | --- | --- | --- | --- |
  | 北大法宝 · 法律智能检索 | `pkulaw.png` | `https://www.pkulaw.com/favicon.ico` | 32×32 ico → png |
  | 企查查 | `qcc.png` | `https://qcc-static.qcc.com/resources/web/omaterial/favicon.png`（qcc.com 首页 `link rel=icon`） | 原样 60×60 png |
  | 华宇元典法律数据 | `huayu.png` | `https://www.chineselaw.com/favicon.ico`（元典智库 = 华宇元典官网） | 128×128 ico → png |
  | ima 知识库 | `ima.svg` | `https://fe-static.ima.myqcloud.com/ima/assets/chat/favicon.svg`（ima.qq.com 首页 icon） | 官方 SVG 原样 |
  | 腾讯文档 | `tencent-docs.png` | `https://docs.idqqimg.com/tim/docs/desktop/favicon.ico`（docs.qq.com 首页 icon） | 32×32 ico → png |
  | 腾讯会议 | `tencent-meeting.png` | `https://cdn.meeting.tencent.com/assets/next-website/logo128.png`（官网 apple-touch-icon） | 原样 128×128 png |
  | GitHub | `github.png` | `https://github.githubassets.com/favicons/favicon.png`（github.com 首页 icon） | 原样 32×32 png |
  | 通达信 | `tdx.png` | `https://www.tdx.com.cn/templates/tdxOfficial/images/favicon.ico` | 128×128 ico → png |

  ico 用 Pillow 取最大帧转 PNG、大于 128px 缩到 128px；全部本地打包，不依赖外链（私有化/离线可用）。
- **`apps/web/src/app/page.tsx`**：`MCP_CONNECTORS` 改为 `{ id, name, logo }`（`/mcp-logos/<id>.png|svg`）；删除 CR-361 的自绘 `McpLogo` 组件；列表项改为 `<img src={item.logo} className="h-5 w-5 rounded-[5px] object-contain">`。

## 2. 影响范围

`apps/web` 对话页快捷操作 MCP 飞出层 + 新增 `apps/web/public/mcp-logos/` 静态资源。无后端、接口、迁移改动。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；
- 实机（临时 3001 端口自起 web）：打开快捷操作 → 展开 MCP 飞出层 → 8 个 `<img>` 全部 `complete && naturalWidth > 0`（naturalWidth：pkulaw 32、qcc 60、huayu 128、ima 150(svg)、tencent-docs 32、tencent-meeting 128、github 32、tdx 128）；转出 PNG 的封面图人工核对与对应官网品牌一致（红「法」、蓝底放大镜、元典智库蓝绿条纹、腾讯会议蓝山形、GitHub 猫、通达信红底白鸟等）；截图核对页面其余部分正常。

## 4. 回滚方案

revert 本 CR（删 `public/mcp-logos/` 并恢复自绘 McpLogo）。

## 5. 遗留与下一步

- 品牌 logo 的版权 / 商标归各公司所有，此处按用户要求用于标明连接器身份；若要公开发布或再分发，需确认各品牌的使用规范 / 授权；
- 「启动动画我想要这样」的参考素材仍未收到，待补充后另起 CR 修改开屏动画。

## 6. 决策记录

- 下载到本地 `public/` 而不是外链第三方 CDN：私有化部署 / 离线环境下也能显示，且不受第三方资源变动影响；
- ico 统一转 PNG（浏览器对 ico 的 `<img>` 支持不一致，尤其 Safari）；ima 官方只提供 SVG 则直接使用；
- 华宇元典官网确认：`chineselaw.com` 页面标题为「元典智库：智能开放的法律搜索引擎」（华宇元典旗下），其 favicon 与其品牌标识一致。