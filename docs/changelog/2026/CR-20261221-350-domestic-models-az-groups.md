# CR-20261221-350 · 模型目录改为仅国内模型并按 A–Z 字母分组（31 个）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-350 |
| 项目版本 | v0.288.8 → v0.288.9 |
| 变更类型 | feat（前端：模型目录聚焦国内模型、字母分组） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-349（26 个按 通用/国产/海外 分组）；用户反馈：继续丰富、按字母 a–z 分类、重点国内模型、目前只展示国内模型 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容（仅 `apps/web/src/app/page.tsx`）

- **只展示国内模型**：移除 通用（均衡 / 极致）与 海外（GPT / Claude / Gemini / Grok / Mistral / Llama）条目；`group` + `MODEL_GROUPS` 改为 `letter` 字段 + 派生 `MODEL_LETTERS`（去重升序），列表按字母标题分组（B / D / G / H / K / L / M / P / Q / S / W / X / Y）。
- **目录 26 → 31 个国内模型**：
  - B：Baichuan-4（新）
  - D：DeepSeek-V4.1、DeepSeek-V4.1-Flash、DeepSeek-R2（新）、Doubao-Seed-2.0、Doubao-Seed-2.0-mini（新）
  - G：GLM-5.4、GLM-5.3、GLM-5.4-Air（新）
  - H：Hy4、Hy4 flash
  - K：Kimi K2.5、Kimi K2.5-Thinking（新）
  - L：LongCat-Flash（新，美团）
  - M：MiniMax-M4、MiniMax-M4-Highspeed、MiniMax-M4-Pro（新）、MiMo-7B（新，小米）
  - P：Pangu-5（新，华为）
  - Q：Qwen3.5-Max、Qwen3.5-Plus、Qwen3.5-Flash（新）、Qwen3.5-Coder（新）
  - S：Step-3、Spark-5.0（新，讯飞星火）、Skywork-3（新，天工）、SenseNova-V6（新，商汤）
  - W：文心 5.0（按拼音首字母归 W）
  - X：XVERSE-A5（新，元象）
  - Y：Yi-Large（新）、Yi-Lightning（新，零一万物）
- **`ModelMark` 新增 9 种标识**：百川三竖流、美团猫头、小米芯片、盘古 P、星火四角星、天工云、日日新太阳、元象 X、Yi 的 Y；DeepSeek-R2 / Doubao-mini / GLM-Air / Kimi-Thinking / MiniMax-Pro / Qwen-Flash·Coder 复用同族标识。移除不再展示的海外厂商标识分支（GPT/Claude/Gemini/Grok/Mistral/Llama）。
- 默认模型仍为 `DEFAULT_MODEL_ID="deepseek-flash"`；旧的 localStorage 模型 id 若已不在目录中自动回落默认模型。

## 2. 影响范围

仅 `apps/web/src/app/page.tsx`（模型目录、ModelMark、列表分组渲染）。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；
- 实机：选项数 31；字母标题顺序 `B D G H K L M P Q S W X Y`；首项 Baichuan-4、滚动到底末项 Yi-Lightning；选 LongCat-Flash 后圆钮 aria-label 变为「选择模型（当前 LongCat-Flash）」并显示猫头标识，随后恢复 DeepSeek-V4.1-Flash；截图核对字母分组与选中高亮。

## 4. 回滚方案

revert 本 CR（海外模型条目可从 CR-349 找回；对应 ModelMark 分支需一并恢复）。

## 5. 遗留与下一步

- 「目前只展示国内模型」为阶段性口径：后续要恢复海外模型时，把条目加回 `MODELS` 并补回对应 `ModelMark` 分支即可（字母分组会自动生效）；
- 31 项按字母分组仍为滚动浏览，暂无搜索框；倍率为展示占位值；
- 模型选择仍只存本机偏好，未接真实 LLM。

## 6. 决策记录

- 分组键用显式 `letter` 字段而非取名称首字符：`文心 5.0` 等中文名按拼音首字母 W 归类，避免运行时推断出错；
- 仅渲染有模型的字母标题（不铺满 26 个空字母），保持列表紧凑；
- 均衡 / 极致不是厂商模型，按「只展示国内模型」一并移出目录。