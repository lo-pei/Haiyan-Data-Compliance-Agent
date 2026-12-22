"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import {
  ApiError,
  changePassword,
  clearAvatar,
  fetchMe,
  getMyPreferences,
  getUser,
  updateAvatar,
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

const ACCOUNT_TABS = [
  { id: "profile", label: "基本资料" },
  { id: "security", label: "登录与安全" },
  { id: "preferences", label: "助手偏好" },
] as const;
type AccountTab = (typeof ACCOUNT_TABS)[number]["id"];

const INPUT_CLASS =
  "h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink";

// 头像裁剪（CR-357）：240px 圆形裁剪框 + 拖动位置 + 缩放滑杆；导出 256×256 JPEG
const CROP_BOX = 240;
const AVATAR_SIZE = 256;

type CropDraft = {
  src: string;
  naturalW: number;
  naturalH: number;
  zoom: number;
  x: number;
  y: number;
};

function clampOffset(draft: CropDraft): { x: number; y: number } {
  const base = CROP_BOX / Math.min(draft.naturalW, draft.naturalH);
  const scale = base * draft.zoom;
  const maxX = Math.max(0, (draft.naturalW * scale - CROP_BOX) / 2);
  const maxY = Math.max(0, (draft.naturalH * scale - CROP_BOX) / 2);
  return {
    x: Math.min(maxX, Math.max(-maxX, draft.x)),
    y: Math.min(maxY, Math.max(-maxY, draft.y)),
  };
}

function renderAvatar(draft: CropDraft): Promise<string> {
  return new Promise((resolve, reject) => {
    const image = new window.Image();
    image.onload = () => {
      const ratio = AVATAR_SIZE / CROP_BOX;
      const base = CROP_BOX / Math.min(draft.naturalW, draft.naturalH);
      const scale = base * draft.zoom;
      const width = draft.naturalW * scale * ratio;
      const height = draft.naturalH * scale * ratio;
      const canvas = document.createElement("canvas");
      canvas.width = AVATAR_SIZE;
      canvas.height = AVATAR_SIZE;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        reject(new Error("浏览器不支持画布裁剪"));
        return;
      }
      // 透明区域用白底填充（导出 JPEG）
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, AVATAR_SIZE, AVATAR_SIZE);
      ctx.drawImage(
        image,
        (AVATAR_SIZE - width) / 2 + draft.x * ratio,
        (AVATAR_SIZE - height) / 2 + draft.y * ratio,
        width,
        height,
      );
      resolve(canvas.toDataURL("image/jpeg", 0.86));
    };
    image.onerror = () => reject(new Error("图片读取失败"));
    image.src = draft.src;
  });
}

