# vLLM 私有化推理服务（D6 交付物）

把 IDCA 的语义通道从云端模型切到本地 vLLM 的部署编排与操作手册。含**脚本不含硬件**：GPU 服务器、驱动与 `nvidia-container-toolkit` 由交付环境提供，本目录只负责推理服务与平台接入。

- 编排：[docker-compose.vllm.yml](docker-compose.vllm.yml)（叠加在 `deploy/compose` 之上，不改基础三服务）
- 模型权重目录：`deploy/vllm/models/`（已被 git 忽略，权重不入库）
- 端点自检：`scripts/check_vllm_endpoint.py`

## 1. 硬件与模型档位（D2）

| 档位 | 推荐配置 | 关键变量 |
| --- | --- | --- |
| 默认 14B AWQ | 单卡 ≥ 24 GB 显存 | `VLLM_MODEL=/models/<14b-awq 目录>`、`VLLM_SERVED_NAME=idca-14b`、TP=1、GPU 数 1 |
| 高配 32B AWQ | 双卡 ≥ 24 GB（或单卡 ≥ 48 GB） | `VLLM_MODEL=/models/<32b-awq 目录>`、`VLLM_SERVED_NAME=idca-32b`、TP=2、GPU 数 2（compose 里 `count: 2`） |

模型选型不限厂商：任何带 `config.json` 的 HuggingFace 格式权重均可，AWQ 量化由 vLLM 按模型配置自动识别（个别旧版本需要手动加 `--quantization awq`，把参数补进 compose 的 `command` 即可）。以 `Qwen2.5-14B-Instruct-AWQ` 这类同量级开源模型为常见起点，具体以客户合规要求为准。

## 2. 准备模型权重

在 GPU 服务器上把权重下载到 `deploy/vllm/models/<目录>`，例如：

```bash
# ModelScope（国内网络）
pip install modelscope
modelscope download --model <org>/<model-AWQ> --local_dir deploy/vllm/models/14b-awq

# 或 HuggingFace
huggingface-cli download <org>/<model-AWQ> --local-dir deploy/vllm/models/14b-awq
```

容器内路径即 `/models/14b-awq`（只读挂载）。`deploy/vllm/models/.gitignore` 已忽略全部权重文件，不要把权重提交进仓库。

## 3. 启动与接入

```bash
cd deploy/compose
# 首次：复制变量模板并按需修改（VLLM_* 段落在文件末尾）
cp .env.example .env
# 叠加启动
docker compose -f docker-compose.yml -f ../vllm/docker-compose.vllm.yml up -d
```

叠加文件会自动完成接入，无需手改基础编排：

- `vllm` 服务以 OpenAI 兼容协议暴露在容器网内 `http://vllm:8000/v1`（宿主机映射 `8001`）；
- `api` 服务覆盖为 `IDCA_LLM_ENABLED=true`、`IDCA_LLM_BASE_URL=http://vllm:8000/v1`、`IDCA_LLM_MODEL=${VLLM_SERVED_NAME}`、`IDCA_LLM_API_KEY=${VLLM_API_KEY}`，并等待 `vllm` 健康后再启动；
- 首次启动要加载权重，健康检查给了 10 分钟 `start_period`；加载期间 `api` 会等在 `depends_on` 上。

非 compose 的本机开发（API 直接跑在宿主机）时，手动指向宿主机映射端口：

```powershell
$env:IDCA_LLM_ENABLED = "true"
$env:IDCA_LLM_BASE_URL = "http://127.0.0.1:8001/v1"
$env:IDCA_LLM_MODEL = "idca-14b"
$env:IDCA_LLM_API_KEY = "idca-local-dev"   # 必须非空，否则语义通道按未配置降级
$env:IDCA_LLM_TIMEOUT_SECONDS = "120"
```

注意：`IDCA_LLM_API_KEY` 必须非空语义通道才启用（`build_llm_client` 的空值判定）；vLLM 用 `--api-key` 时两边保持同一个值。

## 4. 验证

