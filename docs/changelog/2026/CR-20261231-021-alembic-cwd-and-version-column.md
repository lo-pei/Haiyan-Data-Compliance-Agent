# CR-20261231-021 · Alembic 配置与 cwd 解耦、版本列宽常量统一

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-021 |
| 项目版本 | v0.407.17 → v0.407.18 |
| 变更类型 | fix（审核报告 low #78 / #79 / #80；复核 #83 / #88 / #98 已处置） |
| 日期 | 2026-12-31 |
| 责任人 | A（后端与迁移维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-146（版本列加宽到 VARCHAR(255)）、CR-20261231-010（RLS 幂等，#83）、CR-20261231-011（离线 `--sql` 守卫），审核报告 low #78/#79/#80 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核 low 三条都落在 Alembic 配置层，本批一并处理；同时复核三条被前置 CR 覆盖的 low，避免重复修。

### #78 · `alembic.ini` 的相对路径按 cwd 解析

`alembic.ini:2-3` 原为 `script_location = alembic`、`prepend_sys_path = .`，Alembic 会按**当前工作目录**解析。实测复现：

```text
$ cd src && ../.venv/Scripts/python.exe -m alembic -c ../alembic.ini heads
FAILED: Path doesn't exist: alembic.  Please use the 'init' command to create a new scripts folder.
```

CI、编辑器任务、或在 `apps/web` 里执行脚本时，只要不是从仓库根启动就失败。同一根因还牵连第二处：默认连接串 `sqlite+aiosqlite:///./var/idca.db` 也是相对 cwd，修好 ini 后 `alembic current` 会指向 `src/var/idca.db`（不存在）而报 `unable to open database file`。

### #79 · `sqlalchemy.url` 留空但无说明

`alembic.ini:5` 的 `sqlalchemy.url =` 是有意留空（由 `alembic/env.py` 从 `get_settings().database_url` 读取），但没有任何注释，容易被后来者「补全」成明文口令提交。

### #80 · DDL 硬编码 `VARCHAR(255)`

`alembic/env.py` 的 `_ensure_version_table` 里 `CREATE TABLE` 与 `ALTER TABLE` 两处 DDL 都写字面量 `VARCHAR(255)`，而比较逻辑用的是 `_VERSION_COLUMN_LENGTH`。常量一旦调整，DDL 不会跟着变，导致「列宽」与「判定阈值」脱节。

### 复核结论（不重复修）

| # | 结论 |
| --- | --- |
| #83 `0003_rls.py` 的 `CREATE POLICY` 无存在性判断 | 已由 [CR-20261231-010](CR-20261231-010-tenant-time-indexes-rls-idempotent.md) 修复：新增 `_policy_exists()` 查 `pg_policies`，非离线模式且策略已存在时 `continue`，与 `DROP POLICY IF EXISTS` 对称 |
| #88 `next start --port 3000` 覆盖 `PORT` | 已不存在：`apps/web/package.json` 的 `"start": "next start"` 无端口参数 |
| #98 `--font-mono` 以 `sans-serif` 结尾 | 已不存在：`globals.css` 的 `--font-mono` 末位已是 `monospace` |

## 2. 实现

### 2.1 `alembic.ini`

```ini
[alembic]
script_location = %(here)s/alembic
prepend_sys_path = %(here)s
version_path_separator = os
sqlalchemy.url =
```

- `%(here)s` 指向 ini 所在目录，`script_location` / `prepend_sys_path` 与 cwd 解耦。
- 为空 URL 与 `script_location` 各补注释，说明「连接串由 `env.py` 从 `IDCA_DATABASE_URL` 读取，不提交口令」。
- **本批新发现的约束**：Alembic 用 `configparser.read(..., encoding="locale")` 读取 ini，在 zh-CN Windows 上是 GBK。第一版写了 UTF-8 中文注释后所有 `alembic` 命令直接 `UnicodeDecodeError: 'gbk' codec can't decode byte 0xaf`。因此本文件注释**全部改回英文/ASCII**，并在文件头写明「保持 ASCII-only」。

### 2.2 `alembic/env.py`

