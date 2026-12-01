"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { clearSession, getUser, logout as signOut } from "@/lib/api";
import type { User } from "@/lib/types";

const NAV = [
  { key: "workbench", label: "工作台", href: "/" },
  { key: "rules", label: "规则库", href: null },
  { key: "assets", label: "数据资产", href: null },
  { key: "audit", label: "审计日志", href: "/audit" },
] as const;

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
    setUser(getUser());
  }, []);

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
          <div className="flex items-center gap-4">
            <span className="hidden text-xs text-ink-muted sm:inline">
              {user?.display_name || user?.email || ""}
            </span>
            <button
              type="button"
              onClick={logout}
              className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
            >
              退出
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto flex max-w-[1440px] flex-col gap-0 px-4 sm:px-6 lg:flex-row lg:px-8 xl:px-12">
        <nav className="flex shrink-0 gap-6 overflow-x-auto border-line py-3 lg:w-[232px] lg:flex-col lg:gap-1 lg:overflow-visible lg:border-r lg:py-8 lg:pr-6">
          {NAV.map((item) =>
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
                className="flex shrink-0 items-center justify-between gap-2 whitespace-nowrap py-2 text-sm text-ink-muted/50 lg:pl-3"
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
