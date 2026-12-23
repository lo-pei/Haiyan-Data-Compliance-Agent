// 个人设置中心偏好（CR-384）：主题 / 对话字号 / 链接打开方式；强调色功能已移除、固定默认。
// 服务端 `/me/ui-preferences` 为准；localStorage 只做首屏缓存（避免主题闪烁）。
import type { UiPreferencesUpdate } from "@/lib/api";

export const UI_PREFS_CACHE_KEY = "idca.uiPrefs";

// 对话字号随窗口宽度按比例缩放：小窗口收紧，大窗口逐步放大。
export const FONT_SIZE_PX: Record<UiPreferencesUpdate["font_size"], string> = {
  sm: "clamp(11px, 0.82vw, 12px)",
  md: "clamp(12px, 0.88vw, 12.5px)",
  lg: "clamp(12px, 0.92vw, 13px)",
  xl: "clamp(12.5px, 0.95vw, 13.5px)",
  xxl: "clamp(13px, 1vw, 14.5px)",
};

export function resolveTheme(mode: UiPreferencesUpdate["theme_mode"]): "light" | "dark" {
  if (mode === "light" || mode === "dark") return mode;
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

export function applyUiPreferences(
  prefs: Pick<
    UiPreferencesUpdate,
    "theme_mode" | "theme_accent" | "font_size" | "link_open_mode" | "tool_content_guard"
  >,
): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = resolveTheme(prefs.theme_mode);
  root.dataset.accent = "default";
  root.dataset.fontSize = prefs.font_size;
  root.style.setProperty(
    "--chat-font-size",
    FONT_SIZE_PX[prefs.font_size] ?? "clamp(12px, 0.9vw, 13px)",
  );
  try {
    window.localStorage.setItem(UI_PREFS_CACHE_KEY, JSON.stringify(prefs));
  } catch {
    // 本机存储不可用时忽略（主题仍在当前页面生效）
  }
}

export function readCachedUiPreferences(): Partial<UiPreferencesUpdate> | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(UI_PREFS_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<UiPreferencesUpdate>;
    if (!parsed || typeof parsed !== "object") return null;
    return parsed;
  } catch {
    return null;
  }
}

export function applyCachedUiPreferences(): void {
  const cached = readCachedUiPreferences();
  if (!cached) return;
  applyUiPreferences({
    theme_mode: cached.theme_mode ?? "system",
    theme_accent: cached.theme_accent ?? "default",
    font_size: cached.font_size ?? "md",
    link_open_mode: cached.link_open_mode ?? "same",
    tool_content_guard: cached.tool_content_guard ?? true,
  });
}
