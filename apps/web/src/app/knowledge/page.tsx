"use client";

import KnowledgeExperience from "@/components/KnowledgeExperience";

// 知识库（CR-20261222-400 本地优先重构 + CR-444 模块化入口）：
// 进入先选择大模块（法律法规库 / 自定义知识库 / 全部知识库），再进入具体工作区。
export default function KnowledgePage() {
  return <KnowledgeExperience />;
}
