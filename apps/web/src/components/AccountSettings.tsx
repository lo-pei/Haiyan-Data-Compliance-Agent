"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import AppBackgroundSettings from "@/components/AppBackgroundSettings";
import { PrivacyPolicyDocument, TermsDocument } from "@/components/LegalDocuments";
import ModelUsageSettings from "@/components/ModelUsageSettings";
import {
  ApiError,
  changePassword,
  clearSession,
  deleteMyAccount,
  fetchMe,
  getUiPreferences,
  getUser,
  updateAvatar,
  updateProfile,
  updateUiPreferences,
  type UiPreferences,
  type UiPreferencesUpdate,
} from "@/lib/api";
import { applyUiPreferences } from "@/lib/uiPreferences";
import type { User } from "@/lib/types";

const ACCOUNT_TABS = [
  { id: "profile", label: "账号" },
  { id: "security", label: "登录与安全" },
  { id: "personalize", label: "个性化" },
  { id: "models", label: "模型与用量" },
  { id: "more", label: "更多设置" },
  { id: "privacy", label: "隐私政策" },
  { id: "terms", label: "使用条款" },
] as const;
type AccountTab = (typeof ACCOUNT_TABS)[number]["id"];

const TAB_GROUP: Record<AccountTab, string> = {
  profile: "账号",
  security: "账号",
  personalize: "偏好与能力",
  models: "偏好与能力",
  more: "偏好与能力",
  privacy: "法律与隐私",
  terms: "法律与隐私",
};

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

function ThemePreviewSurface({ dark }: { dark: boolean }) {
  const bg = dark ? "#1c1c1c" : "#ffffff";
  const side = dark ? "#171717" : "#f7f7f6";
  const surface = dark ? "#242424" : "#ffffff";
  const line = dark ? "#383838" : "#e6e6e4";
  const ink = dark ? "#ececeb" : "#242424";
  const muted = dark ? "#adadab" : "#999997";
  const accent = dark ? "#ededec" : "#252525";
  return (
    <div className="flex h-full w-full overflow-hidden" style={{ background: bg }}>
      <div
        className="flex w-[27%] shrink-0 flex-col gap-[5px] p-[6px]"
        style={{ background: side, borderRight: `1px solid ${line}` }}
      >
        <div className="flex items-center gap-[3px]">
          <span className="h-[5px] w-[5px] rounded-full" style={{ background: accent }} />
          <span className="h-[4px] w-[18px] rounded-full" style={{ background: ink, opacity: 0.72 }} />
        </div>
        {[0.9, 0.62, 0.74, 0.5].map((width, index) => (
          <span
            key={index}
            className="h-[3px] rounded-full"
            style={{ width: `${width * 100}%`, background: muted, opacity: 0.65 }}
          />
        ))}
      </div>
      <div className="flex min-w-0 flex-1 flex-col items-center justify-center px-[8px]">
        <span
          className="mb-[7px] whitespace-nowrap text-[6px] leading-none"
          style={{ color: ink }}
        >
          海晏合规助手
        </span>
        <div
          className="flex h-[24px] w-[88%] items-center gap-[3px] rounded-[5px] border px-[5px]"
          style={{ background: surface, borderColor: line }}
        >
          <span
            className="h-[3px] w-[38%] rounded-full"
            style={{ background: muted, opacity: 0.55 }}
          />
          <span className="ml-auto h-[8px] w-[8px] rounded-full" style={{ background: accent }} />
        </div>
        <div
          className="mt-[6px] h-[16px] w-[70%] rounded-[5px]"
          style={{ background: surface, border: `1px solid ${line}`, opacity: 0.8 }}
        />
      </div>
    </div>
  );
}

function ThemeModePreview({ mode }: { mode: string }) {
  return (
    <div
      className="h-[88px] overflow-hidden rounded-[9px] border border-line bg-surface shadow-[0_1px_2px_rgba(16,24,40,0.05)]"
      aria-label={`${mode} 主页预览`}
    >
      {mode === "system" ? (
        <div className="grid h-full grid-cols-2">
          <ThemePreviewSurface dark={false} />
          <ThemePreviewSurface dark />
        </div>
      ) : (
        <ThemePreviewSurface dark={mode === "dark"} />
      )}
    </div>
  );
}