- `_database_url()`：对 `sqlite+aiosqlite:///` 前缀的相对路径，以 `Path(config.config_file_name).resolve().parent` 为锚点重解析；`/abs/path` 与 `C:/abs/path`（第二位是 `:`）视为绝对路径原样返回，`IDCA_DATABASE_URL` 显式覆盖时同样不受影响。
- `_ensure_version_table`：两处 DDL 改用 `f"VARCHAR({_VERSION_COLUMN_LENGTH})"`，与比较逻辑共用同一常量。
- 顺带修正 `ruff` 报出的 import 顺序（`from pathlib import Path` 归入标准库组）与既有 `E501` 长行（CR-011 的中文提示按语义拆成三段字符串，内容不变）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `alembic.ini`、`alembic/env.py` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无新迁移；head 仍 `0101_tenant_time_indexes` |
| 配置/环境变量 | 是 | `script_location` / `prepend_sys_path` 改用 `%(here)s`；默认 SQLite 相对路径锚点从 cwd 变为 ini 目录 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 轻微 | `sqlalchemy.url` 留空的意图写明，降低「被填入明文口令」的风险 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- **从仓库根执行**：行为完全不变（`%(here)s` 解析结果就是 cwd）。
- **从其他目录执行**：由「报 `Path doesn't exist` / `unable to open database file`」变为正常工作，这是本 CR 的目的。
- **自定义 SQLite 相对路径**：若显式设置 `IDCA_DATABASE_URL=sqlite+aiosqlite:///./custom.db`，相对路径仍按 ini 目录解析（此前按 cwd）。这是有意的语义统一，需要在 CI 里显式给出绝对路径或 `--config` 与库同时位于同一目录。
- **离线 `--sql`**：SQLite 目标仍按 CR-20261231-011 抛中文 `RuntimeError`；PostgreSQL 目标输出不变（`version_num VARCHAR(255)`），本批已验证 1463 行脚本内容一致。
- 无数据迁移、无回滚脚本需求。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| #78 复现（修复前） | `cd src && python -m alembic -c ../alembic.ini heads` | `FAILED: Path doesn't exist: alembic.`（exit 1） |
| #78 修复后 · 子目录 | `cd src && ... heads` / `current` / `check` | 全部 exit 0：`0101_tenant_time_indexes (head)`、`No new upgrade operations detected.` |
| #78 修复后 · 仓库根 | `alembic heads` / `current` / `check` | 全部 exit 0，输出同上 |
| SQLite 相对路径锚定 | 上一步的 `current`（需连库）在 `cd src` 下 | 修复 ini 后仍报 `unable to open database file`；`_database_url()` 锚定到 ini 目录后 exit 0 |
| #80 离线 DDL | `IDCA_DATABASE_URL=postgresql+asyncpg://... alembic upgrade head --sql` | exit 0、**1463 行**；含 `version_num VARCHAR(255) NOT NULL`、2 条 `CREATE POLICY`（与 CR-011 基线一致） |
| 离线 SQLite 守卫不回退 | `IDCA_DATABASE_URL=sqlite+aiosqlite:///./var/idca.db alembic upgrade head --sql` | exit 1 且打印 CR-011 的中文提示（未因锚定逻辑被绕过） |
| 静态检查 | `ruff check alembic/env.py` | `All checks passed!` |
| 迁移守卫测试 | `pytest tests/test_migration_revision_ids.py -q` | 3 passed |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.18、head 0101） |

未覆盖：未在真实 PostgreSQL 上执行 `alembic upgrade head`（本 CR 不涉及 DDL 语义变更，仅拼装常量）；未在 CI 的非 Windows 环境验证 `%(here)s`（Alembic 官方支持该插值，且已在本地 Windows 验证）。

## 6. 回滚方案

1. 代码：`git checkout -- alembic.ini alembic/env.py`。
2. 版本与记录：四处版本号回退到 `0.407.17`，删除本 CR，回退变更索引行、`STATE.md`、审核报告进度行与计划表对应段落，并重跑 `scripts/build_data_manifest.py --generate`。
3. 无数据库回滚步骤（未改模型、迁移或数据）。

## 7. 遗留与下一步

- 审核余量（本批后）：medium 约 3 / low 约 20（此前记录的「low 约 9」是估算偏高，本批按报告表格重新点数）。
- 剩余 low 主要集中在：`launch_desktop.ps1` 四条（#106–#109）、`setup_branch_protection.ps1` 两条（#110/#111）、`knowledge-hub-e2e.mjs` 四条（#90–#93）、`scan-authed.mjs` 两条（#94/#95）、`test-knowledge-lib.mjs` 两条（#96/#97）、`globals.css` 的 `.app-bg-preview` 重复（#99）、`desktop/package.json` caret 范围（#100）、`desktop/preload.cjs` 的 send/invoke 混用（#101，需先复核 CR-20261231-015 是否已覆盖）、shutdown-preview 缺 viewport/title（#89）、V5 动画 `prefers-reduced-motion`（#104）、openai-docs 字节级 hash（#112）。
- 建议下一批：脚本类 low（#106–#109 或 #110/#111），两者都能用本地脚本直接验证，不依赖外网与图形环境。
- P1-B 仍余：站外通知投递、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **用 `%(here)s` 而不是把 ini 路径写死成绝对路径**：绝对路径会把机器路径带进版本库，换机即坏；`%(here)s` 是 Alembic 官方插值，天然可移植。
2. **SQLite 相对路径一起锚定**：只修 ini 路径会让 `alembic current` 仍失败，「命令不依赖 cwd」这个目标只完成一半；两处锚定后行为才自洽。
3. **锚点选 ini 目录而不是「向上找 pyproject.toml」**：ini 目录就是迁移配置的根，向上探测会在多层仓库/子模块下产生歧义；`--config` 指向任何位置的 ini 都能得到确定结果。
4. **`alembic.ini` 注释改为英文**：`configparser` 用 locale 编码读 ini（zh-CN Windows 是 GBK），中文注释会让所有 `alembic` 命令直接崩溃；这条约束写进文件头，避免后来者再踩。
5. **DDL 用 f-string 拼常量而不是给 `sa.text` 传 bindparam**：`ALTER TABLE ... TYPE VARCHAR(:len)` 在 PostgreSQL 里不能用绑定参数；常量是模块级整数，不存在注入面。
6. **顺带修 ruff 报的既有 E501**：改动只有一句中文提示的换行位置，语义不变；留着会让 `ruff check` 常红，掩盖后续真实告警。
7. **#83/#88/#98 记为「复核已处置」而不是再改一遍**：三条都已被前置 CR 覆盖，重复修改会制造无意义的 diff；在 CR 里写明复核结论，后续审阅者不必再查。
