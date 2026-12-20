# CR-20261221-344 · Logo 方向 A 设计脚本与矢量资产入库

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-344 |
| 项目版本 | v0.288.2 → v0.288.3 |
| 变更类型 | docs（设计资产：Logo 生成脚本与导出图） |
| 日期 | 2026-12-21 |
| 责任人 | A（设计） |
| 关联里程碑 | M1 内测 · 品牌资产 |
| 关联 CR | CR-330（WorkBuddy 色板）；用户提供 Logo 方向 A 的 matplotlib 代码与参考图，要求保存 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

- 新增 `docs/design/logo/` 目录（4 个资产 + 说明）：
  - `logo_direction_a.py`：用户提供的「方向 A：校验通过 + 数据流线」matplotlib 生成脚本。相对原稿仅两处整理：去掉未使用的 `numpy` 导入（ruff F401）；输出路径改为固定写到脚本所在目录（`pathlib.Path(__file__).resolve().parent`），避免在任意 cwd 运行时把 PNG/SVG 写进仓库根。
  - `logo_direction_a.png`（300 dpi）、`logo_direction_a.svg`：用 `uv run --with matplotlib python docs/design/logo/logo_direction_a.py` 生成并入库。
  - `logo_direction_a_ref.jpg`：用户提供的参考图，原样保存。
  - `README.md`：文件清单与再生成命令。

## 2. 影响范围

仅新增 `docs/design/logo/` 下文档与资产；无后端、接口、迁移、前端代码改动。matplotlib 不列入项目依赖（用 uv 临时环境运行）。

## 3. 验证方式与结果

- `uv run --with matplotlib python docs/design/logo/logo_direction_a.py` 生成 PNG（95 KB）与 SVG（4 KB），已查看 PNG；
- `uv run ruff check docs/design/logo/logo_direction_a.py` 通过；
- **如实说明**：脚本当前渲染结果与参考图形态有明显差异（脚本勾形弧顶更圆、右端 S 勾更窄，参考图更接近「N」形折线）——脚本中的贝塞尔控制点只是近似，本次按用户「保存起来」原样入库，未擅自改形。

## 4. 回滚方案

revert 本 CR（删除 `docs/design/logo/` 即可）。

## 5. 遗留与下一步

- 如需把 Logo 接入前端品牌位（侧栏 `IDCA` 字标、登录页、favicon），先与用户对齐最终形态（当前脚本渲染 ≠ 参考图），再由 SVG 导出适配侧栏尺寸的图标；
- `logo_direction_a.py` 的曲线控制点若要贴近参考图，需要按参考图重新描点。

## 6. 决策记录

- 脚本放 `docs/design/logo/` 而非 `scripts/`：它是设计资产生成器而非运维脚本，与 `docs/design/DESIGN.md` 同域。
- 不把 matplotlib 加进 dev 依赖：仅此一处一次性用途，用 `uv run --with matplotlib` 即可，避免膨胀锁文件。