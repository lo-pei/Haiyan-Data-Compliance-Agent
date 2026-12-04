# CR-20261204-155 vLLM 私有化部署脚本与端点自检（D6 交付物）

| 项目 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-155 |
| 项目版本 | v0.115.0 → v0.116.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（工程） |
| 关联里程碑 | M1 内测 · D6 私有化部署 / D2 模型档位 |
| 关联 CR | CR-20261204-152（D1–D7 拍板）、CR-20261203-077（语义通道云基线）、CR-20261202-065（语义 Prompt v4） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

D1–D7 已于 2026-12-04 拍板：**D6 = 含 vLLM 部署脚本（不含硬件）**、**D2 = 14B AWQ 默认 / 32B 高配**（见 CR-152 与《决策与外部阻塞推进》§1.3）。此前语义通道只有云端真机验证（`deepseek-v4.1-flash`，CR-077 基线），compose 只编排 api + web + postgres；私有化客户要求文档不出域，交付包里却没有可执行的推理服务编排、接入参数与验收流程——客户需要自行摸索 vLLM，交付体验差，D2 的私有化语义回归也无从执行。

本条交付 D6 的软件部分：一个不改动基础编排的 vLLM compose 叠加文件、一份操作手册（含 D2 回归流程）、一个与实际审查代码路径一致的端点自检脚本，以及相应的静态校验与测试。真机（GPU）回归属于 D2，待有 GPU 环境后按 README §5 执行。

## 2. 变更内容

### 2.1 vLLM Compose 叠加文件（`deploy/vllm/docker-compose.vllm.yml`）

- 新增 `vllm` 服务：`vllm/vllm-openai` 镜像（`VLLM_IMAGE` 可覆盖），OpenAI 兼容端点暴露在容器网 8000（宿主机 8001）；参数全部走 `${VLLM_*:-默认}` 插值——`--model`、`--served-model-name`、`--max-model-len`、`--gpu-memory-utilization`、`--tensor-parallel-size`、`--api-key`。
- GPU 通过 `deploy.resources.reservations.devices`（`driver: nvidia`、`count: 1`）预留；32B 双卡档位需手动把 `count` 改 2 并把 `VLLM_TENSOR_PARALLEL_SIZE` 设 2（README 已写明），不做变量插值以避免 compose 模式转换的坑。
- 权重只读挂载 `./models:/models:ro`，`HF_HUB_OFFLINE=1` 禁止运行期联网下载；`ipc: host`（vLLM 官方推荐）；健康检查探测 `/health`（`start_period: 600s` 覆盖首次权重加载）。
- 同一文件叠加 `api` 服务：`IDCA_LLM_ENABLED=true`、`IDCA_LLM_BASE_URL=http://vllm:8000/v1`、`IDCA_LLM_API_KEY=${VLLM_API_KEY}`、`IDCA_LLM_MODEL=${VLLM_SERVED_NAME}`、`IDCA_LLM_TIMEOUT_SECONDS` 默认放宽到 120，并以 `condition: service_healthy` 等待 vLLM——避免模型加载期首批审查全部降级。
- 不传 `--quantization`：AWQ 由 vLLM 按模型配置自动识别；也不改动基础 `docker-compose.yml`。

### 2.2 操作手册与权重目录（`deploy/vllm/README.md`、`deploy/vllm/models/.gitignore`）

- README：硬件档位表（14B AWQ 单卡 24 GB 默认 / 32B 双卡高配）、模型获取（ModelScope / HuggingFace 到 `deploy/vllm/models/`）、启动与宿主机开发接入、验证命令、**D2 私有化语义回归流程与验收口径**（dev 集 P/R 不降、semantic-1 R ≥ 0.833 且零误报、`semantic_status` 全部 ok）、安全与运维要点、故障排查表。
- `models/.gitignore`：`*` + `!.gitignore`，权重永不入库。

### 2.3 配置接入

- `deploy/compose/.env.example`：追加 vLLM 段（`VLLM_IMAGE`、`VLLM_MODEL=/models/14b-awq`、`VLLM_SERVED_NAME=idca-14b`、`VLLM_MAX_MODEL_LEN=8192`、`VLLM_GPU_MEMORY_UTILIZATION=0.9`、`VLLM_TENSOR_PARALLEL_SIZE=1`、`VLLM_API_KEY=idca-local-dev`、`IDCA_LLM_TIMEOUT_SECONDS=120`），注释说明叠加用法与生产固定版本要求。
- 根 `.env.example`：语义通道段下补本地 vLLM 接入提示（`http://127.0.0.1:8001/v1`、`idca-14b`、任意非空 Key）。

### 2.4 端点自检（`src/idca/llm/probe.py` + `scripts/check_vllm_endpoint.py`）

- `probe.py`（逻辑进 idca 包，脚本只做 CLI）：`fetch_models()`（GET `{base_url}/models`，Bearer 认证，结构不符抛 `ValueError`）、`first_semantic_rule()`、`probe_semantic()`（走生产同款 `SemanticChannel`，semantic-v4 Prompt，单规则判定）。
- `check_vllm_endpoint.py`：参数默认取 `IDCA_LLM_BASE_URL` / `IDCA_LLM_API_KEY` 或 `VLLM_API_KEY` / `IDCA_LLM_MODEL` / `IDCA_LLM_TIMEOUT_SECONDS`；先核对模型列表（不一致时提示 `--served-model-name` 与 `IDCA_LLM_MODEL` 对齐），再用内置隐私政策片段跑一次语义判定；退出码 0 通过 / 1 端点或调用失败 / 2 参数或规则集错误。

### 2.5 测试与 CI

