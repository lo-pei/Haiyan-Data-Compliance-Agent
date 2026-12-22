"use client";

import AppShell from "@/components/AppShell";
import KnowledgeWorkspace from "@/components/KnowledgeWorkspace";

// 知识库（CR-20261222-383）：在文档库下新增的独立页面；随账号云端或仅本机文件夹。
export default function KnowledgePage() {
  return (
    <AppShell active="knowledge">
      <KnowledgeWorkspace />
    </AppShell>
  );
}
