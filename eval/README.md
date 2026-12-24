# eval · 金标集评测

评测方案见 [docs/eval/金标集评测方案.md](../docs/eval/金标集评测方案.md)。

## 当前状态

- dev：12 份，调参用，已饱和（P=1.0 / R=1.0，无区分能力）。
- test / test-v2 / regression：均已运行并消耗，不得再用于调参。
- test-v3：12 份封存样本，2026-12-01 首跑，报告见 `reports/sealed-test-v3.md`，结果 P=0.935 / R=0.915 / 高风险 0.857（未达 0.95）。
- test-v7：12 份封存样本，2026-12-01 运行，报告见 `reports/sealed-test-v7.md`，结果 P=1.000 / R=0.972 / 高风险 0.947（未达 0.95）；当前基准以此为准，精确率已饱和。
- test-v5：12 份封存样本，P=0.955 / R=0.955 / 高风险 0.938；已因后续修复污染。
- test-v4：11 份定向验证样本，验证高风险校准，高风险召回 1.000；**定向集，不作基准、不对外引用**。
- robust-1：8 份「非标准写法但实质合规」对抗样本，8 份全部用同义/口语表述满足义务，报告见 `reports/sealed-robust-1.md`，结果 P=**0.000**（FP=49 / TN=2）；用于给精确率提供下界证据，**已消耗**。
- robust-2：8 份换行业、换措辞的同类对抗样本（35 条标注），基线见 `reports/sealed-robust-2-baseline.md`（FP=30），修完 17-003/19-001/44-001/51-001 后复测见 `reports/sealed-robust-2.md`（FP=5）；规则集需为 2026.12.9 及以上，**已消耗**。
- robust-3：8 份新行业样本（21 条合规 + 7 条刻意违规），基线见 `reports/sealed-robust-3-baseline.md`（FP=9 / TN=12），修完 15-001/39-001/48-001/50-001 后复测见 `reports/sealed-robust-3.md`（P=1.000 / R=1.000 / FP=0）；7 条违规样本在放宽后仍全部命中，规则集需为 2026.12.10 及以上，**已消耗**。
- robust-4：8 份专测漏判的样本（5 条违规含「不可撤回」「单独告知 + 同意」「最终解释权」「时限以合同为准」，7 条合规），基线见 `reports/sealed-robust-4-baseline.md`（R=0.400 / FN=3），收紧 15-001/50-001 后复测见 `reports/sealed-robust-4.md`（P=1.000 / R=1.000 / FN=0）；规则集需为 2026.12.11 及以上，**已消耗**。
- robust-5：6 份专测「句内正向 + 否决」的样本（4 条违规：恕不撤回／概不受理撤回／详见附件／按内部流程，2 条合规），基线见 `reports/sealed-robust-5-baseline.md`（R=0.000 / FN=4），改用 DSL `unless` 并补否决短语后复测见 `reports/sealed-robust-5.md`（P=1.000 / R=1.000 / FN=0）；规则集需为 2026.12.12 及以上，**已消耗**。
- robust-6：4 份专测「跨句推诿 / 后置否决」的样本（2 条违规：「时限如下。具体见附件」「撤销不受理」，2 条合规），基线见 `reports/sealed-robust-6-baseline.md`（R=0.000 / FN=2），补跨句与后置否决后复测见 `reports/sealed-robust-6.md`（P=1.000 / R=1.000 / FN=0）；规则集需为 2026.12.13 及以上，**已消耗**。
- test-v7 复测（2026-12-02）：规则集 2026.12.13 下 P=1.000 / R=0.986 / 高风险 **0.947**（唯一 FN 为 t7-06 · 17-001「获得更顺畅的体验」），见 `reports/sealed-test-v7-recheck.md`；补 17-001 近义空泛词后规则集 2026.12.14 下 P=1.000 / R=1.000 / 高风险 **1.000**，见 `reports/sealed-test-v7-after-17-001.md`。**该次复测已据结果调参，不作为封存证据。**
- robust-7：7 份专测 17-001 空泛目的同义词的样本（4 条违规：「更顺畅/更便捷/更好/更高效」，3 条合规：注册认证、配送、结算），基线见 `reports/sealed-robust-7-baseline.md`（R=0.000 / FN=4），补近义词后复测见 `reports/sealed-robust-7.md`（P=1.000 / R=1.000 / 高风险 1.000、FP=0）；规则集需为 2026.12.14 及以上，**已消耗**。
- semantic-1：10 份语义定向集（6 条规则关键词盲区的违规 + 4 条同主题合规对照），基线见 `reports/sealed-semantic-1-baseline.md`（P=0 / R=0 / FN=6 / TN=4）；v2 四次全对；v3 见 `reports/sealed-semantic-1-prompt-v3.md`（P/R/高风险 1.000，冲突 7.0%）；规则集 2026.12.14、模型 `deepseek-v4.1-flash`，**已消耗**。
- test-v8：10 份独立封存集（标准合规、权利缺口、敏感、共享、未成年人、出境、安全、自动化决策），基线见 `reports/sealed-test-v8-baseline.md`（P=1.000 / R=0.571 / 高风险 0.286 / FN=6），语义 v3 复核见 `reports/sealed-test-v8-semantic.md`（P=0.875 / R=1.000 / 高风险 1.000 / 冲突 9.0%），2 条误报均为 17-001；规则集 2026.12.14、模型 `deepseek-v4.1-flash`，**已消耗**。
- semantic-2：8 份 17-001 开发集（4 条「动作 + 具体对象」合规、4 条抽象评价违规），只用于调规则与 Prompt；规则 2026.12.15 + Prompt v4 下 P/R 1.000、FP=0。
- test-v9：12 份扩集封存样本，含 `gold-pass-a.json` / `gold-pass-b.json` / 仲裁 `gold.json`；两遍 AI 标注 Kappa **0.954**（70/71，唯一分歧 t9-11 · 17-001），见 `reports/sealed-test-v9-annotation.md`。规则基线 P=0.929 / R=0.929 / 高风险 0.875（FP=1 为 45-001、FN=1 为 29-001）；语义 v4 复核 P=0.875 / R=1.000 / 高风险 1.000 / 冲突 4.6%，17-001 TP=3 / FP=0，剩余 2 条 FP 为 45-001 与 23-001；**已消耗**。
- test-v10：10 份阶段二新封存样本，只覆盖新增 12 条高价值规则（数据安全法 / 网络安全法 / 网络数据安全管理条例 / 出境 / 自动化决策），规则集 2026.12.24 首跑见 `reports/sealed-test-v10.md`：P=1.000 / R=1.000 / 高风险 1.000 / 引用可定位 100%（159/159），语义通道 disabled；单人名合成样本，**未据结果调参，也不得对外宣称通用准确率**。
- dev-3：10 份 45-001 / 23-001 定向开发集（可携带权三种达标写法 + 拒绝与缺失，第三方提供两种达标写法 + 未同意与一般同意 + 不共享对照），只用于调规则与判据；规则 2026.12.16 下基线 P/R 1.000（旧规则 2026.12.15 为 P=0.500 / R=0.750），见 `reports/dev-dev-3-baseline.md`；2026-12-03 语义 v4 复核 23-001 TP=2 / FP=0（d3-06 不再误报），见 `reports/dev-3-semantic-23-001.md`。
- dev-4：8 份 17-001 / 29-001 定向开发集（服务级目的、空泛目的、体检数据单独同意），先标注后运行；规则 2026.12.17 + 语义 v4 下 P/R 1.000。首跑因 17-001 对象表缺「体检」出现 d4-07 误报，补齐后复跑通过。
- dev-5：8 份 44-001 定向开发集（部分权利四种写法合规、缺失三种写法违规），先标注后运行；规则 2026.12.18 + 语义 v4 下 P/R 1.000。改前（2026.12.17 的「四项齐全」语义）P=0.429 / FP=4，据此确认语义判据过严并放宽为「任一可执行途径即达标」。

