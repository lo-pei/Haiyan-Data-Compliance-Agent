# CR-20261229-007 · 检索结果固定列对齐、「全人常」显示简称、关闭重开恢复知识库页面

## 元信息

| CR 编号 | CR-20261229-007 |
| --- | --- |
| 项目版本 | v0.372.0 → v0.373.0 |
| 变更类型 | feat（法规检索排版、显示简称、页面状态持久化） |
| 日期 | 2026-12-29 |
| 责任人 | A（前端/桌面壳） |
| 关联 CR | CR-20261229-004（法规库 13 项、导航记忆）、CR-20261229-005/006（单行结果、元数据规范、录入批次） |
| Git commit | 见包含此文件的提交 |

## 用户要求

1. 检索结果各列对齐；在本页面把 `全国人民代表大会常务委员会` 简写为 `全人常`，但**不能更改元数据**；
2. 关闭海晏后再次打开，知识库显示离开时的页面，而不是每次重新点击进入。

## 1. 列对齐与显示简称

- **固定五列网格**：`grid-cols-[minmax(0,1fr)_128px_128px_72px_136px] gap-x-2.5`，顺序为 **标题 / 公布日期 / 施行日期 / 状态胶囊 / 法域·效力层级**；不再让日期、状态按文字长度自己占位。
- 日期列使用 `shortLawDate` 只显示 `YYYY-MM-DD`（缺失显示 `—` / `待补`），完整原始值放 `title` tooltip；状态胶囊与右侧法域·层级列固定宽度。
- **显示层简称**：新增 `abbreviateLawTitle`，把 `全国人民代表大会常务委员会` / `全国人大常委会` 显示为 `全人常`；应用于法规库检索结果标题、已打开标签、详情 H2、历史沿革标题、相关法规标题。仅前端渲染时替换，**原始标题字符不动**。
- **元数据与数据零改动**：本次未改任何法律名、笔记标题、DB `knowledge_notes.title`、`law_originals.base_title` / 文件名、Markdown frontmatter、目录或目录 xlsx/csv；`knowledge_notes` 中含「全人常」的记录为 **0**。示例：`ORIG-351` 的 MD `version_title` / `law_name` 与 DB 标题仍为 `全国人民代表大会常务委员会关于修改《中华人民共和国网络安全法》的决定`，页面显示为 `全人常关于修改《中华人民共和国网络安全法》的决定`。
- **检索兼容**：本地短语检索 `_phrase_compact` 把 `全国人民代表大会常务委员会` / `全国人大常委会` 与 `全人常` 归一到同一别名，输入「全人常」可命中原始长标题；新增后端回归测试 `test_phrase_search_abbreviation_keeps_original_title`，并断言返回的 `title` 仍是原始长标题。

## 2. 关闭重开恢复离开的页面

### 2.1 知识库模块与法规库状态

- `KnowledgeExperience`：`localStorage["idca.knowledge.lastView"]` 记录当前子页（`home / law / case / custom / all`）；无 hash 打开时恢复上次子页；hash 优先；`popstate` 优先 `history.state.idcaKnowledgeView`。首屏先渲染 `home` 保持与服务端一致，挂载后立即恢复，避免 hydration 不一致。
- 左侧「返回知识库」回到首页时写入 `home` 并清除法规库记忆；之后重开 `/knowledge` 仍为知识库首页，再点法规卡进入默认检索，不恢复旧详情。
- `LawLibraryView`：`localStorage["idca.lawView.v1"]` 记录 `activeTab / openedIds / query / jurisdiction / level / status / scrollTop`；由 `pushState / replaceState / popstate / 滚动防抖` 同步。重开后恢复已打开标签、当前法规详情、检索词与筛选，以及滚动位置（含 `history.state.idcaLaw` 一致）。
- **滚动恢复守卫**：等法规列表加载完成、检索命中可用（检索词非空时）、当前详情笔记与正文都渲染完成后再应用待恢复位置，避免在列表/正文未就绪时提前把 `scrollTop` 夹成 0 并清掉待恢复值；切换标签与返回检索仍按各自视图保留滚动。

