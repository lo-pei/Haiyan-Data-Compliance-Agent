"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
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
    desc: "上传隐私政策或数据协议，系统切分条款后执行内置规则集，输出可举证的风险清单并进入复核。",
    href: "/workbench",
    cta: "去上传文档",
    group: "all",
  },
  {
    key: "law",
    title: "法规检索与问答",
    desc: "检索三部法律 210 条条文；可基于语料发起多轮法规问答并留存会话。",
    href: "/law",
    cta: "去检索法规",
    group: "law",
  },
  {
    key: "product",
    title: "产品 / 平台合规审查",
    desc: "输入产品网址或粘贴页面正文，系统抓取取证、给出页面观测与隐私政策内容审查，并可由独立复核角色出意见。",
    href: "/product-review",
    cta: "发起产品审查",
    group: "workflow",
  },
  {
    key: "cross-border",
    title: "数据出境评估",
    desc: "按场景问卷判定应走安全评估 / 标准合同备案或认证 / 豁免哪条路径，并给出义务清单与缺项。",
    href: "/cross-border",
    cta: "填写出境问卷",
    group: "workflow",
  },
  {
    key: "dpia",
    title: "影响评估（DPIA）",
    desc: "按场景问卷作答，系统按选项分值给出风险等级与结论；支持基于上一版本再评估与差异对比。",
    href: "/dpia",
    cta: "新建评估",
    group: "workflow",
  },
  {
    key: "incidents",
    title: "安全事件",
    desc: "登记、分级与处置数据安全事件，跟踪响应过程与报告节点。",
    href: "/incidents",
    cta: "登记安全事件",
    group: "workflow",
  },
  {
    key: "remediation",
    title: "整改任务",
    desc: "登记或推进整改任务：五状态流转、会签、转派、附件与逾期提醒。",
    href: "/remediation",
    cta: "新建整改任务",
    group: "workflow",
  },
  {
    key: "deliveries",
    title: "通知投递",
    desc: "查看合规提醒、整改通知的邮件与站内投递记录，支持批量重投。",
    href: "/deliveries",
    cta: "查看通知投递",
    group: "workflow",
  },
  {
    key: "assets",
    title: "数据资产",
    desc: "维护数据源、数据资产与字段分类分级，查看敏感样例脱敏覆盖率。",
    href: "/assets",
    cta: "管理数据资产",
    group: "asset",
  },
  {
    key: "audit",
    title: "审计日志",
    desc: "查看登录、配置变更、审查与助手调用等审计事件，支持筛选与导出。",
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

  const options = OPTIONS.filter((item) => {
    if (item.group === "workflow") return canUseWorkflow;
    if (item.group === "law") return canAskLaw;
    if (item.group === "asset") return canReadAssets;
    return true;
  });

  return (
    <AppShell active="new">
      <h1 className="font-serif text-2xl text-ink">工作台</h1>

      <div className="mt-8 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {options.map((item) => (
          <Link
            key={item.key}
            href={item.href}
            className="group flex flex-col border border-line rounded-card shadow-card bg-surface px-5 py-5 transition-colors duration-150 hover:border-accent"
          >
            <h2 className="font-serif text-lg text-ink">{item.title}</h2>
            <p className="mt-2 flex-1 text-xs leading-relaxed text-ink-muted">
              {item.desc}
            </p>
            <span className="mt-4 text-xs text-accent underline underline-offset-4">
              {item.cta} →
            </span>
          </Link>
        ))}
      </div>
    </AppShell>
  );
}
