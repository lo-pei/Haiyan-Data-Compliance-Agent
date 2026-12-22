"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  getHealth,
  getUiPreferences,
  updateUiPreferences,
  type UiPreferences,
  type UiPreferencesUpdate,
} from "@/lib/api";
import {
  applyUiPreferences,
  resolveTheme,
} from "@/lib/uiPreferences";

type SectionId = "general" | "appearance" | "assistant" | "security" | "about";

type Section = {
  id: SectionId;
  label: string;
  description: string;
  keywords: string;
};

const SECTIONS: Section[] = [
  {
    id: "general",
    label: "通用",
    description: "语言、字号与链接打开方式",
    keywords: "语言 字体 字号 链接 浏览器 通用",
  },
  {
    id: "appearance",
    label: "外观",
    description: "主题模式与强调色",
    keywords: "主题 深色 浅色 跟随系统 配色 外观",
  },
  {
    id: "assistant",
    label: "对话与安全",
    description: "工具内容注入防护与审批说明",
    keywords: "工具 注入 防护 审批 安全 对话",
  },
  {
    id: "security",
    label: "数据与安全",
    description: "服务端安全能力说明（只读）",
    keywords: "安全 网关 加密 敏感 删除 权限 数据",
  },
  {
    id: "about",
    label: "关于与帮助",
    description: "版本、帮助文档与账号设置",
    keywords: "关于 版本 帮助 文档 反馈 账号",
  },
];

function toPayload(prefs: UiPreferences): UiPreferencesUpdate {
  return {
    theme_mode: prefs.theme_mode,
    theme_accent: prefs.theme_accent,
    font_size: prefs.font_size,
    link_open_mode: prefs.link_open_mode,
    tool_content_guard: prefs.tool_content_guard,
  };
}

