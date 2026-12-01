---
description: IDCA 项目全局规则：改动前先读状态快照，改动后必须新增 CR 记录、递增版本号并同步索引
globs:
alwaysApply: true
---

# IDCA 项目协作规则

## 开始任何任务前（强制）

1. 读 `docs/changelog/STATE.md`，确认当前版本、里程碑、已完成、阻塞项、下一步。
2. 读 `docs/changelog/README.md` 第 6 节变更索引表末尾 5 行，了解最近发生了哪些改动。
3. 打开最近 1~2 个 CR 详情，确认改动意图、影响面与遗留问题。
4. 读 `docs/项目开发计划书.md` 中与本次任务相关的章节，遵守其中的设计与验收标准。
5. 若代码/文件现状与记录不一致，先以新 CR 纠正记录，再开工，禁止直接假设。

## 完成任何改动后（强制）

1. 在 `docs/changelog/<当前年份>/` 新建 `CR-YYYYMMDD-NNN-<slug>.md`，套用 `README.md` 第 5 节模板。
2. 在 `docs/changelog/README.md` 第 6 节索引表末尾追加一行，最新一条在最后。
3. 重写 `docs/changelog/STATE.md`：版本号、已完成、未开始、阻塞项、下一步、最后更新的 CR。
4. 项目版本按 SemVer 递增：破坏性 MAJOR、新增能力 MINOR、修复与文档 PATCH。
5. commit message 末尾附 CR 号：`feat(review): 新增条款冲突检测 [CR-20261205-003]`。

## 禁止

- 修改或删除任何历史 CR 文件；勘误必须新建 CR 并在 `关联 CR` 字段回指。
- 只改代码不写 CR，或只写 CR 不更新索引与 `STATE.md`。
- 在 CR 或日志中写入密钥、口令、Token、客户真实数据与个人信息。
- 跳过版本号直接提交。

## 判定标准

任取一条 CR，仅凭该文件 + `STATE.md` 即可回答：改了什么、为什么改、影响哪些模块、如何验证、如何回滚、下一步做什么。答不全即视为未完成，须补录后再交付。
