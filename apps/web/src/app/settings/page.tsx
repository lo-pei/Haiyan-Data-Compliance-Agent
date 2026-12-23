"use client";

import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  getApprovalGroups,
  getAttachmentLimits,
  getAttachmentUsage,
  getClassificationSettings,
  getIncidentEmailTemplate,
  getLawApprovers,
  getRemediationAlertRecipients,
  getRemediationApprovers,
  getRemediationEmailTemplates,
  getRemediationReopenApproval,
  getRemediationReopenLimit,
  getReportCover,
  getReportSettings,
  getReportWordLayout,
  listClassificationRuleVersions,
  previewClassificationRuleVersion,
  previewIncidentEmailTemplate,
  previewRemediationEmailTemplate,
  restoreClassificationRuleVersion,
  testClassificationRule,
  testIncidentEmailTemplate,
  testRemediationEmailTemplate,
  updateApprovalGroups,
  updateAttachmentLimits,
  updateClassificationSettings,
  updateIncidentEmailTemplate,
  updateLawApprovers,
  updateRemediationAlertRecipients,
  updateRemediationApprovers,
  updateRemediationEmailTemplates,
  updateRemediationReopenApproval,
  updateRemediationReopenLimit,
  updateReportCover,
  updateReportSettings,
  updateReportWordLayout,
} from "@/lib/api";
import type {
  ApprovalGroups,
  AttachmentLimits,
  AttachmentUsage,
  ClassificationCustomRule,
  ClassificationLevel,
  ClassificationRuleTestResult,
  ClassificationRuleVersion,
  ClassificationRestorePreview,
  ClassificationSettings,
  IncidentEmailTemplatePreview,
  IncidentEmailTemplateSettings,
  LawApprovers,
  RemediationAlertRecipients,
  RemediationApprovers,
  RemediationEmailTemplatePreview,
  RemediationEmailTemplates,
  RemediationReopenApproval,
  RemediationReopenLimit,
  ReportCoverSettings,
  ReportSettings,
  ReportWordLayoutSettings,
} from "@/lib/types";

type ReopenApprovalChoice = "inherit" | "on" | "off";

function reopenApprovalChoiceOf(value: boolean | null): ReopenApprovalChoice {
  if (value === null) return "inherit";
  return value ? "on" : "off";
}

const EMAIL_TEMPLATE_EVENTS = [
  { value: "remediation_task_reminded", label: "到期提醒" },
  { value: "remediation_task_escalated", label: "逾期升级" },
  { value: "remediation_task_transferred", label: "任务转派" },
] as const;

type EmailTemplateForm = Record<string, { subject: string; body: string }>;

/** 生效模板（租户覆盖或内置默认）↔ 编辑表单。 */
function emailTemplateFormOf(data: RemediationEmailTemplates): EmailTemplateForm {
  const form: EmailTemplateForm = {};
  for (const { value } of EMAIL_TEMPLATE_EVENTS) {
    form[value] = {
      subject: data.effective[value]?.subject ?? "",
      body: data.effective[value]?.body ?? "",
    };
  }
  return form;
}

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

const RULE_LEVELS: { value: ClassificationLevel; label: string }[] = [
  { value: "public", label: "公开" },
  { value: "internal", label: "内部" },
  { value: "personal", label: "个人信息" },
  { value: "sensitive", label: "敏感个人信息" },
  { value: "unknown", label: "待确认" },
];

const RULE_ACTION_LABEL: Record<string, string> = {
  added: "新增",
  changed: "修改",
  removed: "删除",
};

const RULE_ACTION_STYLE: Record<string, string> = {
  added: "text-ok",
  changed: "text-ink",
  removed: "text-danger",
};

const RULE_SOURCE_LABEL: Record<string, string> = {
  custom: "自定义规则",
  builtin: "内置矩阵",
  default: "未命中",
};

const HISTORY_PAGE_SIZE = 10;

const APPROVER_SEVERITIES = [
  { value: "high", label: "高危" },
  { value: "medium", label: "中危" },
  { value: "low", label: "低危" },
] as const;

const RULE_INPUT =
  "mt-1 h-9 w-full border border-line bg-paper px-2 text-xs text-ink outline-none focus:border-ink";

type RuleForm = {
  id: string;
  name: string;
  category: string;
  level: ClassificationLevel;
  confidence: string;
  regex: string;
  keywordsText: string;
  enabled: boolean;
};

function ruleToForm(rule: ClassificationCustomRule): RuleForm {
  return {
    id: rule.id,
    name: rule.name,
    category: rule.category,
    level: rule.level,
    confidence: String(rule.confidence ?? 0.9),
    regex: rule.regex ?? "",
    keywordsText: (rule.keywords ?? []).join("、"),
    enabled: rule.enabled ?? true,
  };
}

function formToRule(form: RuleForm): ClassificationCustomRule {
  return {
    id: form.id.trim(),
    name: form.name.trim(),
    category: form.category.trim(),
    level: form.level,
    confidence: Number(form.confidence),
    regex: form.regex.trim(),
    keywords: form.keywordsText
      .split(/[,，、\s]+/)
      .map((item) => item.trim())
      .filter(Boolean),
    enabled: form.enabled,
  };
}

function blankRule(): RuleForm {
  return {
    id: "",
    name: "",
    category: "",
    level: "internal",
    confidence: "0.9",
    regex: "",
    keywordsText: "",
    enabled: true,
  };
}

function validateRules(forms: RuleForm[]): string {
  const ids = new Set<string>();
  for (const [index, form] of forms.entries()) {
    const label = `第 ${index + 1} 条规则`;
    const id = form.id.trim();
    if (!id) return `${label}：规则 ID 必填`;
    if (!/^[A-Za-z0-9_-]+$/.test(id)) {
      return `${label}：规则 ID 只能包含字母、数字、下划线与短横线`;
    }
    if (ids.has(id)) return `${label}：规则 ID「${id}」重复`;
    ids.add(id);
    if (!form.category.trim()) return `${label}：类别必填`;
    if (!form.regex.trim() && !form.keywordsText.trim()) {
      return `${label}：正则与关键词至少填写一项`;
    }
    if (form.regex.trim()) {
      try {
        new RegExp(form.regex);
      } catch {
        return `${label}：正则无法编译，请检查括号与转义`;
      }
    }
    const confidence = Number(form.confidence);
    if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
      return `${label}：置信度需在 0 到 1 之间`;
    }
  }
  return "";
}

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

function limitsToText(value: number | null): string {
  return value === null ? "" : String(value);
}

/** 附件用量展示：字节转 MB（保留一位小数），小于 1 MB 时按 KB。 */
function formatUsageBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

/** 留空（null）= 跟随全局；非法输入返回 undefined，由调用方提示。 */
function parseLimitInput(text: string): number | null | undefined {
  const trimmed = text.trim();
  if (!trimmed) return null;
  if (!/^\d+$/.test(trimmed)) return undefined;
  return Number(trimmed);
}

/** 会签人与告警接收人共用：租户覆盖值 ↔ 按档位的逗号分隔文本。 */
function severityEmailsToText(data: {
  by_severity: Partial<Record<string, string[]>> | null;
}): Record<string, string> {
  const text: Record<string, string> = {};
  for (const item of APPROVER_SEVERITIES) {
    text[item.value] = (data.by_severity?.[item.value] ?? []).join(", ");
  }
  return text;
}

