import type { Metadata } from "next";

import AppSplash from "@/components/AppSplash";

import "./globals.css";

export const metadata: Metadata = {
  title: "IDCA · 智能数据合规",
  description: "把合规结论做成可举证的证据链",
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
