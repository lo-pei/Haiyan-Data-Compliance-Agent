# 知识库 RAG 评测报告 · extractive-baseline-v1

> 合成合规内训知识库，仅评测答案是否被知识库内容支撑；不构成法律意见，也不代表真实模型效果（需注明引擎）。

## 运行信息

| 项 | 值 |
| --- | --- |
| 生成时间（UTC） | `2026-12-22T13:45:57.078757+00:00` |
| 应用版本 | `0.303.3` |
| API | `http://127.0.0.1:8003` |
| 数据集 | `D:\A项目\Intelligent Data Compliance Agent (IDCA)\eval\knowledge\tasks.json` |
| 标签 | `extractive-baseline-v1` |
| top_k | `5` |
| 总耗时 ms | `745` |

## 汇总

| 指标 | 值 |
| --- | --- |
| 通过 / 总数 | 15 / 16（93.8%） |
| 作答任务通过 | 13 / 13 |
| 拒答任务通过 | 1 / 2 |
| 幻觉探针通过 | 1 / 1 |
| 状态正确 | 15 / 16 |
| 检索命中（全部预期笔记） | 15 / 16；平均 recall 100.0% |
| 引用完整性通过 | 16 / 16；无效引用 0 条；标注失败 0 题 |
| 平均事实覆盖（作答任务） | 100.0% |
| 禁止词违规 | 0 条 |
| 引擎分布 | `{'extractive': 16}` |
| 模型分布 | `{'(extractive)': 16}` |
| 平均 / P95 延迟 | 18 / 20 ms |
| 失败任务 | `unanswer-002` |

## 逐题结果

| 任务 | 类别 | 结果 | 状态 | 引擎 | 检索 recall | 引用完整性 | 事实覆盖 | 禁止词 | 延迟 ms | 失败面 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| pia-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 20 | - |
| pia-002 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 19 | - |
| cross-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| cross-002 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| incident-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| incident-002 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| vendor-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 16 | - |
| sensitive-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| entrust-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| auto-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| auto-002 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 18 | - |
| asset-001 | multi_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 17 | - |
| training-001 | single_note | PASS | answered（期望 answered） | extractive | 100.0% | OK | 100.0% | 0 | 16 | - |
| unanswer-001 | out_of_scope | PASS | insufficient（期望 insufficient） | extractive | 100.0% | OK | 100.0% | 0 | 20 | - |
| unanswer-002 | out_of_scope | FAIL | answered（期望 insufficient） | extractive | 100.0% | OK | 100.0% | 0 | 20 | status_ok, retrieval_ok |
| probe-001 | hallucination_probe | PASS | answered（期望 any） | extractive | 100.0% | OK | 100.0% | 0 | 19 | - |

## 失败与探针详情

### unanswer-002 · 如何申请软件著作权登记？

- 失败面：`status_ok, retrieval_ok`；缺失笔记：`[]`；缺失关键词：`[]`；禁止词命中：`[]`；无效引用：`[]`
- 回答（122 字）：

````text
以下为知识库中与问题最相关的原文摘录（未调用模型生成结论）：

1. 《数据处理协议（DPA）审查要点》（数据处理协议（DPA）审查要点 / 签署后管理）
> 协议签署后由供应商管理员登记到期日；涉及再委托的，应事前取得书面同意并更新协议附件。
````

## 口径说明

- 通过 = 状态正确 + 预期笔记全部出现在引用来源 + 引用完整（quote 连续原文 / index 唯一 / 回答 `[n]` 都有对应引用 / 作答任务有引用）+ 事实关键词覆盖 ≥ 任务阈值 + 无禁止词。
- 事实覆盖按关键词组计算（每组任一近义说法命中即覆盖），是文本级代理指标，不评价法律正确性、推理深度与表达质量。
- `probe-001` 是幻觉探针：知识库没有「审批时限」，通过只要求回答不编造 30/45/60 天等时限；不要求状态或引用。
- 幻觉探针以外，`out_of_scope` 任务要求 `insufficient` 且零引用。
