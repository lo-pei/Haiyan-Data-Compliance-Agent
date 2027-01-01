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
// CR-20261227-004：若 3 秒内水合仍未接管（脚本报错/资源被拦截），兜底展开侧栏，避免永久 width:0。
const BOOT_SCRIPT = `(function(){var root=document.documentElement;var gutter=248;var restore=function(){if(root.dataset.sidebarReady==='true')return;root.dataset.sidebarBootCollapsed='0';root.dataset.sidebarCollapsed='false';root.style.setProperty('--sidebar-gutter',gutter+'px');root.dataset.sidebarReady='true';};window.setTimeout(restore,3000);try{var rawW=Number(localStorage.getItem('idca.sidebarWidth')||'248');var w=Number.isFinite(rawW)&&rawW>0?Math.min(420,Math.max(200,Math.round(rawW))):248;gutter=w;var collapsed=localStorage.getItem('idca.sidebarCollapsed')==='1';root.style.setProperty('--sidebar-gutter',(collapsed?0:w)+'px');root.dataset.sidebarBootCollapsed=collapsed?'1':'0';root.dataset.sidebarCollapsed=collapsed?'true':'false';root.dataset.sidebarResizing='false';root.dataset.sidebarReady='false';var raw=localStorage.getItem('idca.uiPrefs');if(raw){var p=JSON.parse(raw)||{};var mode=p.theme_mode||'system';var dark=mode==='dark'||(mode==='system'&&window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches);root.dataset.theme=dark?'dark':'light';root.dataset.accent='default';var fs=p.font_size||'md';root.dataset.fontSize=fs;var map={sm:'clamp(11px, 0.82vw, 12px)',md:'clamp(12px, 0.88vw, 12.5px)',lg:'clamp(12px, 0.92vw, 13px)',xl:'clamp(12.5px, 0.95vw, 13.5px)',xxl:'clamp(13px, 1vw, 14.5px)'};root.style.setProperty('--chat-font-size',map[fs]||map.md);var bm=p.background_mode||'default';var bc=p.background_color||'#ffffff';var bi=p.background_image||'';var bd=Number(p.background_dim);if(!Number.isFinite(bd))bd=55;root.dataset.appBg=bm;root.style.setProperty('--app-bg-color',bm==='color'?bc:'var(--paper)');root.style.setProperty('--app-bg-image',(bm==='image'&&bi)?'url("'+bi.replace(/"/g,'%22')+'")':'none');root.style.setProperty('--app-bg-dim',bm==='image'?String(Math.min(0.9,Math.max(0,bd/100))):'0');}window.setTimeout(restore,3000);}catch(e){restore();}})();`;

// 桌面软件版（Edge/Chrome app 窗口）标题栏配色：与页面白色系一致。
export const viewport: Viewport = {
  themeColor: "#f7f7f6",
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
      lang="zh-Hans-CN"
      data-idca-electron={isElectronWindow ? "true" : undefined}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: BOOT_SCRIPT }} />
        {/* 审核 #47：脚本被完全禁用时启动态永远不会解除，侧栏会停在 width:0；
            用 noscript 兜底按默认展开渲染，保证无 JS 环境也能看到完整布局。 */}
        <noscript>
          <style
            dangerouslySetInnerHTML={{
              __html:
                'html:not([data-sidebar-ready="true"]) aside[data-app-sidebar],' +
                'html:not([data-sidebar-ready="true"]) aside[data-app-sidebar]>div{' +
                'width:var(--sidebar-gutter,248px)!important;opacity:1!important;' +
                'pointer-events:auto!important;transform:none!important}',
            }}
          />
        </noscript>
      </head>
      <body>
        <AppSplash />
        {/* CR-395：关闭程序时对整个版面做「凝缩成黑点」动画；不参与路由切换。 */}
        <div id="idca-page-root">{children}</div>
      </body>
    </html>
  );
}
