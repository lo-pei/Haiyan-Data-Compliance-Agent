# CR-20261204-147 · 前端容器化收尾与编排静态校验

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-147 |
| 项目版本 | v0.109.0 → v0.110.0 |
| 变更类型 | fix |
| 日期 | 2026-12-04 |
| 责任人 | A（平台与部署） |
| 关联里程碑 | M2 试点准备（一键部署） |
| 关联 CR | CR-20261202-051（容器化与 RLS 设计）、CR-20261202-054（PG 迁移修复）、CR-20261204-146（RLS 实测） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

容器化骨架（CR-051）早已就位：`deploy/api.Dockerfile`、`apps/web/Dockerfile`
（Next standalone 三阶段）、compose 三服务 postgres/api/web。收尾时发现三件事：

1. **工程侧遗留表陈旧**：「前端未容器化 / compose 只有 Postgres」自 v0.27.0 起就不
   成立，误导后来者重复规划；
2. **web 的 API 地址配置实际不生效**：compose 只给 web 传运行时环境变量
   `NEXT_PUBLIC_API_BASE`，而 Next.js 在**构建期**把 `NEXT_PUBLIC_*` 内联进前端
   产物；Dockerfile 虽声明了同名 `ARG`，compose 却没传 `build.args`，构建时永远是
   默认空值——想指向独立 API 域名的部署会静默失效；
3. **编排没有任何静态校验**：context/dockerfile 路径、端口映射与 EXPOSE、健康依赖、
   命名卷声明、构建参数是否传入，全都只能等 `docker compose up` 才暴露；本机没有
   Docker，问题会一路带到用户机器上。

## 2. 变更内容

- `deploy/compose/docker-compose.yml`：web 服务的 `build` 增加
  `args: NEXT_PUBLIC_API_BASE: ${NEXT_PUBLIC_API_BASE:-}`，让构建期变量真正生效；
  运行时环境变量保留（服务端组件仍可读）；
- `deploy/compose/.env.example`：补 `NEXT_PUBLIC_API_BASE` 注释示例，注明构建期
  生效、修改后需重建 web 镜像；
- 新增 `scripts/check_compose.py`：不依赖 Docker 的编排静态校验——
  - 每个 build 服务的 context / dockerfile 必须存在；
  - 宿主端口映射里的容器端口必须在 Dockerfile 中 EXPOSE；
  - `depends_on` 中 `condition: service_healthy` 的依赖必须定义 healthcheck；
  - 服务引用的命名卷必须在顶层 `volumes` 声明；
  - Dockerfile 里 `NEXT_PUBLIC_*` 构建参数必须由 `build.args` 传入（防止本 CR 修复
    的静默失效回归）；
- `.github/workflows/ci.yml`：
  - `quality` 任务在 ruff 之后新增「编排静态校验」（`python scripts/check_compose.py`）；
  - 新增 `images` 任务：在 GitHub 运行器上实际 `docker build` API 镜像与前端镜像
    （不推送），让 Dockerfile 的破坏在 CI 可见——此前从未有任何任务构建过镜像。
- 文档：`docs/下一步清单.md` 工程侧遗留表两行改为已完成状态（见第 7 节）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `scripts/check_compose.py` |
| 前端页面 | 否 | 页面代码不变 |
| 接口 API | 否 | 不涉及 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 是 | compose 构建参数补 `NEXT_PUBLIC_API_BASE`（默认空值行为不变） |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 是 | web 镜像构建参数修正；新增编排校验脚本可直接本地运行 |
| 权限/安全 | 否 | 不涉及 |

## 4. 兼容性与迁移

- 默认部署（`NEXT_PUBLIC_API_BASE` 不设）：构建参数为空，浏览器按页面主机名访问
  8000 端口，行为与旧版完全一致；
- 指定了独立 API 域名：重建 web 镜像后配置才真正生效（这正是修复点）；
- 静态校验脚本只读文件，不改变任何行为；CI 新增 `images` 任务不推送、不部署。

## 5. 验证方式与结果

**5.1 前端构建（对应 Dockerfile builder 阶段）**

- `cd apps/web && NEXT_TELEMETRY_DISABLED=1 npm run build`：**成功**，全部页面/路由
  产出，`.next/standalone/server.js` 存在（runner 阶段 COPY 的正是它）；
- `npm run typecheck`：通过（含 CR-144/145 全部前端改动）；
- `node_modules` 由既有 `package-lock.json` 安装，`npm ci` 路径与镜像一致。

**5.2 编排静态校验**

- 修复后：`python scripts/check_compose.py` → `compose 校验通过`；
- 反向用例：把 web 的 `build.args` 删掉重新校验，精确报出
  「服务 web 的 Dockerfile 声明构建参数 NEXT_PUBLIC_API_BASE，但 build.args 未传入」；
  把 compose 拷到其他目录校验，报出 context 不存在——两类错误都能拦住；
- `ruff check scripts/check_compose.py`：通过。

**5.3 全量回归（覆盖 CR-144~147 全部改动）**

- `IDCA_TEST_POSTGRES_URL=postgresql+asyncpg://postgres@127.0.0.1:55432/postgres`
  下 `pytest -q`：**461 passed + 1 skipped**（跳过项为 MySQL 连接器，需
  `IDCA_TEST_MYSQL_URL`）；不设该变量时 456 passed + 6 skipped；
- `ruff check src tests scripts`、`alembic check`（SQLite）、
  `python scripts/check_compose.py`、`python scripts/check_changelog.py --mode all`
  均通过。

**5.4 未能本地验证的部分**

- 本机无 Docker：镜像实际构建由新增的 CI `images` 任务承担，首次推送后观察；
- `docker compose up` 的运行时行为（健康检查时序、卷挂载）仍无本机证据。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. compose 回滚后默认空值部署不受影响；已按修复后构建的镜像可继续运行；
3. 无数据操作。

## 7. 遗留与下一步

- 镜像构建与 compose 一键启动的真实执行依赖 CI `images` 任务或具备 Docker 的
  环境；本机只有静态校验（路径/端口/健康依赖/卷/构建参数五类）；
- `scripts/check_compose.py` 不解析 Dockerfile 的 RUN/COPY 合法性，只查 EXPOSE 与
  ARG；镜像构建任务补上这一层；
- 工程侧遗留表已更新：RLS 未实测 → 第 128 项（v0.109.0 本机 PG 16 实测）；
  前端未容器化 → 本 CR（v0.110.0）。

## 8. 决策记录

- **构建参数走 compose `build.args` 而不是改成运行时注入**：Next.js 的
  `NEXT_PUBLIC_*` 是构建期内联语义，改运行时注入需要引入动态配置端点，远超本次
  收尾范围；
- **静态校验用脚本而不是新依赖**：项目已直接依赖 PyYAML，`scripts/` 已有同类校验
  脚本（`check_changelog.py`），保持风格一致；
- **CI 只构建不运行镜像**：镜像能构建是最容易回归破的一环；compose 运行时验证
  需要带服务依赖的集成环境，放到后续验收；
- **遗留表按「已改…（第 N 项）」惯例标注而不是删行**：保留问题演进的可见性。