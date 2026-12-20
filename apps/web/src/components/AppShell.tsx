"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { clearSession, fetchMe, getUser, logout as signOut } from "@/lib/api";
import type { User } from "@/lib/types";

const NAV = [
  { key: "workbench", label: "工作台", href: "/" },
  { key: "law", label: "法规检索", href: "/law" },
  { key: "dpia", label: "影响评估", href: "/dpia" },
  { key: "product-review", label: "产品审查", href: "/product-review" },
  { key: "cross-border", label: "数据出境", href: "/cross-border" },
  { key: "incidents", label: "安全事件", href: "/incidents" },
  { key: "remediation", label: "整改闭环", href: "/remediation" },
  { key: "deliveries", label: "通知投递", href: "/deliveries" },
  { key: "rules", label: "规则库", href: null },
  { key: "assets", label: "数据资产", href: "/assets" },
  { key: "open-api", label: "开放接口", href: "/open-api" },
  { key: "audit", label: "审计日志", href: "/audit" },
  { key: "settings", label: "平台设置", href: "/settings" },
  { key: "users", label: "用户管理", href: "/users" },
] as const;

const ASSET_ROLES = ["platform_admin", "tenant_admin", "steward", "auditor"];
const WORKFLOW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor", "submitter"];
const LAW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor"];
const OPEN_API_ROLES = ["platform_admin", "tenant_admin", "auditor"];

export default function AppShell({
  active,
  children,
}: {
  active: string;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    const cached = getUser();
    setUser(cached);
    // 本地缓存缺失但 Cookie 仍有效时补一次，避免导航与用户名显示为空
    if (!cached) {
      void fetchMe()
        .then(setUser)
        .catch(() => undefined);
    }
    // 账号设置页保存显示名后，头部即时刷新
    const onUserUpdated = () => {
      const next = getUser();
      if (next) setUser(next);
    };
    window.addEventListener("idca:user-updated", onUserUpdated);
    return () => window.removeEventListener("idca:user-updated", onUserUpdated);
  }, []);

  // 报告设置只对租户/平台管理员展示；其余角色沿用只读页面，避免点进去就 403
  const canManage =
    Boolean(user?.is_superuser) ||
    (user?.roles ?? []).some(
      (role) => role === "tenant_admin" || role === "platform_admin",
    );
  const canReadAssets =
    Boolean(user?.is_superuser) ||
    (user?.roles ?? []).some((role) => ASSET_ROLES.includes(role));
  const roles = user?.roles ?? [];
  const canAskLaw = Boolean(user?.is_superuser) || roles.some((role) => LAW_ROLES.includes(role));
  const canUseWorkflow =
    Boolean(user?.is_superuser) || roles.some((role) => WORKFLOW_ROLES.includes(role));
  const canOpenApi =
    Boolean(user?.is_superuser) || roles.some((role) => OPEN_API_ROLES.includes(role));
  const nav = NAV.filter((item) => {
    if (item.key === "settings" || item.key === "users") return canManage;
    if (item.key === "assets") return canReadAssets;
    if (item.key === "open-api") return canOpenApi;
    if (item.key === "law") return canAskLaw;
    if (
      item.key === "dpia" ||
      item.key === "product-review" ||
      item.key === "cross-border" ||
      item.key === "incidents" ||
      item.key === "remediation" ||
      item.key === "deliveries"
    )
      return canUseWorkflow;
    return true;
  });

  async function logout() {
    await signOut();
    clearSession();
    router.replace("/login");
  }

  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between px-4 sm:px-6 lg:px-8 xl:px-12">
          <div className="flex items-baseline gap-3">
            <Link href="/" className="font-mono text-sm tracking-[0.18em] text-ink">
              IDCA
            </Link>
            <span className="text-line">/</span>
            <span className="font-serif text-[15px] text-ink">智能数据合规工作台</span>
          </div>
          <details className="relative">
            <summary className="flex cursor-pointer list-none items-center gap-1.5 rounded-control px-2.5 py-1.5 text-xs text-ink-muted hover:bg-accent-weak hover:text-ink">
              <span className="hidden max-w-[160px] truncate sm:inline">
                {user?.display_name || user?.email || "账号"}
              </span>
              <span aria-hidden="true">▾</span>
            </summary>
            <div className="absolute right-0 z-30 mt-2 w-60 rounded-card border border-line bg-surface p-1.5 shadow-card">
              <div className="border-b border-line px-2 pb-2 pt-1">
                <div className="truncate text-sm text-ink">
                  {user?.display_name || "—"}
                </div>
                <div className="truncate text-[11px] text-ink-muted">
                  {user?.email || ""}
                </div>
              </div>
              <Link
                href="/account"
                className="mt-1 block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak"
              >
                账号设置
              </Link>
              {canManage ? (
                <Link
                  href="/users"
                  className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak"
                >
                  用户管理
                </Link>
              ) : null}
              <button
                type="button"
                onClick={logout}
                className="block w-full rounded-control px-2 py-1.5 text-left text-xs text-danger hover:bg-accent-weak"
              >
                退出登录
              </button>
            </div>
          </details>
        </div>
      </header>

      <div className="mx-auto flex max-w-[1440px] flex-col gap-0 px-4 sm:px-6 lg:flex-row lg:px-8 xl:px-12">
        <nav className="flex shrink-0 gap-6 overflow-x-auto border-line py-3 lg:w-[232px] lg:flex-col lg:gap-1 lg:overflow-visible lg:border-r lg:py-8 lg:pr-6">
          {nav.map((item) =>
            item.href ? (
              <Link
                key={item.key}
                href={item.href}
                className={`flex shrink-0 items-center justify-between whitespace-nowrap py-2 text-sm ${
                  item.key === active
                    ? "text-ink lg:border-l-2 lg:border-accent lg:pl-3"
                    : "text-ink-muted hover:text-ink lg:pl-3"
                }`}
              >
                {item.label}
              </Link>
            ) : (
              <span
                key={item.key}
                className="flex shrink-0 items-center justify-between gap-2 whitespace-nowrap py-2 text-sm text-ink-muted lg:pl-3"
                title="尚未开放"
              >
                {item.label}
                <span className="hidden font-mono text-[11px] tracking-wider sm:inline">
                  未开放
                </span>
              </span>
            ),
          )}
        </nav>

        <main className="min-w-0 flex-1 py-8 lg:py-10 lg:pl-8">{children}</main>
      </div>
    </div>
  );
}
