import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";

import AppSplash from "@/components/AppSplash";

import "./globals.css";

export const metadata: Metadata = {
  title: "海晏 · 智能数据合规",
  description: "把合规结论做成可举证的证据链",
  manifest: "/manifest.webmanifest",
};

// 首帧前应用本地缓存的侧栏宽度/收起状态与界面偏好，避免开机后二次重排（页面/对话框晃动）。
const BOOT_SCRIPT = `(function(){try{var root=document.documentElement;var rawW=Number(localStorage.getItem('idca.sidebarWidth')||'248');var w=Number.isFinite(rawW)&&rawW>0?Math.min(420,Math.max(200,Math.round(rawW))):248;var collapsed=localStorage.getItem('idca.sidebarCollapsed')==='1';root.style.setProperty('--sidebar-gutter',(collapsed?0:w)+'px');root.dataset.sidebarBootCollapsed=collapsed?'1':'0';root.dataset.sidebarCollapsed=collapsed?'true':'false';root.dataset.sidebarResizing='false';root.dataset.sidebarReady='false';var raw=localStorage.getItem('idca.uiPrefs');if(raw){var p=JSON.parse(raw)||{};var mode=p.theme_mode||'system';var dark=mode==='dark'||(mode==='system'&&window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches);root.dataset.theme=dark?'dark':'light';root.dataset.accent='default';var fs=p.font_size||'md';root.dataset.fontSize=fs;var map={sm:'clamp(11px, 0.82vw, 12px)',md:'clamp(12px, 0.88vw, 12.5px)',lg:'clamp(12px, 0.92vw, 13px)',xl:'clamp(12.5px, 0.95vw, 13.5px)',xxl:'clamp(13px, 1vw, 14.5px)'};root.style.setProperty('--chat-font-size',map[fs]||map.md);}}catch(e){}})();`;

// 桌面软件版（Edge/Chrome app 窗口）标题栏配色：与页面白色系一致。
export const viewport: Viewport = {
  themeColor: "#f7f6f4",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  let isElectronWindow = false;
  try {
    const cookieStore = await cookies();
    isElectronWindow = cookieStore.get("idca_electron")?.value === "1";
  } catch {
    // 静态渲染 / 极端环境下无 cookies()，按普通浏览器处理
  }
  return (
    <html
      lang="zh-CN"
      data-idca-electron={isElectronWindow ? "true" : undefined}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: BOOT_SCRIPT }} />
      </head>
      <body>
        <AppSplash />
        {/* CR-395：关闭程序时对整个版面做「凝缩成黑点」动画；不参与路由切换。 */}
        <div id="idca-page-root">{children}</div>
      </body>
    </html>
  );
}
