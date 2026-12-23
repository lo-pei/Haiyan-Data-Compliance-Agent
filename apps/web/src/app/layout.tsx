import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";

import AppSplash from "@/components/AppSplash";

import "./globals.css";

export const metadata: Metadata = {
  title: "海晏 · 智能数据合规",
  description: "把合规结论做成可举证的证据链",
  manifest: "/manifest.webmanifest",
};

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
    <html lang="zh-CN" data-idca-electron={isElectronWindow ? "true" : undefined}>
      <body>
        <AppSplash />
        {/* CR-395：关闭程序时对整个版面做「凝缩成黑点」动画；不参与路由切换。 */}
        <div id="idca-page-root">{children}</div>
      </body>
    </html>
  );
}
