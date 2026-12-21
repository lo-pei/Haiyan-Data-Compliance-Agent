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
        {children}
      </body>
    </html>
  );
}