### 2.2 Electron 桌面壳最后路由

- `desktop/main.cjs`：在 `app.getPath("userData")` 写 `idca-last-route.json`，仅保存同源且非 `/login` 的 URL；`did-navigate` / `did-navigate-in-page` 更新，重试加载沿用最近 URL；启动 `createWindow` 时优先读取上次 URL。
- 实测 route 文件：`%APPDATA%\海晏\idca-last-route.json`，内容为 `{"url":"http://127.0.0.1:3000/knowledge", ...}`（从知识库详情离开）/ `.../knowledge#law`（从法规库进入时）。

## 3. 验证

| 项目 | 结果 |
| --- | --- |
| 列对齐（Headless Chrome，1446×844 截图） | 8 行结果 5 列左坐标分别一致：`[481] [896] [1034] [1172] [1254]`；行高 **37px**；长标题/英文标题不破坏列位置 |
| 简称显示 | 搜索「网络安全法」首行标题显示 `全人常关于修改《中华人民共和国网络安全法》的决定`；搜索「全人常」返回 97 篇；打开后 H2/标签均为简称 |
| 元数据不变 | DB `knowledge_notes` 标题仍为原始全称，含「全人常」记录 0；MD frontmatter `version_title` / `original_file` 保留全称；未执行任何改名/写库脚本 |
| 法规详情重开（Chrome） | 搜索「水法」→ 打开 2026 第二次修订 → 滚动 450px → 新导航重开：H2 仍为该版本，`scrollTop=450`；再次无 hash 重开仍为 450px |
| 返回检索与滚动（Chrome） | 搜索「网络安全法」37 条 → 滚动 140px → 打开 2025 版滚动 420px → 点 `返回`：检索词、37 条结果、`scrollTop=140` 恢复 |
| 离开知识库后再进（Chrome） | 检索页点「返回知识库」→ home，`idca.lawView.v1=null`、`lastView=home`；无 hash 重开仍为 home；点法规卡进入默认检索（1054 行，未恢复旧详情） |
| Electron 完全退出重开 | 在 Electron 内点击知识库 → 法规卡 → 搜索「水法」→ 打开 2026 版 → 滚动 360px；杀掉进程后重启，恢复 `/knowledge` 的 `水法（2026年第二次修订）` 详情与检索词，窗口可见后 `scrollTop=360`；随后再次冷启动，当前保留的另一状态（`水法（2016年第二次修正）`、`scrollTop=200`）也按离开时的状态恢复 |
| 静态与测试 | `npx tsc --noEmit` 通过；新增 `test_phrase_search_abbreviation_keeps_original_title` 通过；`tests/test_knowledge_workspace.py`、`test_user_ui_preferences.py`、`test_health.py` 共 20 项通过（见验证日志）；`node --check desktop/main.cjs` 通过；`check_changelog --mode all` 通过 |

> 说明：自动化的 Electron 进程由后台启动时窗口可能被系统最小化；Chromium 会暂停隐藏窗口的 `requestAnimationFrame`。把窗口还原后滚动恢复立即生效（用户正常打开窗口时同样如此），不是数据丢失。测试期间最终可用浏览器/桌面端重启并健康检查确认。

## 4. 影响范围、回滚与说明

- **影响范围**：前端显示与客户端持久化（法规库、知识库模块）；本地检索别名匹配；Electron 窗口启动 URL；无 DB schema / 数据 / API 合同变更。
- **回滚**：移除 `localStorage["idca.knowledge.lastView"]`、`localStorage["idca.lawView.v1"]` 与 `idca-last-route.json` 即可清除状态；前端恢复改动集中在 `KnowledgeExperience.tsx`、`LawLibraryView.tsx`；Electron 路由恢复集中在 `desktop/main.cjs` 的 `LAST_ROUTE_FILE` 辅助函数与 `createWindow`。
- **说明**：初始实现曾因空列表/正文未加载时提前应用滚动导致重开 scrollTop=0，已增加就绪守卫并回归验证；简称只存在于显示层，任何数据维护脚本不得据此改元数据。
- 工作区存在并行未提交改动，本次未单独 git 提交/推送。
