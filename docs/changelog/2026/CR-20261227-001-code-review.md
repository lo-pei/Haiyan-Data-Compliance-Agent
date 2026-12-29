# CR-20261227-001 · 全库代码审核（Open Code Review 2026-12-27）

## 元信息

| CR 编号 | CR-20261227-001 |
| --- | --- |
| 项目版本 | v0.368.1 → v0.368.2 |
| 变更类型 | docs（代码审核报告） |
| 日期 | 2026-12-27 |
| 责任人 | A（代码质量） |
| 关联里程碑 | 阶段三「工程与交付」 |
| 关联 CR | CR-20261217-323（上轮 P0 修复）、CR-20261224-467（原始审核 JSON 清理） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

用户要求使用 Alibaba Open Code Review（`@alibaba-group/open-code-review`）对当前项目做一次全库审核。上一轮审核为 2026-12-16（80 条），此后新增了复核转整改、规则 45 条、案例库、知识库等大量代码，需要重新建立代码质量基线。

## 2. 变更内容

- 使用 OCR v1.14.14 的 `ocr scan` 整文件模式，模型 `deepseek-flash`（复用项目 `.env` 的 OpenAI 兼容网关），会话 `ee35a775-d35a-4b27-87a1-037e803e26b8`。
- 范围 377 个文件，排除 `node_modules`、`.next`、`.venv`、`docs/changelog`、`eval/datasets`、`knowledge`、`var` 等；预算 400 万 token，实际 4,174,954，耗时 10m50s，`budget_exceeded=true`。
- 产出 **113 条评论**：high 9 / medium 68 / low 36 / critical 0；bug 48、maintainability 23、security 16、performance 12、test 9、documentation 2、other 2、style 1。
- 新增报告 [代码审核报告-20261227.md](../代码审核报告-20261227.md)：含 9 条 high 逐条读码核验、28 条 medium 精选、工具总体摘要、与上轮对照、修复顺序、复现命令与 113 条附录索引。
- 关键结论：
  - **P0 桌面壳信任边界**：`desktop/main.cjs` 缺 `will-navigate`、IPC 不校验 sender、`open-path` 可打开任意白名单后缀路径；
  - **P0 RLS 实际失效**：`FORCE RLS` 不约束 superuser，而默认 compose 用 `POSTGRES_USER` 连接；
  - **P0 运维脚本注入**：`scan-authed.mjs` 的 `shell:true` 字符串插值、`fetch-codex-manual.mjs` 的 curl 裸参数；
  - **P1 迁移完整性**：`0005` 缺回填、`0001` 缺 `(document_id,index)` 唯一约束、`0012` 租户默认空串、`0021` 未用 `batch_alter_table`、`env.py` 离线路径绕过版本表处理；
  - 上轮 `shoot.mjs` 的 `path` 遮蔽已修复；`scan-authed` 注入、`setup_branch_protection` 的 `restrictions=$null`、`globals.css` 对比度仍在。
- 本轮只出报告，未改业务代码。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 否 | 未改代码 |
| 接口 API | 否 | 未改接口 |
| 数据模型/迁移 | 否 | 未改迁移 |
| 配置/环境变量 | 否 | 未新增配置；OCR 配置写入本机工具配置，不入库 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 报告披露安全风险，但未包含密钥、Token 或真实客户数据 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

纯文档新增；不影响运行。原始 JSON 仅在本机临时目录，未入库（与 CR-467 的清理口径一致）。

## 5. 验证方式与结果

- 报告附录由 JSON 直接生成 113 行，级别/类别/位置与工具输出一致；
- 9 条 high 全部人工读码：`desktop/main.cjs` IPC 与导航、`0003_rls.py` + compose 用户、`scan-authed.mjs`、`splash-wave.html`、`globals.css`、V5 动画、`test-knowledge-lib.mjs` 均已确认；
- `check_changelog --mode all` 通过；
- 未跑 pytest / 前端构建（纯文档）。

## 6. 回滚方案

1. 删除 `docs/代码审核报告-20261227.md`；
2. 回退 `docs/changelog/README.md` 索引行、`STATE.md` 的版本与「代码审核」行、`docs/README.md` 的审核入口，以及版本号三处；
3. 本机原始 JSON 可保留或删除，不影响仓库。

## 7. 遗留与下一步

- P0：桌面壳导航/IPC/open-path 三处、RLS 连接角色、两个脚本注入；
- P1：迁移回填与唯一约束、隐私测试哨兵、焦点与对比度；
- 预算上限导致 6 个迁移文件在宽限轮未完成，可单独 `ocr scan --path alembic --max-tokens-budget 1500000` 补跑；
- 建议按「P0 一个 CR、迁移一个 CR、前端可访问性一个 CR」拆分修复，不要混在本次报告 CR 里。

## 8. 决策记录

1. **复用 `.env` 网关与 `deepseek-flash`**：不新增外部服务与密钥；模型名取自项目配置，报告注明。
2. **预算 4M 而非无限**：与上轮口径一致，优先保证核心代码覆盖；迁移尾部 6 个文件留待单独补跑。
3. **报告入库、原始 JSON 不入库**：报告含全部 113 条索引，原始 JSON 体积大且为工具中间产物。
4. **本轮不顺手修代码**：审核与修复分开，避免报告结论被「边审边改」稀释；P0 另立 CR。
