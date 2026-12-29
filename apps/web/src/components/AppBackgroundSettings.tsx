"use client";

import { useRef, useState } from "react";

import type { UiPreferences, UiPreferencesUpdate } from "@/lib/api";

const FALLBACK_PRESETS = [
  { id: "default", label: "跟随主题", color: "" },
  { id: "warm", label: "暖纸", color: "#f3efe8" },
  { id: "mist", label: "雾蓝", color: "#e9f1f7" },
  { id: "sage", label: "浅绿", color: "#eaf1ea" },
  { id: "lilac", label: "淡紫", color: "#f1edf6" },
  { id: "sand", label: "米杏", color: "#f5f0e7" },
  { id: "rose", label: "浅樱", color: "#f7eeee" },
];

const DEFAULTS = {
  background_mode: "default" as const,
  background_color: "#ffffff",
  background_image: "",
  background_dim: 55,
};

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取图片失败，请重试"));
    reader.readAsDataURL(file);
  });
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("图片解析失败，请换一张图片"));
    image.src = src;
  });
}

/** 上传图片压缩为 JPEG data URL（最长边 1600，控制本地缓存与数据库体积）。 */
async function compressBackgroundImage(file: File): Promise<string> {
  if (!file.type.startsWith("image/")) {
    throw new Error("请选择图片文件（PNG / JPG / WebP / GIF）");
  }
  if (file.size > 8 * 1024 * 1024) {
    throw new Error("图片不能超过 8MB，请压缩后再上传");
  }
  const source = await readFileAsDataUrl(file);
  const image = await loadImage(source);
  const sourceWidth = image.naturalWidth || image.width;
  const sourceHeight = image.naturalHeight || image.height;
  if (!sourceWidth || !sourceHeight) throw new Error("图片尺寸无效");
  const maxSide = 1600;
  const scale = Math.min(1, maxSide / Math.max(sourceWidth, sourceHeight));
  const baseWidth = Math.max(1, Math.round(sourceWidth * scale));
  const baseHeight = Math.max(1, Math.round(sourceHeight * scale));

  const render = (width: number, height: number, quality: number): string => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("当前环境不支持图片处理");
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, width, height);
    context.drawImage(image, 0, 0, width, height);
    return canvas.toDataURL("image/jpeg", quality);
  };

  let output = render(baseWidth, baseHeight, 0.78);
  if (output.length > 1_300_000) {
    output = render(Math.round(baseWidth * 0.82), Math.round(baseHeight * 0.82), 0.68);
  }
  if (output.length > 1_300_000) {
    output = render(Math.round(baseWidth * 0.64), Math.round(baseHeight * 0.64), 0.58);
  }
  if (output.length > 1_300_000) {
    throw new Error("图片压缩后仍然过大，请换一张更小的图片");
  }
  return output;
}

