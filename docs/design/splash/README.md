# 启动动画 V5「像素浪花」· 源文件归档

用户于 2026-12-22 提供的桌面文件 `V5 像素浪花动画页.html` 已原样归档于此，桌面副本已清理（2026-12-26）。

| 项 | 内容 |
| --- | --- |
| 原始归档 | `docs/design/splash/V5-像素浪花动画页.html`（8,220 bytes，与用户桌面源文件逐字节一致） |
| SHA-256 | `F307EDE2252B05DCD9377F655105329DDC142F8C156447B1A686863FC98A6DA1` |
| 应用内运行版本 | `apps/web/public/splash-wave.html`（8,211 bytes） |
| 运行入口 | `apps/web/src/components/AppSplash.tsx` → iframe `/splash-wave.html`，`BOOT_MS=5000`（完整 5s） |
| 与原始版唯一差异 | 结尾：原始 V5 在冲白后渐隐到黑；应用版按 CR-20261223-416 删除黑色覆盖层，3.9s 冲白后保持白色，由外层 `.app-boot-splash` 淡出直接露出主页面，避免「白后又变黑」。其余动画代码未改 |

- 原始文件：`docs/design/splash/V5-像素浪花动画页.html`（本目录）
- 运行时文件：`apps/web/public/splash-wave.html`
- 集成记录：[CR-20261222-397](../changelog/2026/CR-20261222-397-account-settings-v5-splash-desktop.md) · [CR-20261223-416](../changelog/2026/CR-20261223-416-splash-model-alias-project-folders.md)
- 归档核对：[设计源文件归档-20261226](../设计源文件归档-20261226.md)
