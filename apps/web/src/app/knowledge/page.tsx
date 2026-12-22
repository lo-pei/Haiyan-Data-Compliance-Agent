"use client";

import AppShell from "@/components/AppShell";
import KnowledgeHub from "@/components/KnowledgeHub";

// 知识库（CR-20261222-400 本地优先重构）：一个总知识库 + 若干分知识库；默认保存在本机安装目录，
// 可按分知识库开启「同步云端」。旧 KnowledgeWorkspace（云端 / 浏览器文件夹双模式）保留但不在此渲染。
export default function KnowledgePage() {
  return (
    <AppShell active="knowledge">
      <KnowledgeHub />
    </AppShell>
  );
}
