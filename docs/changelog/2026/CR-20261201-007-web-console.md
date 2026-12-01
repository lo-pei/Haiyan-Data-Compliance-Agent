# CR-20261201-007 · 前端控制台与设计规范落地

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261201-007 |
| 项目版本 | v0.3.0 → v0.4.0 |
| 变更类型 | feat |
| 日期 | 2026-12-01 |
| 责任人 | C（前端 & DevOps） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261201-006（补齐其「无前端」遗留） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

后端已具备登录、文档解析、规则审查能力，但没有可操作的界面，无法演示与试用。本次按 [Impeccable](https://github.com/pbakaus/impeccable) 与 [Taste Skill](https://github.com/Leonxlnx/taste-skill) 的设计方法建立前端，并先把方法沉淀为项目规范。

两个参考的定位不同：Impeccable 是界面评审与「反 AI 味」规则集，Taste Skill 是营销站的交付纪律。IDCA 是企业合规工作台，不能照搬营销站的摄影、shader 与叙事手法，故做了逐项取舍（见 `docs/design/DESIGN.md` §0）。

## 2. 变更内容

**设计规范**

- 新增 `docs/design/DESIGN.md`：反 AI 味 10 条硬约束、色彩（OKLCH 语义 token）、字体层级（衬线标题 + 无衬线正文 + 等宽编号）、间距栅格、组件规则、动效边界、八项验收清单。
- 明确不采纳项：摄影/拼贴版式、shader、滚动叙事、标题上方的圆角图标块、全站 Inter。

**前端应用 `apps/web`**

| 路由 | 内容 |
| --- | --- |
| `/login` | 左右分栏：品牌论述 + 登录表单 |
| `/` | 工作台：上传区（含拖拽）+ 文档表格 + 空态 |
| `/reviews/[id]` | 审查详情三栏：原文（风险高亮） / 风险清单 / 证据与法条 |

- 技术栈：Next.js 15.5 + React 19 + TypeScript + Tailwind v4，自托管设计 token，无组件库皮肤。
- 登录态存 localStorage，请求层统一注入 Token，401 自动清理并跳登录。
- 上传后自动发起审查并跳转详情；已解析文档可单独「发起审查」。

**后端配套**

- 新增列表接口：`GET /api/v1/documents`、`GET /api/v1/reviews`（支持 `document_id` 过滤与分页参数）。
- 新增 CORS 配置 `IDCA_CORS_ORIGINS`，默认放行 `localhost:3000` 与 `127.0.0.1:3000`。
- 服务方法由 `list` 改名为 `list_documents` / `list_reviews`：原名覆盖内置 `list`，导致同模块后续类型注解在类定义期报错。

**验收工具**

- 新增 `apps/web/scripts/shoot.mjs`：用本机 Chrome（puppeteer-core）登录后按 1440/1280/1024/768/390 截图，同时检测横向溢出并收集控制台错误。
- CI 新增 `web` 任务：`npm ci` → `tsc --noEmit` → `npm run build`，防止前端在无人察觉时构建失败。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `apps/web`；后端新增列表方法与 CORS |
| 接口 API | 是 | 新增 2 个 GET 列表接口；无破坏性变更 |
| 数据模型/迁移 | 否 | 沿用 0001–0004 |
| 配置/环境变量 | 是 | 新增 `IDCA_CORS_ORIGINS`；前端使用 `NEXT_PUBLIC_API_BASE` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 前端容器编排待补 |
| 权限/安全 | 是 | 前端拿到令牌后存于 localStorage；CORS 白名单收窄到本地开发域名 |

## 4. 关键决策

**D-1 自建工程配置而非脚手架**

`create-next-app` 在本机因全局目录权限失败，改为手写 `package.json` / `tsconfig` / `postcss` 配置，依赖仍走 npm 官方源。好处是配置完全可控，没有脚手架默认样式包袱。

**D-2 不引入组件库**

Tailwind v4 + 设计 token 直接实现，避免默认圆角、阴影与配色把设计语言带偏。代价是表单、表格组件需自行维护。

**D-3 Token 存 localStorage 而非 httpOnly Cookie**

- 理由：后端当前是 Bearer 方案，改 Cookie 需引入 CSRF 防护与刷新令牌，超出本次范围。
- 代价：XSS 可读取令牌。**上线前必须改为 httpOnly + SameSite Cookie 或引入短时令牌 + 刷新机制**，已记入遗留。

**D-4 三栏只在 ≥1280px 生效，以下堆叠**

合规审查的核心是「原文—风险—证据」对照，窄屏并排必然挤压；宁可堆叠也不做不可读的三栏。

## 5. 验证方式与结果

| 验证项 | 方式 | 结果 |
| --- | --- | --- |
| 静态检查 | `uv run ruff check .` | 通过 |
| 后端测试 | `uv run pytest -q` | 32 passed |
| 前端构建 | `npm run build` | 编译成功，首屏 JS 110 kB |
| 前端 CI | `web` 任务（npm ci / tsc / build） | 随本次提交生效 |
| 真实渲染 | `node apps/web/scripts/shoot.mjs` | 登录成功、三栏可见 |
| 响应式 | 1440/1280/1024/768/390 | 全部无横向滚动 |
| 控制台 | 收集 `console.error` 与 `pageerror` | 0 条（修复前有 favicon 404） |

**首轮发现并修复的缺陷**

| # | 缺陷 | 原因 | 修复 |
| --- | --- | --- | --- |
| 1 | 登录标题出现「据链」孤字换行 | 容器用 `max-w-[34ch]`，`ch` 按 14px 计算远窄于 32px 标题 | 改为固定 `max-w-[430px]`，字号回调至 32px |
| 2 | 原文栏条款标题重复出现两次 | `segment.heading` 即正文首行，渲染时又输出整段 | 正文剥离首行后再渲染 |
| 3 | 移动端导航被挤成竖排（「工作/台」） | `flex` 未禁换行 + 每项带「未开放」角标 | 加 `whitespace-nowrap`、小屏隐藏角标、容器横向滚动 |
| 4 | 控制台 favicon 404 | 未提供站点图标 | 新增 `app/icon.svg` |

## 6. 回滚方案

1. `git revert <本 CR 提交>`。
2. 删除 `apps/web`、`docs/design`。
3. 回退后端：删除两个列表接口与 CORS 中间件，`list_documents` / `list_reviews` 可保留（无副作用）。
4. 本地清理 `apps/web/node_modules` 与 `.next`。

## 7. 已知限制

- 令牌存 localStorage，存在 XSS 读取风险，上线前必须改 Cookie 方案。
- 无刷新令牌，8 小时过期后需重新登录。
- 列表无分页 UI，仅默认 20 条。
- 无报告导出、无风险项人工复核操作、无批量上传。
- 未接入 `npx impeccable detect` 做确定性扫描，当前依赖人工清单与截图。
- 前端未容器化，`deploy/compose` 仍只有 Postgres。

## 8. 下一步

1. 报告导出（DOCX/PDF）与风险项复核（采纳/驳回/改写）。
2. 审查异步化，前端改为任务进度 + 轮询。
3. 令牌改 httpOnly Cookie + 刷新令牌。
4. 接入语义通道后，三栏增加「语义判定」来源标识与冲突提示。
5. 前端容器化并入 compose，形成一键启动。
6. 把 `shoot.mjs` 接进 CI，作为视觉回归基线。
