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
      <section className="rise hidden flex-col justify-between border-r border-line px-10 py-12 min-[880px]:flex xl:px-16">
        <div className="flex items-center gap-2">
          <img src="/logo.svg" alt="" className="brand-logo h-4 w-auto shrink-0" />
          <span className="text-xs tracking-[0.18em] text-ink-muted">海晏</span>
        </div>

        <div className="max-w-[430px]">
          <h1 className="font-serif text-[26px] leading-[1.3] text-ink">
            把合规结论，
            <br />
            做成可举证的证据链
          </h1>
          <p className="mt-6 max-w-[400px] text-ink-muted">
            每一条风险都锚定原文位置与法条依据，可复核、可导出、可应对监管问询。
          </p>
          <dl className="mt-10 border-t border-line text-sm">
            {[
              ["规则与语义双通道", "确定性规则兜底，模型补语义盲区"],
              ["证据可回跳", "结论绑定条款偏移，点击即可定位原文"],
              ["数据不出域", "支持私有化部署与国产模型"],
            ].map(([term, desc], index) => (
              <div
                key={term}
                className="grid grid-cols-[auto_1fr_auto] items-baseline gap-4 border-b border-line py-3"
              >
                <dt className="whitespace-nowrap text-ink">{term}</dt>
                <dd className="text-xs text-ink-muted">{desc}</dd>
                <span className="font-mono text-xs text-ink-muted">
                  {String(index + 1).padStart(2, "0")}
                </span>
              </div>
            ))}
          </dl>
        </div>

        <p className="font-mono text-xs tracking-wider text-ink-muted">
          私有化部署 · 数据不出域
        </p>
      </section>

      <section className="flex items-center justify-center px-6 py-16">
        <div className="w-full max-w-[360px]">
        <div className="min-[880px]:hidden">
            <h1 className="font-serif text-2xl">智能数据合规工作台</h1>
          </div>

            <h2 className="font-serif text-xl text-ink min-[880px]:mt-0">登录</h2>
          <p className="mt-2 text-xs text-ink-muted">
            使用组织分配的账号。首次部署可用初始化管理员登录。
          </p>

          <form onSubmit={onSubmit} className="mt-8 space-y-5">
            <div>
              <label htmlFor="email" className="block text-xs text-ink-muted">
                邮箱
              </label>
              <input
                id="email"
                type="email"
                required
                autoComplete="username"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                className="mt-1.5 h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                placeholder="you@company.com"
              />
            </div>

            <div>
              <label htmlFor="password" className="block text-xs text-ink-muted">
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
                  className="mt-1.5 h-11 w-full border border-line rounded-control bg-surface px-3 pr-14 text-sm text-ink outline-none focus:border-ink"
                  placeholder="输入密码"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((value) => !value)}
                  aria-label={showPassword ? "隐藏密码" : "显示密码"}
                  className="absolute right-2 top-1/2 mt-[3px] -translate-y-1/2 rounded-control px-2 py-1 text-xs text-ink-muted hover:text-ink"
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
              className="h-11 w-full bg-accent rounded-control text-sm text-white transition-opacity duration-150 hover:opacity-90 disabled:opacity-40"
            >
              {pending ? "正在验证…" : "进入工作台"}
            </button>
          </form>

          <p className="mt-8 text-xs leading-relaxed text-ink-muted">
            登录行为会记录在当前租户的审计日志中。连续失败 5 次将锁定账号。
          </p>
        </div>
      </section>
    </main>
  );
}