function OptionButtons<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { id: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1.5" role="radiogroup">
      {options.map((option) => {
        const selected = option.id === value;
        return (
          <button
            key={option.id}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(option.id)}
            className={`h-8 rounded-control border px-3 text-xs transition-colors duration-150 ${
              selected
                ? "border-ink bg-ink text-paper"
                : "border-line bg-surface text-ink hover:border-ink"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

function Toggle({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors duration-150 ${
        checked ? "bg-[#12a37b]" : "bg-[#d6d3cd]"
      }`}
    >
      <span
        className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow-sm transition-all duration-150 ${
          checked ? "left-[22px]" : "left-0.5"
        }`}
      />
    </button>
  );
}

function Row({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-2 rounded-card border border-line bg-surface p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <div className="text-sm text-ink">{title}</div>
        <div className="mt-0.5 text-xs leading-relaxed text-ink-muted">{description}</div>
      </div>
      {children ? <div className="shrink-0">{children}</div> : null}
    </div>
  );
}

export default function PreferencesPage() {
  const [prefs, setPrefs] = useState<UiPreferences | null>(null);
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [saving, setSaving] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState<SectionId>("general");
  const [health, setHealth] = useState<{ version: string; edition: string; env: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [ui, h] = await Promise.all([getUiPreferences(), getHealth()]);
        if (cancelled) return;
        setPrefs(ui);
        setHealth(h);
        applyUiPreferences(ui);
      } catch (error) {
        if (!cancelled) {
          setLoadError(error instanceof ApiError ? error.message : "读取个人设置失败");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // 跟随系统：系统配色变化时即时切换（仅页面内；全站由 AppShell 同样监听）
  useEffect(() => {
    if (!prefs || prefs.theme_mode !== "system") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => {
      const root = document.documentElement;
      root.dataset.theme = resolveTheme("system");
    };
    media.addEventListener?.("change", onChange);
    return () => media.removeEventListener?.("change", onChange);
  }, [prefs]);

  const visibleSections = useMemo(() => {
    const term = query.trim().toLowerCase();
    if (!term) return SECTIONS;
    return SECTIONS.filter((section) =>
      `${section.label} ${section.description} ${section.keywords}`.toLowerCase().includes(term),
    );
  }, [query]);

  useEffect(() => {
    if (visibleSections.length > 0 && !visibleSections.some((section) => section.id === active)) {
      setActive(visibleSections[0].id);
    }
  }, [visibleSections, active]);

  async function save(patch: Partial<UiPreferencesUpdate>) {
    if (!prefs || saving) return;
    const previous = prefs;
    const payload = { ...toPayload(prefs), ...patch };
    const optimistic = { ...prefs, ...patch };
    setPrefs(optimistic);
    applyUiPreferences(optimistic);
    setSaving(true);
    setSaveError("");
    try {
      const saved = await updateUiPreferences(payload);
      setPrefs(saved);
      applyUiPreferences(saved);
    } catch (error) {
      setPrefs(previous);
      applyUiPreferences(previous);
      setSaveError(error instanceof ApiError ? error.message : "保存失败，请稍后重试");
    } finally {
      setSaving(false);
    }
  }

  function sectionBody() {
    if (!prefs) return null;
    const options = prefs.options;
    if (active === "general") {
      return (
        <div className="space-y-3">
          <Row title="语言" description="当前界面仅提供简体中文；多语言将在后续版本评估。">
            <div className="flex items-center gap-2">
              <span className="rounded-control border border-line bg-paper px-3 py-1.5 text-xs text-ink">
                简体中文
              </span>
              <span className="text-xs text-ink-muted">唯一可用</span>
            </div>
          </Row>
          <Row
            title="字体大小"
            description="作用于对话正文（5 档）；标题与其他页面不受影响。"
          >
            <div className="flex flex-col items-end gap-1.5">
              <OptionButtons
                options={options.font_sizes.map((item) => ({
                  id: item.id as UiPreferencesUpdate["font_size"],
                  label: item.label,
                }))}
                value={prefs.font_size}
                onChange={(value) => void save({ font_size: value })}
              />
              <span className="text-xs text-ink-muted" style={{ fontSize: "var(--chat-font-size, 16px)" }}>
                示例：个人信息保护合规审查。
              </span>
            </div>
          </Row>
          <Row
            title="链接打开方式"
            description="作用于对话内的助手操作入口（如「打开法规检索」）。"
          >
            <OptionButtons
              options={options.link_open_modes.map((item) => ({
                id: item.id as UiPreferencesUpdate["link_open_mode"],
                label: item.label,
              }))}
              value={prefs.link_open_mode}
              onChange={(value) => void save({ link_open_mode: value })}
            />
          </Row>
        </div>
      );
    }
    if (active === "appearance") {
      return (
        <div className="space-y-4">
          <div className="rounded-card border border-line bg-surface p-4">
            <div className="text-sm text-ink">主题模式</div>
            <div className="mt-0.5 text-xs text-ink-muted">深色主题使用 CSS 变量切换；图片主题本期不提供。</div>
            <div className="mt-3 grid grid-cols-3 gap-2">
              {options.theme_modes.map((item) => {
                const selected = item.id === prefs.theme_mode;
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => void save({ theme_mode: item.id as UiPreferencesUpdate["theme_mode"] })}
                    className={`rounded-card border p-2 text-left transition-colors duration-150 ${
                      selected ? "border-ink ring-1 ring-ink/15" : "border-line hover:border-ink/50"
                    }`}
                  >
                    <span
                      className={`block h-12 w-full overflow-hidden rounded-control border border-line ${
                        item.id === "dark"
                          ? "bg-[#1e232a]"
                          : item.id === "light"
                            ? "bg-[#f5f7f9]"
                            : "bg-[linear-gradient(90deg,#f5f7f9_50%,#1e232a_50%)]"
                      }`}
                      aria-hidden="true"
                    >
                      <span
                        className={`m-2 block h-2 w-2/3 rounded-full ${
                          item.id === "dark" ? "bg-[#8fb6e8]" : "bg-[#1b3555]"
                        }`}
                      />
                    </span>
                    <span className="mt-1.5 block text-xs text-ink">{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
          <div className="rounded-card border border-line bg-surface p-4">
            <div className="text-sm text-ink">强调色</div>
            <div className="mt-0.5 text-xs text-ink-muted">改变主按钮 / 选中态 / 链接的强调色，不改布局。</div>
            <div className="mt-3 flex flex-wrap gap-2">
              {options.theme_accents.map((item) => {
                const selected = item.id === prefs.theme_accent;
                const colors: Record<string, string> = {
                  default: "#1b3555",
                  warm: "#8f6212",
                  forest: "#2f6b3f",
                  violet: "#6d4aa6",
                };
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => void save({ theme_accent: item.id as UiPreferencesUpdate["theme_accent"] })}
                    className={`flex items-center gap-2 rounded-control border px-3 py-2 text-xs transition-colors duration-150 ${
                      selected ? "border-ink" : "border-line hover:border-ink/60"
                    }`}
                  >
                    <span
                      className="h-4 w-4 rounded-full"
                      style={{ backgroundColor: colors[item.id] ?? "#1b3555" }}
                      aria-hidden="true"
                    />
                    {item.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      );
    }
    if (active === "assistant") {
      return (
        <div className="space-y-3">
          <Row
            title="工具内容注入防护"
            description="识别工具返回内容中诱导危险操作的指令；命中时在结果前加隔离警示（不改变工具成功/失败状态），并让模型按不可信数据处理。"
          >
            <Toggle
              checked={prefs.tool_content_guard}
              onChange={(checked) => void save({ tool_content_guard: checked })}
              label="工具内容注入防护"
            />
          </Row>
          <Row
            title="AI 智能审批"
            description="当前所有工具均为只读，审批策略固定为自动放行；写工具接入后才会提供风险提示 / 逐次批准。"
          >
            <span className="rounded-control border border-line bg-paper px-3 py-1.5 text-xs text-ink-muted">
              自动审批（只读）
            </span>
          </Row>
          <p className="px-1 text-xs leading-relaxed text-ink-muted">
            说明：该防护是一层保守的规则检测（不替代完整的模型注入防护）。对话内的权限四档与模型 / MCP 开关位于对话页底栏，保存于服务端运行配置。
          </p>
        </div>
      );
    }
    if (active === "security") {
      return (
        <div className="space-y-3">
          <Row title="传输加密" description="生产环境由 HTTPS 反向代理提供；当前连接协议见浏览器地址栏（本页不提供开关）。" />
          <Row title="安全网关" description="是否经过统一安全网关 / WAF 由部署层决定；IDCA 应用不提供用户级网关开关。" />
          <Row title="敏感保护" description="数据资产分级与字段样例掩码在「数据资产」模块管理；本页不做全局开关。" />
          <Row title="删除保护 / 批量删除审批" description="当前 IDCA 没有回收站与批量删除审批语义，不提供不生效的开关。" />
          <p className="px-1 text-xs leading-relaxed text-ink-muted">
            以上为只读说明。IDCA 的审计、租户隔离、只读工具白名单与密钥加密仍是服务端强制项。
          </p>
        </div>
      );
    }
    return (
      <div className="space-y-3">
        <Row title="当前版本" description={health ? `环境 ${health.env} · 版本 ${health.edition}` : "读取中…"}>
          <span className="font-mono text-sm text-ink">{health ? `v${health.version}` : "…"}</span>
        </Row>
        <Row title="帮助文档" description="项目 README 与功能说明（GitHub）。">
          <a
            href="https://github.com/lo-pei/idca#readme"
            target="_blank"
            rel="noreferrer"
            className="inline-block h-8 rounded-control border border-line px-3 text-xs leading-8 text-ink hover:border-ink"
          >
            查看文档 ↗
          </a>
        </Row>
        <Row title="意见反馈" description="通过 GitHub Issues 提交问题与建议。">
          <a
            href="https://github.com/lo-pei/idca/issues"
            target="_blank"
            rel="noreferrer"
            className="inline-block h-8 rounded-control border border-line px-3 text-xs leading-8 text-ink hover:border-ink"
          >
            填写反馈 ↗
          </a>
        </Row>
        <Row title="账号设置" description="资料、头像、登录安全与助手人设偏好。">
          <Link
            href="/account"
            className="inline-block h-8 rounded-control border border-line px-3 text-xs leading-8 text-ink hover:border-ink"
          >
            打开账号设置
          </Link>
        </Row>
        <p className="px-1 text-xs leading-relaxed text-ink-muted">
          升级由管理员按部署文档执行；本页仅展示 `/healthz` 返回的当前版本，不提供虚假的「检查更新」按钮。浏览器插件、内置运行时、锁屏运行、本地缓存路径与桌面通知属于桌面端能力，Web 版不提供。
        </p>
      </div>
    );
  }

  return (
    <AppShell active="preferences">
      <div className="mx-auto w-full max-w-[1100px]">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-serif text-2xl text-ink">设置</h1>
            <p className="mt-1 text-xs text-ink-muted">
              个人偏好与服务端运行配置。修改即时保存到服务端；主题 / 字号同时缓存到本机以便首屏应用。
            </p>
          </div>
          <Link href="/" className="text-xs text-ink-muted hover:text-ink">
            ← 返回对话
          </Link>
        </div>

        {loadError ? (
          <div role="alert" className="mt-4 rounded-card border border-danger/30 bg-surface p-4 text-sm text-danger">
            读取个人设置失败：{loadError}
          </div>
        ) : null}

        <div className="mt-5 flex flex-col gap-4 lg:flex-row">
          <aside className="shrink-0 lg:w-[220px]">
            <label className="flex h-9 items-center gap-2 rounded-control border border-line bg-surface px-3 text-xs text-ink-muted">
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" className="h-3.5 w-3.5 shrink-0" aria-hidden="true">
                <circle cx="7" cy="7" r="4.2" />
                <path d="M10.2 10.2L13.5 13.5" />
              </svg>
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索设置项"
                aria-label="搜索设置项"
                className="min-w-0 flex-1 bg-transparent text-xs text-ink outline-none placeholder:text-ink-muted"
              />
            </label>
            <nav role="tablist" aria-label="设置分类" className="mt-3 space-y-0.5">
              {visibleSections.map((section) => {
                const selected = section.id === active;
                return (
                  <button
                    key={section.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setActive(section.id)}
                    className={`block w-full rounded-control px-3 py-2 text-left text-sm transition-colors duration-150 ${
                      selected ? "bg-[#eceae6] font-medium text-ink" : "text-ink hover:bg-[#f1f0ed]"
                    }`}
                  >
                    <span className="block">{section.label}</span>
                    <span className="mt-0.5 block text-xs font-normal leading-relaxed text-ink-muted">
                      {section.description}
                    </span>
                  </button>
                );
              })}
              {visibleSections.length === 0 ? (
                <p className="px-3 py-2 text-xs text-ink-muted">没有匹配的设置项</p>
              ) : null}
            </nav>
          </aside>

          <section className="min-w-0 flex-1" role="tabpanel" aria-label={SECTIONS.find((section) => section.id === active)?.label}>
            {saveError ? (
              <div role="alert" className="mb-3 rounded-card border border-danger/30 bg-surface px-3 py-2 text-xs text-danger">
                {saveError}
              </div>
            ) : null}
            {prefs ? (
              <>
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="font-serif text-lg text-ink">
                    {SECTIONS.find((section) => section.id === active)?.label}
                  </h2>
                  {saving ? <span className="text-xs text-ink-muted">正在保存…</span> : null}
                </div>
                {sectionBody()}
              </>
            ) : !loadError ? (
              <div className="rounded-card border border-line bg-surface p-6 text-sm text-ink-muted">正在加载个人设置…</div>
            ) : null}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
