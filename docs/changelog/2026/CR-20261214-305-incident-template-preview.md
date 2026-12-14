# CR-20261214-305 · 事件通知模板页面内预览

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261214-305 |
| 项目版本 | v0.264.0 → v0.265.0 |
| 变更类型 | feat（事件通知：模板预览） |
| 日期 | 2026-12-14 |
| 责任人 | A（事件响应闭环） |
| 关联里程碑 | M1 内测 · C4 事件响应 |
| 关联 CR | CR-20261214-299（事件邮件模板）；CR-20261214-300（`{{name}}` 语法与设置页）；CR-20261214-301（测试发送） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

事件通知模板此前只能靠「测试发送」核对渲染效果：需要 SMTP 可用，还会给收件人发一封真实邮件。本条新增页面内预览接口，用固定样例事件渲染当前草稿并直接返回，编辑时即可逐字核对占位符替换结果。

## 2. 变更内容

**2.1 后端**

- `src/idca/api/schemas.py`：新增 `IncidentEmailTemplatePreviewRequest`（复用模板长度校验）与 `IncidentEmailTemplatePreviewRead`（`subject` / `body`）。
- `src/idca/api/routers/settings.py`：新增 `POST /settings/incident-email-template/preview`（`settings:write`）：
  - 按既有白名单校验占位符，未知占位符 422；
  - 用 `test_payload()` 的固定样例事件渲染草稿，只返回预览；
  - 不保存、不发送、不写审计。
- `tests/test_incident_email_template.py`：新增 `test_template_preview`，覆盖草稿渲染、单花括号保留、不落库、未知占位符/空值 422 与无权限 403。

**2.2 前端**

- `apps/web/src/lib/types.ts`：新增 `IncidentEmailTemplatePreview`。
- `apps/web/src/lib/api.ts`：新增 `previewIncidentEmailTemplate`。
- `apps/web/src/app/settings/page.tsx`：模板编辑区新增「预览」按钮与预览框（标明固定样例、未发送）；保存或清空覆盖时清除旧预览；渲染失败展示接口错误。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 设置接口、设置页 |
| 接口 API | 是 | 新增预览端点（只增，不影响既有读写接口） |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 无新增，预览不依赖 SMTP |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随前后端版本部署 |
| 权限/安全 | 是 | `settings:write`，仅渲染固定样例，不读取真实事件数据 |
| 审计 | 否 | 预览无副作用，不写审计 |

## 4. 兼容性与迁移

- 新端点只增，旧客户端无感知；
- 预览使用草稿而非已保存模板，未保存的修改也可先看效果；
- 回滚：revert 本 CR 提交并重新部署，无数据影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_incident_email_template.py -q`：4 passed（19.59s）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：791 passed, 6 skipped（672.94s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/settings` 16.1 kB / First Load 128 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 草稿含 `{{title}}` / `{{severity}}` | 返回样例事件渲染后的主题与正文 |
| 草稿含单花括号 | 按原文保留，不做替换 |
| 未知占位符 | 422，提示「未知占位符」 |
| 主题或正文为空 | 422（长度校验） |
| 无 `settings:write` 角色 | 403 |
| 预览后读取模板 | 仍为未覆盖状态，草稿未落库 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；
- 预览固定使用样例事件，不能选择真实事件渲染；
- 预览为纯文本，不模拟邮件客户端换行与编码。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更。

## 7. 遗留与下一步

- 整改提醒/升级/转派模板仍无页面内预览与测试发送；
- 预览与测试发送共用样例事件，样例字段变更会影响两处展示；
- 下一步继续法规问答会话多轮等方向。

## 8. 决策记录

1. **预览草稿而非生效模板**：编辑过程中最需要核对的是尚未保存的内容，接口直接接收主题与正文；
2. **POST 而非 GET**：草稿正文可能较长，放请求体避免 URL 长度与编码问题，语义上仍是只读渲染；
3. **不写审计**：预览不改变租户配置、不发送邮件，无追溯价值，避免审计噪声。
