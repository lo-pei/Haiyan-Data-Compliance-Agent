"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { PersonalizeSettings } from "@/components/PersonalizeModal";
import {
  ApiError,
  changePassword,
  fetchMe,
  getMyPreferences,
  getUser,
  updateAvatar,
  updateMyPreferences,
  updateProfile,
} from "@/lib/api";
import type { User } from "@/lib/types";

const ACCOUNT_TABS = [
  { id: "profile", label: "基本资料" },
  { id: "security", label: "登录与安全" },
  { id: "preferences", label: "助手偏好" },
  { id: "more", label: "更多设置" },
  { id: "privacy", label: "隐私政策" },
  { id: "terms", label: "使用条款" },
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

export default function AccountSettings({
  variant = "page",
  onNavigate,
}: {
  variant?: "page" | "modal";
  onNavigate?: () => void;
}) {
  const modal = variant === "modal";
  const card = "";
  const sectionTitle = "sr-only";
  const [tab, setTab] = useState<AccountTab>("profile");

  function switchTab(next: AccountTab) {
    setTab(next);
    // 切换左侧目录后回到内容顶部；弹窗固定高度，滚动只发生在内容区。
    window.requestAnimationFrame(() => {
      document.querySelector<HTMLElement>("[data-account-settings-scroll]")?.scrollTo({
        top: 0,
      });
    });
  }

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
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => avatarInputRef.current?.click()}
              className="h-8 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
            >
              上传头像
            </button>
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

  const moreSection = (
    <section>
      <h2 className="sr-only">更多设置</h2>
      <p className="mt-1 text-xs text-ink-muted">
        偏好设置、个性化与管理员入口集中在这里；管理员入口仅对相应角色显示。
      </p>
      <div className="mt-4 space-y-4">
        <Link
          href="/preferences"
          onClick={onNavigate}
          className="block rounded-control border border-line px-4 py-3 transition-colors duration-150 hover:border-accent"
        >
          <div className="text-sm text-ink">偏好设置</div>
          <div className="mt-1 text-xs text-ink-muted">
            主题 / 强调色、对话字号、链接打开方式、工具内容注入防护
          </div>
        </Link>
        <div className="rounded-control border border-line px-4 py-3">
          <PersonalizeSettings />
        </div>
        {canManage || canOpenApi ? (
          <>
            <h3 className="font-serif text-base text-ink">管理中心</h3>
            <div className="grid gap-3 sm:grid-cols-3">
              {canManage ? (
                <Link
                  href="/users"
                  onClick={onNavigate}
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
                  onClick={onNavigate}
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
                  onClick={onNavigate}
                  className="rounded-control border border-line px-4 py-3 transition-colors duration-150 hover:border-accent"
                >
                  <div className="text-sm text-ink">开放接口</div>
                  <div className="mt-1 text-xs text-ink-muted">
                    API Key 管理、限流配额与请求流水
                  </div>
                </Link>
              ) : null}
            </div>
          </>
        ) : null}
      </div>
    </section>
  );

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

  const privacySection = (
    <section aria-label="隐私政策">
      <h2 className="font-serif text-base text-ink">隐私政策</h2>
      <p className="mt-1 text-xs text-ink-muted">
        更新日期：2026-12-22 · 适用于 IDCA 智能数据合规 Agent
      </p>
      <div className="mt-4 space-y-4 text-sm leading-relaxed text-ink-muted">
        <div>
          <h3 className="font-medium text-ink">一、适用范围</h3>
          <p className="mt-1">
            本政策适用于 IDCA 智能数据合规 Agent（含私有化单租户与 SaaS 多租户部署形态，以下简称“本系统”）。本系统由部署主体（企业或组织）在其自有或租用环境中运行；私有化部署时，部署主体是相关数据的处理者；多租户部署时，各租户管理员管理本租户的数据。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">二、我们处理的信息</h3>
          <ul className="mt-1 list-disc space-y-1.5 pl-5">
            <li>
              <span className="text-ink">账号信息：</span>
              显示名、登录邮箱、可选绑定的手机号与微信号、头像、角色权限及登录安全状态（失败次数、锁定时间等）。
            </li>
            <li>
              <span className="text-ink">登录与安全：</span>
              httpOnly 会话 Cookie、访问与刷新令牌标识及吊销记录、IP 地址、User-Agent、trace_id。
            </li>
            <li>
              <span className="text-ink">业务内容：</span>
              上传的文档原文、切分片段与画像，审查与复核记录、风险项与证据、报告，法规问答记录，合规评估、整改、事件与分级台账，数据源字段元数据及逐字段掩码样例，助手会话、运行事件与用量统计。
            </li>
            <li>
              <span className="text-ink">操作与审计：</span>
              登录、上传、审查、复核、导出、设置变更、助手运行等审计记录（事件、操作者、时间、IP/UA、trace_id 与必要元数据；不记录口令或完整密钥）。
            </li>
            <li>
              <span className="text-ink">界面偏好：</span>
              浏览器 localStorage 中保存的界面状态（如侧边栏是否收起、显示配色）与展示用缓存。
            </li>
          </ul>
        </div>
        <div>
          <h3 className="font-medium text-ink">三、处理目的与依据</h3>
          <p className="mt-1">
            上述信息用于提供规则审查、人工复核、法规检索、合规评估、助手会话等功能，保障系统安全、排查故障并满足审计与留存要求。处理个人信息的合法性基础，由部署主体依据其与用户之间的约定及适用法律确定。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">四、对外提供与委托处理</h3>
          <p className="mt-1">
            默认不向第三方提供数据。仅当部署主体启用相应配置时，完成该功能所必需的文本或上下文才会发送至其配置的外部服务（如 OpenAI 兼容模型接口、MCP 连接器、邮件 SMTP、Webhook 或归档存储）。语义通道与对话模型规划器默认关闭；密钥只保存在服务端部署环境，不保存在浏览器。第三方服务对信息的处理同时受其自身条款与隐私政策约束。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">五、存储与保留期限</h3>
          <p className="mt-1">
            数据存储在部署主体控制的数据库、文件存储或对象存储中。保留期限按部署主体的配置与制度执行；超过期限的数据按配置的保留/归档策略清理或删除。清理失败时不会先行删除源数据。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">六、安全措施</h3>
          <p className="mt-1">
            本系统采用基于角色的访问控制、租户隔离与查询过滤、Argon2id 口令哈希、刷新令牌吊销及操作审计等措施。互联网上线应由部署主体启用 HTTPS、更换默认密钥并妥善管理账号；任何系统均无法保证绝对安全。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">七、你的权利</h3>
          <p className="mt-1">
            你可以通过「基本资料」查阅、更正账号信息，通过「登录与安全」修改密码；如需查阅、复制、更正或删除其他个人信息、撤回同意或注销账号，请联系部署主体的系统管理员或合规负责人。我们会依法在合理期限内响应。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">八、未成年人保护</h3>
          <p className="mt-1">
            本系统面向企业与组织的合规工作场景，不面向未满 14 周岁的儿童。若业务文档涉及未成年人个人信息，部署主体应依法另行取得监护人同意并履行相应义务。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">九、政策更新与联系</h3>
          <p className="mt-1">
            我们可能因功能或法律变化更新本政策，并在本页标注更新日期。疑问或权利请求请联系部署主体的系统管理员或合规负责人；如为 SaaS 多租户部署，请先联系所在租户的管理员。
          </p>
        </div>
      </div>
      <p className="mt-4 rounded-control border border-line bg-paper px-3 py-2 text-xs leading-relaxed text-ink-muted">
        提示：本页为随产品内置的通用说明文本，不构成针对特定部署的法律意见；正式对外使用前，部署主体应结合自身业务、实际配置与适用法律由法务审阅并调整。
      </p>
    </section>
  );

  const termsSection = (
    <section aria-label="使用条款">
      <h2 className="font-serif text-base text-ink">使用条款</h2>
      <p className="mt-1 text-xs text-ink-muted">
        更新日期：2026-12-22 · 适用于 IDCA 智能数据合规 Agent
      </p>
      <div className="mt-4 space-y-4 text-sm leading-relaxed text-ink-muted">
        <div>
          <h3 className="font-medium text-ink">一、服务说明</h3>
          <p className="mt-1">
            本系统提供文档合规审查、法规检索与问答、数据资产分类分级、合规评估与整改等辅助能力，帮助组织把合规风险、法条依据与原文证据建立可复核的对应关系。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">二、不构成法律意见</h3>
          <p className="mt-1">
            系统输出的规则结论、模型回答、评估与报告均为自动化辅助结果，可能存在误报、漏报或滞后，不构成律师意见或对监管结果的保证；正式引用以官方公布的最新法规文本为准。作出合规决策前应由具备资质的专业人员结合具体事实进行人工复核。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">三、账号与使用</h3>
          <p className="mt-1">
            账号由所在组织分配，请妥善保管登录凭据，不得出借、转让或绕过权限控制。管理员可依组织制度停用账号或调整权限。因账号保管不善造成的损失由使用者自行承担。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">四、上传内容规范</h3>
          <p className="mt-1">
            使用者应确保上传的文档、数据与提供的提示词来源合法，已取得必要授权与告知，不含恶意代码或不法内容，并避免上传与业务无关的敏感个人信息。不得利用本系统实施侵权、歧视、规避监管或其他违法活动。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">五、第三方连接与模型</h3>
          <p className="mt-1">
            部署主体可配置 OpenAI 兼容模型、MCP 连接器、邮件或 Webhook 等外部服务。启用后，完成相应功能所需的信息将发送至该第三方，其可用性与处理规则受第三方条款约束；部署主体应在启用前完成安全与合规评估。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">六、知识产权</h3>
          <p className="mt-1">
            本系统软件、规则 DSL、界面与文档的知识产权归其权利人所有；内置法规语料按官方发布文本录入并标注来源。使用者对合法输入与依法生成的内容保留相应权利，报告可用于本组织内部合规工作，但不得未经授权转售、反向工程或用于侵害他人权益的用途。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">七、服务变更与中断</h3>
          <p className="mt-1">
            系统可能因维护升级、网络或第三方服务故障、不可抗力等原因中断或调整功能。管理员可在必要时停用账号或终止本系统的使用。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">八、责任限制</h3>
          <p className="mt-1">
            在适用法律允许的最大范围内，本系统按“现状”提供，不对依赖自动输出作出的经营或法律决策承担间接损失；因故意、重大过失或依法不得限制的责任不受本款限制。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">九、适用法律与争议</h3>
          <p className="mt-1">
            本条款适用中华人民共和国法律（为本条款目的，不含香港特别行政区、澳门特别行政区与台湾地区法律）。争议应先友好协商；协商不成的，向部署主体所在地有管辖权的人民法院提起诉讼。
          </p>
        </div>
        <div>
          <h3 className="font-medium text-ink">十、更新与联系</h3>
          <p className="mt-1">
            本条款可能随产品功能与法律要求更新，并在本页标注更新日期；继续使用即表示接受更新后的条款。如有疑问，请联系部署主体的系统管理员或合规负责人。
          </p>
        </div>
      </div>
      <p className="mt-4 rounded-control border border-line bg-paper px-3 py-2 text-xs leading-relaxed text-ink-muted">
        提示：本页为系统内置的通用示例条款，部署主体可结合自身业务、合同安排与实际部署调整；正式对外使用前请由法务审核。
      </p>
    </section>
  );

  const tabBar = (
    <div
      role="tablist"
      aria-label="账号设置分区"
      aria-orientation="vertical"
      className="flex shrink-0 gap-1 overflow-x-auto sm:w-44 sm:flex-col sm:overflow-visible sm:border-r sm:border-line sm:pr-3"
    >
      {ACCOUNT_TABS.map((item) => {
        const active = tab === item.id;
        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => switchTab(item.id)}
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
    tab === "profile"
      ? profileSection
      : tab === "security"
        ? passwordSection
          : tab === "preferences"
            ? prefsSection
            : tab === "more"
              ? moreSection
            : tab === "privacy"
            ? privacySection
            : termsSection;

  if (modal) {
    return (
      <>
        <div className="flex min-h-0 flex-1 flex-col gap-3 sm:flex-row sm:gap-0">
          {tabBar}
          <div
            role="tabpanel"
            data-account-settings-scroll
            className="min-w-0 flex-1 overflow-y-auto sm:pl-5"
          >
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
        <div className="flex flex-col gap-4 sm:flex-row sm:gap-0">
          {tabBar}
          <div role="tabpanel" className="min-w-0 flex-1 sm:pl-5">
            {activeSection}
          </div>
        </div>
      </div>
      {cropDialog}
    </>
  );
}
