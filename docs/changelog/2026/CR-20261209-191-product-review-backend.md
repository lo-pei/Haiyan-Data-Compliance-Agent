# CR-20261209-191 · 产品审查：数据模型、主链路与三格式报告

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261209-191 |
| 项目版本 | v0.150.0 → v0.151.0 |
| 变更类型 | feat（产品审查后端主链路：3 张新表 + 迁移 0061、纯文本建档、抓取→观测→复用审查流水线→惰性定稿、API 与 Markdown/Word/PDF 报告） |
| 日期 | 2026-12-09 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 产品审查能力第 2/5 步 |
| 关联 CR | CR-20261209-190（抓取与观测基建）；后续 CR-192（独立复核 agent + 前端页） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-190 交付了抓取、静态抽取与页面观测的纯函数基建，但没有调用方。本 CR 把「产品/平台合规审查」的主链路打通：

- 用户提交产品名 + 网址（或粘贴正文兜底）→ 服务端抓取首页并留快照 → 自动发现隐私政策并抓取 → 生成 7 项页面观测；
- 政策/粘贴正文经新增的纯文本建档进入**现有审查流水线**（33 条规则 + 语义通道），不另起 worker；
- 内容审查完成后「惰性定稿」产品级三档结论（条件更新，幂等）；
- 提供创建/列表/详情/报告三个格式的 API；独立复核 agent 与前端页面留给 CR-192。

## 2. 变更内容

### 2.1 数据模型与迁移（0061）

- `product_reviews`（35 列）：产品名/输入与最终 URL、证据来源与抓取状态、HTTP 状态与抓取时间、原始 HTML 的 gzip 快照 + SHA-256 + 字节数、fetch_meta（重定向链/content-type/charset/耗时）、页面标题与正文长度、隐私政策地址/状态/指纹、`document_id` 与 `review_id`（FK SET NULL，审查清理不删证据）、状态机（pending/running/completed/failed）、三档 verdict 与依据快照、内容提示、复核状态/模型/Prompt 版本/错误、创建人。
- `product_observations`：7 个观测项一行一条，含 status/severity/evidence/detail/heuristic/false_positive_hint；`(product_review_id, key)` 唯一。
- `product_reviewer_notes`：独立复核逐条意见（run_id/model/prompt_version/target/stance/comment/quote），CR-192 写入。
- 迁移 `alembic/versions/0061_product_reviews.py`（down_revision `0060_audit_log_trace_id`），SQLite/PG 兼容；`alembic upgrade head` + `alembic check` 零漂移。

### 2.2 纯文本建档（`DocumentService.create_from_text`）

- 新增 `create_from_text(tenant_id, filename, text, declared_scope)`：非空校验后按 Markdown 编码走既有 `ingest`（解析→切分→状态机），为「抓取/粘贴正文直接进入审查」提供最短路径；空文本抛 `AppError`。

### 2.3 产品审查服务（`domains/compliance/product.py`）

- `ProductService.create`：标题/正文长度/URL 形态校验（422，附「可粘贴正文」提示）；抓取首页（沿用 CR-190 的 SSRF 加固抓取器，可注入 fetcher 供测试）；政策候选发现（同域优先，取第一名）并进行第二次抓取（可见正文 ≥500 字才算可达）；生成观测；选择审查文本（政策正文 `full` > 粘贴正文 `fragment`）；页面正文 <200 字给出「疑似 SPA」提示；持久化产品行与观测行；可审时 `create_from_text` + `ReviewService.create(enqueue=True)`（同事务入队）→ `status=running`；无可审文本时直接定稿（`derive_verdict`，典型为「发现高风险项」）。
- `get`：读取前**惰性定稿**——关联审查 `completed` 时按 findings 严重度与观测重算 verdict 并条件更新（`WHERE status='running' AND verdict=''`，幂等、并发安全）；审查 `failed` 时产品置 failed 并记录原因；返回详情（产品 + 观测 + 审查 + 复核意见）。
- `list_products`：租户内按创建时间倒序分页。
- `review_summary`：findings 计数（高/中/低）、覆盖缺口数（`is_coverage_gap`）、语义状态、规则集版本，详情接口与报告共用。
- **报告三格式**：`report_markdown/report_docx/report_pdf`（仿 DPIA 的独立报告函数，不改既有 `build_*` 签名）。章节：基本信息与证据来源 → 口径与免责 → 产品级结论（含计数依据）→ 页面可观测事实（含启发式与误报提示）→ 隐私政策内容审查（逐条 finding 表）→ 独立复核意见（CR-192 前为「尚未执行」）→ 建议与后续 → 附录局限。Word/PDF 复用封面、页脚、租户抬头与版式基建。
- `_safe_filename`：标题进文件名前清洗路径分隔符与控制字符（自查发现：含 `/` 的标题会沿存储层拼路径）。

