# CR-20261202-051 · 一键容器化、RLS 真库验证与登录态设计扫描

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-051 |
| 项目版本 | v0.26.0 → v0.27.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（平台 / 前端 / 运维） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261201-006（RLS 策略）、CR-20261201-008（Impeccable 门禁）、CR-20261202-047（审查任务队列） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

STATE §8 剩余三项都卡在环境前提上，本次一次性补齐：

- **容器化**：compose 里只有 Postgres，API 与前端要手工起，无法一键启动；
- **RLS**：策略只写在迁移 0003 里，从未在真实 PostgreSQL 上验证过非授权租户能否越权；
- **设计扫描**：CI 只扫登录页，工作台与审查详情因为需要登录态而长期缺席门禁。

## 2. 变更内容

**2.1 容器化**

- 新增 [deploy/api.Dockerfile](../../../deploy/api.Dockerfile)：`uv` 官方 Python 3.12 镜像，先装依赖再拷源码；入口先 `alembic upgrade head` 再起 uvicorn。
- 新增 [apps/web/Dockerfile](../../../apps/web/Dockerfile)：Node 22 三阶段（deps → builder → runner），基于 Next standalone 产物运行。
- [apps/web/next.config.ts](../../../apps/web/next.config.ts) 开启 `output: "standalone"`。
- [deploy/compose/docker-compose.yml](../../../deploy/compose/docker-compose.yml) 补 `api` 与 `web` 服务：依赖 postgres 健康、存储卷 `idca-storage`、两个健康检查；JWT 密钥用 `${IDCA_JWT_SECRET:?...}` 强制设置。
- 新增 [deploy/compose/.env.example](../../../deploy/compose/.env.example)、根目录 [.dockerignore](../../../.dockerignore)、[apps/web/.dockerignore](../../../apps/web/.dockerignore)。

**2.2 RLS 真库验证**

- 新增 [tests/test_rls_postgres.py](../../../tests/test_rls_postgres.py)：未设置 `IDCA_TEST_POSTGRES_URL` 时整模块跳过，不影响本地 SQLite 测试。
- 测试创建非超级用户角色 `idca_rls_app`（超级用户会绕过 RLS），验证四项：本租户可读、无租户上下文零可见、跨租户插入被拒绝、`segments` 与父文档同口径隔离。
- CI 新增 `rls` 任务：Postgres 16 service + `alembic upgrade head` + 定向 pytest。

**2.3 登录态设计扫描与视觉基线**

- 新增 [apps/web/scripts/scan-authed.mjs](../../../apps/web/scripts/scan-authed.mjs)：Puppeteer 登录后把同一浏览器通过 `--remote-debugging-port` 暴露给 `impeccable detect --cdp`，扫描工作台与审查详情，覆盖 1280×800 / 390×844；primary finding 即失败。
- 新增 [scripts/seed_demo_review.py](../../../scripts/seed_demo_review.py)：CI 里现场上传示例文档并等审查完成，输出 `REVIEW_ID`，不依赖手工造数。
- CI 新增 `design` 任务：起 API（SQLite）→ 造审查样本 → 构建并启动前端 → 登录态扫描 → `shoot.mjs` 多视口截图 → 上传截图产物作为视觉基线。
- [docs/design/DESIGN.md](../../design/DESIGN.md) §7 同步登录态扫描说明与已知边界。

**2.4 扫描暴露的视觉修正**

- `--warn` 由 `oklch(0.62 0.13 70)` 调深到 `oklch(0.52 0.13 70)`：原琥珀在纸色底上仅 3.6:1，低于 4.5:1 门槛；同步更新 DESIGN.md 色彩表。
- [AppShell.tsx](../../../apps/web/src/components/AppShell.tsx) 未开放导航项去掉 `text-ink-muted/50`（实际对比度 2.2:1），改用正常次要色。
- 审查详情三栏在 xl 档加 `max-h-[74vh]` + 纵向滚动，消除「首屏单列远超一屏」的布局告警，与原文栏现有滚动行为对齐。

**2.5 附带修复：审查测试竞态**

`ReviewService.create()` 新增 `enqueue: bool = True`。此前 `test_semantic` 三个用例直接 `create` 后同步 `execute`，而同进程 worker 会领取同一队列任务并覆盖结论，导致偶发 `source=rule`（本次全量测试复现 1 次）。测试改用 `enqueue=False`，生产路径默认入队不变。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 Dockerfile、compose 服务、扫描/造数脚本、RLS 测试；改动 `next.config.ts`、`globals.css`、`AppShell.tsx`、审查详情页、`reviews/service.py`（新增参数）、CI |
| 接口 API | 否 | 无接口变更 |
| 数据模型/迁移 | 否 | 复用 0003 RLS 策略与既有迁移链 |
| 配置/环境变量 | 是 | compose 新增 `IDCA_JWT_SECRET` 等；CI 新增 `IDCA_TEST_POSTGRES_URL` |
| 规则 DSL | 否 | — |
| 部署清单 | 是 | `docker compose up -d --build` 可一键启动 postgres + api + web；首次需复制 `.env.example` |
| 权限/安全 | 是（验证） | RLS 测试覆盖跨租户读写；compose 强制显式 JWT 密钥 |

