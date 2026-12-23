"use client";

import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  createUser,
  listUserRoles,
  listUsers,
  resetUserPassword,
  updateUser,
} from "@/lib/api";
import type { AdminUser, RoleOption } from "@/lib/types";

const PAGE_SIZE = 20;
const INPUT_CLASS =
  "h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink";

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function RoleChecks({
  options,
  value,
  onChange,
}: {
  options: RoleOption[];
  value: string[];
  onChange: (next: string[]) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {options.map((role) => {
        const checked = value.includes(role.code);
        return (
          <label
            key={role.code}
            className={`flex cursor-pointer items-center gap-1.5 rounded-control border px-2 py-1 text-xs transition-colors duration-150 ${
              checked
                ? "border-accent bg-accent-weak text-accent"
                : "border-line text-ink-muted hover:border-ink"
            }`}
          >
            <input
              type="checkbox"
              className="sr-only"
              checked={checked}
              onChange={() =>
                onChange(
                  checked
                    ? value.filter((code) => code !== role.code)
                    : [...value, role.code],
                )
              }
            />
            {role.name}
          </label>
        );
      })}
    </div>
  );
}

export default function UsersPage() {
  const [roles, setRoles] = useState<RoleOption[]>([]);
  const [items, setItems] = useState<AdminUser[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [keywordDraft, setKeywordDraft] = useState("");
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [forbidden, setForbidden] = useState(false);

  // 新建用户
  const [creating, setCreating] = useState(false);
  const [newEmail, setNewEmail] = useState("");
  const [newName, setNewName] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRoles, setNewRoles] = useState<string[]>(["reviewer"]);
  const [createBusy, setCreateBusy] = useState(false);
  const [createError, setCreateError] = useState("");

  // 行内编辑
  const [editId, setEditId] = useState("");
  const [editName, setEditName] = useState("");
  const [editRoles, setEditRoles] = useState<string[]>([]);
  const [editActive, setEditActive] = useState(true);

  // 行内重置密码
  const [resetId, setResetId] = useState("");
  const [resetValue, setResetValue] = useState("");
  const [resetError, setResetError] = useState("");
  const [rowBusy, setRowBusy] = useState("");

  const load = useCallback(async (nextOffset: number, kw: string) => {
    setLoading(true);
    setError("");
    try {
      const page = await listUsers({
        keyword: kw,
        limit: PAGE_SIZE,
        offset: nextOffset,
      });
      setItems(page.items);
      setTotal(page.total);
      setOffset(nextOffset);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 403 || err.code === 1005)) {
        setForbidden(true);
      } else {
        setError(err instanceof ApiError ? err.message : "读取用户列表失败");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void listUserRoles()
      .then(setRoles)
      .catch(() => undefined);
    void load(0, "");
  }, [load]);

  function applySearch(event: React.FormEvent) {
    event.preventDefault();
    const kw = keywordDraft.trim();
    setKeyword(kw);
    setNotice("");
    void load(0, kw);
  }

  function openCreate() {
    setCreating(true);
    setNewEmail("");
    setNewName("");
    setNewPassword("");
    setNewRoles(["reviewer"]);
    setCreateError("");
    setNotice("");
  }

  async function submitCreate(event: React.FormEvent) {
    event.preventDefault();
    setCreateError("");
    setNotice("");
    if (!newEmail.includes("@")) {
      setCreateError("请输入正确的邮箱");
      return;
    }
    if (newPassword.length < 8) {
      setCreateError("初始密码至少 8 位");
      return;
    }
    if (newRoles.length === 0) {
      setCreateError("至少选择一个角色");
      return;
    }
    setCreateBusy(true);
    try {
      const created = await createUser({
        email: newEmail.trim(),
        display_name: newName.trim(),
        password: newPassword,
        role_codes: newRoles,
      });
      setCreating(false);
      setNotice(`已创建用户 ${created.email}`);
      await load(offset, keyword);
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "创建用户失败");
    } finally {
      setCreateBusy(false);
    }
  }

  function startEdit(user: AdminUser) {
    setEditId(user.id);
    setEditName(user.display_name);
    setEditRoles([...user.roles]);
    setEditActive(user.is_active);
    setResetId("");
    setNotice("");
  }

  async function saveEdit(user: AdminUser) {
    setRowBusy(user.id);
    setError("");
    setNotice("");
    try {
      const updated = await updateUser(user.id, {
        display_name: editName,
        role_codes: editRoles,
        is_active: editActive,
      });
      setEditId("");
      setNotice(`已更新用户 ${updated.email}`);
      await load(offset, keyword);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "更新用户失败");
    } finally {
      setRowBusy("");
    }
  }

  function startReset(user: AdminUser) {
    setResetId(user.id);
    setResetValue("");
    setResetError("");
    setEditId("");
    setNotice("");
  }

  async function submitReset(user: AdminUser) {
    if (resetValue.length < 8) {
      setResetError("新密码至少 8 位");
      return;
    }
    setRowBusy(user.id);
    setResetError("");
    setNotice("");
    try {
      await resetUserPassword(user.id, resetValue);
      setResetId("");
      setNotice(`已重置 ${user.email} 的密码，并解除登录锁定`);
      await load(offset, keyword);
    } catch (err) {
      setResetError(err instanceof ApiError ? err.message : "重置密码失败");
    } finally {
      setRowBusy("");
    }
  }

  const pageIndex = Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <AppShell active="users">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">用户管理</h1>
        </div>
        {!forbidden ? (
          <div className="font-mono text-xs text-ink-muted">共 {total} 个用户</div>
        ) : null}
      </div>

      {forbidden ? (
        <div className="mt-10 border border-line rounded-card shadow-card bg-surface px-6 py-12 text-center">
          <p className="text-sm text-ink">当前角色无权访问用户管理</p>
          <p className="mt-2 text-xs text-ink-muted">
            用户管理仅对租户管理员与平台管理员开放。
          </p>
        </div>
      ) : (
        <>
          <div className="mt-6 flex flex-wrap items-end justify-between gap-3">
            <form onSubmit={applySearch} className="flex flex-wrap items-center gap-2">
              <input
                value={keywordDraft}
                onChange={(event) => setKeywordDraft(event.target.value)}
                placeholder="按邮箱或显示名搜索"
                maxLength={100}
                className={`${INPUT_CLASS} w-56`}
              />
              <button
                type="submit"
                className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
              >
                查询
              </button>
              {keyword ? (
                <button
                  type="button"
                  onClick={() => {
                    setKeywordDraft("");
                    setKeyword("");
                    void load(0, "");
                  }}
                  className="h-9 px-2 text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  清除
                </button>
              ) : null}
            </form>
            <button
              type="button"
              onClick={openCreate}
              className="h-9 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90"
            >
              新建用户
            </button>
          </div>

          {notice ? (
            <p className="mt-3 rounded-control border-l-2 border-ok bg-surface px-3 py-2 text-xs text-ok">
              {notice}
            </p>
          ) : null}
          {error ? (
            <p role="alert" className="mt-3 rounded-control border-l-2 border-danger bg-surface px-3 py-2 text-xs text-danger">
              {error}
            </p>
          ) : null}

          {creating ? (
            <form
              onSubmit={submitCreate}
              className="mt-4 border border-line rounded-card shadow-card bg-surface px-5 py-4"
            >
              <h2 className="font-serif text-base text-ink">新建用户</h2>
              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                <label className="block text-xs text-ink-muted">
                  邮箱
                  <input
                    value={newEmail}
                    onChange={(event) => setNewEmail(event.target.value)}
                    placeholder="name@company.com"
                    className={`mt-1 w-full ${INPUT_CLASS}`}
                  />
                </label>
                <label className="block text-xs text-ink-muted">
                  显示名
                  <input
                    value={newName}
                    maxLength={100}
                    onChange={(event) => setNewName(event.target.value)}
                    className={`mt-1 w-full ${INPUT_CLASS}`}
                  />
                </label>
                <label className="block text-xs text-ink-muted">
                  初始密码（至少 8 位）
                  <input
                    type="password"
                    value={newPassword}
                    onChange={(event) => setNewPassword(event.target.value)}
                    autoComplete="new-password"
                    className={`mt-1 w-full ${INPUT_CLASS}`}
                  />
                </label>
              </div>
              <div className="mt-3">
                <div className="text-xs text-ink-muted">角色</div>
                <div className="mt-1.5">
                  <RoleChecks options={roles} value={newRoles} onChange={setNewRoles} />
                </div>
              </div>
              {createError ? (
                <p role="alert" className="mt-2 text-xs text-danger">
                  {createError}
                </p>
              ) : null}
              <div className="mt-3 flex gap-2">
                <button
                  type="submit"
                  disabled={createBusy}
                  className="h-9 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
                >
                  {createBusy ? "创建中…" : "创建"}
                </button>
                <button
                  type="button"
                  onClick={() => setCreating(false)}
                  className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
                >
                  取消
                </button>
              </div>
            </form>
          ) : null}

          <div className="mt-4 overflow-x-auto border border-line rounded-card shadow-card overflow-hidden bg-surface">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-line text-left text-xs text-ink-muted">
                  <th className="px-4 py-3 font-normal">邮箱</th>
                  <th className="px-4 py-3 font-normal">显示名</th>
                  <th className="px-4 py-3 font-normal">角色</th>
                  <th className="px-4 py-3 font-normal">状态</th>
                  <th className="px-4 py-3 font-normal">创建时间</th>
                  <th className="px-4 py-3 text-right font-normal">操作</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-xs text-ink-muted">
                      加载中…
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-xs text-ink-muted">
                      {keyword ? `没有匹配「${keyword}」的用户` : "还没有用户，点右上角「新建用户」开始"}
                    </td>
                  </tr>
                ) : (
                  items.map((user) => (
                    <tr key={user.id} className="border-b border-line align-top last:border-0">
                      <td className="px-4 py-3 font-mono text-xs text-ink">{user.email}</td>
                      <td className="px-4 py-3 text-ink">{user.display_name || "—"}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1.5">
                          {user.role_names.map((name) => (
                            <span
                              key={name}
                              className="rounded-control bg-accent-weak px-2 py-0.5 text-xs text-accent"
                            >
                              {name}
                            </span>
                          ))}
                          {user.is_superuser ? (
                            <span className="rounded-control border border-line px-2 py-0.5 text-xs text-ink-muted">
                              超级管理员
                            </span>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs">
                        {user.is_active ? (
                          <span className="text-ok">启用</span>
                        ) : (
                          <span className="text-danger">已停用</span>
                        )}
                        {user.is_locked ? (
                          <span className="ml-2 text-warn">已锁定</span>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-ink-muted">
                        {formatTime(user.created_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() => startEdit(user)}
                          className="text-xs text-accent underline underline-offset-4"
                        >
                          编辑
                        </button>
                        <span className="px-2 text-line">·</span>
                        <button
                          type="button"
                          onClick={() => startReset(user)}
                          className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                        >
                          重置密码
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {editId ? (
            <div className="mt-3 border border-line rounded-card shadow-card bg-surface px-5 py-4">
              {(() => {
                const user = items.find((item) => item.id === editId);
                if (!user) return null;
                return (
                  <>
                    <h2 className="font-serif text-base text-ink">
                      编辑用户 · <span className="font-mono text-xs">{user.email}</span>
                    </h2>
                    <div className="mt-3 grid gap-3 sm:grid-cols-2">
                      <label className="block text-xs text-ink-muted">
                        显示名
                        <input
                          value={editName}
                          maxLength={100}
                          onChange={(event) => setEditName(event.target.value)}
                          className={`mt-1 w-full ${INPUT_CLASS}`}
                        />
                      </label>
                      <div>
                        <div className="text-xs text-ink-muted">角色</div>
                        <div className="mt-1.5">
                          <RoleChecks options={roles} value={editRoles} onChange={setEditRoles} />
                        </div>
                      </div>
                    </div>
                    <label className="mt-3 flex items-center gap-2 text-xs text-ink">
                      <input
                        type="checkbox"
                        checked={editActive}
                        onChange={(event) => setEditActive(event.target.checked)}
                      />
                      账号启用（取消勾选即停用，停用后无法登录）
                    </label>
                    <div className="mt-3 flex gap-2">
                      <button
                        type="button"
                        disabled={rowBusy === user.id}
                        onClick={() => void saveEdit(user)}
                        className="h-9 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
                      >
                        {rowBusy === user.id ? "保存中…" : "保存"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditId("")}
                        className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
                      >
                        取消
                      </button>
                    </div>
                  </>
                );
              })()}
            </div>
          ) : null}

          {resetId ? (
            <div className="mt-3 border border-line rounded-card shadow-card bg-surface px-5 py-4">
              {(() => {
                const user = items.find((item) => item.id === resetId);
                if (!user) return null;
                return (
                  <>
                    <h2 className="font-serif text-base text-ink">
                      重置密码 · <span className="font-mono text-xs">{user.email}</span>
                    </h2>
                    <p className="mt-1 text-xs text-ink-muted">
                      设置新的登录密码（至少 8 位），同时清除登录失败计数与锁定状态。
                    </p>
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <input
                        type="password"
                        value={resetValue}
                        autoComplete="new-password"
                        onChange={(event) => setResetValue(event.target.value)}
                        placeholder="新密码（至少 8 位）"
                        className={`${INPUT_CLASS} w-56`}
                      />
                      <button
                        type="button"
                        disabled={rowBusy === user.id}
                        onClick={() => void submitReset(user)}
                        className="h-9 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
                      >
                        {rowBusy === user.id ? "提交中…" : "确认重置"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setResetId("")}
                        className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
                      >
                        取消
                      </button>
                    </div>
                    {resetError ? (
                      <p role="alert" className="mt-2 text-xs text-danger">
                        {resetError}
                      </p>
                    ) : null}
                  </>
                );
              })()}
            </div>
          ) : null}

          <div className="mt-4 flex items-center justify-between text-xs text-ink-muted">
            <span>
              第 {pageIndex} / {pageCount} 页 · 每页 {PAGE_SIZE} 条
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={offset === 0 || loading}
                onClick={() => void load(Math.max(0, offset - PAGE_SIZE), keyword)}
                className="h-8 rounded-control border border-line px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                上一页
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total || loading}
                onClick={() => void load(offset + PAGE_SIZE, keyword)}
                className="h-8 rounded-control border border-line px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </div>
        </>
      )}
    </AppShell>
  );
}