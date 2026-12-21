"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  changePassword,
  fetchMe,
  getMyPreferences,
  getUser,
  updateMyPreferences,
  updateProfile,
} from "@/lib/api";
import type { User } from "@/lib/types";

const ROLE_LABEL: Record<string, string> = {
  platform_admin: "平台管理员",
  tenant_admin: "租户管理员",
  reviewer: "合规专员",
  steward: "数据治理工程师",
  submitter: "业务提交人",
  auditor: "只读审计员",
};

const INPUT_CLASS =
  "h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink";

export default function AccountPage() {
  const [user, setUser] = useState<User | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [profileNotice, setProfileNotice] = useState("");
  const [profileError, setProfileError] = useState("");
  const [profileBusy, setProfileBusy] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordNotice, setPasswordNotice] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [passwordBusy, setPasswordBusy] = useState(false);

  // 助手偏好（CR-352）：优化提示词时参考的通用人设 / 个性 / 常用行为风格
  const [personaPrompt, setPersonaPrompt] = useState("");
  const [personality, setPersonality] = useState("");
  const [behaviorStyle, setBehaviorStyle] = useState("");
  const [prefsNotice, setPrefsNotice] = useState("");
  const [prefsError, setPrefsError] = useState("");
  const [prefsBusy, setPrefsBusy] = useState(false);

  // 管理中心：用户管理 / 平台设置 / 开放接口 收纳在账号设置里（CR-332）
  const roles = user?.roles ?? [];
  const canManage =
    Boolean(user?.is_superuser) ||
    roles.some((role) => role === "tenant_admin" || role === "platform_admin");
  const canOpenApi =
    Boolean(user?.is_superuser) ||
    roles.some(
      (role) =>
        role === "platform_admin" || role === "tenant_admin" || role === "auditor",
    );

  useEffect(() => {
    const cached = getUser();
    if (cached) {
      setUser(cached);
      setDisplayName(cached.display_name);
    }
    void fetchMe()
      .then((me) => {
        setUser(me);
        setDisplayName(me.display_name);
      })
      .catch(() => undefined);
    void getMyPreferences()
      .then((prefs) => {
        setPersonaPrompt(prefs.persona_prompt);
        setPersonality(prefs.personality);
        setBehaviorStyle(prefs.behavior_style);
      })
      .catch(() => undefined);
  }, []);

  async function saveProfile(event: React.FormEvent) {
    event.preventDefault();
    setProfileNotice("");
    setProfileError("");
    const name = displayName.trim();
    if (!name) {
      setProfileError("显示名不能为空");
      return;
    }
    setProfileBusy(true);
    try {
      const updated = await updateProfile({ display_name: name });
      setUser(updated);
      setDisplayName(updated.display_name);
      setProfileNotice("已保存");
    } catch (err) {
      setProfileError(err instanceof ApiError ? err.message : "保存失败，请稍后重试");
    } finally {
      setProfileBusy(false);
    }
  }

  async function savePassword(event: React.FormEvent) {
    event.preventDefault();
    setPasswordNotice("");
    setPasswordError("");
    if (newPassword.length < 8) {
      setPasswordError("新密码至少 8 位");
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordError("两次输入的新密码不一致");
      return;
    }
    setPasswordBusy(true);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordNotice("密码已修改，下次登录请使用新密码");
    } catch (err) {
      setPasswordError(
        err instanceof ApiError ? err.message : "修改密码失败，请稍后重试",
      );
    } finally {
      setPasswordBusy(false);
    }
  }

  async function savePreferences(event: React.FormEvent) {
    event.preventDefault();
    setPrefsNotice("");
    setPrefsError("");
    setPrefsBusy(true);
    try {
      const saved = await updateMyPreferences({
        persona_prompt: personaPrompt,
        personality,
        behavior_style: behaviorStyle,
      });
      setPersonaPrompt(saved.persona_prompt);
      setPersonality(saved.personality);
      setBehaviorStyle(saved.behavior_style);
      setPrefsNotice("已保存");
    } catch (err) {
      setPrefsError(err instanceof ApiError ? err.message : "保存失败，请稍后重试");
    } finally {
      setPrefsBusy(false);
    }
  }

  return (
    <AppShell active="account">
      <h1 className="font-serif text-2xl text-ink">账号设置</h1>
      <p className="mt-1 text-xs text-ink-muted">
        管理你的显示名、登录密码与助手偏好；邮箱与角色由管理员维护。
      </p>

      <div className="mt-8 grid gap-6 lg:grid-cols-2">
        <section className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
          <h2 className="font-serif text-lg text-ink">基本资料</h2>
          <dl className="mt-4 space-y-3 text-sm">
            <div className="flex items-center justify-between gap-4 border-b border-line pb-3">
              <dt className="text-xs text-ink-muted">邮箱</dt>
              <dd className="font-mono text-xs text-ink">{user?.email || "—"}</dd>
            </div>
            <div className="flex items-center justify-between gap-4 border-b border-line pb-3">
              <dt className="text-xs text-ink-muted">角色</dt>
              <dd className="flex flex-wrap justify-end gap-1.5">
                {(user?.roles ?? []).map((role) => (
                  <span
                    key={role}
                    className="rounded-control bg-accent-weak px-2 py-0.5 text-[11px] text-accent"
                  >
                    {ROLE_LABEL[role] ?? role}
                  </span>
                ))}
                {user?.is_superuser ? (
                  <span className="rounded-control bg-accent-weak px-2 py-0.5 text-[11px] text-accent">
                    超级管理员
                  </span>
                ) : null}
              </dd>
            </div>
          </dl>

          <form onSubmit={saveProfile} className="mt-5">
            <label htmlFor="display-name" className="block text-xs text-ink-muted">
              显示名
            </label>
            <div className="mt-1.5 flex gap-2">
              <input
                id="display-name"
                value={displayName}
                maxLength={100}
                onChange={(event) => setDisplayName(event.target.value)}
                className={INPUT_CLASS}
                placeholder="用于页面顶部与报告操作者展示"
              />
              <button
                type="submit"
                disabled={profileBusy}
                className="h-10 shrink-0 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {profileBusy ? "保存中…" : "保存"}
              </button>
            </div>
            {profileError ? (
              <p role="alert" className="mt-2 border-l-2 border-danger pl-3 text-xs text-danger">
                {profileError}
              </p>
            ) : null}
            {profileNotice ? <p className="mt-2 text-xs text-ok">{profileNotice}</p> : null}
          </form>
        </section>

        <section className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
          <h2 className="font-serif text-lg text-ink">修改密码</h2>
          <p className="mt-1 text-xs text-ink-muted">
            新密码至少 8 位，且不能与当前密码相同。修改后当前登录保持有效。
          </p>
          <form onSubmit={savePassword} className="mt-4 space-y-3">
            <div>
              <label htmlFor="current-password" className="block text-xs text-ink-muted">
                当前密码
              </label>
              <input
                id="current-password"
                type="password"
                required
                autoComplete="current-password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                className={`mt-1.5 ${INPUT_CLASS}`}
              />
            </div>
            <div>
              <label htmlFor="new-password" className="block text-xs text-ink-muted">
                新密码
              </label>
              <input
                id="new-password"
                type="password"
                required
                autoComplete="new-password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                className={`mt-1.5 ${INPUT_CLASS}`}
              />
            </div>
            <div>
              <label htmlFor="confirm-password" className="block text-xs text-ink-muted">
                确认新密码
              </label>
              <input
                id="confirm-password"
                type="password"
                required
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                className={`mt-1.5 ${INPUT_CLASS}`}
              />
            </div>
            {passwordError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {passwordError}
              </p>
            ) : null}
            {passwordNotice ? (
              <p className="text-xs text-ok">{passwordNotice}</p>
            ) : null}
            <button
              type="submit"
              disabled={passwordBusy}
              className="h-10 w-full rounded-control bg-accent text-sm text-white transition-opacity duration-150 hover:opacity-90 disabled:opacity-40"
            >
              {passwordBusy ? "提交中…" : "修改密码"}
            </button>
          </form>
        </section>
      </div>

      <section className="mt-6 border border-line rounded-card shadow-card bg-surface px-5 py-5">
        <h2 className="font-serif text-lg text-ink">助手偏好</h2>
        <p className="mt-1 text-xs text-ink-muted">
          优化提示词时会参考这些偏好；只对当前账号生效，不会读取其他项目或其他人的对话。
        </p>
        <form onSubmit={savePreferences} className="mt-4 space-y-3">
          <div>
            <label htmlFor="persona-prompt" className="block text-xs text-ink-muted">
              通用人设提示词
            </label>
            <textarea
              id="persona-prompt"
              rows={3}
              maxLength={500}
              value={personaPrompt}
              onChange={(event) => setPersonaPrompt(event.target.value)}
              className="mt-1.5 min-h-[84px] w-full resize-y border border-line rounded-control bg-paper px-3 py-2 text-sm text-ink outline-none focus:border-ink"
              placeholder="例如：你是严谨的企业合规专员，回答先给结论再列依据"
            />
            <p className="mt-1 text-xs text-ink-muted">最多 500 字，可留空。</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="personality" className="block text-xs text-ink-muted">
                个性
              </label>
              <input
                id="personality"
                value={personality}
                maxLength={200}
                onChange={(event) => setPersonality(event.target.value)}
                className={`mt-1.5 ${INPUT_CLASS}`}
                placeholder="例如：细致、审慎，不夸大结论"
              />
            </div>
            <div>
              <label htmlFor="behavior-style" className="block text-xs text-ink-muted">
                常用行为风格
              </label>
              <input
                id="behavior-style"
                value={behaviorStyle}
                maxLength={200}
                onChange={(event) => setBehaviorStyle(event.target.value)}
                className={`mt-1.5 ${INPUT_CLASS}`}
                placeholder="例如：简洁直答，先结论后步骤"
              />
            </div>
          </div>
          {prefsError ? (
            <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
              {prefsError}
            </p>
          ) : null}
          {prefsNotice ? <p className="text-xs text-ok">{prefsNotice}</p> : null}
          <button
            type="submit"
            disabled={prefsBusy}
            className="h-10 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
          >
            {prefsBusy ? "保存中…" : "保存偏好"}
          </button>
        </form>
      </section>

      {canManage || canOpenApi ? (
        <section className="mt-6 border border-line rounded-card shadow-card bg-surface px-5 py-5">
          <h2 className="font-serif text-lg text-ink">管理中心</h2>
          <p className="mt-1 text-xs text-ink-muted">
            管理类功能收纳在账号设置中：用户管理、平台设置与开放接口仅对相应管理员角色可见。
          </p>
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            {canManage ? (
              <Link
                href="/users"
                className="rounded-control border border-line px-4 py-3 transition-colors duration-150 hover:border-accent"
              >
                <div className="text-sm text-ink">用户管理</div>
                <div className="mt-1 text-xs text-ink-muted">
                  新建用户、分配角色、启停账号、重置密码
                </div>
              </Link>
            ) : null}
            {canManage ? (
              <Link
                href="/settings"
                className="rounded-control border border-line px-4 py-3 transition-colors duration-150 hover:border-accent"
              >
                <div className="text-sm text-ink">平台设置</div>
                <div className="mt-1 text-xs text-ink-muted">
                  报告抬头、分级矩阵、通知模板与审批组
                </div>
              </Link>
            ) : null}
            {canOpenApi ? (
              <Link
                href="/open-api"
                className="rounded-control border border-line px-4 py-3 transition-colors duration-150 hover:border-accent"
              >
                <div className="text-sm text-ink">开放接口</div>
                <div className="mt-1 text-xs text-ink-muted">
                  API Key 管理、限流配额与请求流水
                </div>
              </Link>
            ) : null}
          </div>
        </section>
      ) : null}
    </AppShell>
  );
}