- `tests/test_vllm_probe.py`（5 个用例）：httpx.MockTransport 校验 URL 拼接、Bearer 头、坏载荷 `ValueError`、HTTP 503 抛出，FakeClient 校验 `probe_semantic` 的 Prompt 含规则与文本、引用保持；`first_semantic_rule` 跳过无语义规则。
- `tests/test_vllm_compose.py`（5 个用例）：叠加层只定义 vllm + api；api 的环境变量与 vllm `command` 中的模型名/密钥一致；`service_healthy` 依赖且 vllm 有健康检查；nvidia GPU 预留与 `/models:ro` 只读挂载；`8001:8000` 端口；叠加层引用的每个 `${VAR}` 都在 `deploy/compose/.env.example` 有记录（防配置漂移）。
- CI `quality` 任务新增「编排静态校验（vLLM 叠加文件）」步骤：`python scripts/check_compose.py deploy/vllm/docker-compose.vllm.yml`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `idca.llm.probe`（无既有模块改动） |
| 接口 API | 否 | 不新增/不修改任何 HTTP 接口 |
| 数据模型/迁移 | 否 | 无新表、无迁移 |
| 配置/环境变量 | 是 | 新增 `VLLM_*`（仅叠加层使用）；根 `.env.example` 仅注释提示 |
| 规则 DSL | 否 | 规则集不变 |
| Prompt | 否 | 复用 `semantic-v4`，未改 Prompt 正文 |
| 部署清单 | 是 | 新增 vLLM 叠加编排与操作手册；基础 compose 不改 |
| 权限/安全 | 是 | 私有化下文档不出域；`VLLM_API_KEY` 为本地占位密钥，生产须替换 |

## 4. 兼容性与迁移

- 完全向后兼容：不启用叠加文件时基础三服务行为与参数不变；`vllm` 服务只有在 `-f ../vllm/docker-compose.vllm.yml` 时才存在。
- 既有云端/关闭语义的部署无需任何操作；私有化部署按 README 准备权重与 `.env`（复制 `.env.example` 后 VLLM 段已有默认值）。
- `IDCA_LLM_API_KEY` 必须非空（`build_llm_client` 的空值判定），叠加层两侧统一取 `VLLM_API_KEY`，默认 `idca-local-dev`。
- 镜像默认 `vllm/vllm-openai:latest` 仅为开箱可用，生产应固定经过验证的版本号（README 与 `.env.example` 均有标注）。

## 5. 验证方式与结果

**5.1 新增测试**：`pytest tests/test_vllm_probe.py tests/test_vllm_compose.py -q` → **10 passed**（0.82s）。

**5.2 编排静态校验**：`python scripts/check_compose.py deploy/vllm/docker-compose.vllm.yml` → 通过（健康依赖、只读路径卷、无命名卷/构建缺失）。

**5.3 静态检查**：`ruff check`（probe、CLI 脚本、两个测试文件）→ All checks passed。

**5.4 全量回归**：`pytest -q`（SQLite）→ **475 passed, 6 skipped**（161.25s），较上一基线（465 passed + 6 skipped）恰为新增的 10 个用例；PostgreSQL 本轮未复跑——本条不涉及 schema/RLS 与租户隔离改动，PG 基线仍为此前的 470 passed + 1 skipped。

**5.5 未执行项（如实说明）**：本机无 GPU 与 Docker，`docker compose config` 合并渲染、vLLM 真机启动与 `check_vllm_endpoint.py` 端到端冒烟未执行；CI 只做叠加文件的静态校验。D2 私有化语义回归（dev / semantic-1 对齐云端基线）待 GPU 环境按 README §5 执行。

## 6. 回滚方案

不使用叠加文件即恢复原部署：`docker compose -f docker-compose.yml up -d`（或 `docker compose -f docker-compose.yml -f ../vllm/docker-compose.vllm.yml down` 后按原方式启动）。删除 `deploy/vllm/`、CI 的 vLLM 校验步骤与 `probe.py`/CLI/测试即可完整回退代码；`.env.example` 的新增段落无运行时影响，保留或删除皆可。

## 7. 遗留与下一步

- **D2 私有化语义回归未执行**（需 GPU 真机）：按 README §5 跑 dev + semantic-1，与云端基线（dev P=0.958 / R=1.0、semantic-1 R=0.833、冲突率不上升、`semantic_status` 全部 ok）逐项对比，结果写后续 CR。
- 镜像版本未固定（`latest`）；vLLM 大版本升级后需重跑端点冒烟与回归。
- 个别旧版 vLLM 不自动识别 AWQ 时需手动补 `--quantization awq`（README 已注明）。
- Helm chart 与 30 分钟部署演练未做（M3 门槛，见《决策与外部阻塞推进》§2.2）。

## 8. 决策记录

- **叠加文件而非独立 compose**：私有化场景总是一起启动 api/web/postgres，叠加层保证接入参数（base URL、模型名、Key、超时、健康依赖）在一处声明，基础编排保持通用。
- **不做 GPU 数量/TP 的变量联动**：compose 对 `deploy.resources` 的变量插值在模式转换与类型推断上易出坑；32B 属一次性手工配置，改为 README 明示，宁可少一个开关也不留一个静默错误的默认。
- **不传 `--quantization`**：AWQ 由 vLLM 按模型 config 自动识别；强行传参在非 AWQ 权重上会直接启动失败。
- **自检脚本复用生产语义通道**：用 `SemanticChannel` + semantic-v4 而非裸 HTTP 打 `/chat/completions`，冒烟通过即证明「平台配置 → 客户端 → Prompt → 解析」整条链路，而不是只证明端口活着。
- **逻辑放 idca 包、脚本做 CLI**：沿用项目约定，测试可注入 MockTransport / FakeClient，不依赖网络与 GPU。