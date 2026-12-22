# CR-20261222-371 · 模型选择：补回七家厂商 19 个模型目录（仅名称、未配置态禁用）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-371 |
| 项目版本 | v0.293.0 → v0.293.1 |
| 变更类型 | fix（前端：模型选择器的厂商目录，仅展示名称、不显示 logo） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-370（31→19 七家目录 + 去 logo）、CR-369（模型选择改为服务端真实选项、删除了装饰性目录）；用户要求：模型选择页不显示 logo，仅保留 DeepSeek / GLM / MiniMax / Hy / Kimi / Qwen / Doubao 这几家的模型 |
| Git commit | 见包含此文件的提交 |

## 1. 背景

CR-370 已按用户要求把 31 个模型过滤到七家 19 个并删除 logo；但随后合入的 CR-369 把模型目录彻底改成服务端真实选项（auto / local / 服务端 `IDCA_LLM_MODEL`），并删除了这 19 个目录——用户看到的将是「自动 / 本地 / 一个服务端模型」，不符合本轮「仅保留七家模型」的明确要求。本 CR 在不恢复「可随意选中却实际不可用」的假可选前提下补回七家目录。

## 2. 变更内容

- `apps/web/src/app/page.tsx` 新增 `VENDOR_MODEL_CATALOG`（19 条，七家：DeepSeek 3 / Doubao 2 / GLM 3 / Hy 2 / Kimi 2 / MiniMax 3 / Qwen 4；id 用服务端配置可对应的 id，DeepSeek-V4.1-Flash 对应 `deepseek-v4.1-flash`）与 `withVendorModelCatalog(server)`：
  - 保留 `GET /assistant/options` 返回的真实选项，`auto` / `local` 在前；
  - 服务端已配置且 id 相同的目录项沿用真实 `available` 状态与原因，并把显示名改为友好名（如 `DeepSeek-V4.1-Flash`）；
  - 服务端未配置的目录项补为 `available=false`，原因「未配置 · 需管理员在服务端启用对应模型」，前端由现有 `disabled` UI 置灰不可点；
  - 仅七家目录 + 两个系统选项（auto/local），不显示 logo（ModelMark 已在 CR-370 删除）。
- `/assistant/options` 仍是可用性的唯一真源；没有改后端、模型规划器、preferences 校验与测试。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过。
- Headless Chrome（1440×900，v0.293.0 API 重启后）实测模型列表：`role=option` **21** 项 = `自动（服务端默认）`、`本地确定性规划器` + **19** 个七家目录；19 个目录/未配置项全部 `disabled=true`、`svg=false`；选择按钮 `svg=false`；七家名称全部在列表（DeepSeek / GLM / MiniMax / Hy / Kimi / Qwen / Doubao）；当前配置 `deepseek-v4.1-flash` 显示为 `DeepSeek-V4.1-Flash` 并带服务端原因「未启用对话模型规划器」。
- 当前 `.env` 未启模型规划器，所以 enabled 仅 auto/local；这是服务端真实状态，不伪造可用。

## 4. 回滚方案

`git revert <本次提交>`：删除 `VENDOR_MODEL_CATALOG` / `withVendorModelCatalog`，将 `setModelOptions(withVendorModelCatalog(options.models))` 改回 `setModelOptions(options.models)`，版本号与 changelog 同步回退。

## 5. 遗留与下一步

- 仍需管理员在服务端启用模型规划器（`IDCA_LLM_ENABLED=true`、`IDCA_ASSISTANT_LLM_ENABLED=true`、`IDCA_LLM_API_KEY`、`IDCA_LLM_MODEL`）；只有配置的模型 id 才是可选，如需切换 GLM / Kimi 等需把 `IDCA_LLM_MODEL` 设为对应 id 并重启/校验。
- 目录里的名称是展示目录，不代表网关实际托管；未配置态禁用避免误导。

## 6. 决策记录

- 不把 19 个模型伪装成 `available=true`（CR-369 的审计结论；否则用户能选中但后端回落 auto，是假选项）。
- 采用「服务端真实可用选项 + 七家目录未配置置灰」折中：既满足用户「仅保留七家」的视觉要求，也不违背服务端真源与可解释性。
