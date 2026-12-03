"use client";

import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  getClassificationSettings,
  getReportSettings,
  updateClassificationSettings,
  updateReportSettings,
} from "@/lib/api";
import type {
  ClassificationCustomRule,
  ClassificationSettings,
  ReportSettings,
} from "@/lib/types";

const TEMPLATES = [
  { value: "standard", label: "标准报告" },
  { value: "executive", label: "管理层摘要" },
  { value: "audit", label: "监管举证报告" },
] as const;

type TemplateBrandingForm = {
  title: string;
  confidential: string;
};

type Form = {
  report_org_name: string;
  report_title: string;
  report_confidential: string;
  default_template: string;
  template_branding: Record<string, TemplateBrandingForm>;
};

const GLOBAL_DEFAULTS: Form = {
  report_org_name: "",
  report_title: "",
  report_confidential: "",
  default_template: "standard",
  template_branding: {},
};

function brandingForm(data: ReportSettings): Form {
  const templateBranding: Record<string, TemplateBrandingForm> = {};
  for (const item of TEMPLATES) {
    const saved = data.template_branding?.[item.value];
    templateBranding[item.value] = {
      title: saved?.title ?? "",
      confidential: saved?.confidential ?? "",
    };
  }
  return {
    report_org_name: data.report_org_name,
    report_title: data.report_title,
    report_confidential: data.report_confidential,
    default_template: data.default_template,
    template_branding: templateBranding,
  };
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

export default function ReportSettingsPage() {
  const [form, setForm] = useState<Form>(GLOBAL_DEFAULTS);
  const [saved, setSaved] = useState<ReportSettings | null>(null);
  const [matrixData, setMatrixData] = useState<ClassificationSettings | null>(null);
  const [matrix, setMatrix] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [matrixBusy, setMatrixBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [matrixNotice, setMatrixNotice] = useState("");
  const [matrixError, setMatrixError] = useState("");
  const [rulesText, setRulesText] = useState("[]");
  const [rulesBusy, setRulesBusy] = useState(false);
  const [rulesNotice, setRulesNotice] = useState("");
  const [rulesError, setRulesError] = useState("");

  const load = useCallback(async () => {
    try {
      const [report, classification] = await Promise.all([
        getReportSettings(),
        getClassificationSettings(),
      ]);
      setSaved(report);
      setForm(brandingForm(report));
      setMatrixData(classification);
      setMatrix(classification.matrix);
      setRulesText(JSON.stringify(classification.custom_rules ?? [], null, 2));
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取设置失败");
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
      setForm(brandingForm(data));
      setError("");
      setNotice("已保存，之后导出的报告按此配置生成抬头与默认模板");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  async function submitMatrix() {
    if (!matrix) return;
    setMatrixBusy(true);
    setMatrixNotice("");
    setMatrixError("");
    try {
      const data = await updateClassificationSettings(matrix);
      setMatrixData(data);
      setMatrix(data.matrix);
      setMatrixNotice(
        `已切换到「${data.name}」，之后导入或同步的字段按新矩阵识别`,
      );
    } catch (err) {
      setMatrixError(err instanceof ApiError ? err.message : "切换分级矩阵失败");
    } finally {
      setMatrixBusy(false);
    }
  }

  async function submitRules() {
    if (!matrixData) return;
    setRulesBusy(true);
    setRulesNotice("");
    setRulesError("");
    let parsed: unknown;
    try {
      parsed = JSON.parse(rulesText);
    } catch {
      setRulesError("规则不是合法 JSON，请检查括号与引号");
      setRulesBusy(false);
      return;
    }
    if (!Array.isArray(parsed)) {
      setRulesError("规则必须是 JSON 数组");
      setRulesBusy(false);
      return;
    }
    try {
      const data = await updateClassificationSettings(
        matrixData.matrix,
        parsed as ClassificationCustomRule[],
      );
      setMatrixData(data);
      setRulesText(JSON.stringify(data.custom_rules ?? [], null, 2));
      setRulesNotice(
        `已保存 ${data.custom_rules.length} 条自定义规则，之后导入或同步的字段优先按这些规则识别`,
      );
    } catch (err) {
      setRulesError(err instanceof ApiError ? err.message : "保存自定义规则失败");
    } finally {
      setRulesBusy(false);
    }
  }

  function setTemplateField(
    template: string,
    field: keyof TemplateBrandingForm,
    value: string,
  ) {
    setForm((current) => ({
      ...current,
      template_branding: {
        ...current.template_branding,
        [template]: {
          title: current.template_branding[template]?.title ?? "",
          confidential: current.template_branding[template]?.confidential ?? "",
          [field]: value,
        },
      },
    }));
  }

  const selectedMatrix =
    matrixData?.templates.find((item) => item.id === matrix) ?? null;

  return (
    <AppShell active="settings">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">平台设置</h1>
          <p className="mt-1 text-xs text-ink-muted">
            报告抬头与分级矩阵按租户生效；报告配置保存后立即对导出生效，矩阵切换后新导入或同步的字段按新口径识别。
          </p>
        </div>
        <p className="font-mono text-xs text-ink-muted">
          {saved?.updated_at
            ? `最近更新 ${formatTime(saved.updated_at)}`
            : "尚未自定义"}
        </p>
      </div>

      <section className="mt-6 max-w-[720px] border border-line bg-surface px-6 py-6">
        <h2 className="text-sm text-ink">报告抬头与模板</h2>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submit(form);
            }}
            className="mt-4 space-y-5"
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

            <div className="border-t border-line pt-5">
              <p className="text-xs text-ink-muted">分模板抬头（可选）</p>
              <p className="mt-1 text-[11px] leading-5 text-ink-muted">
                为单套模板设置标题或保密声明，留空则沿用上方的通用配置；机构名称三套模板共用。
              </p>
              <div className="mt-3 space-y-3">
                {TEMPLATES.map((item) => (
                  <fieldset key={item.value} className="border border-line px-4 py-3">
                    <legend className="px-1 text-xs text-ink-muted">{item.label}</legend>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <input
                        aria-label={`${item.label}标题`}
                        value={form.template_branding[item.value]?.title ?? ""}
                        onChange={(event) =>
                          setTemplateField(item.value, "title", event.target.value)
                        }
                        maxLength={120}
                        placeholder={`标题：${saved?.report_title || "个人信息保护合规审查报告"}`}
                        className="h-10 w-full border border-line bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
                      />
                      <input
                        aria-label={`${item.label}保密声明`}
                        value={form.template_branding[item.value]?.confidential ?? ""}
                        onChange={(event) =>
                          setTemplateField(item.value, "confidential", event.target.value)
                        }
                        maxLength={120}
                        placeholder={`保密声明：${saved?.report_confidential || "内部资料 · 请勿外传"}`}
                        className="h-10 w-full border border-line bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
                      />
                    </div>
                  </fieldset>
                ))}
              </div>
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

      <section className="mt-6 max-w-[720px] border border-line bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">分级矩阵</h2>
          <p className="font-mono text-[11px] text-ink-muted">
            {matrixData ? `当前版本 ${matrixData.version}` : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          字段级识别按所选矩阵执行。切换只影响之后的导入与同步；已有数据可对数据库源执行「全量同步」，
          CSV 源重新导入后按新矩阵刷新。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-4">
            <div>
              <label htmlFor="matrix" className="block text-xs text-ink-muted">
                识别矩阵
              </label>
              <select
                id="matrix"
                value={matrix}
                onChange={(event) => setMatrix(event.target.value)}
                className="mt-1.5 h-11 w-full border border-line bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              >
                {(matrixData?.templates ?? []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </div>

            {selectedMatrix ? (
              <div className="border border-line bg-paper px-4 py-3">
                <p className="text-xs text-ink">{selectedMatrix.name}</p>
                <p className="mt-1 text-xs leading-5 text-ink-muted">
                  {selectedMatrix.description}
                </p>
                <p className="mt-1 font-mono text-[11px] text-ink-muted">
                  {selectedMatrix.standard} · {selectedMatrix.rule_count} 条规则 · 版本{" "}
                  {selectedMatrix.version}
                </p>
              </div>
            ) : null}

            {matrixError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {matrixError}
              </p>
            ) : null}
            {matrixNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {matrixNotice}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={matrixBusy || !matrixData || matrix === matrixData.matrix}
                onClick={() => void submitMatrix()}
                className="h-9 border border-ink bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {matrixBusy ? "切换中…" : "保存矩阵"}
              </button>
              <span className="font-mono text-[11px] text-ink-muted">
                最近操作人 {matrixData?.updated_by || "—"}
              </span>
            </div>

            <div className="border-t border-line pt-4">
              <label htmlFor="custom-rules" className="block text-xs text-ink-muted">
                自定义识别规则（JSON 数组，最多 20 条）
              </label>
              <p className="mt-1 text-[11px] leading-5 text-ink-muted">
                每条按 <span className="font-mono">regex</span>（样例值）与{" "}
                <span className="font-mono">keywords</span>（字段名/注释）匹配，命中优先于内置规则；
                <span className="font-mono">level</span> 取 public / internal / personal /
                sensitive / unknown。
              </p>
              <p className="mt-1 break-all font-mono text-[11px] leading-5 text-ink-muted">
                {'示例：[{"id":"emp-no","name":"内部工号","category":"员工信息","level":"internal","regex":"","keywords":["工号"]}]'}
              </p>
              <textarea
                id="custom-rules"
                rows={8}
                value={rulesText}
                onChange={(event) => setRulesText(event.target.value)}
                spellCheck={false}
                className="mt-2 w-full border border-line bg-paper p-2 font-mono text-[12px] leading-5 text-ink outline-none focus:border-ink"
              />
              {rulesError ? (
                <p role="alert" className="mt-2 border-l-2 border-danger pl-3 text-xs text-danger">
                  {rulesError}
                </p>
              ) : null}
              {rulesNotice ? (
                <p role="status" className="mt-2 border-l-2 border-ok pl-3 text-xs text-ok">
                  {rulesNotice}
                </p>
              ) : null}
              <div className="mt-3 flex flex-wrap items-center gap-4">
                <button
                  type="button"
                  disabled={rulesBusy || !matrixData}
                  onClick={() => void submitRules()}
                  className="h-9 border border-line px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  {rulesBusy ? "保存中…" : "保存规则"}
                </button>
                <span className="text-[11px] text-ink-muted">
                  已保存 {matrixData?.custom_rules.length ?? 0} 条
                </span>
              </div>
            </div>
          </div>
        )}
      </section>
    </AppShell>
  );
}
