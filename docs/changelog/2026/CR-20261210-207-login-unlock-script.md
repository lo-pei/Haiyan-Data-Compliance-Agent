# CR-20261210-207 · 登录锁定运维解锁脚本（dry-run 与审计）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261210-207 |
| 项目版本 | v0.166.0 → v0.167.0 |
| 变更类型 | feat（运维能力：列出锁定账号与解锁脚本；审计 `account_unlocked`；审计页新增筛选项） |
| 日期 | 2026-12-10 |
| 责任人 | A（后端 + 运维） |
| 关联里程碑 | M1 内测 · 账号安全运维 |
| 关联 CR | STATE §7「登录锁定是账号级…无自动解锁入口（只能等 15 分钟或管理员改库）」 |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

登录锁定（连续失败 5 次锁 15 分钟）是账号级防护：误锁或被人恶意锁平时，此前只能等锁定到期或直接改库——没有安全、可审计的运维出口。本 CR 提供**运维解锁脚本**：列出当前锁定账号、预演（dry-run）、执行解锁（清零失败次数与锁定时间），并写 `account_unlocked` 审计。

## 2. 变更内容

### 2.1 服务（`domains/auth/service.py`）

- `unlock_login(email, *, dry_run=False) -> (User | None, bool)`：邮箱归一化后查找；返回「账号 + 是否处于锁定/失败计数状态」；**仅在真实发生清零时**写审计 `account_unlocked`（actor 固定 `ops-script`，租户与操作对象归属被解锁账号，detail 仅记邮箱）；dry-run 不落库、不写审计；已解锁账号再次调用返回 changed=False（幂等不重复审计）。
- `list_locked_accounts()`：按 `locked_until` 升序返回**锁定期未过**的账号（SQLite 读出的裸时间按 UTC 归一比较，与登录路径同一口径）。

### 2.2 运维脚本（`scripts/unlock_login.py`）

- `--list-locked`：打印「邮箱 · 锁定至 · 失败次数」或「当前没有处于锁定期的账号」；
- `--email <邮箱> [--dry-run]`：预演只报告不修改；执行后打印结果；
- 退出码：成功 0、未找到账号 1、缺参 2、Schema 未就绪 2；不改动除 `failed_attempts/locked_until` 之外的任何字段。

### 2.3 审计页

- 事件筛选新增「账号解锁」（成功色），`EVENT_LABEL` 自动映射。

### 2.4 测试与实测

- `tests/test_login_unlock.py`：所列账号包含被锁账号；dry-run 库不变且无审计；实际解锁清零并写 1 条审计；再次解锁幂等（审计仍 1 条）；未知账号返回 (None, False)。
- 开发库端到端：临时创建并锁定 `ops-demo@idca.local` → 脚本列出 → 预演 → 解锁 → 审计接口可见 `account_unlocked`（detail 含 target_email 与 trace_id）→ 删除演示账号（审计行保留为证据）。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移（复用 `users` 既有字段） |
| 后端接口 | 无接口变化（运维脚本直连服务层） |
| 前端 | 审计页新增 1 个事件筛选项 |
| 配置与运维 | 新增脚本，需运维按其流程执行；无自动调度 |
| 角色 | 脚本为本机运维动作，不经 RBAC（与其它清理脚本一致） |

## 4. 兼容性与迁移

- 纯增量：登录/锁定逻辑不变；脚本独立；回滚 = 撤回本 CR 提交（审计行留存）。

## 5. 验证方式与结果

### 5.1 静态检查

- `ruff check .`：通过；`tsc --noEmit`：0 错误。

### 5.2 聚焦测试

```text
pytest tests/test_login_unlock.py -q
→ 1 passed in 2.21s
```

### 5.3 脚本与浏览器实测

```text
python scripts/unlock_login.py --list-locked
→ ops-demo@idca.local · 锁定至 2026-12-09 19:15 · 失败 5 次
python scripts/unlock_login.py --email ops-demo@idca.local --dry-run
→ 预演：账号处于锁定/失败计数状态，将清零（未修改）：ops-demo@idca.local
python scripts/unlock_login.py --email ops-demo@idca.local
→ 已解锁：ops-demo@idca.local（失败次数与锁定时间已清零，审计 account_unlocked）
```

- 审计页出现「账号解锁」筛选项；`GET /audit-logs?event=account_unlocked` 返回 1 条（detail：target_email、trace_id），console 无错误。

### 5.4 全量回归

```text
.venv\Scripts\python.exe -m pytest -q
→ 711 passed, 6 skipped in 237.44s (0:03:57)（710 项基线 + 新增 1 项解锁用例）
```

## 6. 回滚方案

- 撤回本 CR 提交：移除脚本、服务方法与筛选项；无迁移；已写审计行保留（可被审计留存清理）。

## 7. 遗留与下一步

- 无界面解锁入口与自动解锁（到期自动解除是既有行为）；脚本不校验操作者身份（本机运维信任模型，与清理脚本一致）；
- 锁定仍无 IP 维度、验证码与解锁通知；解锁按邮箱全局（邮箱唯一约束），不做租户限定；
- 审计 actor 固定 `ops-script`，不区分具体运维人员（如需多人运维应接入堡垒机或审计网关）。

## 8. 决策记录

1. **脚本而非界面按钮**：「解锁他人账号」是高权限运维动作，做成界面会引入越权与误操作面；脚本在本机执行、天然带运维审计上下文。
2. **dry-run 必带选项**：解锁前先看「是否真的处于锁定/计数状态」，避免对正常账号做无意义写操作。
3. **仅真实清零才写审计**：重复解锁不产生噪音；审计语义是「发生过一次解锁」，不是「有人点过按钮」。
4. **审计归属被解锁账号的租户**：该租户的管理员能在自己的审计页看到「谁的账号被解锁」，跨租户不泄露。
5. **只动两个字段**：不改密码、角色、状态——解锁的语义严格限定为「清除失败计数与锁定时间」。