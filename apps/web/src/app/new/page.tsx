"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import LawImpactNoticeInbox from "@/components/LawImpactNoticeInbox";
import WorkbenchContinuePanel from "@/components/WorkbenchContinuePanel";
import { getUser } from "@/lib/api";
import type { User } from "@/lib/types";

const WORKFLOW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor", "submitter"];
const LAW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor"];
const ASSET_ROLES = ["platform_admin", "tenant_admin", "steward", "auditor"];

type TaskOption = {
  key: string;
  title: string;
  desc: string;
  href: string;
  cta: string;
  group: "workflow" | "law" | "asset" | "all";
};

const OPTIONS: TaskOption[] = [
  {
    key: "review",
    title: "文档合规审查",
    desc: "上传隐私政策或数据协议，逐条核对原文、风险与法律依据。",
    href: "/workbench",
    cta: "上传文档",
    group: "all",
  },
  {
    key: "law",
    title: "法规检索与问答",
    desc: "检索法规原文，围绕条文连续提问并保留会话。",
    href: "/law",
    cta: "检索法规",
    group: "law",
  },
  {
    key: "product",
    title: "产品与平台审查",
    desc: "提交网址或页面正文，检查隐私政策并交由复核人确认。",
    href: "/product-review",
    cta: "发起产品审查",
    group: "workflow",
  },
  {
    key: "cross-border",
    title: "数据出境评估",
    desc: "填写场景问卷，确认适用路径、应尽义务和缺失材料。",
    href: "/cross-border",
    cta: "填写出境问卷",
    group: "workflow",
  },
  {
    key: "dpia",
    title: "影响评估（DPIA）",
    desc: "评估个人信息处理风险，对照上次结论查看变化。",
    href: "/dpia",
    cta: "新建评估",
    group: "workflow",
  },
  {
    key: "incidents",
    title: "安全事件",
    desc: "登记事件、判定等级，跟踪处置进度和报告节点。",
    href: "/incidents",
    cta: "登记安全事件",
    group: "workflow",
  },
  {
    key: "remediation",
    title: "整改任务",
    desc: "分派整改任务，跟踪会签、附件及逾期提醒。",
    href: "/remediation",
    cta: "新建整改任务",
    group: "workflow",
  },
  {
    key: "deliveries",
    title: "通知投递",
    desc: "核对邮件和站内通知的投递记录，批量重投失败消息。",
    href: "/deliveries",
    cta: "查看通知投递",
    group: "workflow",
  },
  {
    key: "assets",
    title: "数据资产",
    desc: "管理数据源和字段分级，检查敏感样例的脱敏覆盖率。",
    href: "/assets",
    cta: "管理数据资产",
    group: "asset",
  },
  {
    key: "audit",
    title: "审计日志",
    desc: "筛选并导出登录、配置变更、文档审查和助手调用记录。",
    href: "/audit",
    cta: "查看审计日志",
    group: "all",
  },
];

export default function WorkbenchPage() {
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    setUser(getUser());
  }, []);

  const roles = user?.roles ?? [];
  const canUseWorkflow =
    Boolean(user?.is_superuser) ||
    roles.some((role) => WORKFLOW_ROLES.includes(role));
  const canAskLaw =
    Boolean(user?.is_superuser) || roles.some((role) => LAW_ROLES.includes(role));
  const canReadAssets =
    Boolean(user?.is_superuser) || roles.some((role) => ASSET_ROLES.includes(role));

  // 文档审查为所有角色共有的首项，其他入口按角色显示。
  const [review, ...options] = OPTIONS.filter((item) => {
    if (item.group === "workflow") return canUseWorkflow;
    if (item.group === "law") return canAskLaw;
    if (item.group === "asset") return canReadAssets;
    return true;
  });

  return (
    <AppShell active="new">
      <h1 className="font-serif text-2xl text-ink">工作台</h1>

      <WorkbenchContinuePanel />

      <LawImpactNoticeInbox />

      <div className="mt-6 grid gap-4 @container">
        <Link
          href={review.href}
          data-feature=""
          className="index-tab group flex flex-wrap items-center justify-between gap-5 rounded-card border border-line bg-surface p-5 transition-colors hover:border-accent/50 sm:p-6"
        >
          <div>
            <h2 className="text-xl text-accent">{review.title}</h2>
            <p className="mt-2 text-base leading-relaxed text-ink-muted">{review.desc}</p>
          </div>
          <span className="primary-action h-10 gap-2 px-4 group-hover:opacity-90">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="size-4">
              <path d="M8 10V2M4.5 5.5 8 2l3.5 3.5M2 10v3a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-3" />
            </svg>
            {review.cta}
          </span>
        </Link>
        <div className="grid overflow-hidden rounded-card border border-line bg-surface @min-[560px]:grid-cols-2 @min-[880px]:grid-cols-3">
          {options.map((item) => (
            <Link
              key={item.key}
              href={item.href}
              className="group flex flex-col border-b border-r border-line p-5 transition-colors hover:bg-accent-weak focus-visible:-outline-offset-2 sm:p-6"
            >
              <h2 className="text-lg text-ink">{item.title}</h2>
              <p className="mt-2 flex-1 text-sm leading-relaxed text-ink-muted">{item.desc}</p>
              <span className="mt-4 flex items-center gap-2 text-sm text-accent group-hover:underline group-hover:underline-offset-4">
                {item.cta}
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="size-4">
                  <path d="M2 8h12M9 3l5 5-5 5" />
                </svg>
              </span>
            </Link>
          ))}
        </div>
      </div>
    </AppShell>
  );
}