```bash
# 1) 服务端模型列表（Key 与 .env 的 VLLM_API_KEY 一致）
curl -H "Authorization: Bearer idca-local-dev" http://127.0.0.1:8001/v1/models

# 2) 端点 + 语义链路冒烟（用真实规则集与 semantic-v4 Prompt 跑一次单规则判定）
uv run python scripts/check_vllm_endpoint.py
# 可显式指定：--base-url / --api-key / --model / --rule / --text-file / --timeout
```

冒烟通过的标准：`/models` 返回目标模型 → 语义通道返回可解析的判定 JSON（0 条或 1 条都算解析成功）→ 退出码 0。模型名不在列表时通常是 `--served-model-name` 与 `IDCA_LLM_MODEL` 不一致。

## 5. 私有化语义回归（D2 验收流程，需要 GPU 真机）

对齐基准（云端，2026-12-02，`deepseek-v4.1-flash`，见 `eval/reports/`）：

| 数据集 | P | R | 高风险 R | 冲突率 | 降级 |
| --- | --- | --- | --- | --- | --- |
| dev（12 份） | 0.958 | 1.000 | 1.000 | 25.1% | 0/12 |
| semantic-1（10 份，规则盲区） | 1.000 | 0.833 | 0.833 | 28.1%–29.4% | 0/10 |

验收口径：dev 集 **P/R 不降**、冲突率不升；semantic-1 **R ≥ 0.833** 且零误报；全部审查 `semantic_status=ok`（降级率为 0）。semantic-1 已消耗，只用于模型对齐评估，不得据结果调规则或 Prompt。

流程：

1. 按第 3 节启动（或宿主机指到 `8001`），确认冒烟通过；
2. 每份文档要跑语义（每次审查 2–4 次模型调用），用评测脚本跑两集：

```bash
uv run python eval/run_eval.py --password "<管理员密码>" \
  --docs eval/datasets/dev/docs.json --gold eval/datasets/dev/gold.json \
  --out eval/reports/vllm-dev-<日期>.md

uv run python eval/run_eval.py --password "<管理员密码>" \
  --docs eval/datasets/semantic-1/docs.json --gold eval/datasets/semantic-1/gold.json \
  --out eval/reports/vllm-semantic-1-<日期>.md
```

3. 报告头的「语义通道状态」应为 `{'ok': N}`；与基准表逐项对比，结论写进 CR 的验证节。

14B 单卡的单份耗时预计高于云端（云端 P95 约 13–21 秒），评测脚本的等待超时是 180 秒/份；若单份更慢，先调小 `VLLM_MAX_MODEL_LEN` 或检查 GPU 是否被其他进程占用。

## 6. 安全与运维要点

- 文档不出域：语义调用只经过容器网内的 vLLM；宿主机 `8001` 端口建议只绑内网或加防火墙，不要把推理服务直接暴露公网。
- `VLLM_API_KEY` 是本地占位密钥，生产请换成随机长串并同步 `.env` 两侧。
- 生产请固定 `VLLM_IMAGE` 版本号（默认 `latest` 仅为开箱可用）；升级镜像后重跑第 4、5 节。
- 停止推理服务：`docker compose -f docker-compose.yml -f ../vllm/docker-compose.vllm.yml down`；只停 vllm 用 `... stop vllm`（此时语义调用失败会按既有降级逻辑回落纯规则，审查不中断，`semantic_status=failed`）。

## 7. 故障排查

| 现象 | 排查方向 |
| --- | --- |
| 容器起不来，报 `could not select device driver "" with capabilities: [[gpu]]` | 未装 `nvidia-container-toolkit`，或 `nvidia-ctk runtime configure` 后未重启 docker |
| `/health` 长时间不通过 | 权重加载中（首次可 5–10 分钟）；或显存不足 OOM，调低 `VLLM_MAX_MODEL_LEN` / `VLLM_GPU_MEMORY_UTILIZATION` |
| `/models` 列表里的名字与 `IDCA_LLM_MODEL` 不一致 | 统一 `--served-model-name` 与 `VLLM_SERVED_NAME` |
| 审查全部 `semantic_status=failed` | 看 API 日志的模型调用错误：Key 不匹配（401）、超时（调大 `IDCA_LLM_TIMEOUT_SECONDS`）、模型未加载完 |
| 冒烟脚本 HTTP 404 | `--base-url` 少了 `/v1`，或 vLLM 未启动完成 |