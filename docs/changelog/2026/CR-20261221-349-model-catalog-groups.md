# CR-20261221-349 · 模型目录扩充至 26 个并按通用/国产/海外分组

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-349 |
| 项目版本 | v0.288.7 → v0.288.8 |
| 变更类型 | feat（前端：模型选择器目录扩充与分组） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-341（模型选择器）、CR-345（圆形标识 ModelMark）、CR-348（去绿色徽标）；用户反馈：继续增加大模型的类型 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容（仅 `apps/web/src/app/page.tsx`）

- **模型目录 9 → 26 个**，按 `group` 字段分三组（`MODEL_GROUPS`：通用 / 国产 / 海外），列表内显示分组小标题（12px 墨灰）：
  - 通用：均衡、极致、Hy4、Hy4 flash；
  - 国产：DeepSeek-V4.1（新增）、DeepSeek-V4.1-Flash、Qwen3.5-Max、Qwen3.5-Plus、Kimi K2.5、Doubao-Seed-2.0、文心 5.0、Step-3、MiniMax-M4、MiniMax-M4-Highspeed、GLM-5.4、GLM-5.3；
  - 海外：GPT-5.2、GPT-5.2 mini、Claude Opus 5.5、Claude Sonnet 5.5、Claude Haiku 5.5、Gemini 3 Pro、Gemini 3 Flash、Grok 4.1、Mistral Large 3、Llama 4.1 405B。
- **`ModelMark` 新增厂商标识**（内联单色 SVG，保持圆钮只显示标识）：DeepSeek-V4.1 复用浪纹+圆点；Qwen 圆环尾钩、Kimi 字母 K、豆包豆形椭圆、文心「文」、Step 阶梯、GPT 双环结、Claude 六芒号线、Gemini 四角星芒、Grok 交叉斜线、Mistral 三级条纹、Llama 无限环；自定义模型仍为滑杆。
- **默认模型常量**：新增 `DEFAULT_MODEL_ID = "deepseek-flash"`，状态初值与未知 id 回退都改用它（原先回退写死 `MODELS[4]`，目录重排后会指向错误模型）。
- 倍率沿用原展示口径（相对倍率，仅展示，不接计费）。

## 2. 影响范围

仅 `apps/web/src/app/page.tsx`（模型目录、ModelMark、列表渲染、默认值常量）。已保存的 `idca.model` 旧 id 均仍有效。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；控制台无报错；
- 实机：展开列表选项数 26，分组标签为「通用 / 国产 / 海外」，列表可滚动；选 Claude Opus 5.5 后圆钮 aria-label 与标识（六芒号线）更新，再选回 DeepSeek-V4.1-Flash 默认值恢复；截图核对分组与选中高亮。

## 4. 回滚方案

revert 本 CR。

## 5. 遗留与下一步

- 模型选择仍只存本机偏好、未接真实 LLM（沿用 CR-341）；
- 26 项列表为滚动浏览，暂无搜索框；
- 新增模型的显示倍率为占位值，接入真实网关时以实际计价为准。

## 6. 决策记录

- 用 `group` 字段 + 分组标题而非平铺 26 项：同厂商聚合、便于扩展；
- 延续 CR-345 的单色几何标识体系，不引入厂商彩色官方 logo；
- 默认模型抽成常量，避免再出现数组下标耦合。