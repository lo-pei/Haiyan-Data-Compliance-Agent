# CR-20261226-001 · 桌面源文件归档核对与清理（法律原件 / 莫比乌斯 Logo / V5 启动动画）

## 元信息

| CR 编号 | CR-20261226-001 |
| --- | --- |
| 项目版本 | v0.368.0 → v0.368.1 |
| 变更类型 | docs / chore（素材归档与清理） |
| 日期 | 2026-12-26 |
| 责任人 | A（资产归档） |
| 关联 CR | CR-449（原件入库）、CR-432（Logo 替换）、CR-397/416（V5 启动动画） |
| Git commit | 见包含此文件的提交 |

## 用户问题

「`法律(2)` 文件夹、`V5 像素浪花动画页.html`、`mobius_logo_vector.svg` 这些内容是否已经存入项目应用中，桌面可以删掉？」

## 核对结论

| 桌面项 | 项目/应用内位置 | 核对结果 | 桌面处理 |
| --- | --- | --- | --- |
| `法律(2)/`（377 原件） | `var/idca.db` → `law_originals`（377 行，BLOB 11,751,063 bytes）+ `knowledge/` 本地笔记（366 新原件笔记 + 11 已有法规笔记） | 377/377 与 DB 按 SHA-256 + 字节数 + 文件名 全部一致；`content` 无空值；`note_id` 377 个非空且唯一；下载读 DB | 移入 `var/archive/law-originals-source/法律(2)/`（原样保留），桌面已无 |
| `mobius_logo_vector.svg` | `docs/design/logo/mobius_logo_vector.svg`；衍生素材 `apps/web/public/logo.svg`、`app/icon.svg|png`、`favicon.ico`、`desktop/icon.ico` | 与桌面文件 SHA-256 完全一致（`22F5FFA2…F57581C854`，1,309 bytes） | 已删除（项目内已有逐字节原版） |
| `V5 像素浪花动画页.html` | 原始版归档至 `docs/design/splash/V5-像素浪花动画页.html`；运行版 `apps/web/public/splash-wave.html`（由 `AppSplash.tsx` iframe 加载，5s） | 原始版与桌面文件逐字节一致（8,220 bytes，`F307EDE2…FC98A6DA1`）；运行版仅结尾按 CR-416 改为冲白后保持白色（8,211 bytes），其余动画代码一致 | 已删除（原版已归档 + 运行版在项目内） |

## 实现改动

- `docs/design/splash/V5-像素浪花动画页.html`：用户原始 V5 启动动画页原样归档（新增）；
- `docs/design/splash/README.md`：源文件 / 运行版本 / 差异 / 关联 CR 说明（新增）；
- `docs/设计源文件归档-20261226.md`：三项素材的完整归档核对记录（新增）；
- `scripts/import_law_originals.py`：
  - 默认源目录改为优先 `ROOT/var/archive/law-originals-source/法律(2)`，桌面旧路径保留为兼容回退；
  - docstring 同步说明归档位置；
- 桌面清理：`法律(2)` 移入项目归档（桌面移除）；`mobius_logo_vector.svg`、`V5 像素浪花动画页.html` 删除；未动桌面其他文件。

## 验证

- 归档后再次核对：`var/archive/law-originals-source/法律(2)` 377 个文件与 `law_originals` 按 SHA-256+size+filename 377/377 匹配，0 bad；
- `law_originals`：377 行、`content` 总字节 11,751,063、空内容 0；`note_id` 377 个唯一；`knowledge/` 中三个原件库 `.md` 数 186/161/19，中国库 449（含 11 篇关联原件）；
- 桌面三项路径均已不存在；项目内归档/源文件存在且哈希匹配；
- `python -m py_compile scripts/import_law_originals.py` 通过；`check_changelog` 通过。

## 备注

- 法规原件、笔记是运行数据（`var/`、`knowledge/`），不随 Git 提交；请保留项目目录并备份 `var/idca.db` 与 `knowledge/`；
- `var/archive/law-originals-source/` 为原始源文件归档（约 11.2MB），如确认不再重跑导入可按需删除；删除不影响应用使用（应用只读 `var/idca.db` 的 `content`）。
