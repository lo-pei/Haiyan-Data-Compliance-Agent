"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  compareCrossBorder,
  createCrossBorder,
  downloadCrossBorderReport,
  getCrossBorder,
  getCrossBorderTemplate,
  listCrossBorder,
} from "@/lib/api";
import type {
  CrossBorderAssessment,
  CrossBorderCompare,
  CrossBorderObligation,
  CrossBorderQuestion,
  CrossBorderTemplate,
} from "@/lib/types";

const PAGE_SIZE = 10;
const PAGE_SIZES = [10, 20, 50];

const STATUS_LABEL: Record<string, string> = {
  done: "已完成",
  partial: "部分完成",
  missing: "缺失",
  todo: "待核对",
  na: "不适用",
};

const STATUS_COLOR: Record<string, string> = {
  done: "text-ok",
  partial: "text-warn",
  missing: "text-danger",
  todo: "text-ink-muted",
  na: "text-ink-muted",
};

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function obligationStatusLabel(item: CrossBorderObligation): string {
  if (!item.applicable) return "不适用";
  return STATUS_LABEL[item.status] ?? item.status;
}

const STATUS_VALUES = ["completed", "draft"];
const ROUTE_VALUES = [
  "security_assessment",
  "standard_contract_or_certification",
  "exempt",
  "boundary",
];

/** 从地址栏读取状态/路径筛选、页码与页大小；非法值回落默认，刷新与分享可还原。 */
function readCrossBorderListState(): {
  status: string;
  route: string;
  pageIndex: number;
  pageSize: number;
} {
  if (typeof window === "undefined") {
    return { status: "", route: "", pageIndex: 0, pageSize: PAGE_SIZE };
  }
  const params = new URLSearchParams(window.location.search);
  const status = params.get("status") ?? "";
  const route = params.get("route") ?? "";
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  return {
    status: STATUS_VALUES.includes(status) ? status : "",
    route: ROUTE_VALUES.includes(route) ? route : "",
    pageIndex: page,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
  };
}

