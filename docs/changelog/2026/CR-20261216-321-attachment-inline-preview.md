# CR-20261216-321 · 整改附件在线预览

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261216-321 |
| 项目版本 | v0.280.0 → v0.281.0 |
| 变更类型 | feat（整改附件：白名单类型在线预览） |
| 日期 | 2026-12-16 |
| 责任人 | A（全栈） |
| 关联里程碑 | M1 内测 · 整改闭环 |
| 关联 CR | CR-113（整改附件）；STATE §7「附件只有上传/列表/下载/删除，无在线预览」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

核对整改证据（截图、报送 PDF、说明文本）目前只能逐个下载再本地打开。本条为白名单类型提供在线预览：图片在弹窗内直接显示，PDF/文本在弹窗内嵌浏览；其余类型（doc/xlsx/zip 等）仍需下载。

## 2. 变更内容

**2.1 后端（`api/routers/remediation.py`）**

- 附件下载端点新增 `inline` 查询参数：`inline=1` 时按**扩展名白名单**内联返回——`.pdf`→`application/pdf`、`.png/.jpg/.jpeg`→对应图片类型、`.txt/.md`→`text/plain; charset=utf-8`；媒体类型由服务端按扩展名决定（**不信任上传时声明的 content_type**），统一带 `X-Content-Type-Options: nosniff`，PDF 另加 `Content-Security-Policy: sandbox`；白名单外 422「该附件类型不支持在线预览」；不带 `inline` 的下载语义不变。
- `tests/test_remediation_attachments.py`：新增 `test_attachment_inline_preview_whitelist`——txt/png 内联的媒体类型与头、上传声明 `text/html` 被忽略、zip 422、普通下载仍为 attachment。

**2.2 前端（`/remediation` 附件区）**

- 白名单类型（与服务端一致）的附件行新增「预览」；弹窗内图片用 `<img>`、PDF/文本用 `<iframe>`（地址带 `inline=1`），右上「关闭预览」。
- 预览请求走浏览器原生资源加载（同站 Cookie 鉴权），不做 blob 中转，大文件不占页面内存。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 整改附件接口、整改页 |
| 接口 API | 是 | 下载端点新增可选 `inline` 参数（只增） |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端与前端版本部署 |
| 权限/安全 | 是 | 沿用 `workflow:read`；内联类型服务端定死、nosniff、PDF CSP sandbox |
| 审计 | 否 | 预览与下载同路径，均不写审计（既有口径） |

## 4. 兼容性与迁移

- 下载端点只增参数，旧客户端无感知；回滚：revert 本 CR。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `uv run pytest tests/test_remediation_attachments.py -q`：8 passed（含新增 1 项）；
- `uv run ruff check .`、`npx tsc --noEmit`：通过；
- 全量回归见 §5.3。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| txt 内联 | `text/plain`、`Content-Disposition: inline`、nosniff |
| png 内联（上传声明 text/html） | 服务端按扩展名返回 `image/png` |
| zip 内联 | 422「不支持在线预览」 |
| 普通下载 | 仍为 attachment 语义 |

**5.3 全量回归**

```text
uv run pytest -q
→ 803 passed, 6 skipped（v0.280.0 基线 802 + 本 CR 新增 1 项）
```

**5.4 浏览器与构建**

- `npm run build` 通过；
- 预览环境：种草一条 PNG 与一条 txt 附件——PNG 行「预览」打开弹窗显示图片、txt 以纯文本呈现，docx 行无「预览」按钮；关闭预览恢复列表；console 无错误。演示数据已清理。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署；
2. 无迁移与数据变更。

## 7. 遗留与下一步

- 预览类型白名单固定（PDF/图片/txt/md）；docx/xlsx 需客户端解析库，暂不预览；
- 无缩略图与版本；预览不写审计（与下载一致，若合规需要可统一补「附件查看」留痕）；
- 大文件预览受浏览器 PDF/图片解码能力约束，服务端无尺寸限制（上传上限既有）。

## 8. 决策记录

1. **服务端内联而非前端 blob**：`<img>/<iframe>` 直接指向带 `inline=1` 的接口，浏览器原生渲染 PDF/图片，不在 JS 里持有大文件；Cookie 同站鉴权天然生效。
2. **媒体类型由扩展名决定**：上传时记录的 `content_type` 来自客户端、可伪造（测试里用 `text/html` 冒充 png 即被纠正）；内联响应必须服务端定类型，配合 nosniff 与 PDF 的 CSP sandbox 收敛注入面。
3. **白名单外返回 422 而非回落下载**：静默回落到下载会让「预览」按钮行为不可预测；直接告知「只能下载」更清楚。
4. **预览与下载共用端点**：检索、租户校验、文件存在性检查全复用，只多一个响应头分支，避免第二条读路径漂移。