export default function AccountSettings({ variant = "page" }: { variant?: "page" | "modal" }) {
  const modal = variant === "modal";
  const card = "";
  const sectionTitle = "sr-only";
  const [tab, setTab] = useState<AccountTab>("profile");

  const [user, setUser] = useState<User | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [wechat, setWechat] = useState("");
  const [profileNotice, setProfileNotice] = useState("");
  const [profileError, setProfileError] = useState("");
  const [profileBusy, setProfileBusy] = useState(false);

  const [avatarNotice, setAvatarNotice] = useState("");
  const [avatarError, setAvatarError] = useState("");
  const [crop, setCrop] = useState<CropDraft | null>(null);
  const [cropBusy, setCropBusy] = useState(false);
  const [cropError, setCropError] = useState("");
  const avatarInputRef = useRef<HTMLInputElement | null>(null);
  const dragRef = useRef<{ startX: number; startY: number; baseX: number; baseY: number } | null>(
    null,
  );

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
      (role) => role === "platform_admin" || role === "tenant_admin" || role === "auditor",
    );

  function applyUser(next: User) {
    setUser(next);
    setDisplayName(next.display_name);
    setEmail(next.email);
    setPhone(next.phone || "");
    setWechat(next.wechat || "");
  }

  useEffect(() => {
    const cached = getUser();
    if (cached) applyUser(cached);
    void fetchMe()
      .then((me) => applyUser(me))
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
      setProfileError("账号名称不能为空");
      return;
    }
    const address = email.trim().toLowerCase();
    if (!address) {
      setProfileError("绑定邮箱不能为空");
      return;
    }
    setProfileBusy(true);
    try {
      const updated = await updateProfile({
        display_name: name,
        email: address,
        phone: phone.trim(),
        wechat: wechat.trim(),
      });
      applyUser(updated);
      setProfileNotice("已保存");
    } catch (err) {
      setProfileError(err instanceof ApiError ? err.message : "保存失败，请稍后重试");
    } finally {
      setProfileBusy(false);
    }
  }

  function onAvatarPicked(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setAvatarError("请选择图片文件（PNG / JPEG / WebP）");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const src = String(reader.result || "");
      const image = new window.Image();
      image.onload = () => {
        setAvatarError("");
        setAvatarNotice("");
        setCropError("");
        setCrop({
          src,
          naturalW: image.naturalWidth || 1,
          naturalH: image.naturalHeight || 1,
          zoom: 1,
          x: 0,
          y: 0,
        });
      };
      image.onerror = () => setAvatarError("图片读取失败，请换一张试试");
      image.src = src;
    };
    reader.onerror = () => setAvatarError("图片读取失败，请换一张试试");
    reader.readAsDataURL(file);
  }

  // 裁剪弹窗打开时：Esc 只关裁剪框（捕获阶段拦截，不冒泡到外层账号弹窗）
  useEffect(() => {
    if (!crop) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        setCrop(null);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [crop]);

  function cropPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    if (!crop) return;
    dragRef.current = {
      startX: event.clientX,
      startY: event.clientY,
      baseX: crop.x,
      baseY: crop.y,
    };
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // 合成事件或无指针捕获能力时忽略，仍可拖动
    }
  }

  function cropPointerMove(event: React.PointerEvent<HTMLDivElement>) {
    if (!crop || !dragRef.current) return;
    const drag = dragRef.current;
    const next = clampOffset({
      ...crop,
      x: drag.baseX + (event.clientX - drag.startX),
      y: drag.baseY + (event.clientY - drag.startY),
    });
    setCrop({ ...crop, x: next.x, y: next.y });
  }

  function cropPointerUp(event: React.PointerEvent<HTMLDivElement>) {
    dragRef.current = null;
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // 未捕获指针时忽略
    }
  }

  function cropZoom(nextZoom: number) {
    if (!crop) return;
    const clamped = clampOffset({ ...crop, zoom: nextZoom });
    setCrop({ ...crop, zoom: nextZoom, x: clamped.x, y: clamped.y });
  }

  async function saveCroppedAvatar() {
    if (!crop) return;
    setCropBusy(true);
    setCropError("");
    try {
      const dataUrl = await renderAvatar(crop);
      const updated = await updateAvatar(dataUrl);
      applyUser(updated);
      setCrop(null);
      setAvatarNotice("头像已更新");
      setAvatarError("");
    } catch (err) {
      setCropError(
        err instanceof ApiError || err instanceof Error ? err.message : "头像保存失败，请重试",
      );
    } finally {
      setCropBusy(false);
    }
  }

  async function removeAvatar() {
    setAvatarError("");
    setAvatarNotice("");
    try {
      const updated = await clearAvatar();
      applyUser(updated);
      setAvatarNotice("已移除头像");
    } catch (err) {
      setAvatarError(err instanceof ApiError ? err.message : "移除失败，请稍后重试");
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

  const cropBase = crop ? CROP_BOX / Math.min(crop.naturalW, crop.naturalH) : 1;
  const cropScale = crop ? cropBase * crop.zoom : 1;
  const dispW = crop ? crop.naturalW * cropScale : 0;
  const dispH = crop ? crop.naturalH * cropScale : 0;

  const profileSection = (
    <section className={card}>
      <h2 className={sectionTitle}>基本资料</h2>
      <div className="mt-4 flex items-center gap-4">
        <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-full bg-accent-weak text-xl font-medium text-accent">
          {user?.avatar ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={user.avatar} alt="当前头像" className="h-full w-full object-cover" />
          ) : (
            <span>{(displayName || user?.email || "账").trim().slice(0, 1).toUpperCase()}</span>
          )}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap gap-1.5">
            {(user?.roles ?? []).map((role) => (
              <span
                key={role}
                className="rounded-control bg-accent-weak px-2 py-0.5 text-xs text-accent"
              >
                {ROLE_LABEL[role] ?? role}
              </span>
            ))}
            {user?.is_superuser ? (
              <span className="rounded-control bg-accent-weak px-2 py-0.5 text-xs text-accent">
                超级管理员
              </span>
            ) : null}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => avatarInputRef.current?.click()}
              className="h-8 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
            >
              上传头像
            </button>
            {user?.avatar ? (
              <button
                type="button"
                onClick={() => void removeAvatar()}
                className="h-8 rounded-control px-2 text-xs text-ink-muted transition-colors duration-150 hover:text-danger"
              >
                移除头像
              </button>
            ) : null}
            <input
              ref={avatarInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="hidden"
              onChange={onAvatarPicked}
            />
          </div>
        </div>
      </div>
      {avatarError ? (
        <p role="alert" className="mt-2 border-l-2 border-danger pl-3 text-xs text-danger">
          {avatarError}
        </p>
      ) : null}
      {avatarNotice ? <p className="mt-2 text-xs text-ok">{avatarNotice}</p> : null}

      <form onSubmit={saveProfile} className="mt-5 space-y-3">
        <div>
          <label htmlFor="account-name" className="block text-xs text-ink-muted">
            账号名称
          </label>
          <input
            id="account-name"
            value={displayName}
            maxLength={100}
            onChange={(event) => setDisplayName(event.target.value)}
            className={`mt-1.5 ${INPUT_CLASS}`}
            placeholder="用于侧栏、页面顶部与报告操作者展示"
          />
        </div>
        <div>
          <label htmlFor="account-email" className="block text-xs text-ink-muted">
            绑定邮箱
          </label>
          <input
            id="account-email"
            type="email"
            value={email}
            maxLength={255}
            onChange={(event) => setEmail(event.target.value)}
            className={`mt-1.5 ${INPUT_CLASS}`}
            placeholder="you@company.com"
          />
          <p className="mt-1 text-xs text-ink-muted">用于登录与通知，修改后请用新邮箱登录。</p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="account-phone" className="block text-xs text-ink-muted">
              绑定手机号
            </label>
            <input
              id="account-phone"
              value={phone}
              maxLength={30}
              onChange={(event) => setPhone(event.target.value)}
              className={`mt-1.5 ${INPUT_CLASS}`}
              placeholder="选填，例如 13800000000"
            />
          </div>
          <div>
            <label htmlFor="account-wechat" className="block text-xs text-ink-muted">
              绑定微信
            </label>
            <input
              id="account-wechat"
              value={wechat}
              maxLength={60}
              onChange={(event) => setWechat(event.target.value)}
              className={`mt-1.5 ${INPUT_CLASS}`}
              placeholder="选填，微信号"
            />
          </div>
        </div>
        {profileError ? (
          <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
            {profileError}
          </p>
        ) : null}
        {profileNotice ? <p className="text-xs text-ok">{profileNotice}</p> : null}
        <button
          type="submit"
          disabled={profileBusy}
          className="h-10 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
        >
          {profileBusy ? "保存中…" : "保存资料"}
        </button>
      </form>
    </section>
  );

  const passwordSection = (
    <section className={card}>
      <h2 className={sectionTitle}>修改密码</h2>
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
        {passwordNotice ? <p className="text-xs text-ok">{passwordNotice}</p> : null}
        <button
          type="submit"
          disabled={passwordBusy}
          className="h-10 w-full rounded-control bg-accent text-sm text-white transition-opacity duration-150 hover:opacity-90 disabled:opacity-40"
        >
          {passwordBusy ? "提交中…" : "修改密码"}
        </button>
      </form>
    </section>
  );

  const prefsSection = (
    <section className={card}>
      <h2 className={sectionTitle}>助手偏好</h2>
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
  );

  const adminSection =
    !modal && (canManage || canOpenApi) ? (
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
    ) : null;

  const cropDialog = crop ? (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 px-4"
      onClick={() => {
        if (!cropBusy) setCrop(null);
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="裁剪头像"
        className="w-full max-w-sm rounded-card border border-line bg-surface p-4 shadow-card"
        onClick={(event) => event.stopPropagation()}
      >
        <h3 className="font-serif text-base text-ink">裁剪头像</h3>
        <p className="mt-0.5 text-xs text-ink-muted">
          拖动调整位置，滑动调整大小；保存后生成 256×256 的圆形头像。
        </p>
        <div
          className="relative mx-auto mt-3 h-60 w-60 cursor-grab touch-none select-none overflow-hidden rounded-full bg-[#e9e7e3] active:cursor-grabbing"
          onPointerDown={cropPointerDown}
          onPointerMove={cropPointerMove}
          onPointerUp={cropPointerUp}
          onPointerCancel={cropPointerUp}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={crop.src}
            alt="头像裁剪预览"
            draggable={false}
            className="pointer-events-none absolute left-1/2 top-1/2 max-w-none select-none"
            style={{
              width: dispW,
              height: dispH,
              marginLeft: -dispW / 2 + crop.x,
              marginTop: -dispH / 2 + crop.y,
            }}
          />
        </div>
        <label className="mt-3 block text-xs text-ink-muted">
          大小
          <input
            type="range"
            min={1}
            max={3}
            step={0.01}
            value={crop.zoom}
            onChange={(event) => cropZoom(Number(event.target.value))}
            className="mt-1 w-full accent-[#262626]"
          />
        </label>
        {cropError ? (
          <p role="alert" className="mt-2 border-l-2 border-danger pl-3 text-xs text-danger">
            {cropError}
          </p>
        ) : null}
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setCrop(null)}
            disabled={cropBusy}
            className="h-9 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => void saveCroppedAvatar()}
            disabled={cropBusy}
            className="h-9 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
          >
            {cropBusy ? "保存中…" : "保存头像"}
          </button>
        </div>
      </div>
    </div>
  ) : null;

  const tabBar = (
    <div
      role="tablist"
      aria-label="账号设置分区"
      aria-orientation="vertical"
      className="flex shrink-0 gap-1 overflow-x-auto sm:w-40 sm:flex-col sm:overflow-visible"
    >
      {ACCOUNT_TABS.map((item) => {
        const active = tab === item.id;
        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => setTab(item.id)}
            className={`whitespace-nowrap rounded-control px-3.5 py-2 text-left text-sm transition-colors duration-150 ${
              active
                ? "bg-side-active font-medium text-ink"
                : "text-ink-muted hover:bg-[#f1f0ed] hover:text-ink"
            }`}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
  const activeSection =
    tab === "profile" ? profileSection : tab === "security" ? passwordSection : prefsSection;

  if (modal) {
    return (
      <>
        <div className="flex flex-col gap-4 sm:flex-row sm:gap-6">
          {tabBar}
          <div role="tabpanel" className="min-w-0 flex-1">
            {activeSection}
          </div>
        </div>
        {cropDialog}
      </>
    );
  }

  return (
    <>
      <h1 className="font-serif text-2xl text-ink">账号设置</h1>
      <p className="mt-1 text-xs text-ink-muted">
        管理账号名称、头像、绑定信息、登录密码与助手偏好。
      </p>
      <div className="mt-6 rounded-card border border-line bg-surface px-5 py-5 shadow-card sm:px-6">
        <div className="flex flex-col gap-4 sm:flex-row sm:gap-6">
          {tabBar}
          <div role="tabpanel" className="min-w-0 flex-1">
            {activeSection}
          </div>
        </div>
      </div>
      {adminSection}
      {cropDialog}
    </>
  );
}