export default function AccountSettings({
  variant = "page",
  onNavigate,
  initialTab,
}: {
  variant?: "page" | "modal";
  onNavigate?: () => void;
  initialTab?: AccountTab;
}) {
  const modal = variant === "modal";
  const card = "";
  const sectionTitle = "sr-only";
  const [tab, setTab] = useState<AccountTab>(initialTab ?? "profile");
  const [settingsQuery, setSettingsQuery] = useState("");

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
  const [profileError, setProfileError] = useState("");
  const [profileBusy, setProfileBusy] = useState(false);
  const [editingProfileField, setEditingProfileField] = useState<string | null>(
    null,
  );
  const [profileDraft, setProfileDraft] = useState("");
  const editingProfileFieldRef = useRef<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletePassword, setDeletePassword] = useState("");
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [deleteError, setDeleteError] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);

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

  const [splashEnabled, setSplashEnabled] = useState(false);
  const [shutdownEnabled, setShutdownEnabled] = useState(false);
  const [uiPrefs, setUiPrefs] = useState<UiPreferences | null>(null);
  const [uiPrefsError, setUiPrefsError] = useState("");
  const [uiPrefsSaving, setUiPrefsSaving] = useState(false);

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

  function startProfileFieldEdit(label: string, value: string) {
    editingProfileFieldRef.current = label;
    setEditingProfileField(label);
    setProfileDraft(value);
    setProfileError("");
  }

  useEffect(() => {
    try {
      setSplashEnabled(
        window.localStorage.getItem("idca.splashAnimationEnabled") === "1",
      );
      setShutdownEnabled(
        window.localStorage.getItem("idca.shutdownAnimationEnabled") === "1",
      );
    } catch {
      // 本机存储不可用时按默认关闭处理
    }
    const cached = getUser();
    if (cached) applyUser(cached);
    void fetchMe()
      .then((me) => applyUser(me))
      .catch(() => undefined);
    void getUiPreferences()
      .then((prefs) => {
        setUiPrefs(prefs);
        applyUiPreferences(prefs);
      })
      .catch(() => setUiPrefsError("读取个性化设置失败"));
  }, []);

  async function saveUiPrefs(patch: Partial<UiPreferencesUpdate>) {
    if (!uiPrefs || uiPrefsSaving) return;
    const previous = uiPrefs;
    const payload: UiPreferencesUpdate = {
      theme_mode: uiPrefs.theme_mode,
      theme_accent: "default",
      font_size: uiPrefs.font_size,
      link_open_mode: uiPrefs.link_open_mode,
      tool_content_guard: uiPrefs.tool_content_guard,
      background_mode: uiPrefs.background_mode ?? "default",
      background_color: uiPrefs.background_color ?? "#ffffff",
      background_image: uiPrefs.background_image ?? "",
      background_dim: uiPrefs.background_dim ?? 55,
      ...patch,
    } as UiPreferencesUpdate;
    const optimistic = { ...uiPrefs, ...patch };
    setUiPrefs(optimistic);
    applyUiPreferences(optimistic);
    setUiPrefsSaving(true);
    setUiPrefsError("");
    try {
      const saved = await updateUiPreferences(payload);
      setUiPrefs(saved);
      applyUiPreferences(saved);
    } catch (error) {
      setUiPrefs(previous);
      applyUiPreferences(previous);
      setUiPrefsError(error instanceof ApiError ? error.message : "保存个性化设置失败");
    } finally {
      setUiPrefsSaving(false);
    }
  }

  async function saveProfileField(field: string | null, rawDraft: string) {
    if (!field) return;
    setProfileError("");
    const draft = rawDraft.trim();
    const originalName = displayName.trim();
    const originalEmail = email.trim().toLowerCase();
    const originalPhone = phone.trim();
    const originalWechat = wechat.trim();
    const name = field === "姓名" ? draft : originalName;
    const address =
      field === "电子邮箱" ? draft.toLowerCase() : originalEmail;
    const nextPhone = field === "绑定手机号" ? draft : originalPhone;
    const nextWechat = field === "绑定微信" ? draft : originalWechat;

    const unchanged =
      (field === "姓名" && draft === originalName) ||
      (field === "电子邮箱" && address === originalEmail) ||
      (field === "绑定手机号" && draft === originalPhone) ||
      (field === "绑定微信" && draft === originalWechat);
    if (unchanged) {
      if (editingProfileFieldRef.current === field) {
        editingProfileFieldRef.current = null;
        setEditingProfileField(null);
        setProfileDraft("");
      }
      return;
    }
    if (!name) {
      setProfileError("账号名称不能为空");
      return;
    }
    if (!address) {
      setProfileError("绑定邮箱不能为空");
      return;
    }
    setProfileBusy(true);
    try {
      const updated = await updateProfile({
        display_name: name,
        email: address,
        phone: nextPhone,
        wechat: nextWechat,
      });
      applyUser(updated);
      if (editingProfileFieldRef.current === field) {
        editingProfileFieldRef.current = null;
        setEditingProfileField(null);
        setProfileDraft("");
      }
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

  async function confirmDeleteAccount(event: React.FormEvent) {
    event.preventDefault();
    setDeleteError("");
    if (deleteConfirmText.trim() !== "删除账号") {
      setDeleteError("请输入「删除账号」以确认删除");
      return;
    }
    if (!deletePassword) {
      setDeleteError("请输入当前登录密码");
      return;
    }
    setDeleteBusy(true);
    try {
      await deleteMyAccount(deletePassword, deleteConfirmText.trim());
      // 清除本机缓存的个人偏好/侧栏设置等（以 idca. 开头），避免下一个账号继承。
      try {
        const keys: string[] = [];
        for (let index = 0; index < window.localStorage.length; index += 1) {
          const key = window.localStorage.key(index);
          if (key && key.startsWith("idca.")) keys.push(key);
        }
        keys.forEach((key) => window.localStorage.removeItem(key));
      } catch {
        // 本机存储不可用时仍继续退出
      }
      clearSession();
      window.location.replace("/login");
    } catch (err) {
      setDeleteError(
        err instanceof ApiError ? err.message : "删除账号失败，请稍后重试",
      );
      setDeleteBusy(false);
    }
  }

  const deleteDialog = deleteOpen ? (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="删除账号"
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/35 px-4"
      onClick={() => {
        if (!deleteBusy) setDeleteOpen(false);
      }}
    >
      <div
        className="max-h-[calc(100dvh-2rem)] w-full max-w-md overflow-y-auto rounded-card border border-line bg-surface p-5 shadow-card"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 className="font-serif text-lg text-ink">删除账号</h2>
        <p className="mt-2 text-xs leading-relaxed text-ink-muted">
          删除账号后你将无法再登录，以下个人数据会被清除且无法恢复：
        </p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-ink-muted">
          <li>账号资料、头像、手机号、微信与个人偏好</li>
          <li>全部对话记录、思考/行动过程与个人知识库</li>
          <li>个人 API Key、自定义技能、自定义模型与用量记录</li>
        </ul>
        <p className="mt-2 text-xs leading-relaxed text-ink-muted">
          组织/租户的业务数据（如文档、审查记录、项目资料）不属于个人账号数据，将按合规要求保留。
        </p>
        <form onSubmit={confirmDeleteAccount} className="mt-4 space-y-3">
          <div>
            <label htmlFor="delete-account-password" className="block text-xs text-ink-muted">
              当前登录密码
            </label>
            <input
              id="delete-account-password"
              type="password"
              autoComplete="current-password"
              value={deletePassword}
              onChange={(event) => setDeletePassword(event.target.value)}
              className={`mt-1.5 ${INPUT_CLASS}`}
              required
            />
          </div>
          <div>
            <label htmlFor="delete-account-confirm" className="block text-xs text-ink-muted">
              输入「删除账号」以确认
            </label>
            <input
              id="delete-account-confirm"
              value={deleteConfirmText}
              onChange={(event) => setDeleteConfirmText(event.target.value)}
              placeholder="删除账号"
              className={`mt-1.5 ${INPUT_CLASS}`}
              required
            />
          </div>
          {deleteError ? (
            <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
              {deleteError}
            </p>
          ) : null}
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => {
                if (!deleteBusy) setDeleteOpen(false);
              }}
              disabled={deleteBusy}
              className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={deleteBusy}
              className="h-9 rounded-control bg-danger px-4 text-xs text-white hover:opacity-90 disabled:opacity-40"
            >
              {deleteBusy ? "删除中…" : "确认删除账号"}
            </button>
          </div>
        </form>
      </div>
    </div>
  ) : null;

  const cropBase = crop ? CROP_BOX / Math.min(crop.naturalW, crop.naturalH) : 1;
  const cropScale = crop ? cropBase * crop.zoom : 1;
  const dispW = crop ? crop.naturalW * cropScale : 0;
  const dispH = crop ? crop.naturalH * cropScale : 0;

  const profileRows = [
    {
      label: "姓名",
      desc: "你的账号显示名称",
      value: displayName,
      empty: "未设置",
      maxLength: 100,
      type: "text",
      onChange: setDisplayName,
    },
    {
      label: "电子邮箱",
      desc: "与你的账号关联的电子邮箱地址",
      value: email,
      empty: "未设置",
      maxLength: 255,
      type: "email",
      onChange: setEmail,
    },
    {
      label: "绑定手机号",
      desc: "用于安全验证与联系，可选",
      value: phone,
      empty: "未绑定",
      maxLength: 30,
      type: "text",
      onChange: setPhone,
    },
    {
      label: "绑定微信",
      desc: "用于账号找回与通知，可选",
      value: wechat,
      empty: "未绑定",
      maxLength: 60,
      type: "text",
      onChange: setWechat,
    },
  ];

  const profileSection = (
    <section>
      <h2 className={sectionTitle}>账号</h2>
      <div className="border-b border-line pb-5">
        <div className="text-[15px] text-ink">头像</div>
        <div className="mt-1 text-xs text-ink-muted">显示在侧边栏、账号菜单与报告中</div>
        <div className="mt-3 flex items-center gap-3">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-full bg-accent-weak text-lg text-accent">
            {user?.avatar ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={user.avatar} alt="当前头像" className="h-full w-full object-cover" />
            ) : (
              <span>{(displayName || user?.email || "账").trim().slice(0, 1).toUpperCase()}</span>
            )}
          </div>
          <button
            type="button"
            onClick={() => avatarInputRef.current?.click()}
            className="h-8 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
          >
            更换头像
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
      {avatarError ? (
        <p role="alert" className="mt-3 border-l-2 border-danger pl-3 text-xs text-danger">
          {avatarError}
        </p>
      ) : null}
      {avatarNotice ? <p className="mt-3 text-xs text-ok">{avatarNotice}</p> : null}

      <div className="mt-5 divide-y divide-line border-y border-line">
        {profileRows.map((row) => {
          const editing = editingProfileField === row.label;
          return (
            <div key={row.label} className="flex flex-col gap-2 py-4">
              <div className="min-w-0">
                <div className="text-[15px] text-ink">{row.label}</div>
                <div className="mt-1 text-xs text-ink-muted">{row.desc}</div>
              </div>
              {editing ? (
                <input
                  autoFocus
                  aria-label={row.label}
                  type={row.type}
                  value={profileDraft}
                  maxLength={row.maxLength}
                  readOnly={profileBusy}
                  onChange={(event) => setProfileDraft(event.target.value)}
                  onBlur={(event) =>
                    void saveProfileField(row.label, event.currentTarget.value)
                  }
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      event.currentTarget.blur();
                    }
                  }}
                  className="h-9 w-full max-w-[420px] rounded-control border border-line bg-paper px-2.5 text-sm text-ink outline-none focus:border-[#b8b3ab] focus-visible:outline-none"
                />
              ) : (
                <div className="flex min-w-0 items-center gap-1.5">
                  <span
                    className={`truncate text-sm ${
                      row.value ? "text-ink" : "text-ink-muted"
                    }`}
                  >
                    {row.value || row.empty}
                  </span>
                  <button
                    type="button"
                    onClick={() => startProfileFieldEdit(row.label, row.value)}
                    disabled={profileBusy}
                    aria-label={`编辑${row.label}`}
                    className="flex h-7 w-7 shrink-0 items-center justify-center rounded-control text-ink-muted transition-colors hover:bg-soft hover:text-ink"
                  >
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
                      <path d="M10.8 2.8l2.4 2.4-7.2 7.2H3.6V10z" />
                    </svg>
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>
      {profileError ? (
        <p role="alert" className="mt-3 border-l-2 border-danger pl-3 text-xs text-danger">
          {profileError}
        </p>
      ) : null}
      <div className="mt-8 rounded-card border border-danger/25 bg-paper/50 p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <div className="text-sm text-ink">删除账号</div>
            <div className="mt-1 text-xs leading-relaxed text-ink-muted">
              永久停用当前账号并删除个人资料、对话记录、个人知识库与偏好；组织业务数据按合规要求保留。
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              setDeletePassword("");
              setDeleteConfirmText("");
              setDeleteError("");
              setDeleteOpen(true);
            }}
            className="h-9 shrink-0 rounded-control border border-danger/40 px-3 text-xs text-danger transition-colors duration-150 hover:bg-danger/5"
          >
            删除账号
          </button>
        </div>
      </div>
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
          className="h-10 w-full rounded-control bg-accent text-sm text-on-accent transition-opacity duration-150 hover:opacity-90 disabled:opacity-40"
        >
          {passwordBusy ? "提交中…" : "修改密码"}
        </button>
      </form>
    </section>
  );

  const personalizeSection = (
    <section>
      <h2 className="sr-only">个性化</h2>
      {uiPrefs ? (
        <div className="space-y-7">
          <div>
            <div className="text-[15px] text-ink">皮肤</div>
            <div className="mt-2 divide-y divide-line border-y border-line">
              <div className="py-4">
                <div className="flex items-center justify-between gap-4">
                  <div className="text-sm text-ink">开机</div>
                  <div className="flex items-center gap-2.5">
                    <span className="text-xs text-ink-muted">开机动画</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={splashEnabled}
                      aria-label="开机动画"
                      onClick={() => {
                        const next = !splashEnabled;
                        setSplashEnabled(next);
                        try {
                          window.localStorage.setItem(
                            "idca.splashAnimationEnabled",
                            next ? "1" : "0",
                          );
                        } catch {
                          // 本机存储不可用时仅当前页面生效
                        }
                      }}
                      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors duration-150 ${
                        splashEnabled ? "bg-accent" : "bg-ink-muted/40"
                      }`}
                    >
                      <span
                        className={`absolute top-0.5 h-5 w-5 rounded-full bg-surface shadow-sm left-0.5 transition-transform duration-150 ${
                          splashEnabled ? "translate-x-5" : "translate-x-0"
                        }`}
                      />
                    </button>
                  </div>
                </div>
                <div
                  className={`mt-2.5 w-[200px] max-w-full overflow-hidden rounded-[9px] border border-line bg-[#05070a] ${
                    splashEnabled ? "ring-2 ring-ink/25 ring-offset-2 ring-offset-surface" : ""
                  }`}
                >
                  <iframe
                    src="/splash-preview.html"
                    title="开机动画动态演示"
                    data-animation-preview="splash"
                    tabIndex={-1}
                    loading="lazy"
                    className="pointer-events-none block h-[112px] w-full border-0"
                  />
                </div>
              </div>
              <div className="py-4">
                <div className="text-sm text-ink">使用中 · 主题模式</div>
                <div className="mt-3 grid grid-cols-3 gap-2.5">
                  {uiPrefs.options.theme_modes.map((option) => {
                    const active = uiPrefs.theme_mode === option.id;
                    return (
                      <div key={option.id} className="min-w-0">
                        <button
                          type="button"
                          aria-pressed={active}
                          onClick={() =>
                            void saveUiPrefs({
                              theme_mode: option.id as UiPreferencesUpdate["theme_mode"],
                            })
                          }
                          className={`h-8 w-full rounded-control border px-2 text-xs transition-colors duration-150 ${
                            active
                              ? "border-ink bg-ink text-paper"
                              : "border-line bg-surface text-ink hover:border-ink"
                          }`}
                        >
                          {option.label}
                        </button>
                        <div
                          className={`mt-2 rounded-[10px] ${
                            active ? "ring-2 ring-ink/25 ring-offset-2 ring-offset-surface" : ""
                          }`}
                        >
                          <ThemeModePreview mode={option.id} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
              <div className="py-4">
                <div className="flex items-center justify-between gap-4">
                  <div className="text-sm text-ink">关机</div>
                  <div className="flex items-center gap-2.5">
                    <span className="text-xs text-ink-muted">关机动画</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={shutdownEnabled}
                      aria-label="关机动画"
                      onClick={() => {
                        const next = !shutdownEnabled;
                        setShutdownEnabled(next);
                        try {
                          window.localStorage.setItem(
                            "idca.shutdownAnimationEnabled",
                            next ? "1" : "0",
                          );
                        } catch {
                          // 本机存储不可用时仅当前页面生效
                        }
                      }}
                      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors duration-150 ${
                        shutdownEnabled ? "bg-accent" : "bg-ink-muted/40"
                      }`}
                    >
                      <span
                        className={`absolute top-0.5 h-5 w-5 rounded-full bg-surface shadow-sm left-0.5 transition-transform duration-150 ${
                          shutdownEnabled ? "translate-x-5" : "translate-x-0"
                        }`}
                      />
                    </button>
                  </div>
                </div>
                <div
                  className={`mt-2.5 w-[200px] max-w-full overflow-hidden rounded-[9px] border border-line bg-[#05070a] ${
                    shutdownEnabled ? "ring-2 ring-ink/25 ring-offset-2 ring-offset-surface" : ""
                  }`}
                >
                  <iframe
                    src="/shutdown-preview.html"
                    title="关机动画动态演示"
                    data-animation-preview="shutdown"
                    tabIndex={-1}
                    loading="lazy"
                    className="pointer-events-none block h-[112px] w-full border-0"
                  />
                </div>
              </div>
            </div>
          </div>
          <div>
            <div className="text-[15px] text-ink">界面</div>
            <div className="mt-2 divide-y divide-line border-y border-line">
              <div className="py-4">
                <div className="text-sm text-ink">字号</div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {uiPrefs.options.font_sizes.map((option) => {
                    const active = uiPrefs.font_size === option.id;
                    return (
                      <button
                        key={option.id}
                        type="button"
                        aria-pressed={active}
                        onClick={() =>
                          void saveUiPrefs({
                            font_size: option.id as UiPreferencesUpdate["font_size"],
                          })
                        }
                        className={`h-8 rounded-control border px-3 text-xs transition-colors duration-150 ${
                          active
                            ? "border-ink bg-ink text-paper"
                            : "border-line hover:border-ink"
                        }`}
                      >
                        {option.label}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="py-4">
                <div className="text-sm text-ink">链接打开方式</div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {uiPrefs.options.link_open_modes.map((option) => {
                    const active = uiPrefs.link_open_mode === option.id;
                    return (
                      <button
                        key={option.id}
                        type="button"
                        aria-pressed={active}
                        onClick={() =>
                          void saveUiPrefs({
                            link_open_mode: option.id as UiPreferencesUpdate["link_open_mode"],
                          })
                        }
                        className={`h-8 rounded-control border px-3 text-xs transition-colors duration-150 ${
                          active
                            ? "border-ink bg-ink text-paper"
                            : "border-line hover:border-ink"
                        }`}
                      >
                        {option.label}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="py-4">
                <AppBackgroundSettings
                  prefs={uiPrefs}
                  onChange={saveUiPrefs}
                  saving={uiPrefsSaving}
                />
              </div>
              <div className="flex items-center justify-between gap-4 py-4">
                <div className="min-w-0">
                  <div className="text-sm text-ink">工具内容注入防护</div>
                  <div className="mt-1 text-xs text-ink-muted">
                    识别工具返回内容中诱导危险操作的指令，命中时在结果前加隔离警示。
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={uiPrefs.tool_content_guard}
                  aria-label="工具内容注入防护"
                  onClick={() =>
                    void saveUiPrefs({ tool_content_guard: !uiPrefs.tool_content_guard })
                  }
                  className={`relative h-6 w-11 shrink-0 rounded-full transition-colors duration-150 ${
                    uiPrefs.tool_content_guard ? "bg-accent" : "bg-ink-muted/40"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 h-5 w-5 rounded-full bg-surface shadow-sm left-0.5 transition-transform duration-150 ${
                      uiPrefs.tool_content_guard ? "translate-x-5" : "translate-x-0"
                    }`}
                  />
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : uiPrefsError ? (
        <p role="alert" className="mt-4 text-xs text-danger">
          {uiPrefsError}
        </p>
      ) : (
        <p className="mt-4 text-xs text-ink-muted">正在加载个性化设置…</p>
      )}
      {uiPrefsError && uiPrefs ? (
        <p role="alert" className="mt-2 text-xs text-danger">
          {uiPrefsError}
        </p>
      ) : null}
    </section>
  );

  const moreSection = (
    <section>
      <h2 className="sr-only">更多设置</h2>
      <p className="mt-1 text-xs text-ink-muted">
        管理中心入口仅对相应角色显示；界面与阅读偏好已移至「个性化」。
      </p>
      <div className="mt-4 space-y-4">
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

  const settingsTerm = settingsQuery.trim().toLocaleLowerCase();
  const filteredTabs = ACCOUNT_TABS.filter(
    (item) =>
      !settingsTerm || item.label.toLocaleLowerCase().includes(settingsTerm),
  );
  const tabGroups = ["账号", "偏好与能力", "法律与隐私"].map((group) => ({
    group,
    items: filteredTabs.filter((item) => TAB_GROUP[item.id] === group),
  }));
  const activeTabMeta = ACCOUNT_TABS.find((item) => item.id === tab) ?? ACCOUNT_TABS[0];

  const tabBar = (
    <div className="flex w-full shrink-0 flex-col gap-2 min-[880px]:w-[216px]">
      <div className="px-2 text-[18px] tracking-[-0.01em] text-ink">设置</div>
      <label className="relative block">
        <span className="sr-only">搜索设置</span>
        <svg
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.4"
          strokeLinecap="round"
          className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
          aria-hidden="true"
        >
          <circle cx="7" cy="7" r="4.2" />
          <path d="M10.2 10.2L14 14" />
        </svg>
        <input
          value={settingsQuery}
          onChange={(event) => setSettingsQuery(event.target.value)}
          placeholder="搜索设置"
          aria-label="搜索设置"
          className="h-9 w-full rounded-[9px] border border-line bg-surface pl-8 pr-3 text-xs text-ink outline-none placeholder:text-ink-muted focus:border-ink"
        />
      </label>
      <div
        role="tablist"
        aria-label="账号设置分区"
        aria-orientation="vertical"
        className="flex gap-1 overflow-x-auto pb-1 min-[880px]:mt-1 min-[880px]:flex-col min-[880px]:overflow-visible min-[880px]:pb-0"
      >
        {tabGroups.map((group) =>
          group.items.length > 0 ? (
            <div key={group.group} role="presentation" className="contents min-[880px]:flex min-[880px]:flex-col min-[880px]:gap-1.5">
              <div className="hidden px-2 pb-1.5 pt-4 text-[15px] font-normal leading-none text-ink min-[880px]:block">
                {group.group}
              </div>
              {group.items.map((item) => {
                const active = tab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => switchTab(item.id)}
                    className={`whitespace-nowrap rounded-[10px] border px-3 py-2 text-left text-sm transition-colors duration-150 min-[880px]:block min-[880px]:w-full ${
                      active
                        ? "border-transparent bg-side-active text-ink"
                        : "border-transparent text-ink-muted hover:bg-side-hover hover:text-ink"
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
          ) : null,
        )}
        {filteredTabs.length === 0 ? (
          <p className="px-2 py-3 text-xs text-ink-muted">没有匹配的设置</p>
        ) : null}
      </div>
    </div>
  );
  const activeSection =
    tab === "profile"
      ? profileSection
      : tab === "security"
        ? passwordSection
        : tab === "personalize"
          ? personalizeSection
            : tab === "models"
              ? <ModelUsageSettings />
            : tab === "more"
              ? moreSection
            : tab === "privacy"
            ? <PrivacyPolicyDocument />
            : <TermsDocument />;

  const content = (
    <>
      <header className={modal ? "mb-5" : "mb-8"}>
        <h1
          className={`${
            modal ? "text-[24px]" : "text-[28px]"
          } leading-tight tracking-[-0.015em] text-ink`}
        >
          {activeTabMeta?.label}
        </h1>
      </header>
      {activeSection}
    </>
  );

  if (modal) {
    return (
      <>
        <div className="flex min-h-0 flex-1 flex-col gap-3 sm:flex-row sm:gap-4">
          {tabBar}
          <div
            role="tabpanel"
            data-account-settings-scroll
            className="min-w-0 flex-1 overflow-y-auto sm:border-l sm:border-line sm:pl-5"
          >
            {content}
          </div>
        </div>
        {cropDialog}
        {deleteDialog}
      </>
    );
  }

  return (
    <div
      data-account-settings="true"
      className="-mx-4 -my-6 min-h-[calc(100vh-48px)] bg-surface px-4 py-6 sm:-mx-6 sm:px-6 lg:-mx-8 lg:-my-8 lg:px-8 lg:py-8"
    >
      <div className="mx-auto flex w-full max-w-[1180px] flex-col gap-0 min-[880px]:flex-row min-[880px]:gap-10">
        <div className="min-[880px]:sticky min-[880px]:top-0 min-[880px]:self-start min-[880px]:pt-1">
          {tabBar}
        </div>
        <div
          role="tabpanel"
          className="min-w-0 flex-1 pt-5 min-[880px]:max-w-[820px] min-[880px]:pt-1"
        >
          {content}
        </div>
      </div>
      {cropDialog}
      {deleteDialog}
    </div>
  );
}