export default function CrossBorderPage() {
  const [template, setTemplate] = useState<CrossBorderTemplate | null>(null);
  const [answers, setAnswers] = useState<Record<string, string | string[]>>({});
  const [title, setTitle] = useState("");
  const [items, setItems] = useState<CrossBorderAssessment[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [routeFilter, setRouteFilter] = useState("");
  // 地址栏恢复完成前不发列表请求，避免先拉默认视图再纠正
  const [listRestored, setListRestored] = useState(false);
  const [listLoading, setListLoading] = useState(true);
  const restoredOffsetRef = useRef(0);
  const restoredOnceRef = useRef(false);
  const [selected, setSelected] = useState<CrossBorderAssessment | null>(null);
  // 再评估：以某次历史评估为上一版本，提交时带 previous_id
  const [reevaluateOf, setReevaluateOf] = useState<CrossBorderAssessment | null>(null);
  // 版本对比：当前评估 vs 上一版本（基准在前）
  const [comparison, setComparison] = useState<CrossBorderCompare | null>(null);
  const [comparing, setComparing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadList = useCallback(
    async (nextOffset: number) => {
      try {
        const filters = {
          status: statusFilter || undefined,
          route: routeFilter || undefined,
        };
        const page = await listCrossBorder(pageSize, nextOffset, filters);
        // 地址栏页码越界时钳到最后一页（无记录回第 1 页）
        const lastOffset =
          Math.max(0, Math.ceil(page.total / pageSize) - 1) * pageSize;
        if (nextOffset > lastOffset) {
          const last = await listCrossBorder(pageSize, lastOffset, filters);
          setItems(last.items);
          setTotal(last.total);
          setOffset(lastOffset);
          return;
        }
        setItems(page.items);
        setTotal(page.total);
        setOffset(nextOffset);
        setError("");
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "读取出境评估列表失败");
      } finally {
        setListLoading(false);
      }
    },
    [statusFilter, routeFilter, pageSize],
  );

  useEffect(() => {
    void (async () => {
      try {
        const tpl = await getCrossBorderTemplate();
        setTemplate(tpl);
        const initial: Record<string, string | string[]> = {};
        for (const question of tpl.questions) {
          initial[question.id] = question.type === "multi" ? [] : "";
        }
        setAnswers(initial);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "加载问卷失败");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  // 挂载后先恢复地址栏筛选、页码与页大小，再发首次列表请求
  useEffect(() => {
    const state = readCrossBorderListState();
    setStatusFilter(state.status);
    setRouteFilter(state.route);
    setPageSize(state.pageSize);
    restoredOffsetRef.current = state.pageIndex * state.pageSize;
    setListRestored(true);
  }, []);

  // 恢复的页码只在首次加载使用；此后筛选变化回第 1 页重查
  useEffect(() => {
    if (!listRestored) return;
    const nextOffset = restoredOnceRef.current ? 0 : restoredOffsetRef.current;
    restoredOnceRef.current = true;
    void loadList(nextOffset);
  }, [listRestored, loadList]);

  useEffect(() => {
    if (!listRestored) return;
    const params = new URLSearchParams();
    if (statusFilter) params.set("status", statusFilter);
    if (routeFilter) params.set("route", routeFilter);
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (offset > 0) params.set("page", String(offset / pageSize + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [listRestored, statusFilter, routeFilter, offset, pageSize]);

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    const pageCount = Math.max(1, Math.ceil(total / pageSize));
    void loadList((Math.min(Math.max(target, 1), pageCount) - 1) * pageSize);
    setPageJumpDraft("");
  }

  function setSingle(questionId: string, value: string) {
    setAnswers((current) => ({ ...current, [questionId]: value }));
  }

  function toggleMulti(questionId: string, key: string) {
    setAnswers((current) => {
      const values = Array.isArray(current[questionId])
        ? (current[questionId] as string[])
        : [];
      const next = values.includes(key)
        ? values.filter((item) => item !== key)
        : [...values, key];
      return { ...current, [questionId]: next };
    });
  }

  async function submit() {
    if (!template) return;
    if (!title.trim()) {
      setError("请填写评估标题（例如「客户数据出境评估 2026Q4」）");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payloadAnswers: Record<string, string | string[]> = {};
      for (const question of template.questions) {
        const value = answers[question.id];
        if (Array.isArray(value)) {
          if (value.length > 0) payloadAnswers[question.id] = value;
        } else if (value && value.trim()) {
          payloadAnswers[question.id] = value.trim();
        }
      }
      const result = await createCrossBorder({
        title: title.trim(),
        answers: payloadAnswers,
        previous_id: reevaluateOf?.id,
      });
      setSelected(result);
      setComparison(null);
      setReevaluateOf(null);
      await loadList(0);
      setNotice(
        result.status === "completed"
          ? `判定完成：${result.route_label}`
          : "必答项未填完，已保存为草稿；补齐后可重新提交。",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "提交评估失败");
    } finally {
      setBusy(false);
    }
  }

  async function openDetail(assessmentId: string) {
    setError("");
    setNotice("");
    try {
      setSelected(await getCrossBorder(assessmentId));
      setComparison(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取评估失败");
    }
  }

  /** 以某次评估为上一版本：回填标题与答案，提交时带 previous_id。 */
  function startReevaluate(item: CrossBorderAssessment) {
    setReevaluateOf(item);
    setTitle(item.title);
    if (template) {
      const next: Record<string, string | string[]> = {};
      for (const question of template.questions) {
        const value = item.answers[question.id];
        next[question.id] =
          question.type === "multi"
            ? Array.isArray(value)
              ? [...value]
              : []
            : typeof value === "string"
              ? value
              : "";
      }
      setAnswers(next);
    }
    setComparison(null);
    setError("");
    setNotice("");
  }

  /** 加载当前评估与上一版本的差异对比（基准为上一版本）。 */
  async function loadComparison(item: CrossBorderAssessment) {
    if (!item.previous_id) return;
    setComparing(true);
    try {
      setComparison(await compareCrossBorder(item.previous_id, item.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载版本对比失败");
    } finally {
      setComparing(false);
    }
  }

  async function exportReport(format: "md" | "docx" | "pdf") {
    if (!selected) return;
    setExporting(format);
    setError("");
    try {
      await downloadCrossBorderReport(selected.id, selected.title, format);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出报告失败");
    } finally {
      setExporting("");
    }
  }

  function renderQuestion(question: CrossBorderQuestion) {
    const value = answers[question.id];
    if (question.type === "multi") {
      const checked = Array.isArray(value) ? value : [];
      return (
        <fieldset key={question.id} className="lg:col-span-2">
          <legend className="text-xs text-ink-muted">
            {question.text}
            {question.advice ? (
              <span className="ml-2 text-xs text-ink-muted/70">{question.advice}</span>
            ) : null}
          </legend>
          <div className="mt-2 space-y-1">
            {question.options.map((option) => (
              <label key={option.key} className="flex items-start gap-2 text-xs text-ink">
                <input
                  id={`cb-ex-${option.key}`}
                  type="checkbox"
                  checked={checked.includes(option.key)}
                  onChange={() => toggleMulti(question.id, option.key)}
                  className="mt-1 h-4 w-4 cursor-pointer accent-[var(--ink)]"
                />
                <span className="leading-6">{option.label}</span>
              </label>
            ))}
          </div>
        </fieldset>
      );
    }
    if (question.type === "text") {
      const textValue = typeof value === "string" ? value : "";
      const long = (question.max_length ?? 0) > 120;
      return (
        <div key={question.id} className={long ? "lg:col-span-2" : ""}>
          <label htmlFor={`cb-${question.id}`} className="text-xs text-ink-muted">
            {question.text}
            {question.required ? <span className="text-danger"> *</span> : null}
          </label>
          {long ? (
            <textarea
              id={`cb-${question.id}`}
              rows={2}
              value={textValue}
              maxLength={question.max_length ?? 500}
              onChange={(event) => setSingle(question.id, event.target.value)}
              className="mt-1 w-full border border-line rounded-control bg-surface p-2 text-xs leading-6 text-ink outline-none focus:border-ink"
            />
          ) : (
            <input
              id={`cb-${question.id}`}
              value={textValue}
              maxLength={question.max_length ?? 200}
              onChange={(event) => setSingle(question.id, event.target.value)}
              className="mt-1 h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
            />
          )}
        </div>
      );
    }
    const singleValue = typeof value === "string" ? value : "";
    return (
      <div key={question.id}>
        <label htmlFor={`cb-${question.id}`} className="text-xs text-ink-muted">
          {question.text}
          {question.required ? <span className="text-danger"> *</span> : null}
        </label>
        <select
          id={`cb-${question.id}`}
          value={singleValue}
          onChange={(event) => setSingle(question.id, event.target.value)}
          className="mt-1 h-11 w-full border border-line rounded-control bg-surface px-2 text-sm text-ink outline-none focus:border-ink"
        >
          <option value="">请选择</option>
          {question.options.map((option) => (
            <option key={option.key} value={option.key}>
              {option.label}
            </option>
          ))}
        </select>
        {question.advice ? (
          <p className="mt-1 text-xs leading-5 text-ink-muted/80">{question.advice}</p>
        ) : null}
      </div>
    );
  }

  return (
    <AppShell active="cross-border">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">企业数据出境合规评估</h1>
        </div>
        <p className="font-mono text-xs text-ink-muted">
          {template
            ? `问卷 ${template.questionnaire_version} · 规则 ${template.rule_version} · 共 ${total} 条评估`
            : `共 ${total} 条评估`}
        </p>
      </div>

      <section className="mt-6 border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <h2 className="text-sm text-ink">场景问卷</h2>
        {reevaluateOf ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border border-line rounded-control px-3 py-2">
            <p className="text-xs leading-5 text-ink-muted">
              以「{reevaluateOf.title}」v{reevaluateOf.version} 为上一版本，提交后生成
              v{reevaluateOf.version + 1}；答案已回填，可修改后重新判定。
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
        {loading || !template ? (
          <p className="py-8 text-xs text-ink-muted">正在加载问卷…</p>
        ) : (
          <>
            <div className="mt-4">
              <label htmlFor="cb-title" className="text-xs text-ink-muted">
                评估标题<span className="text-danger"> *</span>
              </label>
              <input
                id="cb-title"
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                placeholder="例如：客户数据出境评估 2026Q4"
                className="mt-1 h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink lg:w-2/3"
              />
            </div>
            <div className="mt-5 grid gap-4 lg:grid-cols-2">
              {template.questions.map((question) => renderQuestion(question))}
            </div>
            <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs leading-5 text-ink-muted">
                必答项未填完将保存为草稿（不给出确定路径）。豁免只免于三类申报程序，不免除告知、单独同意与影响评估义务。
              </p>
              <button
                type="button"
                onClick={() => void submit()}
                disabled={busy}
                className="h-11 border border-ink px-5 text-sm text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
              >
                {busy ? "判定中…" : reevaluateOf ? "生成再评估" : "提交评估"}
              </button>
            </div>
          </>
        )}
      </section>

      {error ? (
        <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
          {error}
        </p>
      ) : null}
      {notice ? (
        <p role="status" className="mt-4 border-l-2 border-ok pl-3 text-xs text-ok">
          {notice}
        </p>
      ) : null}

      <section className="mt-8">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-2">
          <h2 className="text-sm text-ink">评估记录</h2>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-ink-muted">
              状态
              <select
                value={statusFilter}
                onChange={(event) => {
                  setStatusFilter(event.target.value);
                  setOffset(0);
                }}
                className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
              >
                <option value="">全部</option>
                <option value="completed">已完成</option>
                <option value="draft">草稿</option>
              </select>
            </label>
            <label className="flex items-center gap-2 text-xs text-ink-muted">
              判定路径
              <select
                value={routeFilter}
                onChange={(event) => {
                  setRouteFilter(event.target.value);
                  setOffset(0);
                }}
                className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
              >
                <option value="">全部</option>
                <option value="security_assessment">安全评估</option>
                <option value="standard_contract_or_certification">
                  标准合同/认证
                </option>
                <option value="exempt">豁免</option>
                <option value="boundary">边界情形</option>
              </select>
            </label>
            <span className="text-xs text-ink-muted">按创建时间倒序</span>
          </div>
        </div>
        {loading || listLoading ? (
          <p className="py-10 text-xs text-ink-muted">正在加载…</p>
        ) : items.length === 0 ? (
          <div className="py-12 text-center">
            <p className="text-sm text-ink">
              {statusFilter || routeFilter
                ? "没有符合筛选条件的评估"
                : "还没有出境评估记录"}
            </p>
            <p className="mt-2 text-xs text-ink-muted">
              {statusFilter || routeFilter
                ? "调整状态或判定路径后重试，或把筛选改回「全部」。"
                : "填写上方问卷并提交后，判定路径、义务清单与报告会出现在这里。"}
            </p>
          </div>
        ) : (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line text-xs uppercase tracking-wider text-ink-muted">
                <th className="py-2 pr-4 font-normal">标题</th>
                <th className="hidden py-2 pr-4 font-normal sm:table-cell">判定路径</th>
                <th className="py-2 pr-4 font-normal">状态</th>
                <th className="hidden py-2 pr-4 font-normal lg:table-cell">创建时间</th>
                <th className="py-2 text-right font-normal">操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} className="border-b border-line align-middle">
                  <td className="py-3 pr-4">
                    <span className="block max-w-[36ch] truncate text-sm text-ink">
                      {item.title}
                    </span>
                    <span className="font-mono text-xs text-ink-muted">
                      规则 {item.rule_version} · v{item.version}
                    </span>
                  </td>
                  <td className="hidden py-3 pr-4 text-xs text-ink sm:table-cell">
                    {item.route_label || "—"}
                  </td>
                  <td className="py-3 pr-4 text-xs">
                    <span
                      className={
                        item.status === "completed" ? "text-ok" : "text-warn"
                      }
                    >
                      {item.status === "completed" ? "已完成" : "草稿"}
                    </span>
                  </td>
                  <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                    {formatTime(item.created_at)}
                  </td>
                  <td className="py-3 text-right">
                    <button
                      type="button"
                      onClick={() => void openDetail(item.id)}
                      className="text-xs text-accent underline underline-offset-4"
                    >
                      查看详情
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {items.length > 0 ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-ink-muted">
            <span className="flex items-center gap-2 font-mono">
              共 {total} 条
              <label className="flex items-center gap-1 font-sans">
                每页
                <select
                  value={pageSize}
                  onChange={(event) => {
                    setPageSize(Number(event.target.value));
                    setOffset(0);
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
            </span>
            <div className="flex items-center gap-4">
              <button
                type="button"
                onClick={() => void loadList(Math.max(0, offset - pageSize))}
                disabled={offset === 0}
                className="h-9 border border-line rounded-control px-3 disabled:opacity-40"
              >
                上一页
              </button>
              <span className="font-mono">
                第 {Math.floor(offset / pageSize) + 1} /{" "}
                {Math.max(1, Math.ceil(total / pageSize))} 页
              </span>
              <label className="flex items-center gap-1">
                跳至
                <input
                  value={pageJumpDraft}
                  onChange={(event) => setPageJumpDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") jumpToPage();
                  }}
                  inputMode="numeric"
                  placeholder={String(Math.floor(offset / pageSize) + 1)}
                  aria-label="跳转页码"
                  className="h-9 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                />
                <button
                  type="button"
                  onClick={jumpToPage}
                  className="text-ink underline underline-offset-4"
                >
                  跳转
                </button>
              </label>
              <button
                type="button"
                onClick={() => void loadList(offset + pageSize)}
                disabled={offset + pageSize >= total}
                className="h-9 border border-line rounded-control px-3 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </div>
        ) : null}
      </section>

      {selected ? (
        <section className="mt-10 border-t border-line pt-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h2 className="font-serif text-xl text-ink">{selected.title}</h2>
              <p className="mt-1 text-sm text-ink">{selected.route_label || "待补充必答项"}</p>
              <p className="mt-1 font-mono text-xs text-ink-muted">
                v{selected.version} · 问卷 {selected.questionnaire_version} · 规则{" "}
                {selected.rule_version} ·{" "}
                {selected.status === "completed" ? "已完成" : "草稿"}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void exportReport("md")}
                disabled={Boolean(exporting)}
                className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                {exporting === "md" ? "导出中…" : "导出 Markdown"}
              </button>
              <button
                type="button"
                onClick={() => void exportReport("docx")}
                disabled={Boolean(exporting)}
                className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                {exporting === "docx" ? "导出中…" : "导出 Word"}
              </button>
              <button
                type="button"
                onClick={() => void exportReport("pdf")}
                disabled={Boolean(exporting)}
                className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                {exporting === "pdf" ? "导出中…" : "导出 PDF"}
              </button>
              {selected.previous_id ? (
                <button
                  type="button"
                  onClick={() => void loadComparison(selected)}
                  disabled={comparing}
                  className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
                >
                  {comparing ? "正在对比…" : "与上一版本对比"}
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => startReevaluate(selected)}
                className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink"
              >
                基于此版本再评估
              </button>
            </div>
          </div>

          {selected && comparison && comparison.target.id === selected.id ? (
            <div className="mt-4 border border-line rounded-card shadow-card bg-surface px-4 py-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-mono text-xs text-ink-muted">
                    版本对比 v{comparison.base.version} → v{comparison.target.version}
                  </p>
                  <p className="mt-1 text-sm text-ink">
                    {comparison.route_changed
                      ? `判定路径 ${comparison.base.route_label || "待补充"} → ${
                          comparison.target.route_label || "待补充"
                        }`
                      : `判定路径不变（${comparison.target.route_label || "待补充"}）`}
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
              {comparison.changes.length === 0 ? (
                <p className="mt-3 border-t border-line pt-3 text-xs text-ink-muted">
                  答案与上一版本一致（共 {comparison.unchanged} 题）。
                </p>
              ) : (
                <>
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full border-collapse border-t border-line text-left text-xs">
                      <thead>
                        <tr className="text-xs text-ink-muted">
                          <th className="py-2 pr-3 font-normal">问题</th>
                          <th className="py-2 pr-3 font-normal">
                            v{comparison.base.version}
                          </th>
                          <th className="py-2 font-normal">
                            v{comparison.target.version}
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {comparison.changes.map((change) => (
                          <tr key={change.id} className="border-t border-line align-top">
                            <td className="py-2 pr-3 leading-5 text-ink">
                              {change.text}
                            </td>
                            <td className="py-2 pr-3 leading-5 text-ink-muted">
                              {change.base_value}
                            </td>
                            <td className="py-2 leading-5 text-ink">
                              {change.target_value}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <p className="mt-2 text-xs text-ink-muted">
                    另有 {comparison.unchanged} 题未变化；自填文本超过 80 字只显示前 80 字。
                  </p>
                </>
              )}
            </div>
          ) : null}

          {selected.missing.length > 0 ? (
            <div className="mt-4 border-l-2 border-warn pl-3">
              <p className="text-xs text-warn">待补充必答项（草稿不给出确定路径）</p>
              <ul className="mt-1 list-inside list-disc text-xs text-ink">
                {selected.missing.map((entry) => (
                  <li key={entry.id}>{entry.text}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {selected.boundary_notes.length > 0 ? (
            <div className="mt-4 border-l-2 border-warn pl-3">
              <p className="text-xs text-warn">边界与提示</p>
              <ul className="mt-1 space-y-1 text-xs leading-6 text-ink">
                {selected.boundary_notes.map((note) => (
                  <li key={note}>· {note}</li>
                ))}
              </ul>
            </div>
          ) : null}

          <div className="mt-6">
            <h3 className="text-xs uppercase tracking-wider text-ink-muted">义务清单</h3>
            <table className="mt-2 w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-line text-xs text-ink-muted">
                  <th className="py-2 pr-3 font-normal">义务</th>
                  <th className="hidden py-2 pr-3 font-normal sm:table-cell">性质</th>
                  <th className="py-2 pr-3 font-normal">状态</th>
                  <th className="py-2 font-normal">依据</th>
                </tr>
              </thead>
              <tbody>
                {selected.obligations.map((item) => (
                  <tr key={`${item.id}-${item.title}`} className="border-b border-line align-top">
                    <td className="py-2 pr-3 text-ink">
                      {item.title}
                      {item.advice ? (
                        <span className="mt-1 block text-xs leading-5 text-ink-muted">
                          {item.advice}
                        </span>
                      ) : null}
                    </td>
                    <td className="hidden py-2 pr-3 text-xs text-ink-muted sm:table-cell">
                      {item.kind === "recommended" ? "建议" : "法定义务"}
                    </td>
                    <td
                      className={`py-2 pr-3 ${
                        item.applicable
                          ? STATUS_COLOR[item.status] ?? "text-ink-muted"
                          : "text-ink-muted"
                      }`}
                    >
                      {obligationStatusLabel(item)}
                    </td>
                    <td className="py-2 text-xs text-ink-muted">
                      {item.citation?.law}
                      {item.citation?.article}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-muted">判定依据</h3>
              <ul className="mt-2 space-y-1 text-xs leading-6 text-ink">
                {selected.citations.map((citation) => (
                  <li key={citation.code}>
                    <span className="text-ink">
                      {citation.law}
                      {citation.article}
                    </span>
                    <span className="text-ink-muted">：{citation.note}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-muted">结论</h3>
              <pre className="mt-2 whitespace-pre-wrap font-sans text-xs leading-6 text-ink">
                {selected.conclusion}
              </pre>
            </div>
          </div>
        </section>
      ) : null}
    </AppShell>
  );
}