## 语义通道实测（2026-12-02）

- 接入：阿里云百炼 OpenAI 兼容接口 `https://dashscope.aliyuncs.com/compatible-mode/v1`，模型 `deepseek-v4.1-flash`，temperature=0；密钥只走 `IDCA_LLM_API_KEY`，不落盘。
- Prompt：`semantic-v4`（2026-12-02 起），在 v3 条件规则基础上，按「动作 + 业务对象」区分具体目的与抽象评价，覆盖「提供某服务」「完成某订单」类写法。
- 冲突治理：v3 把 dev/test-v7 冲突从 22%–32% 降到 1.3%/5.9%；v4 在 test-v9 为 4.6%。
- 17-001 收敛：semantic-2 P/R 1.000、FP=0；test-v9 17-001 TP=3 / FP=0（test-v8 的 v8-06/v8-07 类误报未再出现）。
- test-v9 复核：规则基线 P=0.929 / R=0.929 / 高风险 0.875 → 语义 v4 P=0.875 / R=1.000 / 高风险 1.000 / 冲突 4.6% / P95 12.8 秒。
- 成本：10 份 20 次调用，平均每份 810 prompt + 1,014 completion tokens，按 ¥2/M 输入、¥8/M 输出估算约 ¥0.010/份。
- 2026-12-03 冲突复核：dev-3 的 4 条冲突中，17-001 判据补「服务级目的算具体」、29-001 补「体检」关键词，冲突降为 2 条；dev-4 与 semantic-1 复跑 P/R 1.000。
- 2026-12-03 44-001 判据：dev-5 首跑暴露旧语义要求「查阅/复制/更正/删除」四项齐全，与历史 gold（任一途径即合规）矛盾，4 条 FP；放宽为「任一可执行途径即达标」后 dev-5 P/R 1.000，dev-3 冲突 2 → 1（剩 d3-02 只给可携带路径）。
- 标注：test-v9 为两遍 AI 标注（Kappa 0.954），**不是人类双人标注**；正式发布需人工复标。