## 4. 兼容性与迁移

- 既有 `docker compose` 只有 Postgres 的用法保留；新增服务不影响只起数据库的旧流程。
- `output: "standalone"` 只影响构建产物，`npm run dev` / `npm run start` 行为不变。
- `ReviewService.create` 新增仅关键字参数且有默认值，既有调用方无需改动。
- 本地测试仍不依赖 Postgres：RLS 模块在缺少环境变量时跳过；CI 的 `quality` 任务同样跳过。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests eval alembic scripts` 通过 |
| 单元测试 | **125 passed, 4 skipped**（RLS 模块本地跳过；语义竞态修复后连续 3 次通过） |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 迁移 | `alembic check` 无漂移 |
| 登录态扫描 | 本地实跑 `scan-authed.mjs`：工作台/审查详情 × 1280/390 全部 `status=0`，仅剩一条 advisory（断行孤词，不阻塞） |
| 截图 | `shoot.mjs` 五档工作台 + 四档审查详情均无横向溢出 |
| 配置语法 | PyYAML 解析 `ci.yml`（jobs: changelog/quality/rls/design/web）与 compose（services: postgres/api/web）通过 |
| 未验证 | 本机无 Docker，镜像构建与 CI 三个新任务未实际执行；RLS 仅能在 CI 的 Postgres 上跑 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`：回到仅 Postgres 的 compose、无登录态扫描的 CI；
2. 无迁移需要回退；
3. 若只需关掉扫描门禁，可从 CI 移除 `design` 任务；RLS 任务可单独移除，测试文件会自动跳过；
4. 视觉调整回滚后对比度告警会重新出现，属预期。

## 7. 关键决策

**D-1 API 镜像入口执行迁移**

私有化部署没有独立迁移阶段，让容器启动时 `alembic upgrade head` 可避免「起了服务但表还旧」。代价是多实例同时启动会并发迁移；当前按单实例设计，多副本部署时需拆成独立 init job（已知限制）。

**D-2 前端用 standalone 产物**

Node 三阶段 + standalone 只带运行所需文件，镜像明显小于整仓拷贝；`NEXT_PUBLIC_API_BASE` 默认留空，浏览器按页面主机名访问 8000 端口，与 compose 端口映射一致。

**D-3 RLS 必须用非超级用户验证**

Postgres 超级用户始终绕过 RLS，用 `POSTGRES_USER` 直接连库测出来的「隔离成功」是假象。测试显式建 `idca_rls_app`（LOGIN、无超级权限）并仅授予 CRUD。

**D-4 设计扫描走 CDP，不改造 Impeccable**

`impeccable detect` 的 URL 模式无法带登录 Cookie；与其等待上游支持鉴权，不如由 Puppeteer 完成登录，再把同一浏览器通过 `--cdp` 交给扫描器。视口切换在扫描前由脚本完成，扫描器本身不碰页面。

**D-5 截图只做产物基线，不做像素比对**

先解决「有没有图、有没有溢出」，像素 diff 需要稳定的字体与渲染环境，等基线积累后再接。

**D-6 竞态修复放在服务层而非测试层**

测试里手工删队列行仍有窗口；`enqueue=False` 从源头保证「同步执行」不会同时被 worker 领取。

## 8. 已知限制

- 本机无 Docker，镜像构建、compose 起服务、CI 的 `rls` / `design` 任务均未实际执行，首次推送需观察流水线。
- API 容器启动即迁移：多副本并行启动会竞争迁移锁；生产多实例应改用独立迁移 Job。
- 前端镜像只支持同站部署（`NEXT_PUBLIC_API_BASE` 留空走同主机 8000 端口）；跨域部署需显式配置并处理 Cookie SameSite。
- RLS 只覆盖 `documents` / `segments`；`reviews`、`findings`、`audit_logs` 仍只有应用层租户过滤。
- 设计扫描依赖 GitHub 托管镜像预装的 Chrome；若镜像变更需自行安装或设置 `CHROME_PATH`。
- 截图基线只上传产物，无像素对比与阈值告警。
- `--cdp` 扫描按页面当前视口执行，不支持扫描器内部切换响应式档位。
- 视觉修正只覆盖被扫描的工作台与审查详情；审计页未纳入登录态扫描。

## 9. 下一步

1. 语义通道真实模型评测（STATE §8 第 1 项，唯一未过门槛的是 17-001 空泛目的）。
2. 首次推送后核对 `rls`、`design` 任务，必要时补 Chrome 安装或放宽视口。
3. 把审计页纳入登录态扫描；截图基线接入像素对比。
4. 分类分级、DPIA/事件响应、法规库检索；报告模板客户化与批量复核。
