# CR-20261204-125 · DPIA Word 报告接入租户抬头

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-125 |
| 项目版本 | v0.87.0 → v0.88.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（合规评估 / 报告） |
| 关联里程碑 | M2 试点准备（交付物品牌化） |
| 关联 CR | CR-20261204-116（DPIA Word 报告）；报告抬头设置（历史） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审查报告的 Markdown / Word 已使用租户抬头（机构名、标题、保密声明），但 DPIA Word 报告仍是
纯默认标题，归档时无法区分出具机构与密级。本条让 DPIA Word 复用同一套租户抬头配置。

## 2. 变更内容

- `domains/compliance/dpia.report_docx(item, *, branding=None)`：
  - 传入 `ReportBranding` 时写入文档页眉「机构名 · 保密声明」；
  - 报告正文标题保持「个人信息保护影响评估报告 · 评估标题」，不套用审查报告标题，避免张冠李戴；
  - 不传 `branding` 时行为与之前完全一致。
- `api/routers/dpia.py`：Word 导出时通过 `SettingsService.branding(tenant_id)` 取生效抬头
  （租户覆盖优先，空值回落全局 `IDCA_REPORT_*`），Markdown 导出不变。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/compliance/dpia.py`、`api/routers/dpia.py` |
| 前端页面 | 否 | 导出入口与文件名不变 |
| 数据模型/迁移 | 否 | 复用 `tenant_settings` 与全局配置 |
| 配置/环境变量 | 是 | 沿用 `IDCA_REPORT_ORG_NAME` / `IDCA_REPORT_CONFIDENTIAL` 与设置页 |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 否 | 无新增依赖 |
| 权限/安全 | 是 | 抬头按租户读取，不跨租户复用 |

## 4. 兼容性与迁移

- 未配置抬头时使用全局默认值，导出内容与旧版差异仅在页眉；
- 无数据库迁移；回滚只需 revert 本次提交，已导出文件不受影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**407 passed + 6 skipped**；
- `tests/test_dpia.py`：11 passed（扩展 Word 页眉断言）；
- `ruff check src tests scripts`：通过；
- 无模型与前端改动，迁移头仍为 0039。

**5.2 用例覆盖（`tests/test_dpia.py` 扩展）**

| 场景 | 断言 |
| --- | --- |
| 设置抬头后导出 | DOCX 页眉含「示例医疗集团」与「仅供试点」 |
| 还原 | 用例结束把抬头清空，避免影响同租户其它用例 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重启 API；DPIA Word 回到无租户页眉的默认样式；
3. 无需数据库回滚。

## 7. 遗留与下一步

- 只写页眉，未做页脚、封面与分模板切换；
- 标题固定为 DPIA 文案，未提供租户自定义报告标题；
- Markdown 报告仍未带抬头；
- PDF 仍受中文字体方案限制未提供。

## 8. 决策记录

- **只加页眉**：满足归档辨识的最小改动，不动正文结构与现有测试；
- **不套用 `report_title`**：该字段语义是审查报告标题，用于 DPIA 会产生误导；
- **复用 `SettingsService.branding`**：与审查报告共享同一套回落规则，避免两套配置。
