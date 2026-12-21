"use client";

import AccountSettings from "@/components/AccountSettings";
import AppShell from "@/components/AppShell";

// 账号设置页（CR-357）：内容抽到 components/AccountSettings，同一组件也用于侧栏账号菜单的居中弹窗
export default function AccountPage() {
  return (
    <AppShell active="account">
      <AccountSettings />
    </AppShell>
  );
}