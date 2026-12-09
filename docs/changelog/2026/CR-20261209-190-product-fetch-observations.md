# CR-20261209-190 · 产品审查：安全抓取器与页面观测基础设施

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261209-190 |
| 项目版本 | v0.149.0 → v0.150.0 |
| 变更类型 | feat（新增平台抓取基建：SSRF 加固单页抓取、静态 HTML 事实抽取、页面观测项与产品级结论；无 API/迁移） |
| 日期 | 2026-12-09 |
| 责任人 | A（后端） |
| 关联里程碑 | M1 内测 · 产品审查能力第 1/5 步 |
| 关联 CR | 产品/平台合规审查实施计划（CR-190 ~ CR-194）；本 CR 为第 1 步：抓取与观测基建 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

新增能力：用户选择某产品或平台做数据合规审查——系统进入其网页（或使用用户粘贴的正文），判断其个人信息保护合规状况并出具报告，报告再由独立 agent 复核。在整体设计中（见计划文件与后续 CR），本 CR 先交付最小、可单独验证的地基：

- **安全抓取**：面向「用户输入的任意 URL」出站，必须先解决既有先例（`law/watch.py` 的 `validate_url` 只查 scheme/netloc）不够的问题——补 SSRF 加固、逐跳重定向复验、响应体上限与类型白名单，快照（gzip + SHA-256 + 时间 + final_url）留证。
- **静态抽取**：不执行 JS，用标准库 `HTMLParser` 抽取可见文本、链接、脚本域名、表单与隐私政策候选——这是后续「页面观测项」的唯一证据来源。
- **观测与结论**：把抽取结果转成固定观测项（HTTPS、政策入口/可达性、Cookie/同意提示、收集表单、第三方脚本、跟踪域名），并给出产品级三档结论的纯函数，供后续产品审查服务与报告复用。

## 2. 变更内容

### 2.1 平台抓取器（新增 `platform/webfetch.py`）

- `ensure_public_url`：scheme 仅 http/https；拒绝 userinfo 与非 80/443 端口；IP 字面量与 DNS 解析结果（可注入 resolver）必须全部 `ipaddress.is_global`（拒绝 private/loopback/link-local/reserved/CGNAT 等）；解析失败转用户可读 `FetchError`。
- `fetch_page`：`follow_redirects=False` 手动逐跳，**每一跳重新做 URL + IP 校验**（防重定向到内网），跳数上限 `IDCA_PRODUCT_FETCH_MAX_REDIRECTS`（默认 5）；固定 UA `IDCA-Product-Review/1.0`、无 Cookie/Authorization；超时 `IDCA_PRODUCT_FETCH_TIMEOUT_SECONDS`（默认 10s）；流式读取累计解码后字节超过 `IDCA_PRODUCT_FETCH_MAX_BYTES`（默认 2 MB）即中止（防压缩炸弹）；Content-Type 限 text/html、application/xhtml+xml、text/plain；≥400 视为失败不重试。
- 快照：`FetchedPage` 携带 requested/final_url、HTTP 状态、content_type、charset、fetched_at、原始字节、SHA-256、`gzip.compress(mtime=0)` 压缩字节、重定向链、耗时、解码文本与 `HtmlFacts`。
- 已知残留（写入模块 docstring 与 STATE §7）：DNS rebinding 的 TOCTOU 窗口未根除，部署侧建议出口白名单/代理；不支持非标准端口；不检查 robots/ToS。

### 2.2 静态 HTML 抽取（新增 `knowledge/html_facts.py`）

- `extract_facts(html_text, page_url) -> HtmlFacts`：标准库 `HTMLParser`（`convert_charrefs=True`）；跳过 script/style/noscript/template/svg/canvas；块级标签断行；实体解码；`<base href>` 参与相对地址解析（与浏览器行为一致）。
- 事实：`title`、可见 `text`、链接（绝对化，跳过 `javascript:`/`mailto:`/`tel:`/`data:`）、`script_hosts` 与 `third_party_script_hosts`、内联脚本计数、表单 `action/method/fields`、`collected_fields`（email/tel/手机/姓名/身份证等字段名启发式）、`policy_candidates`（链接文本强关键词 + 地址弱信号 + 同域加分，≥3 分入选，按分数排序取前 3）。
- `text_mentions_policy`：正文关键词判断（粘贴文本模式用）。
- 畸形 HTML 不抛异常，按已解析部分返回。

### 2.3 页面观测与产品级结论（新增 `domains/compliance/product_observations.py`）

- `OBSERVATION_SPECS` 七个观测项：`https_transport`、`privacy_policy_link`、`privacy_policy_reachable`、`consent_mechanism`、`pi_collection_form`、`third_party_scripts`、`tracker_domains`；每项固定携带 `label / heuristic / false_positive_hint`（报告如实披露方法与局限）。
- `observe(PageEvidence)`：按页事实生成观测；粘贴模式（`facts=None`）下 DOM 类观测一律 `unknown`，仅保留文本类启发式；`privacy_policy_link` 缺失且非粘贴时给出 `high`（对应「无政策入口 → 高风险」口径）；跟踪域名命中内置清单（分析/广告域名后缀）记 `medium`。
- `derive_verdict(observations, finding_severities)`：三档——`high_risk`（任一观测或 finding 为 high）/ `attention`（存在 medium/low）/ `no_issue`（否则）；`VERDICT_LABELS` 提供「发现高风险项 / 发现需关注项 / 未发现明显问题（不代表合规）」。