function splitApprovers(text: string): string[] {
  return text
    .split(/[,，、;\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

type ApprovalGroupRow = { name: string; members: string };

/** 生效的审批组 ↔ 编辑行；未配置时给一行空表单。 */
function approvalGroupRowsOf(data: ApprovalGroups): ApprovalGroupRow[] {
  const rows = data.effective_groups.map((group) => ({
    name: group.name,
    members: group.members.join(", "),
  }));
  if (rows.length === 0) return [{ name: "", members: "" }];
  return rows;
}

type LawApproverRow = { code: string; emails: string };

/** 生效的法规会签人 ↔ 编辑行；默认组 "*" 排在最前。 */
function lawApproverRowsOf(data: LawApprovers): LawApproverRow[] {
  const rows = Object.entries(data.effective_by_law)
    .sort(([left], [right]) => {
      if (left === "*") return -1;
      if (right === "*") return 1;
      return left.localeCompare(right);
    })
    .map(([code, emails]) => ({ code, emails: emails.join(", ") }));
  if (rows.length === 0) return [{ code: "*", emails: "" }];
  return rows;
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
  const [rules, setRules] = useState<RuleForm[]>([]);
  const [ruleHistory, setRuleHistory] = useState<ClassificationRuleVersion[]>([]);
  const [ruleHistoryTotal, setRuleHistoryTotal] = useState(0);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [rulesBusy, setRulesBusy] = useState(false);
  const [rulesNotice, setRulesNotice] = useState("");
  const [rulesError, setRulesError] = useState("");
  const [restoringVersion, setRestoringVersion] = useState(0);
  // 恢复预览：确认前展示当前规则与目标快照的差异
  const [restorePreview, setRestorePreview] =
    useState<ClassificationRestorePreview | null>(null);
  const [previewingVersion, setPreviewingVersion] = useState(0);
  const [testName, setTestName] = useState("");
  const [testComment, setTestComment] = useState("");
  const [testSample, setTestSample] = useState("");
  const [testResult, setTestResult] = useState<ClassificationRuleTestResult | null>(null);
  const [testBusy, setTestBusy] = useState(false);
  const [testError, setTestError] = useState("");
  const [limits, setLimits] = useState<AttachmentLimits | null>(null);
  const [attachmentUsage, setAttachmentUsage] = useState<AttachmentUsage | null>(null);
  const [quotaText, setQuotaText] = useState("");
  const [limitText, setLimitText] = useState("");
  const [limitsBusy, setLimitsBusy] = useState(false);
  const [limitsNotice, setLimitsNotice] = useState("");
  const [limitsError, setLimitsError] = useState("");
  const [reopenLimit, setReopenLimit] = useState<RemediationReopenLimit | null>(null);
  const [reopenLimitText, setReopenLimitText] = useState("");
  const [reopenLimitBusy, setReopenLimitBusy] = useState(false);
  const [reopenLimitNotice, setReopenLimitNotice] = useState("");
  const [reopenLimitError, setReopenLimitError] = useState("");
  const [reopenApproval, setReopenApproval] =
    useState<RemediationReopenApproval | null>(null);
  const [reopenApprovalChoice, setReopenApprovalChoice] =
    useState<ReopenApprovalChoice>("inherit");
  const [reopenApprovalBusy, setReopenApprovalBusy] = useState(false);
  const [reopenApprovalNotice, setReopenApprovalNotice] = useState("");
  const [reopenApprovalError, setReopenApprovalError] = useState("");
  const [approvers, setApprovers] = useState<RemediationApprovers | null>(null);
  const [approverText, setApproverText] = useState<Record<string, string>>({
    high: "",
    medium: "",
    low: "",
  });
  const [approversBusy, setApproversBusy] = useState(false);
  const [approversNotice, setApproversNotice] = useState("");
  const [approversError, setApproversError] = useState("");
  const [alertRecipients, setAlertRecipients] =
    useState<RemediationAlertRecipients | null>(null);
  const [alertRecipientText, setAlertRecipientText] = useState<
    Record<string, string>
  >({ high: "", medium: "", low: "" });
  const [alertRecipientsBusy, setAlertRecipientsBusy] = useState(false);
  const [alertRecipientsNotice, setAlertRecipientsNotice] = useState("");
  const [alertRecipientsError, setAlertRecipientsError] = useState("");
  const [emailTemplates, setEmailTemplates] =
    useState<RemediationEmailTemplates | null>(null);
  const [emailTemplateForm, setEmailTemplateForm] = useState<EmailTemplateForm>({});
  const [emailTemplatesBusy, setEmailTemplatesBusy] = useState(false);
  const [emailTemplatesNotice, setEmailTemplatesNotice] = useState("");
  const [emailTemplatesError, setEmailTemplatesError] = useState("");
  // 整改模板预览与测试发送：预览只保留最近一次事件结果
  const [emailTemplatePreview, setEmailTemplatePreview] = useState<
    ({ event: string } & RemediationEmailTemplatePreview) | null
  >(null);
  const [emailTemplatePreviewBusy, setEmailTemplatePreviewBusy] = useState("");
  const [emailTemplateTestEvent, setEmailTemplateTestEvent] = useState<string>(
    EMAIL_TEMPLATE_EVENTS[0].value,
  );
  const [emailTemplateTestTo, setEmailTemplateTestTo] = useState("");
  const [emailTemplateTestBusy, setEmailTemplateTestBusy] = useState(false);
  const [emailTemplateTestNotice, setEmailTemplateTestNotice] = useState("");
  const [emailTemplateTestError, setEmailTemplateTestError] = useState("");
  // 安全事件通知邮件模板：单模板覆盖，未配置时表单回填生效的默认模板
  const [incidentTemplate, setIncidentTemplate] =
    useState<IncidentEmailTemplateSettings | null>(null);
  const [incidentTemplateForm, setIncidentTemplateForm] = useState({
    subject: "",
    body: "",
  });
  const [incidentTemplateBusy, setIncidentTemplateBusy] = useState(false);
  const [incidentTemplateNotice, setIncidentTemplateNotice] = useState("");
  const [incidentTemplateError, setIncidentTemplateError] = useState("");
  // 模板测试发送：向指定邮箱发一封样例邮件，核对渲染效果
  const [incidentTestTo, setIncidentTestTo] = useState("");
  const [incidentTestBusy, setIncidentTestBusy] = useState(false);
  const [incidentTestNotice, setIncidentTestNotice] = useState("");
  const [incidentTestError, setIncidentTestError] = useState("");
  // 模板预览：用固定样例事件渲染当前草稿，不发送
  const [incidentPreview, setIncidentPreview] =
    useState<IncidentEmailTemplatePreview | null>(null);
  const [incidentPreviewBusy, setIncidentPreviewBusy] = useState(false);
  const [lawApprovers, setLawApprovers] = useState<LawApprovers | null>(null);
  const [lawApproverRows, setLawApproverRows] = useState<LawApproverRow[]>([
    { code: "*", emails: "" },
  ]);
  const [lawApproversBusy, setLawApproversBusy] = useState(false);
  const [lawApproversNotice, setLawApproversNotice] = useState("");
  const [lawApproversError, setLawApproversError] = useState("");
  const [approvalGroups, setApprovalGroups] = useState<ApprovalGroups | null>(null);
  const [approvalGroupRows, setApprovalGroupRows] = useState<ApprovalGroupRow[]>([
    { name: "", members: "" },
  ]);
  const [approvalGroupsBusy, setApprovalGroupsBusy] = useState(false);
  const [approvalGroupsNotice, setApprovalGroupsNotice] = useState("");
  const [approvalGroupsError, setApprovalGroupsError] = useState("");
  const [reportCover, setReportCover] = useState<ReportCoverSettings | null>(null);
  const [coverRecipient, setCoverRecipient] = useState("");
  const [coverNote, setCoverNote] = useState("");
  const [coverBusy, setCoverBusy] = useState(false);
  const [coverNotice, setCoverNotice] = useState("");
  const [coverError, setCoverError] = useState("");
  const [wordLayout, setWordLayout] = useState<ReportWordLayoutSettings | null>(null);
  const [wordLayoutChoice, setWordLayoutChoice] = useState("classic");
  const [wordLayoutBusy, setWordLayoutBusy] = useState(false);
  const [wordLayoutNotice, setWordLayoutNotice] = useState("");
  const [wordLayoutError, setWordLayoutError] = useState("");

  const load = useCallback(async () => {
    try {
      const [
        report,
        reportCoverData,
        wordLayoutData,
        classification,
        history,
        limitsData,
        reopenLimitData,
        reopenApprovalData,
        approversData,
        alertRecipientsData,
        emailTemplatesData,
        incidentTemplateData,
        lawApproversData,
        approvalGroupsData,
        attachmentUsageData,
      ] = await Promise.all([
        getReportSettings(),
        getReportCover(),
        getReportWordLayout(),
        getClassificationSettings(),
        listClassificationRuleVersions(HISTORY_PAGE_SIZE, 0).catch(() => null),
        getAttachmentLimits(),
        getRemediationReopenLimit(),
        getRemediationReopenApproval(),
        getRemediationApprovers(),
        getRemediationAlertRecipients(),
        getRemediationEmailTemplates(),
        getIncidentEmailTemplate(),
        getLawApprovers(),
        getApprovalGroups(),
        getAttachmentUsage().catch(() => null),
      ]);
      setSaved(report);
      setForm(brandingForm(report));
      setReportCover(reportCoverData);
      setCoverRecipient(reportCoverData.effective_cover.recipient);
      setCoverNote(reportCoverData.effective_cover.note);
      setWordLayout(wordLayoutData);
      setWordLayoutChoice(wordLayoutData.effective_layout);
      setMatrixData(classification);
      setMatrix(classification.matrix);
      setRules((classification.custom_rules ?? []).map(ruleToForm));
      setLimits(limitsData);
      setQuotaText(limitsToText(limitsData.quota_mb));
      setLimitText(limitsToText(limitsData.limit));
      setAttachmentUsage(attachmentUsageData);
      setReopenLimit(reopenLimitData);
      setReopenLimitText(limitsToText(reopenLimitData.limit));
      setReopenApproval(reopenApprovalData);
      setReopenApprovalChoice(reopenApprovalChoiceOf(reopenApprovalData.required));
      setApprovers(approversData);
      setApproverText(severityEmailsToText(approversData));
      setAlertRecipients(alertRecipientsData);
      setAlertRecipientText(severityEmailsToText(alertRecipientsData));
      setEmailTemplates(emailTemplatesData);
      setEmailTemplateForm(emailTemplateFormOf(emailTemplatesData));
      setIncidentTemplate(incidentTemplateData);
      const incidentDraft =
        incidentTemplateData.template ?? incidentTemplateData.effective;
      setIncidentTemplateForm({
        subject: incidentDraft.subject,
        body: incidentDraft.body,
      });
      setLawApprovers(lawApproversData);
      setLawApproverRows(lawApproverRowsOf(lawApproversData));
      setApprovalGroups(approvalGroupsData);
      setApprovalGroupRows(approvalGroupRowsOf(approvalGroupsData));
      if (history) {
        setRuleHistory(history.items);
        setRuleHistoryTotal(history.total);
      }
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

  async function submitLimits() {
    setLimitsNotice("");
    setLimitsError("");
    const quota = parseLimitInput(quotaText);
    const limit = parseLimitInput(limitText);
    if (quota === undefined || limit === undefined) {
      setLimitsError("上限需填写为非负整数；留空表示跟随全局，0 表示不限制");
      return;
    }
    setLimitsBusy(true);
    try {
      const data = await updateAttachmentLimits({ quota_mb: quota, limit });
      setLimits(data);
      setQuotaText(limitsToText(data.quota_mb));
      setLimitText(limitsToText(data.limit));
      void getAttachmentUsage().then(setAttachmentUsage).catch(() => undefined);
      setLimitsNotice("已保存，之后上传的整改附件按新生效值校验");
    } catch (err) {
      setLimitsError(err instanceof ApiError ? err.message : "保存附件上限失败");
    } finally {
      setLimitsBusy(false);
    }
  }

  async function clearLimits() {
    setLimitsNotice("");
    setLimitsError("");
    setQuotaText("");
    setLimitText("");
    setLimitsBusy(true);
    try {
      const data = await updateAttachmentLimits({ quota_mb: null, limit: null });
      setLimits(data);
      void getAttachmentUsage().then(setAttachmentUsage).catch(() => undefined);
      setLimitsNotice("已清空覆盖，附件上限回落部署全局配置");
    } catch (err) {
      setLimitsError(err instanceof ApiError ? err.message : "保存附件上限失败");
    } finally {
      setLimitsBusy(false);
    }
  }

  async function submitReopenLimit() {
    setReopenLimitNotice("");
    setReopenLimitError("");
    const limit = parseLimitInput(reopenLimitText);
    if (limit === undefined) {
      setReopenLimitError("上限需填写为非负整数；留空表示跟随全局，0 表示不限制");
      return;
    }
    if (limit !== null && limit > 100) {
      setReopenLimitError("重开次数上限最大为 100 次");
      return;
    }
    setReopenLimitBusy(true);
    try {
      const data = await updateRemediationReopenLimit({ limit });
      setReopenLimit(data);
      setReopenLimitText(limitsToText(data.limit));
      setReopenLimitNotice("已保存，重开已关闭任务时按新生效值校验");
    } catch (err) {
      setReopenLimitError(err instanceof ApiError ? err.message : "保存重开上限失败");
    } finally {
      setReopenLimitBusy(false);
    }
  }

  async function clearReopenLimit() {
    setReopenLimitNotice("");
    setReopenLimitError("");
    setReopenLimitText("");
    setReopenLimitBusy(true);
    try {
      const data = await updateRemediationReopenLimit({ limit: null });
      setReopenLimit(data);
      setReopenLimitNotice("已清空覆盖，重开次数上限回落部署全局配置");
    } catch (err) {
      setReopenLimitError(err instanceof ApiError ? err.message : "保存重开上限失败");
    } finally {
      setReopenLimitBusy(false);
    }
  }

  async function submitReopenApproval() {
    setReopenApprovalNotice("");
    setReopenApprovalError("");
    const required =
      reopenApprovalChoice === "inherit" ? null : reopenApprovalChoice === "on";
    setReopenApprovalBusy(true);
    try {
      const data = await updateRemediationReopenApproval({ required });
      setReopenApproval(data);
      setReopenApprovalChoice(reopenApprovalChoiceOf(data.required));
      setReopenApprovalNotice(
        required === null
          ? "已保存：跟随部署全局配置"
          : required
            ? "已保存：关闭任务重开需其他成员审批"
            : "已保存：关闭任务可直接重开",
      );
    } catch (err) {
      setReopenApprovalError(
        err instanceof ApiError ? err.message : "保存重开审批开关失败",
      );
    } finally {
      setReopenApprovalBusy(false);
    }
  }

  async function submitApprovers() {
    setApproversNotice("");
    setApproversError("");
    const max = approvers?.max_approvers ?? 10;
    const bySeverity: Record<string, string[]> = {};
    for (const item of APPROVER_SEVERITIES) {
      const emails = splitApprovers(approverText[item.value] ?? "");
      if (emails.length > max) {
        setApproversError(
          `${item.label}最多填写 ${max} 位会签人（当前 ${emails.length} 位）`,
        );
        return;
      }
      if (emails.length > 0) bySeverity[item.value] = emails;
    }
    if (Object.keys(bySeverity).length === 0) {
      setApproversError(
        "请至少为一个严重程度填写会签人；全部留空会关闭自动会签，如需回落全局配置请点击「清空覆盖」",
      );
      return;
    }
    setApproversBusy(true);
    try {
      const data = await updateRemediationApprovers({ by_severity: bySeverity });
      setApprovers(data);
      setApproverText(severityEmailsToText(data));
      setApproversNotice("已保存，之后创建的整改任务按租户配置自动带出会签人");
    } catch (err) {
      setApproversError(err instanceof ApiError ? err.message : "保存自动会签人失败");
    } finally {
      setApproversBusy(false);
    }
  }

  async function clearApprovers() {
    setApproversNotice("");
    setApproversError("");
    setApproversBusy(true);
    try {
      const data = await updateRemediationApprovers({ by_severity: null });
      setApprovers(data);
      setApproverText(severityEmailsToText(data));
      setApproversNotice("已清空覆盖，自动会签人回落部署全局配置");
    } catch (err) {
      setApproversError(err instanceof ApiError ? err.message : "清空自动会签人覆盖失败");
    } finally {
      setApproversBusy(false);
    }
  }

  async function submitLawApprovers() {
    setLawApproversNotice("");
    setLawApproversError("");
    const max = lawApprovers?.max_approvers ?? 10;
    const maxLaws = lawApprovers?.max_laws ?? 20;
    const byLaw: Record<string, string[]> = {};
    const seen = new Set<string>();
    for (const row of lawApproverRows) {
      const code = row.code.trim().toUpperCase();
      if (!code) {
        setLawApproversError("请填写法规代码；未命中法规的默认组使用 *");
        return;
      }
      if (seen.has(code)) {
        setLawApproversError(`法规 ${code} 重复配置，请合并为一行`);
        return;
      }
      const emails = splitApprovers(row.emails);
      if (emails.length > max) {
        setLawApproversError(
          `法规 ${code} 最多填写 ${max} 位会签人（当前 ${emails.length} 位）`,
        );
        return;
      }
      if (emails.length === 0) {
        setLawApproversError(`法规 ${code} 未填写会签人邮箱；不需要的法规请删除该行`);
        return;
      }
      seen.add(code);
      byLaw[code] = emails;
    }
    if (Object.keys(byLaw).length === 0) {
      setLawApproversError(
        "请至少填写一个法规的会签人；如需关闭自动带出请点击「清除覆盖」",
      );
      return;
    }
    if (Object.keys(byLaw).length > maxLaws) {
      setLawApproversError(`最多配置 ${maxLaws} 个法规的会签人`);
      return;
    }
    setLawApproversBusy(true);
    try {
      const data = await updateLawApprovers({ by_law: byLaw });
      setLawApprovers(data);
      setLawApproverRows(lawApproverRowsOf(data));
      setLawApproversNotice(
        "已保存，之后提交法规更新单未填会签人时按法规代码自动带出",
      );
    } catch (err) {
      setLawApproversError(err instanceof ApiError ? err.message : "保存法规会签人失败");
    } finally {
      setLawApproversBusy(false);
    }
  }

  async function clearLawApprovers() {
    setLawApproversNotice("");
    setLawApproversError("");
    setLawApproversBusy(true);
    try {
      const data = await updateLawApprovers({ by_law: null });
      setLawApprovers(data);
      setLawApproverRows(lawApproverRowsOf(data));
      setLawApproversNotice("已清除覆盖，提交法规更新单不再自动带出会签人");
    } catch (err) {
      setLawApproversError(err instanceof ApiError ? err.message : "清除法规会签人覆盖失败");
    } finally {
      setLawApproversBusy(false);
    }
  }

  async function submitApprovalGroups() {
    setApprovalGroupsNotice("");
    setApprovalGroupsError("");
    const maxGroups = approvalGroups?.max_groups ?? 20;
    const maxMembers = approvalGroups?.max_members ?? 10;
    const groups: { name: string; members: string[] }[] = [];
    const seen = new Set<string>();
    for (const row of approvalGroupRows) {
      const name = row.name.trim();
      if (!name) {
        setApprovalGroupsError("请填写审批组名称；不需要的组请删除该行");
        return;
      }
      if (seen.has(name.toLocaleLowerCase())) {
        setApprovalGroupsError(`审批组「${name}」重复配置，请合并为一组`);
        return;
      }
      const members = splitApprovers(row.members);
      if (members.length === 0) {
        setApprovalGroupsError(`审批组「${name}」至少需要一位成员`);
        return;
      }
      if (members.length > maxMembers) {
        setApprovalGroupsError(
          `审批组「${name}」最多填写 ${maxMembers} 位成员（当前 ${members.length} 位）`,
        );
        return;
      }
      seen.add(name.toLocaleLowerCase());
      groups.push({ name, members });
    }
    if (groups.length === 0) {
      setApprovalGroupsError("请至少配置一个审批组；如需清空请点击「清空审批组」");
      return;
    }
    if (groups.length > maxGroups) {
      setApprovalGroupsError(`最多配置 ${maxGroups} 个审批组`);
      return;
    }
    setApprovalGroupsBusy(true);
    try {
      const data = await updateApprovalGroups({ groups });
      setApprovalGroups(data);
      setApprovalGroupRows(approvalGroupRowsOf(data));
      setApprovalGroupsNotice(
        "已保存，创建法规更新单或整改任务时可从审批组整体带出会签人",
      );
    } catch (err) {
      setApprovalGroupsError(err instanceof ApiError ? err.message : "保存审批组失败");
    } finally {
      setApprovalGroupsBusy(false);
    }
  }

  async function clearApprovalGroups() {
    setApprovalGroupsNotice("");
    setApprovalGroupsError("");
    setApprovalGroupsBusy(true);
    try {
      const data = await updateApprovalGroups({ groups: null });
      setApprovalGroups(data);
      setApprovalGroupRows(approvalGroupRowsOf(data));
      setApprovalGroupsNotice("已清空审批组，创建单据时不再提供审批组选项");
    } catch (err) {
      setApprovalGroupsError(err instanceof ApiError ? err.message : "清空审批组失败");
    } finally {
      setApprovalGroupsBusy(false);
    }
  }

  async function submitReportCover() {
    setCoverNotice("");
    setCoverError("");
    setCoverBusy(true);
    try {
      const data = await updateReportCover({
        cover: {
          recipient: coverRecipient.trim(),
          note: coverNote.trim(),
        },
      });
      setReportCover(data);
      setCoverRecipient(data.effective_cover.recipient);
      setCoverNote(data.effective_cover.note);
      setCoverNotice(
        data.cover
          ? "已保存，之后导出的审查报告与 DPIA 报告封面按此文案生成"
          : "两项均为空，已清除封面附加文案",
      );
    } catch (err) {
      setCoverError(err instanceof ApiError ? err.message : "保存封面文案失败");
    } finally {
      setCoverBusy(false);
    }
  }

  async function clearReportCover() {
    setCoverNotice("");
    setCoverError("");
    setCoverBusy(true);
    try {
      const data = await updateReportCover({ cover: null });
      setReportCover(data);
      setCoverRecipient("");
      setCoverNote("");
      setCoverNotice("已清除封面附加文案，封面恢复默认布局");
    } catch (err) {
      setCoverError(err instanceof ApiError ? err.message : "清除封面文案失败");
    } finally {
      setCoverBusy(false);
    }
  }

  async function submitWordLayout() {
    setWordLayoutNotice("");
    setWordLayoutError("");
    setWordLayoutBusy(true);
    try {
      const data = await updateReportWordLayout({ layout: wordLayoutChoice });
      setWordLayout(data);
      setWordLayoutChoice(data.effective_layout);
      setWordLayoutNotice(
        "已保存，之后导出的 Word 报告按新版式生成；PDF 与 Markdown 不受影响",
      );
    } catch (err) {
      setWordLayoutError(err instanceof ApiError ? err.message : "保存 Word 版式失败");
    } finally {
      setWordLayoutBusy(false);
    }
  }

  async function submitAlertRecipients() {
    setAlertRecipientsNotice("");
    setAlertRecipientsError("");
    const max = alertRecipients?.max_recipients ?? 10;
    const bySeverity: Record<string, string[]> = {};
    for (const item of APPROVER_SEVERITIES) {
      const emails = splitApprovers(alertRecipientText[item.value] ?? "");
      if (emails.length > max) {
        setAlertRecipientsError(
          `${item.label}最多填写 ${max} 位接收人（当前 ${emails.length} 位）`,
        );
        return;
      }
      if (emails.length > 0) bySeverity[item.value] = emails;
    }
    if (Object.keys(bySeverity).length === 0) {
      setAlertRecipientsError(
        "请至少为一个严重程度填写接收人；全部留空会关闭该档通知，如需回落全局配置请点击「清空覆盖」",
      );
      return;
    }
    setAlertRecipientsBusy(true);
    try {
      const data = await updateRemediationAlertRecipients({
        by_severity: bySeverity,
      });
      setAlertRecipients(data);
      setAlertRecipientText(severityEmailsToText(data));
      setAlertRecipientsNotice("已保存，之后发出的整改通知按任务严重度使用租户接收人");
    } catch (err) {
      setAlertRecipientsError(
        err instanceof ApiError ? err.message : "保存告警接收人失败",
      );
    } finally {
      setAlertRecipientsBusy(false);
    }
  }

  async function clearAlertRecipients() {
    setAlertRecipientsNotice("");
    setAlertRecipientsError("");
    setAlertRecipientsBusy(true);
    try {
      const data = await updateRemediationAlertRecipients({ by_severity: null });
      setAlertRecipients(data);
      setAlertRecipientText(severityEmailsToText(data));
      setAlertRecipientsNotice("已清空覆盖，整改告警接收人回落部署全局配置");
    } catch (err) {
      setAlertRecipientsError(
        err instanceof ApiError ? err.message : "清空告警接收人覆盖失败",
      );
    } finally {
      setAlertRecipientsBusy(false);
    }
  }

  async function submitEmailTemplates() {
    setEmailTemplatesNotice("");
    setEmailTemplatesError("");
    setEmailTemplatePreview(null);
    const templates: Record<string, { subject: string; body: string }> = {};
    for (const item of EMAIL_TEMPLATE_EVENTS) {
      const entry = emailTemplateForm[item.value];
      const subject = entry?.subject.trim() ?? "";
      const body = entry?.body.trim() ?? "";
      if (!subject || !body) {
        setEmailTemplatesError(`${item.label}邮件模板的主题与正文不能为空`);
        return;
      }
      templates[item.value] = { subject, body };
    }
    setEmailTemplatesBusy(true);
    try {
      const data = await updateRemediationEmailTemplates({ templates });
      setEmailTemplates(data);
      setEmailTemplateForm(emailTemplateFormOf(data));
      setEmailTemplatesNotice("已保存，之后发出的整改通知邮件按租户模板渲染");
    } catch (err) {
      setEmailTemplatesError(
        err instanceof ApiError ? err.message : "保存邮件模板失败",
      );
    } finally {
      setEmailTemplatesBusy(false);
    }
  }

  async function clearEmailTemplates() {
    setEmailTemplatesNotice("");
    setEmailTemplatesError("");
    setEmailTemplatePreview(null);
    setEmailTemplatesBusy(true);
    try {
      const data = await updateRemediationEmailTemplates({ templates: null });
      setEmailTemplates(data);
      setEmailTemplateForm(emailTemplateFormOf(data));
      setEmailTemplatesNotice("已清空覆盖，整改通知邮件回落内置默认模板");
    } catch (err) {
      setEmailTemplatesError(
        err instanceof ApiError ? err.message : "清空邮件模板覆盖失败",
      );
    } finally {
      setEmailTemplatesBusy(false);
    }
  }

  /** 用固定样例任务渲染某个事件的模板草稿：只预览，不保存也不发送。 */
  async function previewEmailTemplate(event: string) {
    setEmailTemplatesNotice("");
    setEmailTemplatesError("");
    const entry = emailTemplateForm[event];
    const subject = entry?.subject.trim() ?? "";
    const body = entry?.body.trim() ?? "";
    const label =
      EMAIL_TEMPLATE_EVENTS.find((item) => item.value === event)?.label ?? event;
    if (!subject || !body) {
      setEmailTemplatesError(`${label}邮件模板的主题与正文不能为空`);
      return;
    }
    setEmailTemplatePreviewBusy(event);
    try {
      const data = await previewRemediationEmailTemplate({ event, subject, body });
      setEmailTemplatePreview({ event, ...data });
    } catch (err) {
      setEmailTemplatePreview(null);
      setEmailTemplatesError(
        err instanceof ApiError ? err.message : "预览邮件模板失败",
      );
    } finally {
      setEmailTemplatePreviewBusy("");
    }
  }

  /** 用当前生效模板向指定邮箱发送样例任务，核对真实邮件渲染。 */
  async function sendEmailTemplateTest() {
    setEmailTemplateTestNotice("");
    setEmailTemplateTestError("");
    const to = emailTemplateTestTo.trim();
    if (!to) {
      setEmailTemplateTestError("请填写测试收件人邮箱");
      return;
    }
    setEmailTemplateTestBusy(true);
    try {
      const result = await testRemediationEmailTemplate({
        event: emailTemplateTestEvent,
        to,
      });
      if (result.delivered) {
        setEmailTemplateTestNotice(`测试邮件已发送至 ${to}`);
      } else {
        setEmailTemplateTestError(
          `发送失败：${result.error || "SMTP 未配置或投递失败"}`,
        );
      }
    } catch (err) {
      setEmailTemplateTestError(
        err instanceof ApiError ? err.message : "测试发送失败",
      );
    } finally {
      setEmailTemplateTestBusy(false);
    }
  }

  async function submitIncidentTemplate() {
    setIncidentTemplateNotice("");
    setIncidentTemplateError("");
    setIncidentPreview(null);
    if (!incidentTemplateForm.subject.trim() || !incidentTemplateForm.body.trim()) {
      setIncidentTemplateError("事件通知邮件的主题与正文不能为空");
      return;
    }
    setIncidentTemplateBusy(true);
    try {
      const data = await updateIncidentEmailTemplate({
        template: {
          subject: incidentTemplateForm.subject.trim(),
          body: incidentTemplateForm.body,
        },
      });
      setIncidentTemplate(data);
      const draft = data.template ?? data.effective;
      setIncidentTemplateForm({ subject: draft.subject, body: draft.body });
      setIncidentTemplateNotice("已保存，之后发出的事件通知邮件按租户模板渲染");
    } catch (err) {
      setIncidentTemplateError(
        err instanceof ApiError ? err.message : "保存事件通知模板失败",
      );
    } finally {
      setIncidentTemplateBusy(false);
    }
  }

  async function clearIncidentTemplate() {
    setIncidentTemplateNotice("");
    setIncidentTemplateError("");
    setIncidentPreview(null);
    setIncidentTemplateBusy(true);
    try {
      const data = await updateIncidentEmailTemplate({ template: null });
      setIncidentTemplate(data);
      setIncidentTemplateForm({
        subject: data.effective.subject,
        body: data.effective.body,
      });
      setIncidentTemplateNotice("已清空覆盖，事件通知邮件回落内置默认模板");
    } catch (err) {
      setIncidentTemplateError(
        err instanceof ApiError ? err.message : "清空事件通知模板覆盖失败",
      );
    } finally {
      setIncidentTemplateBusy(false);
    }
  }

  async function sendIncidentTemplateTest() {
    setIncidentTestNotice("");
    setIncidentTestError("");
    const to = incidentTestTo.trim();
    if (!to) {
      setIncidentTestError("请填写测试收件人邮箱");
      return;
    }
    setIncidentTestBusy(true);
    try {
      const result = await testIncidentEmailTemplate(to);
      if (result.delivered) {
        setIncidentTestNotice(`测试邮件已发送至 ${to}`);
      } else {
        setIncidentTestError(
          `发送失败：${result.error || "SMTP 未配置或投递失败"}`,
        );
      }
    } catch (err) {
      setIncidentTestError(
        err instanceof ApiError ? err.message : "测试发送失败",
      );
    } finally {
      setIncidentTestBusy(false);
    }
  }

  /** 用固定样例事件渲染当前草稿：只预览，不保存也不发送。 */
  async function previewIncidentTemplate() {
    setIncidentTemplateNotice("");
    setIncidentTemplateError("");
    if (!incidentTemplateForm.subject.trim() || !incidentTemplateForm.body.trim()) {
      setIncidentTemplateError("事件通知邮件的主题与正文不能为空");
      return;
    }
    setIncidentPreviewBusy(true);
    try {
      setIncidentPreview(
        await previewIncidentEmailTemplate({
          subject: incidentTemplateForm.subject.trim(),
          body: incidentTemplateForm.body,
        }),
      );
    } catch (err) {
      setIncidentPreview(null);
      setIncidentTemplateError(
        err instanceof ApiError ? err.message : "预览事件通知模板失败",
      );
    } finally {
      setIncidentPreviewBusy(false);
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

  async function loadHistory(offset = 0, append = false) {
    setHistoryBusy(true);
    try {
      const page = await listClassificationRuleVersions(HISTORY_PAGE_SIZE, offset);
      setRuleHistory((current) => (append ? [...current, ...page.items] : page.items));
      setRuleHistoryTotal(page.total);
    } catch {
      // 历史只是辅助信息，读取失败不打断规则编辑，保留已展示的内容
    } finally {
      setHistoryBusy(false);
    }
  }

  function updateRule(index: number, patch: Partial<RuleForm>) {
    setRules((current) =>
      current.map((item, position) =>
        position === index ? { ...item, ...patch } : item,
      ),
    );
  }

  function removeRule(index: number) {
    setRules((current) => current.filter((_, position) => position !== index));
  }

  function addRule() {
    setRules((current) => (current.length >= 20 ? current : [...current, blankRule()]));
  }

  async function submitRules() {
    if (!matrixData) return;
    setRulesNotice("");
    setRulesError("");
    const message = validateRules(rules);
    if (message) {
      setRulesError(message);
      return;
    }
    setRulesBusy(true);
    try {
      const data = await updateClassificationSettings(
        matrixData.matrix,
        rules.map(formToRule),
      );
      setMatrixData(data);
      setRules((data.custom_rules ?? []).map(ruleToForm));
      setRulesNotice(
        `已保存 ${data.custom_rules.length} 条自定义规则，之后导入或同步的字段优先按这些规则识别`,
      );
      await loadHistory(0);
    } catch (err) {
      setRulesError(err instanceof ApiError ? err.message : "保存自定义规则失败");
    } finally {
      setRulesBusy(false);
    }
  }

  async function previewRuleVersion(version: number) {
    setPreviewingVersion(version);
    setRulesError("");
    setRulesNotice("");
    try {
      setRestorePreview(await previewClassificationRuleVersion(version));
    } catch (err) {
      setRestorePreview(null);
      setRulesError(err instanceof ApiError ? err.message : "加载恢复预览失败");
    } finally {
      setPreviewingVersion(0);
    }
  }

  async function restoreRuleVersion(version: number) {
    setRestoringVersion(version);
    setRulesNotice("");
    setRulesError("");
    try {
      const data = await restoreClassificationRuleVersion(version);
      setMatrixData(data);
      setRules((data.custom_rules ?? []).map(ruleToForm));
      setRestorePreview(null);
      setRulesNotice(`已恢复到第 ${version} 版；本次恢复会作为新的一版记入历史`);
      await loadHistory(0);
    } catch (err) {
      setRulesError(err instanceof ApiError ? err.message : "恢复规则版本失败");
    } finally {
      setRestoringVersion(0);
    }
  }

  async function runRuleTest() {
    if (!testName.trim()) {
      setTestError("请填写字段名");
      return;
    }
    setTestBusy(true);
    setTestError("");
    try {
      const data = await testClassificationRule({
        name: testName.trim(),
        comment: testComment.trim(),
        sample: testSample.trim(),
      });
      setTestResult(data);
    } catch (err) {
      setTestResult(null);
      setTestError(err instanceof ApiError ? err.message : "试跑失败");
    } finally {
      setTestBusy(false);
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
        </div>
        <p className="font-mono text-xs text-ink-muted">
          {saved?.updated_at
            ? `最近更新 ${formatTime(saved.updated_at)}`
            : "尚未自定义"}
        </p>
      </div>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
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
                className="mt-1.5 h-11 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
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
                className="mt-1.5 h-11 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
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
                className="mt-1.5 h-11 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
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
                className="mt-1.5 h-11 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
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
              <p className="mt-1 text-xs leading-5 text-ink-muted">
                为单套模板设置标题或保密声明，留空则沿用上方的通用配置；机构名称三套模板共用。
              </p>
              <div className="mt-3 space-y-3">
                {TEMPLATES.map((item) => (
                  <fieldset key={item.value} className="border border-line rounded-control px-4 py-3">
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
                        className="h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
                      />
                      <input
                        aria-label={`${item.label}保密声明`}
                        value={form.template_branding[item.value]?.confidential ?? ""}
                        onChange={(event) =>
                          setTemplateField(item.value, "confidential", event.target.value)
                        }
                        maxLength={120}
                        placeholder={`保密声明：${saved?.report_confidential || "内部资料 · 请勿外传"}`}
                        className="h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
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
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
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
        <p className="mt-2 font-mono text-xs">
          最近操作人 {saved?.updated_by || "—"}
        </p>
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">封面附加文案</h2>
          <p className="font-mono text-xs text-ink-muted">
            {reportCover
              ? reportCover.cover === null
                ? "未配置"
                : "租户配置"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          审查报告与 DPIA 报告的 Word / PDF 封面可增加一行「报送对象」与一段「附加说明」（如文号、用途说明），
          保存后立即对导出生效；留空则不显示。报送对象最多{" "}
          {reportCover?.max_recipient ?? 80} 字，附加说明最多{" "}
          {reportCover?.max_note ?? 300} 字，可分多行。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-3">
            <label className="block text-xs text-ink-muted">
              报送对象（可选，一行）
              <input
                aria-label="封面报送对象"
                value={coverRecipient}
                maxLength={reportCover?.max_recipient ?? 80}
                onChange={(event) => setCoverRecipient(event.target.value)}
                placeholder="如 报送：集团合规委员会"
                className="mt-1.5 h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="block text-xs text-ink-muted">
              附加说明（可选，可多行）
              <textarea
                aria-label="封面附加说明"
                value={coverNote}
                maxLength={reportCover?.max_note ?? 300}
                onChange={(event) => setCoverNote(event.target.value)}
                rows={3}
                placeholder="如 本报告仅用于内部合规审查，未经授权不得对外提供。"
                className="mt-1.5 w-full border border-line rounded-control bg-paper px-3 py-2 text-sm text-ink outline-none focus:border-ink"
              />
            </label>
            <p className="font-mono text-xs leading-5 text-ink-muted">
              生效：
              {reportCover &&
              (reportCover.effective_cover.recipient ||
                reportCover.effective_cover.note)
                ? [
                    reportCover.effective_cover.recipient,
                    reportCover.effective_cover.note,
                  ]
                    .filter(Boolean)
                    .join("；")
                : "未配置（封面不显示附加文案）"}
            </p>
            {coverError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {coverError}
              </p>
            ) : null}
            {coverNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {coverNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={coverBusy}
                onClick={() => void submitReportCover()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {coverBusy ? "保存中…" : "保存封面文案"}
              </button>
              <button
                type="button"
                disabled={coverBusy}
                onClick={() => void clearReportCover()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空封面文案
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {reportCover?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">Word 报告版式</h2>
          <p className="font-mono text-xs text-ink-muted">
            {wordLayout
              ? wordLayout.layout === null
                ? "未配置"
                : "租户配置"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          审查报告与 DPIA 报告的 Word（DOCX）导出可使用不同版式，保存后立即对新导出生效；
          PDF 与 Markdown 不受影响。经典版式与历史导出外观一致。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-3">
            <div
              role="radiogroup"
              aria-label="Word 报告版式"
              className="grid gap-2 sm:grid-cols-3"
            >
              {(wordLayout?.options ?? []).map((option) => {
                const active = wordLayoutChoice === option.key;
                return (
                  <button
                    key={option.key}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => setWordLayoutChoice(option.key)}
                    className={
                      active
                        ? "border border-ink bg-paper px-3 py-3 text-left"
                        : "border border-line bg-paper px-3 py-3 text-left hover:border-ink/40"
                    }
                  >
                    <span className="block text-xs text-ink">{option.label}</span>
                    <span className="mt-1 block text-xs leading-4 text-ink-muted">
                      {option.description}
                    </span>
                  </button>
                );
              })}
            </div>
            <p className="font-mono text-xs leading-5 text-ink-muted">
              生效：
              {(wordLayout?.options ?? []).find(
                (option) => option.key === wordLayout?.effective_layout,
              )?.label ??
                wordLayout?.effective_layout ??
                "经典（默认）"}
            </p>
            {wordLayoutError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {wordLayoutError}
              </p>
            ) : null}
            {wordLayoutNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {wordLayoutNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={wordLayoutBusy}
                onClick={() => void submitWordLayout()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {wordLayoutBusy ? "保存中…" : "保存版式"}
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {wordLayout?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">附件存储上限</h2>
          <p className="font-mono text-xs text-ink-muted">
            {limits
              ? `生效：配额 ${
                  limits.effective_quota_mb > 0
                    ? `${limits.effective_quota_mb} MB`
                    : "不限制"
                } · 单任务 ${
                  limits.effective_limit > 0 ? `${limits.effective_limit} 个` : "不限制"
                }`
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          整改任务附件按租户累计计量。留空表示跟随部署全局配置，填 0 表示不限制；保存后立即对新上传生效。
        </p>
        {attachmentUsage ? (
          <p className="mt-1 font-mono text-xs text-ink-muted">
            当前已用 {formatUsageBytes(attachmentUsage.used_bytes)} · 附件{" "}
            {attachmentUsage.attachment_count} 个
            {attachmentUsage.quota_bytes
              ? ` · 配额占用 ${Math.round((attachmentUsage.usage_ratio ?? 0) * 100)}%`
              : ""}
          </p>
        ) : null}
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-xs text-ink-muted">
                租户总配额（MB）
                <input
                  aria-label="租户附件配额 MB"
                  value={quotaText}
                  inputMode="numeric"
                  onChange={(event) => setQuotaText(event.target.value)}
                  placeholder={
                    limits && limits.global_quota_mb > 0
                      ? `跟随全局（${limits.global_quota_mb} MB）`
                      : "跟随全局（不限制）"
                  }
                  className="mt-1.5 h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="block text-xs text-ink-muted">
                单个任务附件数量上限（个）
                <input
                  aria-label="单个任务附件数量上限"
                  value={limitText}
                  inputMode="numeric"
                  onChange={(event) => setLimitText(event.target.value)}
                  placeholder={
                    limits && limits.global_limit > 0
                      ? `跟随全局（${limits.global_limit} 个）`
                      : "跟随全局（不限制）"
                  }
                  className="mt-1.5 h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
                />
              </label>
            </div>
            {limitsError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {limitsError}
              </p>
            ) : null}
            {limitsNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {limitsNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={limitsBusy}
                onClick={() => void submitLimits()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {limitsBusy ? "保存中…" : "保存附件上限"}
              </button>
              <button
                type="button"
                disabled={limitsBusy}
                onClick={() => void clearLimits()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空覆盖（回落全局）
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {limits?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">重开次数上限</h2>
          <p className="font-mono text-xs text-ink-muted">
            {reopenLimit
              ? `生效：${
                  reopenLimit.effective_limit > 0
                    ? `每个任务最多重开 ${reopenLimit.effective_limit} 次`
                    : "不限制"
                }`
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          已关闭的整改任务可填写理由重开，本上限按任务累计重开次数校验。留空表示跟随部署全局配置，填 0
          表示不限制；修改后对重开操作立即生效。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-4">
            <label className="block max-w-[320px] text-xs text-ink-muted">
              单个任务重开次数上限（次）
              <input
                aria-label="整改任务重开次数上限"
                value={reopenLimitText}
                inputMode="numeric"
                onChange={(event) => setReopenLimitText(event.target.value)}
                placeholder={
                  reopenLimit && reopenLimit.global_limit > 0
                    ? `跟随全局（${reopenLimit.global_limit} 次）`
                    : "跟随全局（不限制）"
                }
                className="mt-1.5 h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              />
            </label>
            {reopenLimitError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {reopenLimitError}
              </p>
            ) : null}
            {reopenLimitNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {reopenLimitNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={reopenLimitBusy}
                onClick={() => void submitReopenLimit()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {reopenLimitBusy ? "保存中…" : "保存重开上限"}
              </button>
              <button
                type="button"
                disabled={reopenLimitBusy}
                onClick={() => void clearReopenLimit()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空覆盖（回落全局）
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {reopenLimit?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">重开审批</h2>
          <p className="font-mono text-xs text-ink-muted">
            {reopenApproval
              ? reopenApproval.required === null
                ? `跟随全局（${reopenApproval.global_required ? "需审批" : "直接重开"}）`
                : `租户覆盖：${reopenApproval.effective ? "需审批" : "直接重开"}`
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          开启后，重开已关闭的整改任务只登记待审批申请，需由其他成员审批通过后才真正重开并累计重开次数；申请人不能审批自己的申请。留空表示跟随部署全局配置，修改后对重开行为立即生效。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-4">
            <label className="block max-w-[320px] text-xs text-ink-muted">
              重开审批要求
              <select
                aria-label="整改任务重开审批要求"
                value={reopenApprovalChoice}
                onChange={(event) =>
                  setReopenApprovalChoice(event.target.value as ReopenApprovalChoice)
                }
                className="mt-1.5 h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              >
                <option value="inherit">
                  跟随全局（{reopenApproval?.global_required ? "需审批" : "直接重开"}）
                </option>
                <option value="on">开启：重开需他人审批</option>
                <option value="off">关闭：可直接重开</option>
              </select>
            </label>
            {reopenApprovalError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {reopenApprovalError}
              </p>
            ) : null}
            {reopenApprovalNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {reopenApprovalNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={reopenApprovalBusy}
                onClick={() => void submitReopenApproval()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {reopenApprovalBusy ? "保存中…" : "保存重开审批"}
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {reopenApproval?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">自动会签人</h2>
          <p className="font-mono text-xs text-ink-muted">
            {approvers
              ? approvers.by_severity === null
                ? "跟随部署全局配置"
                : "租户覆盖"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          创建整改任务且未手动指定会签人时，按严重程度自动带出。租户配置整表替换部署全局配置：留空的档位不会自动带出任何会签人；每档最多{" "}
          {approvers?.max_approvers ?? 10}{" "}
          位，多个邮箱用逗号或顿号分隔。保存只影响之后创建的任务。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-4">
            <div className="grid gap-3 sm:grid-cols-3">
              {APPROVER_SEVERITIES.map((item) => (
                <label key={item.value} className="block text-xs text-ink-muted">
                  {item.label}
                  <input
                    aria-label={`${item.label}自动会签人`}
                    value={approverText[item.value] ?? ""}
                    onChange={(event) =>
                      setApproverText((current) => ({
                        ...current,
                        [item.value]: event.target.value,
                      }))
                    }
                    placeholder={
                      approvers && approvers.global_by_severity[item.value].length > 0
                        ? `全局默认：${approvers.global_by_severity[item.value].join("、")}`
                        : "全局未配置；留空则不自动带出"
                    }
                    className="mt-1.5 h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
                  />
                </label>
              ))}
            </div>
            <p className="font-mono text-xs leading-5 text-ink-muted">
              生效：高危{" "}
              {approvers?.effective_by_severity.high.join("、") || "不自动带出"} · 中危{" "}
              {approvers?.effective_by_severity.medium.join("、") || "不自动带出"} · 低危{" "}
              {approvers?.effective_by_severity.low.join("、") || "不自动带出"}
            </p>
            {approversError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {approversError}
              </p>
            ) : null}
            {approversNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {approversNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={approversBusy}
                onClick={() => void submitApprovers()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {approversBusy ? "保存中…" : "保存会签人"}
              </button>
              <button
                type="button"
                disabled={approversBusy}
                onClick={() => void clearApprovers()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空覆盖（回落全局）
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {approvers?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">法规更新会签人</h2>
          <p className="font-mono text-xs text-ink-muted">
            {lawApprovers
              ? lawApprovers.by_law === null
                ? "未配置，不自动带出"
                : "租户覆盖"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          提交法规更新单且未手动指定会签人时，按法规代码自动带出；未命中的法规使用默认组（*）。每法规最多{" "}
          {lawApprovers?.max_approvers ?? 10} 位、最多{" "}
          {lawApprovers?.max_laws ?? 20}{" "}
          个法规代码，多个邮箱用逗号或顿号分隔。保存只影响之后提交的更新单，已提交的单据不变。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-3">
            {lawApproverRows.map((row, index) => (
              <div key={index} className="flex flex-wrap items-end gap-3">
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  法规代码
                  <input
                    aria-label={`法规代码 ${index + 1}`}
                    value={row.code}
                    maxLength={32}
                    onChange={(event) =>
                      setLawApproverRows((current) =>
                        current.map((item, position) =>
                          position === index
                            ? { ...item, code: event.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="如 PIPL；* 为默认组"
                    className="h-10 w-40 border border-line rounded-control bg-paper px-3 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <label className="flex flex-1 flex-col gap-1 text-xs text-ink-muted">
                  会签人邮箱（逗号分隔）
                  <input
                    aria-label={`法规会签人 ${index + 1}`}
                    value={row.emails}
                    onChange={(event) =>
                      setLawApproverRows((current) =>
                        current.map((item, position) =>
                          position === index
                            ? { ...item, emails: event.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="approver1@example.com, approver2@example.com"
                    className="h-10 w-full border border-line rounded-control bg-paper px-3 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <button
                  type="button"
                  onClick={() =>
                    setLawApproverRows((current) =>
                      current.filter((_, position) => position !== index),
                    )
                  }
                  className="h-10 text-xs text-ink-muted underline underline-offset-4 hover:text-danger"
                >
                  删除
                </button>
              </div>
            ))}
            <button
              type="button"
              disabled={lawApproverRows.length >= (lawApprovers?.max_laws ?? 20)}
              onClick={() =>
                setLawApproverRows((current) => [
                  ...current,
                  { code: "", emails: "" },
                ])
              }
              className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
            >
              新增法规
            </button>
            <p className="font-mono text-xs leading-5 text-ink-muted">
              生效：
              {Object.entries(lawApprovers?.effective_by_law ?? {})
                .map(([code, emails]) => `${code} → ${emails.join("、")}`)
                .join("；") || "不自动带出"}
            </p>
            {lawApproversError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {lawApproversError}
              </p>
            ) : null}
            {lawApproversNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {lawApproversNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={lawApproversBusy}
                onClick={() => void submitLawApprovers()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {lawApproversBusy ? "保存中…" : "保存法规会签人"}
              </button>
              <button
                type="button"
                disabled={lawApproversBusy}
                onClick={() => void clearLawApprovers()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清除覆盖
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {lawApprovers?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">审批组</h2>
          <p className="font-mono text-xs text-ink-muted">
            {approvalGroups
              ? approvalGroups.groups === null
                ? "未配置"
                : "租户配置"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          创建法规更新单或整改任务时可选择审批组，按组整体带出会签人；每组最多{" "}
          {approvalGroups?.max_members ?? 10} 位成员、最多{" "}
          {approvalGroups?.max_groups ?? 20}{" "}
          组，多个邮箱用逗号或顿号分隔。审批组只是模板，修改只影响之后创建的单据，已创建的单据不变。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-3">
            {approvalGroupRows.map((row, index) => (
              <div key={index} className="flex flex-wrap items-end gap-3">
                <label className="flex w-44 flex-col gap-1 text-xs text-ink-muted">
                  组名
                  <input
                    aria-label={`审批组名称 ${index + 1}`}
                    value={row.name}
                    maxLength={60}
                    onChange={(event) =>
                      setApprovalGroupRows((current) =>
                        current.map((item, position) =>
                          position === index
                            ? { ...item, name: event.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="如 法务会签组"
                    className="h-10 w-full border border-line rounded-control bg-paper px-3 text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <label className="flex flex-1 flex-col gap-1 text-xs text-ink-muted">
                  成员邮箱（逗号分隔）
                  <input
                    aria-label={`审批组成员 ${index + 1}`}
                    value={row.members}
                    onChange={(event) =>
                      setApprovalGroupRows((current) =>
                        current.map((item, position) =>
                          position === index
                            ? { ...item, members: event.target.value }
                            : item,
                        ),
                      )
                    }
                    placeholder="approver1@example.com, approver2@example.com"
                    className="h-10 w-full border border-line rounded-control bg-paper px-3 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <button
                  type="button"
                  onClick={() =>
                    setApprovalGroupRows((current) =>
                      current.filter((_, position) => position !== index),
                    )
                  }
                  className="h-10 text-xs text-ink-muted underline underline-offset-4 hover:text-danger"
                >
                  删除
                </button>
              </div>
            ))}
            <button
              type="button"
              disabled={approvalGroupRows.length >= (approvalGroups?.max_groups ?? 20)}
              onClick={() =>
                setApprovalGroupRows((current) => [
                  ...current,
                  { name: "", members: "" },
                ])
              }
              className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
            >
              新增审批组
            </button>
            <p className="font-mono text-xs leading-5 text-ink-muted">
              生效：
              {(approvalGroups?.effective_groups ?? [])
                .map((group) => `${group.name} → ${group.members.join("、")}`)
                .join("；") || "未配置"}
            </p>
            {approvalGroupsError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {approvalGroupsError}
              </p>
            ) : null}
            {approvalGroupsNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {approvalGroupsNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={approvalGroupsBusy}
                onClick={() => void submitApprovalGroups()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {approvalGroupsBusy ? "保存中…" : "保存审批组"}
              </button>
              <button
                type="button"
                disabled={approvalGroupsBusy}
                onClick={() => void clearApprovalGroups()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空审批组
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {approvalGroups?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">整改告警接收人</h2>
          <p className="font-mono text-xs text-ink-muted">
            {alertRecipients
              ? alertRecipients.by_severity === null
                ? "跟随部署全局配置"
                : "租户覆盖"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          整改任务的提醒、逾期升级与转派通知按任务严重程度带出接收人：Webhook 载荷的
          recipients 与邮件收件人都优先使用这里的配置。租户配置整表替换部署全局配置：留空的档位不接收通知，该档邮件回落任务责任人；每档最多{" "}
          {alertRecipients?.max_recipients ?? 10}{" "}
          位，多个邮箱用逗号或顿号分隔。转派邮件固定发给新责任人，不受此处影响。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-4">
            <div className="grid gap-3 sm:grid-cols-3">
              {APPROVER_SEVERITIES.map((item) => (
                <label key={item.value} className="block text-xs text-ink-muted">
                  {item.label}
                  <input
                    aria-label={`${item.label}告警接收人`}
                    value={alertRecipientText[item.value] ?? ""}
                    onChange={(event) =>
                      setAlertRecipientText((current) => ({
                        ...current,
                        [item.value]: event.target.value,
                      }))
                    }
                    placeholder={
                      alertRecipients &&
                      alertRecipients.global_by_severity[item.value].length > 0
                        ? `全局默认：${alertRecipients.global_by_severity[item.value].join("、")}`
                        : "全局未配置；留空则不作为接收人"
                    }
                    className="mt-1.5 h-10 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
                  />
                </label>
              ))}
            </div>
            <p className="font-mono text-xs leading-5 text-ink-muted">
              生效：高危{" "}
              {alertRecipients?.effective_by_severity.high.join("、") || "空（邮件回落责任人）"}{" "}
              · 中危{" "}
              {alertRecipients?.effective_by_severity.medium.join("、") || "空（邮件回落责任人）"}{" "}
              · 低危{" "}
              {alertRecipients?.effective_by_severity.low.join("、") || "空（邮件回落责任人）"}
            </p>
            {alertRecipientsError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {alertRecipientsError}
              </p>
            ) : null}
            {alertRecipientsNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {alertRecipientsNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={alertRecipientsBusy}
                onClick={() => void submitAlertRecipients()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {alertRecipientsBusy ? "保存中…" : "保存接收人"}
              </button>
              <button
                type="button"
                disabled={alertRecipientsBusy}
                onClick={() => void clearAlertRecipients()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空覆盖（回落全局）
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {alertRecipients?.updated_by || "—"}
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">整改通知邮件模板</h2>
          <p className="font-mono text-xs text-ink-muted">
            {emailTemplates
              ? emailTemplates.templates === null
                ? "跟随内置默认模板"
                : "租户覆盖"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          到期提醒、逾期升级与任务转派三类邮件按此处模板渲染主题与正文：占位符用双花括号包裹（如{" "}
          {"{{task_id}}"}），保存时按事件校验可用占位符；未覆盖的事件使用内置默认模板，Webhook
          载荷不受影响。留空的整体覆盖表示跟随内置默认。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-5">
            {EMAIL_TEMPLATE_EVENTS.map((item) => (
              <div key={item.value} className="border border-line rounded-card shadow-card bg-paper px-4 py-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs text-ink">{item.label}</span>
                  <span className="font-mono text-xs text-ink-muted">
                    可用占位符：
                    {(emailTemplates?.placeholders[item.value] ?? []).join("、") || "—"}
                  </span>
                </div>
                <label className="mt-3 block text-xs text-ink-muted">
                  邮件主题
                  <input
                    aria-label={`${item.label}邮件主题`}
                    value={emailTemplateForm[item.value]?.subject ?? ""}
                    onChange={(event) =>
                      setEmailTemplateForm((current) => ({
                        ...current,
                        [item.value]: {
                          subject: event.target.value,
                          body: current[item.value]?.body ?? "",
                        },
                      }))
                    }
                    className="mt-1.5 h-10 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                  />
                </label>
                <label className="mt-3 block text-xs text-ink-muted">
                  邮件正文
                  <textarea
                    aria-label={`${item.label}邮件正文`}
                    value={emailTemplateForm[item.value]?.body ?? ""}
                    rows={5}
                    onChange={(event) =>
                      setEmailTemplateForm((current) => ({
                        ...current,
                        [item.value]: {
                          subject: current[item.value]?.subject ?? "",
                          body: event.target.value,
                        },
                      }))
                    }
                    className="mt-1.5 w-full border border-line rounded-control bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-ink"
                  />
                </label>
                <div className="mt-3">
                  <button
                    type="button"
                    disabled={emailTemplatePreviewBusy === item.value}
                    onClick={() => void previewEmailTemplate(item.value)}
                    className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                  >
                    {emailTemplatePreviewBusy === item.value ? "渲染中…" : "预览"}
                  </button>
                </div>
                {emailTemplatePreview?.event === item.value ? (
                  <div className="mt-2 border border-line rounded-control bg-surface px-3 py-2">
                    <p className="text-xs tracking-wider text-ink-muted">
                      预览（固定样例任务，未发送）
                    </p>
                    <p className="mt-1 text-sm text-ink">
                      {emailTemplatePreview.subject}
                    </p>
                    <pre className="mt-1 whitespace-pre-wrap break-all font-mono text-xs leading-5 text-ink">
                      {emailTemplatePreview.body}
                    </pre>
                  </div>
                ) : null}
              </div>
            ))}
            {emailTemplatesError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {emailTemplatesError}
              </p>
            ) : null}
            {emailTemplatesNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {emailTemplatesNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={emailTemplatesBusy}
                onClick={() => void submitEmailTemplates()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {emailTemplatesBusy ? "保存中…" : "保存模板"}
              </button>
              <button
                type="button"
                disabled={emailTemplatesBusy}
                onClick={() => void clearEmailTemplates()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空覆盖（回落默认）
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {emailTemplates?.updated_by || "—"}
              </span>
            </div>
            <div className="flex flex-wrap items-end gap-3 border-t border-line pt-3">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                测试事件
                <select
                  value={emailTemplateTestEvent}
                  onChange={(event) => setEmailTemplateTestEvent(event.target.value)}
                  className="h-9 min-w-[160px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  {EMAIL_TEMPLATE_EVENTS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                测试收件人
                <input
                  type="email"
                  value={emailTemplateTestTo}
                  onChange={(event) => setEmailTemplateTestTo(event.target.value)}
                  placeholder="verify@example.com"
                  className="h-9 w-64 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <button
                type="button"
                disabled={emailTemplateTestBusy}
                onClick={() => void sendEmailTemplateTest()}
                className="h-9 border border-line rounded-control px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
              >
                {emailTemplateTestBusy ? "发送中…" : "测试发送"}
              </button>
              <span className="pb-2 font-mono text-xs text-ink-muted">
                使用当前生效模板发送样例任务
              </span>
            </div>
            {emailTemplateTestError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {emailTemplateTestError}
              </p>
            ) : null}
            {emailTemplateTestNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {emailTemplateTestNotice}
              </p>
            ) : null}
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">安全事件通知邮件模板</h2>
          <p className="font-mono text-xs text-ink-muted">
            {incidentTemplate
              ? incidentTemplate.template === null
                ? "跟随内置默认模板"
                : "租户覆盖"
              : "—"}
          </p>
        </div>
        <p className="mt-1 text-xs leading-5 text-ink-muted">
          安全事件通知的邮件主题与正文按此处模板渲染：占位符用双花括号包裹（如{" "}
          {"{{title}}"}），可用占位符：
          {(incidentTemplate?.placeholders ?? []).join("、") || "—"}
          。Webhook 载荷不受影响；未覆盖或清空后回落内置默认模板。
        </p>
        {loading ? (
          <p className="mt-4 text-sm text-ink-muted">读取中…</p>
        ) : (
          <div className="mt-4 space-y-4">
            <label className="block text-xs text-ink-muted">
              邮件主题
              <input
                value={incidentTemplateForm.subject}
                maxLength={incidentTemplate?.max_subject_length ?? 200}
                onChange={(event) =>
                  setIncidentTemplateForm((current) => ({
                    ...current,
                    subject: event.target.value,
                  }))
                }
                className="mt-1.5 h-10 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="block text-xs text-ink-muted">
              邮件正文
              <textarea
                value={incidentTemplateForm.body}
                rows={6}
                maxLength={incidentTemplate?.max_body_length ?? 4000}
                onChange={(event) =>
                  setIncidentTemplateForm((current) => ({
                    ...current,
                    body: event.target.value,
                  }))
                }
                className="mt-1.5 w-full border border-line rounded-control bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-ink"
              />
            </label>
            {incidentTemplateError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {incidentTemplateError}
              </p>
            ) : null}
            {incidentTemplateNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {incidentTemplateNotice}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                disabled={incidentTemplateBusy}
                onClick={() => void submitIncidentTemplate()}
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {incidentTemplateBusy ? "保存中…" : "保存模板"}
              </button>
              <button
                type="button"
                disabled={incidentPreviewBusy}
                onClick={() => void previewIncidentTemplate()}
                className="h-9 border border-line rounded-control px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
              >
                {incidentPreviewBusy ? "渲染中…" : "预览"}
              </button>
              <button
                type="button"
                disabled={incidentTemplateBusy}
                onClick={() => void clearIncidentTemplate()}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                清空覆盖（回落默认）
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {incidentTemplate?.updated_by || "—"}
              </span>
            </div>
            {incidentPreview ? (
              <div className="border border-line rounded-control bg-paper px-3 py-2">
                <p className="text-xs tracking-wider text-ink-muted">
                  预览（固定样例事件，未发送）
                </p>
                <p className="mt-1 text-sm text-ink">{incidentPreview.subject}</p>
                <pre className="mt-1 whitespace-pre-wrap break-all font-mono text-xs leading-5 text-ink">
                  {incidentPreview.body}
                </pre>
              </div>
            ) : null}
            <div className="flex flex-wrap items-end gap-3 border-t border-line pt-3">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                测试收件人
                <input
                  type="email"
                  value={incidentTestTo}
                  onChange={(event) => setIncidentTestTo(event.target.value)}
                  placeholder="verify@example.com"
                  className="h-9 w-64 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <button
                type="button"
                disabled={incidentTestBusy}
                onClick={() => void sendIncidentTemplateTest()}
                className="h-9 border border-line rounded-control px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
              >
                {incidentTestBusy ? "发送中…" : "测试发送"}
              </button>
              <span className="pb-2 font-mono text-xs text-ink-muted">
                使用当前生效模板发送样例事件
              </span>
            </div>
            {incidentTestError ? (
              <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                {incidentTestError}
              </p>
            ) : null}
            {incidentTestNotice ? (
              <p role="status" className="border-l-2 border-ok pl-3 text-xs text-ok">
                {incidentTestNotice}
              </p>
            ) : null}
          </div>
        )}
      </section>

      <section className="mt-6 max-w-[720px] border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="text-sm text-ink">分级矩阵</h2>
          <p className="font-mono text-xs text-ink-muted">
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
                className="mt-1.5 h-11 w-full border border-line rounded-control bg-paper px-3 text-sm text-ink outline-none focus:border-ink"
              >
                {(matrixData?.templates ?? []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </div>

            {selectedMatrix ? (
              <div className="border border-line rounded-control bg-paper px-4 py-3">
                <p className="text-xs text-ink">{selectedMatrix.name}</p>
                <p className="mt-1 text-xs leading-5 text-ink-muted">
                  {selectedMatrix.description}
                </p>
                <p className="mt-1 font-mono text-xs text-ink-muted">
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
                className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
              >
                {matrixBusy ? "切换中…" : "保存矩阵"}
              </button>
              <span className="font-mono text-xs text-ink-muted">
                最近操作人 {matrixData?.updated_by || "—"}
              </span>
            </div>

            <div className="border-t border-line pt-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-xs text-ink-muted">自定义识别规则（最多 20 条）</span>
                <button
                  type="button"
                  disabled={rules.length >= 20}
                  onClick={addRule}
                  className="h-8 border border-line rounded-control px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  新增规则
                </button>
              </div>
              <p className="mt-1 text-xs leading-5 text-ink-muted">
                每条按 <span className="font-mono">regex</span> 匹配样例值、
                <span className="font-mono">keywords</span>（逗号或顿号分隔）匹配字段名与注释；
                命中优先于内置规则，之后的导入与同步都会生效。
              </p>
              {rules.length === 0 ? (
                <p className="mt-3 border border-dashed border-line rounded-card shadow-card px-3 py-4 text-xs text-ink-muted">
                  尚未配置自定义规则；新增一条即可补充内置矩阵覆盖不到的字段。
                </p>
              ) : (
                <ol className="mt-3 space-y-3">
                  {rules.map((rule, index) => (
                    <li
                      key={index}
                      className={`rounded-control border border-line p-3 ${rule.enabled ? "" : "opacity-60"}`}
                    >
                      <div className="flex items-center justify-between gap-3">
                        <span className="font-mono text-xs text-ink-muted">
                          规则 {index + 1}
                          {rule.enabled ? "" : "（已停用）"}
                        </span>
                        <div className="flex items-center gap-3">
                          <label className="flex items-center gap-1 text-xs text-ink-muted">
                            <input
                              type="checkbox"
                              checked={rule.enabled}
                              onChange={(event) =>
                                updateRule(index, { enabled: event.target.checked })
                              }
                              className="h-3 w-3 accent-ink"
                            />
                            启用
                          </label>
                          <button
                            type="button"
                            onClick={() => removeRule(index)}
                            className="text-xs text-ink-muted underline underline-offset-4 hover:text-danger"
                          >
                            删除
                          </button>
                        </div>
                      </div>
                      <div className="mt-2 grid gap-2 sm:grid-cols-2">
                        <label className="block text-xs text-ink-muted">
                          规则 ID
                          <input
                            value={rule.id}
                            maxLength={40}
                            spellCheck={false}
                            onChange={(event) =>
                              updateRule(index, { id: event.target.value })
                            }
                            className={RULE_INPUT}
                          />
                        </label>
                        <label className="block text-xs text-ink-muted">
                          名称（可选）
                          <input
                            value={rule.name}
                            maxLength={120}
                            onChange={(event) =>
                              updateRule(index, { name: event.target.value })
                            }
                            className={RULE_INPUT}
                          />
                        </label>
                        <label className="block text-xs text-ink-muted">
                          类别
                          <input
                            value={rule.category}
                            maxLength={50}
                            onChange={(event) =>
                              updateRule(index, { category: event.target.value })
                            }
                            className={RULE_INPUT}
                          />
                        </label>
                        <label className="block text-xs text-ink-muted">
                          级别
                          <select
                            value={rule.level}
                            onChange={(event) =>
                              updateRule(index, {
                                level: event.target.value as ClassificationLevel,
                              })
                            }
                            className={RULE_INPUT}
                          >
                            {RULE_LEVELS.map((item) => (
                              <option key={item.value} value={item.value}>
                                {item.label}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="block text-xs text-ink-muted">
                          正则（匹配样例值，可留空）
                          <input
                            value={rule.regex}
                            maxLength={300}
                            spellCheck={false}
                            onChange={(event) =>
                              updateRule(index, { regex: event.target.value })
                            }
                            className={`${RULE_INPUT} font-mono text-xs`}
                          />
                        </label>
                        <label className="block text-xs text-ink-muted">
                          置信度（0–1）
                          <input
                            value={rule.confidence}
                            inputMode="decimal"
                            onChange={(event) =>
                              updateRule(index, { confidence: event.target.value })
                            }
                            className={`${RULE_INPUT} font-mono text-xs`}
                          />
                        </label>
                      </div>
                      <label className="mt-2 block text-xs text-ink-muted">
                        关键词（逗号或顿号分隔，可留空）
                        <input
                          value={rule.keywordsText}
                          onChange={(event) =>
                            updateRule(index, { keywordsText: event.target.value })
                          }
                          className={RULE_INPUT}
                        />
                      </label>
                    </li>
                  ))}
                </ol>
              )}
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
                  className="h-9 border border-line rounded-control px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  {rulesBusy ? "保存中…" : "保存规则"}
                </button>
                <span className="text-xs text-ink-muted">
                  共 {rules.length} 条，已保存 {matrixData?.custom_rules.length ?? 0} 条
                </span>
              </div>

              <div className="mt-6 border-t border-line pt-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="text-xs text-ink-muted">命中测试</span>
                  <span className="text-xs text-ink-muted">按已保存的规则试跑，不写库</span>
                </div>
                <div className="mt-2 grid gap-2 sm:grid-cols-3">
                  <label className="block text-xs text-ink-muted">
                    字段名
                    <input
                      value={testName}
                      aria-label="命中测试字段名"
                      maxLength={120}
                      onChange={(event) => setTestName(event.target.value)}
                      className={RULE_INPUT}
                    />
                  </label>
                  <label className="block text-xs text-ink-muted">
                    注释（可选）
                    <input
                      value={testComment}
                      aria-label="命中测试注释"
                      maxLength={200}
                      onChange={(event) => setTestComment(event.target.value)}
                      className={RULE_INPUT}
                    />
                  </label>
                  <label className="block text-xs text-ink-muted">
                    样例值（可选）
                    <input
                      value={testSample}
                      aria-label="命中测试样例值"
                      maxLength={200}
                      onChange={(event) => setTestSample(event.target.value)}
                      className={`${RULE_INPUT} font-mono text-xs`}
                    />
                  </label>
                </div>
                {testError ? (
                  <p role="alert" className="mt-2 border-l-2 border-danger pl-3 text-xs text-danger">
                    {testError}
                  </p>
                ) : null}
                {testResult ? (
                  <p
                    aria-label="命中测试结果"
                    className="mt-2 border-l-2 border-line pl-3 text-xs leading-5 text-ink-muted"
                  >
                    来源 {RULE_SOURCE_LABEL[testResult.source] ?? testResult.source} · 级别{" "}
                    {RULE_LEVELS.find((item) => item.value === testResult.level)?.label ??
                      testResult.level}{" "}
                    · 类别 {testResult.category || "—"} · 规则{" "}
                    <span className="font-mono">{testResult.rule_id || "—"}</span>
                    {testResult.rule_name ? `（${testResult.rule_name}）` : ""} · 置信度{" "}
                    {testResult.confidence.toFixed(2)}
                  </p>
                ) : null}
                <div className="mt-2">
                  <button
                    type="button"
                    disabled={testBusy || !matrixData}
                    onClick={() => void runRuleTest()}
                    className="h-8 border border-line rounded-control px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                  >
                    {testBusy ? "试跑中…" : "试跑"}
                  </button>
                </div>
              </div>

              <div className="mt-6 border-t border-line pt-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="text-xs text-ink-muted">规则变更历史</span>
                  <span className="font-mono text-xs text-ink-muted">
                    共 {ruleHistoryTotal} 版 · 最近在前
                  </span>
                </div>
                {ruleHistory.length === 0 ? (
                  <p className="mt-2 text-xs text-ink-muted">
                    保存规则后在此留档，每次内容变化记一版。
                  </p>
                ) : (
                  <ul className="mt-2 divide-y divide-line border-t border-line">
                    {ruleHistory.map((item) => (
                      <li key={`${item.version}-${item.created_at}`} className="py-2">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <span className="text-xs text-ink">
                            第 {item.version} 版 · {item.rule_count} 条规则
                          </span>
                          <span className="font-mono text-xs text-ink-muted">
                            {formatTime(item.created_at)}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-ink-muted">
                          {item.actor_email || "—"} · 矩阵 {item.matrix_id || "—"}
                        </p>
                        <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                          {(["added", "changed", "removed"] as const).map((action) => {
                            const changed = item.changes.filter(
                              (change) => change.action === action,
                            );
                            if (changed.length === 0) return null;
                            return (
                              <span key={action} className={RULE_ACTION_STYLE[action]}>
                                {RULE_ACTION_LABEL[action]}：
                                {changed
                                  .map((change) => change.name || change.id)
                                  .join("、")}
                              </span>
                            );
                          })}
                        </p>
                        <button
                          type="button"
                          disabled={restoringVersion > 0 || previewingVersion > 0}
                          onClick={() => void previewRuleVersion(item.version)}
                          className="mt-1 text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
                        >
                          {previewingVersion === item.version
                            ? "加载预览中…"
                            : restoringVersion === item.version
                              ? "恢复中…"
                              : "预览恢复"}
                        </button>
                        {restorePreview && restorePreview.version === item.version ? (
                          <div className="mt-2 border border-line rounded-control bg-surface px-3 py-3">
                            <p className="text-xs text-ink">
                              恢复预览：当前 {restorePreview.current_rule_count} 条规则 → 第{" "}
                              {restorePreview.version} 版{" "}
                              {restorePreview.target_rule_count} 条规则
                            </p>
                            {restorePreview.matrix_changed ? (
                              <p className="mt-1 text-xs leading-5 text-warn">
                                该版本保存时使用矩阵 {restorePreview.target_matrix_id || "—"}
                                ，当前为 {restorePreview.current_matrix_id || "—"}；恢复只改自定义规则，不切换当前矩阵。
                              </p>
                            ) : null}
                            {restorePreview.changes.length === 0 ? (
                              <p className="mt-1 text-xs text-ink-muted">
                                当前规则与该版本一致，恢复不会改变规则内容（仍会记一版历史）。
                              </p>
                            ) : (
                              <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs">
                                {(["added", "changed", "removed"] as const).map((action) => {
                                  const changed = restorePreview.changes.filter(
                                    (change) => change.action === action,
                                  );
                                  if (changed.length === 0) return null;
                                  return (
                                    <span
                                      key={action}
                                      className={RULE_ACTION_STYLE[action]}
                                    >
                                      {RULE_ACTION_LABEL[action]}：
                                      {changed
                                        .map((change) => change.name || change.id)
                                        .join("、")}
                                    </span>
                                  );
                                })}
                              </p>
                            )}
                            <div className="mt-2 flex items-center gap-3">
                              <button
                                type="button"
                                disabled={restoringVersion > 0}
                                onClick={() => void restoreRuleVersion(item.version)}
                                className="h-8 border border-ink rounded-control bg-ink px-3 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
                              >
                                {restoringVersion === item.version ? "恢复中…" : "确认恢复"}
                              </button>
                              <button
                                type="button"
                                onClick={() => setRestorePreview(null)}
                                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                              >
                                取消
                              </button>
                            </div>
                          </div>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
                {ruleHistory.length < ruleHistoryTotal ? (
                  <button
                    type="button"
                    disabled={historyBusy}
                    onClick={() => void loadHistory(ruleHistory.length, true)}
                    className="mt-2 h-8 border border-line rounded-control px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                  >
                    {historyBusy ? "加载中…" : "加载更早的变更"}
                  </button>
                ) : null}
              </div>
            </div>
          </div>
        )}
      </section>
    </AppShell>
  );
}
