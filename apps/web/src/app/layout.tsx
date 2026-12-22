import type { Metadata, Viewport } from "next";

import AppSplash from "@/components/AppSplash";

import "./globals.css";

export const metadata: Metadata = {
  title: "IDCA · 智能数据合规",
  description: "把合规结论做成可举证的证据链",
  manifest: "/manifest.webmanifest",
};

// 桌面软件版（Edge/Chrome app 窗口）标题栏配色：与页面白色系一致。
export const viewport: Viewport = {
  themeColor: "#f7f6f4",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <AppSplash />
        {/* CR-395：关闭程序时对整个版面做「凝缩成黑点」动画；不参与路由切换。 */}
        <div id="idca-page-root">{children}</div>
      </body>
    </html>
  );
}
