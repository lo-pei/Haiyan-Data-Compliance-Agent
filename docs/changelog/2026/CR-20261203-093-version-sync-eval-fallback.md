# CR-20261203-093 · 包版本号同步与评测代码版本兜底

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-093 |
| 项目版本 | v0.58.2 → v0.58.3 |
| 变更类型 | fix |
| 日期 | 2026-12-03 |
| 责任人 | A（后端 / 评测） |
| 关联里程碑 | M1 内测产品化 |
| 关联 CR | CR-20261203-092（23-001 语义复测时发现 `/healthz` 版本与报告代码版本不一致） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-092 复测时发现两处版本信息不准：

1. `/healthz` 返回 `version: 0.56.0`，而 `pyproject.toml`、`STATE.md` 已到 `v0.58.2`——
   [idca/__init__.py](../../../src/idca/__init__.py) 的 `__version__` 自 v0.56.0 后未再同步；
2. 评测报告「代码版本」显示 `unknown`——[run_eval.py](../../../eval/run_eval.py) 只尝试
   `git rev-parse`，本机 PATH 里没有 git 时直接回落 `unknown`，报告失去可复现线索。

两处都不影响业务逻辑，但都会让「当前跑的是哪个版本」无法从系统自身回答。

## 2. 变更内容

- `src/idca/__init__.py`：`__version__` 从 `0.56.0` 同步到 `0.58.3`；
- `eval/run_eval.py`：`code_version()` 在 git 不可用时回落到 `v{__version__}`，
  不再输出 `unknown`；仍优先记录 git 短哈希。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `idca/__init__.py`、`eval/run_eval.py` |
| 接口 API | 是（仅字段值） | `/healthz` 的 `version` 变为真实版本 |
| 数据模型/迁移 | 否 | — |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | — |
| 权限/安全 | 否 | — |

## 4. 兼容性与迁移

- 只改版本字符串与报告兜底逻辑，无协议、无数据结构变化；
- 旧报告中的 `unknown` 不回溯修正；
- `__version__` 仍需发版时手工同步，本条未引入自动派生（editable 安装的包元数据可能滞后）。

## 5. 验证方式与结果

- `.venv\Scripts\python.exe -m ruff check src tests scripts eval`：通过；
- `pytest tests/test_health.py -q`：1 passed；
- 无 git 的 shell 中调用 `run_eval.code_version()`：返回 `v0.58.3`；
- 全量 `pytest -q`：**256 passed + 6 skipped**。

## 6. 回滚方案

`git revert <本 CR 提交>`；回滚后 `/healthz` 会重新显示旧版本号，评测报告在无 git 环境回到 `unknown`。

## 7. 遗留与下一步

- `__version__` 与 `pyproject.toml` 仍是两处手工维护，后续可考虑由打包元数据或构建脚本单点生成；
- `code_version()` 的 git 探测依赖 PATH；容器/CI 中若不带 git，会稳定回落到包版本；
- 本条不处理 `check_changelog.py` 对 git 的同类依赖（本地 PATH 缺 git 时校验不可用）。

## 8. 决策记录

- **先修 `__version__` 而不是改 `/healthz` 读 pyproject**：运行时读取 pyproject 在容器/安装场景不可靠，
  包内常量最稳定，保持手工同步并在发版清单里检查；
- **评测版本兜底用包版本而不是留空**：报告要能回答「哪版代码跑的」，`v0.58.3` 比 `unknown` 有用；
- **单独立 CR**：与 23-001 复测结论无关，混在一起会污染验证记录。
