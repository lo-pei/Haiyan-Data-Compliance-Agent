# eval · 金标集评测

评测方案见 [docs/eval/金标集评测方案.md](../docs/eval/金标集评测方案.md)。

## 当前状态

最小闭环：12 份 dev 样本（隐私政策，good/partial/bad 各 4 份）+ 标注文件 + 评测脚本。

尚未完成：其余 3 类文档、双人标注与 Kappa 校验、test 集封存、语义通道真实模型评测。

## 用法

```powershell
# 1. 启动服务（另开终端）
alembic upgrade head
uv run uvicorn idca.api.main:app --port 8000

# 2. 跑评测
uv run python eval/run_eval.py --password 'Admin#12345'
```

可选参数：`--base-url`、`--email`、`--docs`、`--gold`、`--out`。

封存集（只跑一次，不得据结果调参）：

```powershell
uv run python eval/run_eval.py --password 'Admin#12345' `
  --docs eval/datasets/test/docs.json `
  --gold eval/datasets/test/gold.json `
  --out eval/reports/sealed-test.md
```

报告输出到 `eval/reports/<时间戳>-dev.md`。

## 文件

| 文件 | 说明 |
| --- | --- |
| `datasets/dev/docs.json` | 样本正文与元信息 |
| `datasets/dev/gold.json` | 标注：每条文档的 violated / compliant 规则 |
| `schema/label.schema.json` | 标注文件结构约束 |
| `run_eval.py` | 上传 → 审查 → 对账 → 出报告 |
| `reports/` | 历次报告（本地生成） |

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
