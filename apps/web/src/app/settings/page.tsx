"use client";

import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import { ApiError, getReportSettings, updateReportSettings } from "@/lib/api";
import type { ReportSettings } from "@/lib/types";

const TEMPLATES = [
  { value: "standard", label: "标准报告" },
  { value: "executive", label: "管理层摘要" },
  { value: "audit", label: "监管举证报告" },
] as const;

type Form = {
  report_org_name: string;
  report_title: string;
  report_confidential: string;
  default_template: string;
};

const GLOBAL_DEFAULTS: Form = {
  report_org_name: "",
  report_title: "",
  report_confidential: "",
  default_template: "standard",
};

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

export default function ReportSettingsPage() {
  const [form, setForm] = useState<Form>(GLOBAL_DEFAULTS);
  const [saved, setSaved] = useState<ReportSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await getReportSettings();
      setSaved(data);
      setForm({
        report_org_name: data.report_org_name,
        report_title: data.report_title,
        report_confidential: data.report_confidential,
        default_template: data.default_template,
      });
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取报告设置失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function submit(next: Form) {
    setBusy(true);
    setNotice("");
    try {
      const data = await updateReportSettings(next);
      setSaved(data);
      setForm({
        report_org_name: data.report_org_name,
        report_title: data.report_title,
        report_confidential: data.report_confidential,
        default_template: data.default_template,
      });
      setError("");
      setNotice("已保存，之后导出的报告按此配置生成抬头与默认模板");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell active="settings">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">报告设置</h1>
          <p className="mt-1 text-xs text-ink-muted">
            抬头、标题、保密声明与默认模板按租户生效；留空表示沿用全局配置，保存后立即对导出生效。
          </p>
        </div>
        <p className="font-mono text-xs text-ink-muted">
          {saved?.updated_at
            ? `最近更新 ${formatTime(saved.updated_at)}`
            : "尚未自定义"}
        </p>
      </div>

      <section className="mt-6 max-w-[720px] border border-line bg-surface px-6 py-6">
        {loading ? (
          <p className="text-sm text-ink-muted">读取中…</p>
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submit(form);
            }}
            className="space-y-5"
          >
            <div>
              <label htmlFor="org" className="block text-xs text-ink-muted">
                机构名称
              </label>
              <input
                id="org"
                value={form.report_org_name}
                onChange={(event) => setForm({ ...form, report_org_name: event.target.value })}
                maxLength={120}
                placeholder={saved?.report_org_name || "IDCA 智能数据合规"}
                className="mt-1.5 h-11 w-full border border-line bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              />
            </div>

            <div>
              <label htmlFor="title" className="block text-xs text-ink-muted">
                报告标题
              </label>
              <input
                id="title"
                value={form.report_title}
                onChange={(event) => setForm({ ...form, report_title: event.target.value })}
                maxLength={120}
                placeholder={saved?.report_title || "个人信息保护合规审查报告"}
                className="mt-1.5 h-11 w-full border border-line bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              />
            </div>

            <div>
              <label htmlFor="confidential" className="block text-xs text-ink-muted">
                保密声明
              </label>
              <input
                id="confidential"
                value={form.report_confidential}
                onChange={(event) =>
                  setForm({ ...form, report_confidential: event.target.value })
                }
                maxLength={120}
                placeholder={saved?.report_confidential || "内部资料 · 请勿外传"}
                className="mt-1.5 h-11 w-full border border-line bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              />
            </div>

            <div>
              <label htmlFor="template" className="block text-xs text-ink-muted">
                默认报告模板
              </label>
              <select
                id="template"
                value={form.default_template}
                onChange={(event) => setForm({ ...form, default_template: event.target.value })}
                className="mt-1.5 h-11 w-full border border-line bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              >
                {TEMPLATES.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
              <p className="mt-1.5 text-xs text-ink-muted">
                导出时不指定模板时使用该默认值；页面上手动选择的模板优先。
              </p>
            </div>

            {error ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {error}
              </p>
            ) : null}
            {notice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {notice}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-4 pt-1">
              <button
                type="submit"
                disabled={busy}
                className="h-9 border border-ink bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {busy ? "保存中…" : "保存"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void submit(GLOBAL_DEFAULTS)}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                恢复全局默认
              </button>
            </div>
          </form>
        )}
      </section>

      <section className="mt-6 max-w-[720px] text-xs leading-6 text-ink-muted">
        <p>
          默认值来自部署配置 `IDCA_REPORT_ORG_NAME` / `IDCA_REPORT_TITLE` /
          `IDCA_REPORT_CONFIDENTIAL`。本页保存的是租户覆盖值，清空某项后回落到全局配置。
        </p>
        <p className="mt-2 font-mono text-[11px]">
          最近操作人 {saved?.updated_by || "—"}
        </p>
      </section>
    </AppShell>
  );
}
