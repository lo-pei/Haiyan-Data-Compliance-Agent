"use client";

import AppShell from "@/components/AppShell";
import DocLibrary from "@/components/DocLibrary";

// 文档库（CR-364）：以独立页面形式展示，树状浏览历史对话与项目产出文档
export default function LibraryPage() {
  return (
    <AppShell active="library">
      <DocLibrary />
    </AppShell>
  );
}