### 2.4 API（`/api/v1/product-reviews`）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `""` | `review:write` | 创建（201），审计 `product_review_created`（不记完整 URL 与正文） |
| GET | `""` | `review:read` | 列表（limit/offset，含 verdict 中文标签） |
| GET | `/{id}` | `review:read` | 详情（观测、内容审查摘要、复核意见；必要时惰性定稿） |
| GET | `/{id}/report?format=md\|docx\|pdf` | `review:read` | 导出（仅 completed；审计 `product_review_exported`） |

- 权限复用 `review:read/review:write`（不新增权限码，取舍见 §8）；`api/main.py` 注册路由；`api/schemas.py` 新增 7 个读写模型。

### 2.5 测试

- `tests/test_documents.py` 增补 `create_from_text`（parsed/字符偏移/空文本拒绝）。
- 新增 `tests/test_product_reviews_api.py`（8 用例，全部零外网、抓取器以 monkeypatch 注入）：政策路径全链路（创建→观测→入队→轮询→惰性定稿→三格式报告→审计）；PDF 中文字体缺失时 skip（本机实测通过）；无政策直接 high_risk；粘贴模式不调用抓取器且 DOM 观测 unknown；抓取失败无兜底 422（提示可粘贴）；权限（审计员 403）与租户隔离（404）；`_safe_filename` 路径分隔符。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 新增 3 张表（迁移 0061），无既有表变更 |
| 后端接口 | 新增 `/api/v1/product-reviews` 4 个端点；既有接口不变 |
| 渲染 | 产品审查复用既有 worker/队列与审查流水线（不新增后台进程） |
| 配置与运维 | 沿用 CR-190 的 4 个抓取配置；无新增 |
| 角色 | 复用 `review:*`，角色预设不变 |

## 4. 兼容性与迁移

- **升级**：`alembic upgrade head` 创建 3 张新表；既有数据与行为不受影响（本 CR 只新增）。
- **降级**：`alembic downgrade -1` 删除 3 张表 + 回滚路由/服务代码；产品审查数据随之丢弃（尚无外部依赖）。
- **版本耦合**：前端页与复核端点在 CR-192 提供；当前仅 API 可用。

## 5. 验证方式与结果

### 5.1 静态检查与迁移

- `ruff check .`：通过；
- `alembic upgrade head` + `alembic check`：无漂移。

### 5.2 聚焦测试

```text
pytest tests/test_documents.py tests/test_product_reviews_api.py -q
→ 14 passed in 11.21s（抓取全部经注入 fetcher，零外网）
```

- 自查中发现并修复：fpdf `first_row_as_headings=True` 需要加粗字体（cjk 未注册粗体）→ 改为普通表头行；标题含路径分隔符 → `_safe_filename`；`Review.created_by` 列宽 36 不适合邮箱 → 产品服务把用户 id 传给审查、邮箱留在产品行。

### 5.3 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 671 passed, 6 skipped in 217.05s (0:03:37)（663 项基线 + 新增 8 项产品审查用例；6 项按环境跳过）
```

## 6. 回滚方案

- 撤回本 CR 提交 + `alembic downgrade -1`：删除三张表与路由，还原 `main.py`/`schemas.py`/`documents/service.py`；无既有数据受影响。

## 7. 遗留与下一步

- **CR-192**：独立复核 agent（触发端点、`product_reviewer_notes` 写入、报告复核章节生效）与前端 `/product-review` 页面；
- 抓取失败后的「重试」暂无独立端点：可重新发起一次产品审查（如需原单重试另立 CR）；
- 快照 gzip 存库无留存清理（与审查留存策略后续统一）；
- 观测规则与跟踪域名清单为内置常量；粘贴模式无法观测 DOM（未知项不参与结论）；
- 产品列表无状态/关键词筛选与页码跳转；
- 内容审查失败时错误写入 `fetch_error` 字段（复用单列，语义上包含「内容审查失败」前缀）。

## 8. 决策记录

1. **复用既有审查流水线而非新建 worker**：政策正文本质是一份文档审查；`DocumentService.create_from_text` + `ReviewService.create` 让产品审查自动获得规则/语义/复核/留存全部能力，后台零改动。
2. **惰性定稿而非改造 worker 收尾**：worker 不知道产品审查的存在；在读取详情时按关联审查终态条件更新产品结论，幂等且不侵入队列逻辑。
3. **无政策直接定稿 high_risk**：按用户口径「无隐私政策 → 高风险」，且避免把产品页正文当「政策」审查产生误导。
4. **报告独立函数而非扩展 `build_*`**：DPIA 先例证明独立函数可自由组织「观测/复核」章节并复用品牌与 PDF 基建，不破坏既有三模板签名。
5. **权限复用 `review:*`**：避免新增权限码牵动角色预设迁移；代价是产品审查与普通审查在权限粒度上不可分（后续可单独 CR 细分 `product:*`）。
6. **`Review.created_by` 用用户 id、产品行存邮箱**：审查列宽 36 为既有约束，邮箱（可达 254）会超宽；产品行 `created_by` 为 String(120)，保留可读的操作者。