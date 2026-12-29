"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import DesktopWindowControls from "@/components/DesktopWindowControls";
import { fetchMe, login } from "@/lib/api";
import { requestHideToTray } from "@/lib/programLifecycle";

// 本地演示默认账号（可用 NEXT_PUBLIC_IDCA_DEFAULT_* 覆盖；生产部署应替换/移除）。
const DEFAULT_EMAIL =
  process.env.NEXT_PUBLIC_IDCA_DEFAULT_EMAIL || "admin@idca.local";
const DEFAULT_PASSWORD =
  process.env.NEXT_PUBLIC_IDCA_DEFAULT_PASSWORD || "Admin#12345";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState(DEFAULT_EMAIL);
  const [password, setPassword] = useState(DEFAULT_PASSWORD);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    // 记住上次登录的邮箱；Cookie 仍然有效时直接进工作台
    try {
      const last = window.localStorage.getItem("idca.lastEmail");
      if (last) setEmail(last);
    } catch {
      // 忽略本地存储不可用
    }
    void fetchMe()
      .then(() => router.replace("/"))
      .catch(() => undefined);
  }, [router]);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      await login(email, password);
      try {
        window.localStorage.setItem("idca.lastEmail", email.trim());
      } catch {
        // 忽略本地存储不可用
      }
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "登录失败");
      setPending(false);
    }
  }

  return (
    <main className="grid min-h-screen min-[880px]:grid-cols-[1.05fr_1fr]">
      <header className="app-drag-region fixed inset-x-0 top-0 z-50 flex h-8 items-center justify-end px-2 lg:px-3">
        <DesktopWindowControls onClose={requestHideToTray} />
      </header>
      <section className="hidden flex-col justify-between gap-12 border-r border-line bg-side px-10 py-12 min-[880px]:flex xl:px-16">
        <div className="flex items-center gap-2">
          <img src="/logo.svg" alt="" className="brand-logo h-6 w-auto shrink-0" />
          <span className="text-[18px] text-ink">海晏</span>
        </div>

        <div className="w-full max-w-[480px] self-center">
          <h1 className="font-serif text-[clamp(28px,2.6vw,40px)] leading-[1.4] text-accent">
            从合规结论
            <br />
            追溯到原文与法条
          </h1>
          <p className="mt-4 max-w-[400px] text-lg leading-relaxed text-ink-muted">
            审查隐私政策和数据协议，逐条复核风险，导出有据可查的审查报告。
          </p>
          <dl className="mt-10 border-t border-line text-sm">
            {[
              ["双通道审查", "结合规则检查与模型语义分析"],
              ["原文定位", "从风险清单跳转到相关条款"],
              ["本地部署", "支持私有化部署与国产模型"],
            ].map(([term, desc]) => (
              <div
                key={term}
                className="grid grid-cols-[5em_1fr] items-baseline gap-4 border-b border-ink/10 py-4"
              >
                <dt className="whitespace-nowrap text-accent">{term}</dt>
                <dd className="text-sm text-ink-muted">{desc}</dd>
              </div>
            ))}
          </dl>
        </div>

        <p className="font-mono text-xs text-ink-muted">
          海晏 · 智能数据合规工作台
        </p>
      </section>

      <section className="flex items-center justify-center bg-surface px-6 py-16">
        <div className="w-full max-w-[360px]">
          <div className="mb-8 flex items-center gap-2 min-[880px]:hidden">
            <img src="/logo.svg" className="brand-logo h-6 w-auto" alt="" />
            <h1 className="text-lg">海晏 · 智能数据合规工作台</h1>
          </div>

          <h2 className="text-2xl text-ink">登录</h2>
          <p className="mt-2 text-sm text-ink-muted">
            使用组织分配的账号，首次部署可用初始管理员账号。
          </p>

          <form onSubmit={onSubmit} className="mt-8 space-y-5">
            <div>
              <label htmlFor="email" className="block text-sm text-ink">
                邮箱
              </label>
              <input
                id="email"
                type="email"
                required
                autoComplete="username"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                className="mt-2 h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                placeholder="you@company.com"
              />
            </div>

            <div>
              <label htmlFor="password" className="block text-sm text-ink">
                密码
              </label>
              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className="mt-2 h-11 w-full border border-line rounded-control bg-surface px-3 pr-14 text-sm text-ink outline-none focus:border-ink"
                  placeholder="输入密码"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((value) => !value)}
                  aria-label={showPassword ? "隐藏密码" : "显示密码"}
                  className="absolute right-2 top-1/2 mt-1 -translate-y-1/2 rounded-control px-2 py-1 text-xs text-ink-muted hover:text-ink"
                >
                  {showPassword ? "隐藏" : "显示"}
                </button>
              </div>
            </div>

            {error ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {error}
              </p>
            ) : null}

            <button
              type="submit"
              disabled={pending}
              className="primary-action h-11 w-full disabled:opacity-40"
            >
              {pending ? "正在验证…" : "进入工作台"}
            </button>
          </form>

          <p className="mt-8 text-xs leading-relaxed text-ink-muted">
            登录会记入审计日志。连续失败 5 次将锁定账号。
          </p>
        </div>
      </section>
    </main>
  );
}