export default function AppBackgroundSettings({
  prefs,
  onChange,
  saving = false,
}: {
  prefs: UiPreferences;
  onChange: (patch: Partial<UiPreferencesUpdate>) => void | Promise<void>;
  saving?: boolean;
}) {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const presets =
    prefs.options.background_presets && prefs.options.background_presets.length > 0
      ? prefs.options.background_presets
      : FALLBACK_PRESETS;
  const mode = prefs.background_mode || "default";
  const image = prefs.background_image || "";
  const color = prefs.background_color || DEFAULTS.background_color;
  const dim = Number.isFinite(prefs.background_dim) ? prefs.background_dim : DEFAULTS.background_dim;

  function flashNotice(text: string) {
    setError("");
    setNotice(text);
  }

  async function handleFile(file: File | undefined) {
    if (!file) return;
    setError("");
    setNotice("");
    setUploading(true);
    try {
      const dataUrl = await compressBackgroundImage(file);
      await onChange({
        background_mode: "image",
        background_image: dataUrl,
        background_dim: dim,
      });
      flashNotice("背景图片已应用");
    } catch (err) {
      setError(err instanceof Error ? err.message : "图片处理失败，请重试");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function resetBackground() {
    setError("");
    setNotice("");
    await onChange({ ...DEFAULTS });
    flashNotice("已恢复默认背景");
  }

  return (
    <div
      className="rounded-card border border-line bg-surface p-4"
      data-app-background-settings="true"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-sm text-ink">应用背景板</div>
          <div className="mt-0.5 text-xs leading-relaxed text-ink-muted">
            自定义主内容区的背景（侧栏与顶栏保持中性色）；支持纯色、图片与图片遮罩，立即生效并跟随账号保存。
          </div>
        </div>
        <div className="flex items-center gap-2">
          {saving ? <span className="text-[11px] text-ink-muted">保存中…</span> : null}
          {mode !== "default" || image ? (
            <button
              type="button"
              onClick={() => void resetBackground()}
              className="text-[11px] text-ink-muted underline decoration-line underline-offset-2 transition-colors hover:text-ink hover:decoration-ink"
            >
              恢复默认
            </button>
          ) : null}
        </div>
      </div>

      {/* 预设 / 快速纯色 */}
      <div className="mt-3 flex flex-wrap gap-1.5" data-app-bg-presets="true">
        {presets.map((preset) => {
          const isDefault = preset.id === "default";
          const selected =
            (isDefault && mode === "default") ||
            (!isDefault && mode === "color" && color === preset.color);
          return (
            <button
              key={preset.id}
              type="button"
              aria-pressed={selected}
              onClick={() =>
                void (isDefault
                  ? onChange({ background_mode: "default" })
                  : onChange({ background_mode: "color", background_color: preset.color }))
              }
              className={`inline-flex h-8 items-center gap-1.5 rounded-control border px-2.5 text-xs transition-colors duration-150 ${
                selected
                  ? "border-ink bg-[#f7f6f4] text-ink ring-1 ring-ink/10"
                  : "border-line bg-surface text-ink-muted hover:border-ink/50 hover:text-ink"
              }`}
            >
              <span
                className="h-4 w-4 shrink-0 rounded-full border border-line"
                style={{
                  background: isDefault
                    ? "linear-gradient(135deg,#ffffff 50%,#1c1c1c 50%)"
                    : preset.color,
                }}
                aria-hidden="true"
              />
              {preset.label}
            </button>
          );
        })}
      </div>

      {/* 自定义颜色 / 上传图片 */}
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
        <label className="inline-flex items-center gap-2 text-ink-muted">
          <span>自定义颜色</span>
          <input
            type="color"
            value={/^#[0-9a-fA-F]{6}$/.test(color) ? color : DEFAULTS.background_color}
            aria-label="自定义背景颜色"
            onChange={(event) =>
              void onChange({
                background_mode: "color",
                background_color: event.target.value.toLowerCase(),
              })
            }
            className="h-7 w-8 cursor-pointer rounded-[6px] border border-line bg-transparent p-0"
          />
          <span className="font-mono text-[11px] text-ink">{color}</span>
        </label>

        <span className="hidden h-4 w-px bg-line sm:inline-block" aria-hidden="true" />

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex h-8 items-center rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-50"
          >
            {uploading ? "正在处理图片…" : image ? "更换背景图片" : "上传背景图片"}
          </button>
          {image ? (
            <button
              type="button"
              onClick={() => {
                setError("");
                setNotice("");
                void onChange({ background_mode: "default", background_image: "" });
              }}
              className="text-[11px] text-ink-muted underline decoration-line underline-offset-2 transition-colors hover:text-ink hover:decoration-ink"
            >
              移除图片
            </button>
          ) : null}
          <input
            ref={fileInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            className="hidden"
            onChange={(event) => void handleFile(event.target.files?.[0])}
          />
        </div>
      </div>

      {/* 图片遮罩 */}
      {mode === "image" && image ? (
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-ink-muted">
          <span>图片遮罩</span>
          <input
            type="range"
            min={0}
            max={90}
            step={5}
            value={dim}
            aria-label="背景图片遮罩深浅"
            onChange={(event) => void onChange({ background_dim: Number(event.target.value) })}
            className="h-1.5 w-40 cursor-pointer accent-ink"
          />
          <span className="w-9 text-right font-mono text-[11px] text-ink">{dim}%</span>
          <span className="text-[11px]">越高文字越清晰</span>
        </div>
      ) : null}

      {/* 实时预览 */}
      <div
        className="app-bg-preview relative mt-3 h-24 overflow-hidden rounded-[12px] border border-line"
        data-app-bg-preview="true"
      >
        <div className="absolute left-3 top-3 rounded-[9px] border border-line bg-surface/95 px-3 py-2 shadow-card">
          <div className="text-xs text-ink">背景板预览</div>
          <div className="mt-0.5 text-[11px] leading-4 text-ink-muted">
            正文与卡片会叠加在背景板上方
          </div>
        </div>
        <div className="absolute bottom-3 right-3 rounded-[9px] border border-line bg-surface/95 px-3 py-1.5 text-[11px] text-ink-muted shadow-card">
          {mode === "image" && image
            ? `图片背景 · 遮罩 ${dim}%`
            : mode === "color"
              ? `纯色背景 · ${color}`
              : "跟随主题纸色"}
        </div>
      </div>

      {error ? <p className="mt-2 text-[11px] text-danger">{error}</p> : null}
      {notice ? <p className="mt-2 text-[11px] text-ok">{notice}</p> : null}
      <p className="mt-2 text-[11px] leading-4 text-ink-muted">
        建议使用浅色背景或浅色图片；深色背景请配合深色主题使用。图片最长边压缩到 1600px，单张上限约 1.3MB。
      </p>
    </div>
  );
}
