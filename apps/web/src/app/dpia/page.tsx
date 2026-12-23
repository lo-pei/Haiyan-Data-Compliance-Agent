"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  compareDpia,
  createDpia,
  downloadDpiaReport,
  getDpia,
  getUser,
  listDpia,
  getDpiaTemplate,
} from "@/lib/api";
import type { DpiaAssessment, DpiaCompare, DpiaTemplate } from "@/lib/types";

const PAGE_SIZE = 10;
const PAGE_SIZES = [10, 20, 50];
const WORKFLOW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor", "submitter"];
const RISK_LABEL: Record<string, string> = { high: "高风险", medium: "中风险", low: "低风险" };
const RISK_COLOR: Record<string, string> = {
  high: "text-danger",
  medium: "text-warn",
  low: "text-ink-muted",
};

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

/** 从地址栏读取页码与页大小；非法值回落默认，刷新与分享可还原。 */
function readDpiaListState(): { pageIndex: number; pageSize: number } {
  if (typeof window === "undefined") return { pageIndex: 0, pageSize: PAGE_SIZE };
  const params = new URLSearchParams(window.location.search);
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  return {
    pageIndex: Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
  };
}

export default function DpiaPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [template, setTemplate] = useState<DpiaTemplate | null>(null);
  const [title, setTitle] = useState("");
  const [scenario, setScenario] = useState("general");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const [items, setItems] = useState<DpiaAssessment[]>([]);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [loading, setLoading] = useState(true);
  // 地址栏恢复完成前不发列表请求，避免先拉默认视图再纠正
  const [listRestored, setListRestored] = useState(false);
  const [selected, setSelected] = useState<DpiaAssessment | null>(null);
  const [reporting, setReporting] = useState(false);
  // 再评估：以某次历史评估为上一版本，提交时带 previous_id
  const [reevaluateOf, setReevaluateOf] = useState<DpiaAssessment | null>(null);
  // 版本对比：当前评估 vs 上一版本（基准在前）
  const [comparison, setComparison] = useState<DpiaCompare | null>(null);
  const [comparing, setComparing] = useState(false);

  useEffect(() => {
    const user = getUser();
    setAllowed(
      Boolean(
        user &&
          (user.is_superuser || user.roles.some((role) => WORKFLOW_ROLES.includes(role))),
      ),
    );
  }, []);

  useEffect(() => {
    if (!allowed) return;
    void getDpiaTemplate()
      .then((data) => {
        setTemplate(data);
        setScenario(data.scenarios[0]?.code ?? "general");
      })
      .catch((err) =>
        setError(err instanceof ApiError ? err.message : "加载问卷模板失败"),
      );
  }, [allowed]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listDpia(pageSize, pageIndex * pageSize);
      setItems(page.items);
      setTotal(page.total);
      // 地址栏页码越界时钳到最后一页（无记录回第 1 页）
      const lastPage = Math.max(0, Math.ceil(page.total / pageSize) - 1);
      if (pageIndex > lastPage) setPageIndex(lastPage);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载评估记录失败");
    } finally {
      setLoading(false);
    }
  }, [pageIndex, pageSize]);

  // 挂载后先恢复地址栏页码与页大小，再放行首次请求
  useEffect(() => {
    const state = readDpiaListState();
    setPageIndex(state.pageIndex);
    setPageSize(state.pageSize);
    setListRestored(true);
  }, []);

  useEffect(() => {
    if (allowed && listRestored) void refresh();
  }, [allowed, listRestored, refresh]);

  // 页码与页大小非默认才写入地址栏，replaceState 不产生历史栈
  useEffect(() => {
    if (!listRestored) return;
    const params = new URLSearchParams();
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (pageIndex > 0) params.set("page", String(pageIndex + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [listRestored, pageSize, pageIndex]);

  const questions = useMemo(() => {
    if (!template) return [];
    const current = template.scenarios.find((item) => item.code === scenario);
    const index = new Map(template.questions.map((item) => [item.id, item]));
    return (current?.questions ?? [])
      .map((id) => index.get(id))
      .filter((item): item is NonNullable<typeof item> => Boolean(item));
  }, [template, scenario]);

  function changeScenario(code: string) {
    setScenario(code);
    const next = template?.scenarios.find((item) => item.code === code);
    const allowedIds = new Set(next?.questions ?? []);
    setAnswers((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([key]) => allowedIds.has(key))),
    );
  }

  async function submit() {
    if (title.trim().length === 0) {
      setError("请先填写评估标题。");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const created = await createDpia({
        title: title.trim(),
        scenario,
        answers,
        previous_id: reevaluateOf?.id,
      });
      setSelected(created);
      setComparison(null);
      setReevaluateOf(null);
      setPageIndex(0);
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "提交评估失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  async function openDetail(assessmentId: string) {
    try {
      setSelected(await getDpia(assessmentId));
      setComparison(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载评估详情失败");
    }
  }

  /** 以某次评估为上一版本：回填标题、场景与答案，提交时带 previous_id。 */
  function startReevaluate(item: DpiaAssessment) {
    setReevaluateOf(item);
    setTitle(item.title);
    setScenario(item.scenario);
    setAnswers({ ...item.answers });
    setError("");
  }

  /** 加载当前评估与上一版本的差异对比（基准为上一版本）。 */
  async function loadComparison(item: DpiaAssessment) {
    if (!item.previous_id) return;
    setComparing(true);
    try {
      setComparison(await compareDpia(item.previous_id, item.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载版本对比失败");
    } finally {
      setComparing(false);
    }
  }

  async function exportReport(item: DpiaAssessment, format: "md" | "docx" | "pdf") {
    setReporting(true);
    try {
      await downloadDpiaReport(item.id, item.title, format);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出报告失败");
    } finally {
      setReporting(false);
    }
  }

  const pageCount = Math.max(1, Math.ceil(total / pageSize));

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setPageJumpDraft("");
  }

  return (
    <AppShell active="dpia">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">个人信息保护影响评估</h1>
        </div>
        <div className="font-mono text-xs text-ink-muted">
          {template ? `问卷版本 ${template.version}` : ""}
        </div>
      </div>

      {allowed === false ? (
        <div className="mt-10 border border-line rounded-card shadow-card bg-surface px-6 py-12 text-center">
          <p className="text-sm text-ink">当前角色无权使用影响评估</p>
          <p className="mt-2 text-xs text-ink-muted">
            影响评估对合规专员、业务提交人与管理员开放，请联系管理员调整角色。
          </p>
        </div>
      ) : (
        <div className="mt-8 grid gap-8 lg:grid-cols-[1.15fr_0.85fr]">
          <section className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
            <div className="flex items-center justify-between border-b border-line pb-2">
              <h2 className="font-serif text-lg text-ink">
                {reevaluateOf ? `再评估（基于 v${reevaluateOf.version}）` : "新建评估"}
              </h2>
              <span className="text-xs text-ink-muted">必答项缺失可先存为草稿</span>
            </div>
            {reevaluateOf ? (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border border-line rounded-control px-3 py-2">
                <p className="text-xs leading-5 text-ink-muted">
                  以「{reevaluateOf.title}」v{reevaluateOf.version} 为上一版本；场景需保持一致，提交后生成
                  v{reevaluateOf.version + 1}。
                </p>
                <button
                  type="button"
                  onClick={() => setReevaluateOf(null)}
                  className="text-xs text-ink underline underline-offset-4 hover:text-accent"
                >
                  取消再评估
                </button>
              </div>
            ) : null}

            <div className="mt-4 flex flex-col gap-4">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                评估标题（必填）
                <input
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  maxLength={200}
                  placeholder="例如：体检数据用于健康管理的评估"
                  className="h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                评估场景
                <select
                  value={scenario}
                  onChange={(event) => changeScenario(event.target.value)}
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  {(template?.scenarios ?? []).map((item) => (
                    <option key={item.code} value={item.code}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <ol className="mt-6 flex flex-col gap-5">
              {questions.map((question, index) => (
                <li key={question.id} className="border-t border-line pt-4">
                  <p className="text-sm leading-6 text-ink">
                    <span className="mr-2 font-mono text-xs text-ink-muted">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    {question.text}
                    {question.required ? (
                      <span className="ml-2 text-xs text-ink-muted">必答</span>
                    ) : null}
                  </p>
                  <div className="mt-2 flex flex-col gap-2">
                    {question.options.map((option) => {
                      const checked = answers[question.id] === option.key;
                      return (
                        <label
                          key={option.key}
                          className={`flex cursor-pointer items-start gap-2 border px-3 py-2 text-xs leading-5 ${
                            checked
                              ? "border-ink text-ink"
                              : "border-line text-ink-muted hover:border-ink-muted"
                          }`}
                        >
                          <input
                            type="radio"
                            name={question.id}
                            checked={checked}
                            onChange={() =>
                              setAnswers((prev) => ({ ...prev, [question.id]: option.key }))
                            }
                            className="mt-0.5"
                          />
                          <span className="flex-1">{option.label}</span>
                          <span className="font-mono text-xs text-ink-muted">
                            +{option.score}
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </li>
              ))}
            </ol>

            {error ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {error}
              </p>
            ) : null}

            <div className="mt-5 flex items-center gap-4">
              <button
                type="button"
                onClick={() => void submit()}
                disabled={submitting || !template}
                className="h-11 border border-ink px-6 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
              >
                {submitting ? "正在生成…" : reevaluateOf ? "生成再评估" : "生成评估"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setAnswers({});
                  setTitle("");
                  setError("");
                  setReevaluateOf(null);
                }}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
              >
                清空
              </button>
            </div>
          </section>

          <section>
            {selected ? (
              <article className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="font-mono text-xs text-ink-muted">
                      {selected.scenario_name} · v{selected.version} ·{" "}
                      {formatTime(selected.created_at)}
                    </p>
                    <h2 className="mt-1 font-serif text-lg text-ink">{selected.title}</h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelected(null)}
                    className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                  >
                    关闭
                  </button>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-4">
                  <span className={`text-sm ${RISK_COLOR[selected.risk_level]}`}>
                    {RISK_LABEL[selected.risk_level]}
                  </span>
                  <span className="font-mono text-xs text-ink-muted">得分 {selected.score}</span>
                  <span className="font-mono text-xs text-ink-muted">
                    {selected.status === "completed" ? "已完成" : "草稿"}
                  </span>
                </div>
                <p className="mt-4 whitespace-pre-line border-t border-line pt-4 text-sm leading-7 text-ink">
                  {selected.conclusion}
                </p>
                <div className="mt-4 flex flex-wrap items-center gap-4">
                  <button
                    type="button"
                    onClick={() => void exportReport(selected, "md")}
                    disabled={reporting}
                    className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                  >
                    {reporting ? "正在导出…" : "导出评估报告（Markdown）"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void exportReport(selected, "docx")}
                    disabled={reporting}
                    className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                  >
                    导出 Word
                  </button>
                  <button
                    type="button"
                    onClick={() => void exportReport(selected, "pdf")}
                    disabled={reporting}
                    className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                  >
                    导出 PDF
                  </button>
                  {selected.previous_id ? (
                    <button
                      type="button"
                      onClick={() => void loadComparison(selected)}
                      disabled={comparing}
                      className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                    >
                      {comparing ? "正在对比…" : "与上一版本对比"}
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => startReevaluate(selected)}
                    className="text-xs text-ink underline underline-offset-4 hover:text-accent"
                  >
                    基于此版本再评估
                  </button>
                </div>
              </article>
            ) : null}

            {selected && comparison && comparison.target.id === selected.id ? (
              <div className="mt-4 border border-line rounded-card shadow-card bg-surface px-5 py-5">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="font-mono text-xs text-ink-muted">
                      版本对比 v{comparison.base.version} → v{comparison.target.version}
                    </p>
                    <p className="mt-1 text-sm text-ink">
                      得分 {comparison.base.score} → {comparison.target.score}
                      <span className="ml-2 font-mono text-xs text-ink-muted">
                        （{comparison.score_delta > 0 ? "+" : ""}
                        {comparison.score_delta}）
                      </span>
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setComparison(null)}
                    className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                  >
                    收起
                  </button>
                </div>
                <p className="mt-2 text-xs text-ink-muted">
                  {comparison.risk_changed
                    ? `风险等级 ${RISK_LABEL[comparison.base.risk_level]} → ${
                        RISK_LABEL[comparison.target.risk_level]
                      }（${comparison.risk_direction === "up" ? "上升" : "下降"}）`
                    : `风险等级不变（${RISK_LABEL[comparison.target.risk_level]}）`}
                </p>
                {comparison.changes.length === 0 ? (
                  <p className="mt-3 border-t border-line pt-3 text-xs text-ink-muted">
                    答项与上一版本一致（共 {comparison.unchanged} 项），得分未变化。
                  </p>
                ) : (
                  <>
                    <table className="mt-3 w-full border-t border-line text-left text-xs">
                      <thead>
                        <tr className="text-ink-muted">
                          <th className="py-2 pr-3 font-normal">问题</th>
                          <th className="py-2 pr-3 font-normal">v{comparison.base.version}</th>
                          <th className="py-2 font-normal">v{comparison.target.version}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {comparison.changes.map((change) => (
                          <tr key={change.id} className="border-t border-line align-top">
                            <td className="py-2 pr-3 leading-5 text-ink">{change.text}</td>
                            <td className="py-2 pr-3 leading-5 text-ink-muted">
                              {change.base_label}
                              <span className="ml-1 font-mono text-xs">
                                +{change.base_score}
                              </span>
                            </td>
                            <td className="py-2 leading-5 text-ink">
                              {change.target_label}
                              <span className="ml-1 font-mono text-xs text-ink-muted">
                                +{change.target_score}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <p className="mt-2 text-xs text-ink-muted">
                      另有 {comparison.unchanged} 项未变化。
                    </p>
                  </>
                )}
              </div>
            ) : null}

            <div className={`${selected ? "mt-6" : ""} flex items-center justify-between border-b border-line pb-2`}>
              <h2 className="font-serif text-lg text-ink">评估记录</h2>
              <span className="font-mono text-xs text-ink-muted">共 {total} 条</span>
            </div>

            {loading ? (
              <p className="py-8 text-xs text-ink-muted">正在加载…</p>
            ) : items.length === 0 ? (
              <div className="py-12 text-center">
                <p className="text-sm text-ink">还没有评估记录</p>
                <p className="mt-2 text-xs text-ink-muted">
                  在左侧填写标题与问卷后点击「生成评估」，结论会保存在这里。
                </p>
              </div>
            ) : (
              <ul className="mt-2">
                {items.map((item) => (
                  <li key={item.id} className="border-b border-line">
                    <button
                      type="button"
                      onClick={() => void openDetail(item.id)}
                      className="flex w-full flex-wrap items-baseline justify-between gap-2 py-3 text-left"
                    >
                      <span className="text-sm text-ink">{item.title}</span>
                      <span className="flex items-center gap-3">
                        <span className="font-mono text-xs text-ink-muted">
                          v{item.version}
                        </span>
                        <span className={`text-xs ${RISK_COLOR[item.risk_level]}`}>
                          {RISK_LABEL[item.risk_level]}
                        </span>
                        <span className="font-mono text-xs text-ink-muted">
                          {formatTime(item.created_at)}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {items.length > 0 ? (
              <div className="mt-3 flex items-center justify-between text-xs text-ink-muted">
                <button
                  type="button"
                  onClick={() => setPageIndex((index) => Math.max(0, index - 1))}
                  disabled={pageIndex === 0}
                  className="text-ink underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
                >
                  上一页
                </button>
                <span className="flex items-center gap-2 font-mono">
                  第 {pageIndex + 1} / {pageCount} 页
                  <label className="flex items-center gap-1 font-sans">
                    每页
                    <select
                      value={pageSize}
                      onChange={(event) => {
                        setPageSize(Number(event.target.value));
                        setPageIndex(0);
                      }}
                      className="h-8 border border-line rounded-control bg-surface px-1 text-xs text-ink outline-none focus:border-ink"
                    >
                      {PAGE_SIZES.map((size) => (
                        <option key={size} value={size}>
                          {size}
                        </option>
                      ))}
                    </select>
                    条
                  </label>
                  <span className="flex items-center gap-1 font-sans">
                    跳至
                    <input
                      value={pageJumpDraft}
                      onChange={(event) => setPageJumpDraft(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") jumpToPage();
                      }}
                      inputMode="numeric"
                      placeholder={String(pageIndex + 1)}
                      aria-label="跳转页码"
                      className="h-8 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                    />
                    <button
                      type="button"
                      onClick={jumpToPage}
                      className="text-ink underline underline-offset-4"
                    >
                      跳转
                    </button>
                  </span>
                </span>
                <button
                  type="button"
                  onClick={() => setPageIndex((index) => index + 1)}
                  disabled={(pageIndex + 1) * pageSize >= total}
                  className="text-ink underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
                >
                  下一页
                </button>
              </div>
            ) : null}
          </section>
        </div>
      )}
    </AppShell>
  );
}