### 2.4 配置与示例

- `platform/config.py` 新增：`product_fetch_timeout_seconds`（10）、`product_fetch_max_bytes`（2 MB）、`product_fetch_max_redirects`（5）、`product_pasted_max_chars`（200000），环境变量统一 `IDCA_` 前缀。
- `.env.example` 增加对应示例与注释。

### 2.5 测试（新增三组，零外网）

- `tests/test_webfetch.py`（8 用例）：非法目标矩阵（ftp/file/userinfo/非标准端口/回环/链路本地/私网解析/解析失败）、快照字段（SHA-256、gzip 往返、UA 与无 Cookie）、重定向链逐跳、重定向到私网拒绝、跳数上限、内容类型与 HTTP 错误、响应体上限、网络异常包装。
- `tests/test_html_facts.py`（7 用例）：文本与实体、脚本/样式排除、base href 解析、脚本域名判定、表单字段、政策候选排序、畸形 HTML、正文关键词。
- `tests/test_product_observations.py`（5 用例）：无政策→high_risk、跟踪域名/脚本→attention、无同意提示且有上下文→medium、粘贴模式 DOM 观测 unknown、finding 高严重度直接 high_risk。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移、无表结构变化 |
| 后端接口 | 无新增路由（纯基建模块） |
| 前端 | 无变化 |
| 配置与运维 | 新增 4 个抓取边界配置；不新增出站行为（尚无调用方） |
| 角色 | 不变 |

## 4. 兼容性与迁移

- 纯增量：三个新模块此前不存在，无调用方；配置项均有默认值，旧部署不受影响。
- 回滚 = 撤回本 CR 提交；无迁移、无数据变更。
- 后续 CR-191 会引入调用方（产品审查服务）；届时抓取行为才对外生效。

## 5. 验证方式与结果

### 5.1 静态检查

- `ruff check`（本 CR 全部改动文件）：通过；
- 无迁移改动，`alembic check` 不受影响（全量回归中包含）。

### 5.2 聚焦测试

```text
pytest tests/test_webfetch.py tests/test_html_facts.py tests/test_product_observations.py -q
→ 20 passed in 0.40s（全部经 MockTransport / 注入解析器 / 纯函数，零外网）
```

### 5.3 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 663 passed, 6 skipped in 217.58s (0:03:37)（643 项基线 + 新增 20 项抓取/抽取/观测用例；6 项按环境跳过）
```

## 6. 回滚方案

- 撤回本 CR 提交：删除 `platform/webfetch.py`、`knowledge/html_facts.py`、`domains/compliance/product_observations.py` 与三组测试，还原 `config.py` 与 `.env.example`；无迁移、无数据变更。

## 7. 遗留与下一步

- **下一步（CR-191）**：产品审查数据模型（3 张表，迁移 0061）、`DocumentService.create_from_text`、产品审查服务（抓取→观测→建档→入队→惰性定稿）、API 与三格式报告；
- 抓取残留风险：DNS rebinding TOCTOU 未根除；不支持非 80/443 端口；不检查 robots.txt/ToS（上线前法务评估，建议出口白名单/代理）；
- 抽取局限：不执行 JS，SPA 动态渲染的链接/表单/同意组件会漏检（观测统一标注 unknown 与误报提示，粘贴正文兜底）；iframe 内容不解析；
- 观测规则为内置常量（TRACKER_SUFFIXES/CMP_HOST_HINTS/CONSENT_TERMS），后续可外置 YAML 并升版本；
- 快照存储与留存清理、页面观测的人工复核入口在后续 CR 处理。

## 8. 决策记录

1. **抓取安全先于功能**：面向任意用户输入 URL 的抓取是典型 SSRF 面，先独立成 CR 交付并测试，再让业务调用——避免把安全校验混在业务 CR 里被稀释。
2. **逐跳手动重定向**：`follow_redirects=True` 无法在每一跳做 IP 校验；手动循环使「重定向到内网」在请求前即被拒绝。
3. **按解码后字节限额**：httpx 自动解压 content-encoding，按解码后累计字节中止，可同时防压缩炸弹与超大页面。
4. **stdlib HTMLParser 而非引入 bs4**：只需少量事实（文本/链接/脚本/表单），标准库足够且不增依赖，符合「组件越少越可预测」。
5. **观测≠事实声明内置到数据结构**：每条观测强制携带 `heuristic` 与 `false_positive_hint`，报告与 UI 无法省略误报提示——把如实口径做成数据契约而不是文档约定。
6. **粘贴模式 DOM 观测一律 unknown**：没有抓取就没有 DOM 证据，宁缺勿猜；结论映射函数对 unknown 不计风险，仅高置信的 evidence 驱动结论。