尚未完成：人类双人标注与 Kappa、全文/片段区分。

## 用法

```powershell
# 1. 启动服务（另开终端）
alembic upgrade head
uv run uvicorn idca.api.main:app --port 8000

# 2. 跑评测
uv run python eval/run_eval.py --password 'Admin#12345'
```

可选参数：`--base-url`、`--email`、`--docs`、`--gold`、`--out`、`--split`。

封存集（只跑一次，不得据结果调参）：

```powershell
uv run python eval/run_eval.py --password 'Admin#12345' `
  --docs eval/datasets/test-v3/docs.json `
  --gold eval/datasets/test-v3/gold.json `
  --out eval/reports/sealed-test-v3.md
```

报告头会记录代码 commit、规则集版本与数据集版本，确保结果可复现。

报告输出到 `eval/reports/<时间戳>-dev.md`。

## 私有化 vLLM 回归（D2）

语义通道切到本地 vLLM 后，按 [deploy/vllm/README.md](../deploy/vllm/README.md) §5 的流程用同一评测脚本跑 dev 与 semantic-1，报告存为 `reports/vllm-<集>-<日期>.md`，与云端基线（dev P=0.958 / R=1.0；semantic-1 P=1.0 / R=0.833；全部 `semantic_status=ok`）逐项对比。semantic-1 已消耗，只用于模型对齐，不得据结果调规则或 Prompt。

## 文件

| 文件 | 说明 |
| --- | --- |
| `datasets/dev/docs.json` | 样本正文与元信息 |
| `datasets/dev/gold.json` | 标注：每条文档的 violated / compliant 规则 |
| `schema/label.schema.json` | 标注文件结构约束 |
| `run_eval.py` | 上传 → 审查 → 对账 → 出报告 |
| `reports/` | 历次报告（本地生成） |

## 专项评测

- 对话助手 Agent 轨迹：[eval/agent/README.md](agent/README.md)（CR-380，27 条单轮任务；本地规划器基线）。
- 个人知识库 RAG：[eval/knowledge/README.md](knowledge/README.md)（CR-394，10 篇合成笔记 + 16 条问题；检索 / 引用完整性 / 事实覆盖 / 拒答 / 幻觉探针；摘录式基线与本地 OpenAI 兼容桩验证）。

## 标注口径

- 只标注该文档实际涉及的规则；未列出的规则视为不适用，不计入指标。
- `violated`：确实违反，或表述模糊无法判断是否满足。
- `compliant`：用同义表述实质满足。
- 判定以法律实质为准，不以是否出现关键词为准——这正是用来暴露规则误判的。

## 已知限制

- 12 份样本为人工构造，覆盖场景有限，指标只反映规则在这些场景下的表现。
- 单轮单人标注，尚无一致性校验。
- 规则集升级后，历史报告不可直接比较，需记录规则集版本。
- 语义通道需配置真实模型后才有意义；当前默认关闭，报告中的语义状态应为 `disabled`。
