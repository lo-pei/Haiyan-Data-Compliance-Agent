export type User = {
  id: string;
  tenant_id: string;
  email: string;
  display_name: string;
  roles: string[];
  is_superuser: boolean;
  avatar?: string;
  phone?: string;
  wechat?: string;
};

export type AdminUser = {
  id: string;
  email: string;
  display_name: string;
  roles: string[];
  role_names: string[];
  is_superuser: boolean;
  is_active: boolean;
  is_locked: boolean;
  created_at: string | null;
};

export type AdminUserPage = {
  items: AdminUser[];
  total: number;
  limit: number;
  offset: number;
};

export type RoleOption = {
  code: string;
  name: string;
};

export type DocumentItem = {
  id: string;
  tenant_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  status: string;
  declared_scope: string;
  page_count: number;
  char_count: number;
  error: string | null;
  created_at: string;
};

export type Segment = {
  index: number;
  heading: string;
  text: string;
  char_start: number;
  char_end: number;
};

export type Evidence = {
  quote: string;
  char_start: number;
  char_end: number;
};

/** 审查时引用快照中的法规条文（schema: idca-review-citation-v1）。 */
export type CitationSnapshotLaw = {
  law_code: string;
  law_name: string;
  article_no: string;
  article_text: string;
  topic: string;
  corpus_version: string;
  effective_date: string;
  /** known / pending；pending 或日期缺失时不得推定具体施行日期 */
  effective_date_status: string;
  source_url: string;
  /** captured / article_not_indexed / law_code_missing */
  snapshot_status: string;
};

export type CitationSnapshotRule = {
  rule_id: string;
  rule_name: string;
  rule_set_version: string;
  severity: string;
  category: string;
  suggestion: string;
};

export type CitationSnapshotDocument = {
  document_id: string;
  filename: string;
  sha256: string;
  page_count: number;
};

export type CitationSnapshot = {
  schema: string;
  captured_at: string;
  rule: CitationSnapshotRule;
  document: CitationSnapshotDocument;
  law: CitationSnapshotLaw;
};

/** 旧审查未保存快照时为空对象 {}，不得用现行语料补位。 */
export type CitationSnapshotValue = CitationSnapshot | Record<string, never>;

export type Finding = {
  id: string;
  rule_id: string;
  rule_name: string;
  category: string;
  severity: "high" | "medium" | "low";
  law: string;
  article: string;
  source: string;
  confidence: number;
  suggestion: string;
  conflict: boolean;
  semantic_reason: string;
  status: "pending" | "accepted" | "rejected";
  decision_note: string;
  decided_by: string;
  decided_at: string | null;
  segment_index: number | null;
  char_start: number;
  char_end: number;
  is_gap: boolean;
  /** 由本结论生成的整改任务；未转整改时为空串 */
  remediation_task_id: string;
  remediation_status: string;
  evidences: Evidence[];
  /** 法规编码；旧数据为空串 */
  law_code: string;
  /** 审查时法条引用快照；旧数据为 {} */
  citation_snapshot: CitationSnapshotValue;
};

export type CitationCurrent = {
  available: boolean;
  law_code: string;
  law_name: string;
  article_no: string;
  article_text: string;
  topic: string;
  corpus_version: string;
  effective_date: string;
  source_url: string;
  message: string;
};

export type CitationComparisonStatus =
  | "same"
  | "changed"
  | "snapshot_missing"
  | "current_unavailable";

/** GET /api/v1/reviews/{review_id}/findings/{finding_id}/citation 的 data。 */
export type CitationComparison = {
  snapshot: CitationSnapshotValue;
  current: CitationCurrent;
  changed: boolean | null;
  /** 字段名列表，固定顺序：article_text / topic / effective_date / corpus_version / source_url */
  changes: string[];
  status: CitationComparisonStatus;
};

export type ReviewJob = {
  status: string;
  attempts: number;
  progress: number;
  error: string | null;
  enqueued_at: string;
  started_at: string | null;
  finished_at: string | null;
  next_run_at: string | null;
};

export type Review = {
  id: string;
  document_id: string;
  document_filename: string;
  status: string;
  rule_set_version: string;
  semantic_status: string;
  semantic_model?: string;
  semantic_prompt_version?: string;
  document_profile: {
    traits: string[];
    labels: string[];
    sections?: string[];
    section_labels?: string[];
    scope?: string;
    declared_scope?: string;
  };
  findings_count: number;
  gap_count: number;
  pending_count: number;
  accepted_count: number;
  rejected_count: number;
  error: string | null;
  created_at: string;
  findings: Finding[];
  job: ReviewJob | null;
};

export type ReviewSummary = Omit<Review, "findings">;

export type ReviewPage = {
  items: ReviewSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type AuditLogItem = {
  id: string;
  event: string;
  actor_id: string;
  actor_email: string;
  ip: string;
  user_agent: string;
  trace_id: string;
  detail: Record<string, unknown>;
  created_at: string;
};

export type AuditLogPage = {
  items: AuditLogItem[];
  total: number;
  limit: number;
  offset: number;
};

export type AuditEventCount = {
  event: string;
  count: number;
};

export type ApiKeyItem = {
  id: string;
  name: string;
  key_prefix: string;
  permissions: string[];
  created_by: string;
  created_by_email: string;
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  rate_limit_qps: number | null;
  daily_quota: number | null;
};

export type ApiKeyCreated = ApiKeyItem & { key: string };

export type ApiKeyListItem = ApiKeyItem & {
  usage_today: number;
  daily_limit: number;
};

export type ApiKeyUsagePoint = {
  day: string;
  count: number;
};

export type OpenApiRequestLogItem = {
  id: string;
  tenant_id: string;
  key_id: string;
  method: string;
  path: string;
  status_code: number;
  duration_ms: number;
  ip: string;
  user_agent: string;
  trace_id: string;
  created_at: string;
};

export type OpenApiRequestLogPage = {
  items: OpenApiRequestLogItem[];
  total: number;
  limit: number;
  offset: number;
};

export type OpenApiMeta = {
  version: string;
  deprecated: boolean;
  sunset_at: string;
  sunset_header: string;
  app_version: string;
  docs: string;
};

export type ReportExportTrendPoint = {
  date: string;
  count: number;
};

export type ReportExportAlert = {
  threshold: number;
  count: number;
  triggered: boolean;
};

export type ReviewStats = {
  total: number;
  running: number;
  queued: number;
  completed: number;
  failed: number;
  documents: number;
  avg_wait_seconds: number;
  throughput_1h: number;
  oldest_wait_seconds: number;
  report_exports_24h: number;
  report_exports_by_template: Record<string, number>;
  report_exports_trend: ReportExportTrendPoint[];
  report_export_alert: ReportExportAlert;
  /** 由审查结论转出的整改任务（source=review） */
  remediation_total: number;
  remediation_open: number;
};

/** 工作台「继续处理」条目的来源：待我复核 / 临近到期整改 / 上次中断的助手会话。 */
export type WorkbenchContinueKind = "review" | "remediation" | "assistant";

export type WorkbenchContinueItem = {
  kind: WorkbenchContinueKind;
  target_id: string;
  title: string;
  detail: string;
  href: string;
  badge: string;
  /** UTC ISO 时间（审查时间 / 到期时间 / 中断时间）；无对应时间时为 null。 */
  timestamp: string | null;
};

export type WorkbenchContinue = {
  items: WorkbenchContinueItem[];
};

export type ReviewRemediationItem = {
  finding_id: string;
  rule_id: string;
  rule_name: string;
  task_id: string;
  status: string;
  result: "created" | "existing" | "skipped";
  reason: string;
};

export type ReviewRemediationResult = {
  requested: number;
  created: number;
  existing: number;
  skipped: number;
  items: ReviewRemediationItem[];
};

export type BatchReviewResult = {
  created: {
    id: string;
    document_id: string;
    document_filename: string;
    status: string;
  }[];
  skipped: { document_id: string; reason: string }[];
};

export type FindingDecision = {
  id: string;
  review_id: string;
  finding_id: string;
  rule_id: string;
  rule_name: string;
  decision: string;
  note: string;
  actor_id: string;
  actor_email: string;
  restored_from: string;
  created_at: string;
};

export type FindingDecisionPage = {
  items: FindingDecision[];
  total: number;
  limit: number;
  offset: number;
};

export type TemplateBranding = {
  title: string;
  confidential: string;
};

export type ReportSettings = {
  report_org_name: string;
  report_title: string;
  report_confidential: string;
  default_template: "standard" | "executive" | "audit";
  template_branding: Record<string, TemplateBranding>;
  updated_by: string;
  updated_at: string | null;
};

/** 冻结报告的格式与模板；与 POST /reviews/{id}/report-snapshots 的请求契约一致。 */
export type ReportFormat = "md" | "docx" | "pdf";
export type ReportTemplate = "standard" | "executive" | "audit";

/**
 * 冻结保存的完整报告文件（原始字节）的元数据。
 * 已冻结版本不随之后的复核决策、模板、法规或整改变化而改写。
 */
export type ReportSnapshot = {
  id: string;
  review_id: string;
  version: number;
  format: ReportFormat;
  template: ReportTemplate;
  /** 服务端给出的模板中文名（标准报告 / 管理层摘要 / 监管举证） */
  template_label: string;
  /** 冻结时保存的文件名，下载时优先采用服务端返回的文件名 */
  filename: string;
  media_type: string;
  sha256: string;
  size_bytes: number;
  created_by: string;
  created_at: string;
};

/** GET /reviews/{id}/report-snapshots 的 data；items 按 version 降序。 */
export type ReportSnapshotPage = {
  items: ReportSnapshot[];
  total: number;
  limit: number;
  offset: number;
};

export type AttachmentLimits = {
  quota_mb: number | null;
  limit: number | null;
  effective_quota_mb: number;
  effective_limit: number;
  global_quota_mb: number;
  global_limit: number;
  updated_by: string;
  updated_at: string | null;
};

export type AttachmentUsage = {
  attachment_count: number;
  used_bytes: number;
  quota_mb: number;
  quota_bytes: number | null;
  limit: number;
  usage_ratio: number | null;
};

export type RemediationReopenLimit = {
  limit: number | null;
  effective_limit: number;
  global_limit: number;
  updated_by: string;
  updated_at: string | null;
};

export type RemediationReopenApproval = {
  required: boolean | null;
  effective: boolean;
  global_required: boolean;
  updated_by: string;
  updated_at: string | null;
};

export type RemediationApproverSeverity = "high" | "medium" | "low";

export type RemediationApprovers = {
  by_severity: Partial<Record<RemediationApproverSeverity, string[]>> | null;
  effective_by_severity: Record<RemediationApproverSeverity, string[]>;
  global_by_severity: Record<RemediationApproverSeverity, string[]>;
  max_approvers: number;
  updated_by: string;
  updated_at: string | null;
};

export type LawApprovers = {
  by_law: Record<string, string[]> | null;
  effective_by_law: Record<string, string[]>;
  max_approvers: number;
  max_laws: number;
  updated_by: string;
  updated_at: string | null;
};

export type ApprovalGroup = {
  name: string;
  members: string[];
};

export type ApprovalGroups = {
  groups: ApprovalGroup[] | null;
  effective_groups: ApprovalGroup[];
  max_groups: number;
  max_members: number;
  updated_by: string;
  updated_at: string | null;
};

export type ReportCover = {
  recipient: string;
  note: string;
};

export type ReportCoverSettings = {
  cover: ReportCover | null;
  effective_cover: ReportCover;
  max_recipient: number;
  max_note: number;
  updated_by: string;
  updated_at: string | null;
};

export type ReportWordLayoutOption = {
  key: string;
  label: string;
  description: string;
};

export type ReportWordLayoutSettings = {
  layout: string | null;
  effective_layout: string;
  options: ReportWordLayoutOption[];
  updated_by: string;
  updated_at: string | null;
};

export type RemediationAlertRecipients = {
  by_severity: Partial<Record<RemediationApproverSeverity, string[]>> | null;
  effective_by_severity: Record<RemediationApproverSeverity, string[]>;
  global_by_severity: Record<RemediationApproverSeverity, string[]>;
  max_recipients: number;
  updated_by: string;
  updated_at: string | null;
};

export type RemediationEmailTemplate = {
  subject: string;
  body: string;
};

export type RemediationEmailTemplates = {
  templates: Record<string, RemediationEmailTemplate> | null;
  effective: Record<string, RemediationEmailTemplate>;
  defaults: Record<string, RemediationEmailTemplate>;
  events: string[];
  placeholders: Record<string, string[]>;
  max_subject_length: number;
  max_body_length: number;
  updated_by: string;
  updated_at: string | null;
};

export type RemediationEmailTemplatePreview = {
  subject: string;
  body: string;
};

export type RemediationEmailTemplateTestResult = {
  delivered: boolean;
  error: string;
};

export type IncidentEmailTemplate = {
  subject: string;
  body: string;
};

export type IncidentEmailTemplateSettings = {
  template: IncidentEmailTemplate | null;
  effective: IncidentEmailTemplate;
  defaults: IncidentEmailTemplate;
  placeholders: string[];
  max_subject_length: number;
  max_body_length: number;
  updated_by: string;
  updated_at: string | null;
};

export type IncidentEmailTemplateTestResult = {
  delivered: boolean;
  error: string;
};

export type IncidentEmailTemplatePreview = {
  subject: string;
  body: string;
};

export type ClassificationLevel =
  | "public"
  | "internal"
  | "personal"
  | "sensitive"
  | "unknown";

export type AssetClassification = {
  level: ClassificationLevel;
  level_label: string;
  category: string;
  rule_id: string;
  confidence: number;
  source: "rule" | "manual";
  status: "auto" | "confirmed";
  reviewed_by: string;
  reviewed_at: string | null;
};

export type AssetField = {
  id: string;
  asset_id: string;
  asset_name: string;
  name: string;
  data_type: string;
  comment: string;
  sample: string;
  classification: AssetClassification;
};

export type AssetItem = {
  id: string;
  name: string;
  description: string;
  field_count: number;
  fields: AssetField[];
};

export type DataSourceItem = {
  id: string;
  name: string;
  kind: string;
  description: string;
  config: Record<string, unknown>;
  status: "ready" | "error" | string;
  last_synced_at: string | null;
  last_attempt_at: string | null;
  last_error: string;
  consecutive_failures: number;
  next_attempt_at: string | null;
  asset_count: number;
  field_count: number;
  created_at: string | null;
};

export type DataSourceDetail = {
  source: DataSourceItem;
  assets: AssetItem[];
};

export type AssetFieldPage = {
  items: AssetField[];
  total: number;
  limit: number;
  offset: number;
};

export type AssetImportResult = {
  source_id: string;
  assets_created: number;
  fields_created: number;
  fields_updated: number;
  sensitive_fields: number;
  skipped_rows: number;
};

export type AssetStats = {
  sources: number;
  assets: number;
  fields: number;
  unknown_fields: number;
  by_level: Record<string, number>;
  matrix_id: string;
  matrix_name: string;
  matrix_standard: string;
  matrix_version: string;
};

export type ClassificationMatrixItem = {
  id: string;
  name: string;
  standard: string;
  description: string;
  version: string;
  rule_count: number;
};

export type ClassificationCustomRule = {
  id: string;
  name: string;
  category: string;
  level: ClassificationLevel;
  confidence: number;
  regex: string;
  keywords: string[];
  enabled: boolean;
};

export type ClassificationSettings = {
  matrix: string;
  name: string;
  standard: string;
  description: string;
  version: string;
  templates: ClassificationMatrixItem[];
  custom_rules: ClassificationCustomRule[];
  updated_by: string;
  updated_at: string | null;
};

export type ClassificationRuleChange = {
  action: "added" | "changed" | "removed";
  id: string;
  name: string;
};

export type ClassificationRuleVersion = {
  version: number;
  matrix_id: string;
  rule_count: number;
  changes: ClassificationRuleChange[];
  actor_email: string;
  created_at: string;
};

export type ClassificationRestorePreview = {
  version: number;
  current_matrix_id: string;
  target_matrix_id: string;
  matrix_changed: boolean;
  current_rule_count: number;
  target_rule_count: number;
  changes: ClassificationRuleChange[];
};

export type ClassificationRuleVersionPage = {
  items: ClassificationRuleVersion[];
  total: number;
  limit: number;
  offset: number;
};

export type ClassificationRuleTestResult = {
  matrix: string;
  level: ClassificationLevel;
  category: string;
  rule_id: string;
  rule_name: string;
  confidence: number;
  source: "custom" | "builtin" | "default";
};

export type DataMapField = {
  id: string;
  name: string;
  level: ClassificationLevel;
};

export type DataMapAsset = {
  id: string;
  name: string;
  field_count: number;
  by_level: Record<string, number>;
  sensitive_ratio: number;
  fields: DataMapField[];
};

export type DataMapSource = {
  id: string;
  name: string;
  kind: string;
  description: string;
  config: Record<string, unknown>;
  status: string;
  last_synced_at: string | null;
  last_error: string;
  consecutive_failures?: number;
  next_attempt_at?: string | null;
  field_count: number;
  by_level: Record<string, number>;
  assets: DataMapAsset[];
};

export type DataMap = {
  sources: DataMapSource[];
  fields_truncated: boolean;
};

export type DataSourceSyncResult = {
  source_id: string;
  assets_created: number;
  fields_created: number;
  fields_updated: number;
  sensitive_fields: number;
  skipped_rows: number;
  tables_skipped: number;
  assets_removed: number;
  fields_removed: number;
  trigger: string;
  last_synced_at: string | null;
};

export type SourceSyncItem = {
  id: string;
  source_id: string;
  trigger: string;
  full: boolean;
  ok: boolean;
  started_at: string;
  duration_ms: number;
  error: string;
  counts: Record<string, number>;
};

export type SourceSyncPage = {
  items: SourceSyncItem[];
  total: number;
  limit: number;
  offset: number;
};

export type SyncAlert = {
  source_id: string;
  name: string;
  kind: string;
  status: string;
  consecutive_failures: number;
  last_error: string;
  last_attempt_at: string | null;
  next_attempt_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string;
  silenced_until: string | null;
  silenced: boolean;
};

export type LawArticle = {
  id: string;
  law_code: string;
  law_name: string;
  article_no: string;
  topic: string;
  content: string;
  effective_date: string;
  source_url: string;
  corpus_version: string;
};

export type LawArticlePage = {
  items: LawArticle[];
  total: number;
  limit: number;
  offset: number;
};

export type LawCatalogItem = {
  law_code: string;
  law_name: string;
  article_count: number;
  corpus_version: string;
  effective_date: string;
  source_url: string;
};

export type LawCitation = {
  article_no: string;
  law_name: string;
  article_id: string;
  quote: string;
  reason: string;
};

export type LawAskResult = {
  status: "answered" | "refused";
  refusal_reason: string;
  conclusion: string;
  basis: LawCitation[];
  conditions: string;
  exceptions: string;
  advice: string;
  confidence: number;
  prompt_version: string;
  retrieved: LawArticle[];
  record_id: string;
  session_id: string;
};

export type LawQaRecord = {
  id: string;
  question: string;
  law_code: string;
  session_id: string;
  prompt_version: string;
  status: "answered" | "refused";
  refusal_reason: string;
  conclusion: string;
  created_by: string;
  created_at: string;
  feedback: "" | "helpful" | "unhelpful";
  feedback_note: string;
  feedback_reason: string;
  feedback_by: string;
  feedback_at: string | null;
};

export type LawQaRecordPage = {
  items: LawQaRecord[];
  total: number;
  limit: number;
  offset: number;
};

export type LawQaRecordDetail = LawQaRecord & {
  result: LawAskResult;
};

export type LawQaSession = {
  session_id: string;
  items: LawQaRecordDetail[];
  total: number;
};

export type LawQaSessionSummary = {
  session_id: string;
  title: string;
  custom_title?: boolean;
  law_code: string;
  turns: number;
  last_status: "answered" | "refused";
  created_at: string;
  updated_at: string;
};

export type LawQaSessionPage = {
  items: LawQaSessionSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type LawQaFeedbackLawStat = {
  law_code: string;
  total: number;
  helpful: number;
  unhelpful: number;
  helpful_ratio: number;
};

export type LawQaFeedbackPromptStat = {
  prompt_version: string;
  total: number;
  helpful: number;
  unhelpful: number;
  helpful_ratio: number;
};

export type LawQaFeedbackReasonStat = {
  reason: string;
  label: string;
  count: number;
};

export type LawQaFeedbackStats = {
  total: number;
  helpful: number;
  unhelpful: number;
  unrated: number;
  helpful_ratio: number;
  by_law: LawQaFeedbackLawStat[];
  by_prompt: LawQaFeedbackPromptStat[];
  by_reason: LawQaFeedbackReasonStat[];
};

/** 问答时保存的条文快照（来自 result.retrieved 的 LawArticleRead 形状）。 */
export type LawQaCitationArticle = {
  article_id: string;
  law_code: string;
  law_name: string;
  article_no: string;
  topic: string;
  content: string;
  corpus_version: string;
  effective_date: string;
  source_url: string;
};

/** 现行语料中的同名条文；available=false 时 message 说明不可用原因。 */
export type LawQaCitationCurrent = {
  available: boolean;
  article_id: string;
  content: string;
  topic: string;
  corpus_version: string;
  effective_date: string;
  source_url: string;
  message: string;
};

export type LawQaCitationDiffStatus = "same" | "changed" | "current_unavailable";

export type LawQaCitationDiffItem = {
  law_code: string;
  law_name: string;
  article_no: string;
  snapshot: LawQaCitationArticle;
  current: LawQaCitationCurrent;
  changed: boolean | null;
  status: LawQaCitationDiffStatus;
  /** 值发生变化的字段名列表，固定顺序：content / topic / corpus_version / effective_date / source_url */
  changes: string[];
};

/** basis 原句核验：只依据问答时 retrieved 快照判定，失败（false）或未知（null）不得当作通过。 */
export type LawQaBasisCitationCheck = {
  article_no: string;
  law_name: string;
  article_id: string;
  quote: string;
  reason: string;
  snapshot_found: boolean;
  snapshot_article_no: string;
  quote_verified: boolean | null;
  note: string;
};

export type LawQaCitationSnapshotStatus = "same" | "changed" | "snapshot_missing";

/** GET /api/v1/law/qa-records/{record_id}/citations 的 data。 */
export type LawQaCitationSnapshot = {
  record_id: string;
  snapshot_available: boolean;
  status: LawQaCitationSnapshotStatus;
  total: number;
  /** 仅 status=changed 的条文数 */
  changed_count: number;
  /** 仅 current_unavailable 的条文数 */
  unavailable_count: number;
  items: LawQaCitationDiffItem[];
  basis: LawQaBasisCitationCheck[];
  message: string;
};

export type LawCorpusDiffUnit = {
  kind: "paragraph" | "item";
  label: string;
  text: string;
};

export type LawCorpusDiffChange = {
  kind: "paragraph" | "item";
  type: "added" | "removed" | "updated";
  old_index: number | null;
  new_index: number | null;
  old_label: string;
  new_label: string;
  old: string;
  new: string;
};

export type LawCorpusStructuredDiff = {
  summary: {
    paragraphs_old: number;
    paragraphs_new: number;
    items_old: number;
    items_new: number;
    added: number;
    removed: number;
    updated: number;
  };
  old_units: LawCorpusDiffUnit[];
  new_units: LawCorpusDiffUnit[];
  changes: LawCorpusDiffChange[];
  truncated: boolean;
};

export type LawCorpusDiffItem = {
  article_no: string;
  topic: string;
  fields: string[];
  changes: Record<string, { old: string; new: string }>;
  content_diff: string[];
  // 结构化款/项差异；历史更新单为 {}，读取时可能缺字段
  structured_diff?: Partial<LawCorpusStructuredDiff>;
};

export type LawCorpusDiff = {
  added: LawCorpusDiffItem[];
  updated: LawCorpusDiffItem[];
  removed: LawCorpusDiffItem[];
  unchanged: number;
  // 删除条文仍被内置规则引用的清单
  removed_references: LawAffectedRule[];
  // 规则影响核对状态（旧记录可能缺省）：matched / no_match / unmapped
  affected_rules_status?: "matched" | "no_match" | "unmapped";
  removed_references_status?: "matched" | "no_match" | "unmapped";
};

export type LawQaReferenceCheck = {
  article_nos: string[];
  qa_records: number;
  scanned: number;
  truncated: boolean;
};

export type LawAffectedRule = {
  rule_id: string;
  name: string;
  article: string;
  severity: string;
  changed_articles: string[];
  law?: string;
  law_code?: string;
  matched_references?: Array<{
    law_code: string;
    law: string;
    article: string;
    changed_articles: string[];
  }>;
};

export type LawCorpusUpdateApproval = {
  id: string;
  approver_email: string;
  decision: "pending" | "approved" | "rejected";
  note: string;
  decided_at: string | null;
};

export type LawCorpusUpdate = {
  id: string;
  law_code: string;
  law_name: string;
  corpus_version: string;
  previous_version: string;
  status: "pending" | "applied" | "discarded" | "rolled_back";
  note: string;
  diff: LawCorpusDiff;
  affected_rules: LawAffectedRule[];
  // 本租户问答记录对删除条文的引用统计；仅详情/创建接口返回
  qa_references: LawQaReferenceCheck | null;
  approvers: string[];
  approval_threshold: number;
  approvals: LawCorpusUpdateApproval[];
  created_by: string;
  applied_by: string;
  applied_at: string | null;
  rolled_back_by: string;
  rolled_back_at: string | null;
  // 回滚会签：申请人与申请时间；非空表示回滚申请待会签
  rollback_requested_by: string;
  rollback_requested_at: string | null;
  rollback_approvals: LawCorpusUpdateApproval[];
  created_at: string;
};

export type LawCorpusUpdatePage = {
  items: LawCorpusUpdate[];
  total: number;
  limit: number;
  offset: number;
};

export type LawCorpusApplyResult = {
  update: LawCorpusUpdate;
  index: Record<string, string | number>;
};

export type LawCorpusRollbackResult = {
  update: LawCorpusUpdate;
  result: Record<string, string | number>;
  // 需要会签：true 表示回滚已登记为申请，等会签达到阈值后自动执行
  pending: boolean;
};

/** 受影响历史工作：审查结论引用快照的收录状态（旧记录可能缺省）。 */
export type LawUpdateImpactSnapshotStatus =
  | "captured"
  | "article_not_indexed"
  | "law_code_missing"
  | (string & {});

/** 法规更新单影响面中命中的审查结论（只读）。 */
export type LawUpdateImpactFinding = {
  finding_id: string;
  rule_id: string;
  rule_name: string;
  severity: string;
  law: string;
  article: string;
  /** 复核状态：pending / accepted / rejected */
  decision_status: string;
  decision_note: string;
  /** 审查时保存的引用条文号；未保存时为空串 */
  snapshot_article_no: string;
  snapshot_status: LawUpdateImpactSnapshotStatus;
};

/** 受影响的审查（仅按已保存引用快照精确匹配）。 */
export type LawUpdateImpactReview = {
  review_id: string;
  document_filename: string;
  /** 审查状态：pending / running / completed / failed 等 */
  review_status: string;
  created_at: string;
  /** 该审查精确命中的结论总数（matched_findings 可能被展示上限截断） */
  matched_finding_count: number;
  matched_findings: LawUpdateImpactFinding[];
};

/** 受影响的整改任务（只读；可经 /remediation?task=<task_id> 打开对应任务）。 */
export type LawUpdateImpactTask = {
  task_id: string;
  title: string;
  /** 整改状态：open / in_progress / pending_review / verified / closed */
  status: string;
  owner_email: string;
  due_at: string | null;
  finding_id: string;
  review_id: string;
  rule_id: string;
  rule_name: string;
};

/** 影响摘要：仅统计已保存引用快照的精确匹配结果。 */
export type LawUpdateImpactSummary = {
  changed_articles: string[];
  affected_review_count: number;
  affected_finding_count: number;
  affected_task_count: number;
  active_task_count: number;
};

/** 「可能相关」折叠区的匹配依据：法规+条号线索 / 规则映射线索。 */
export type LawUpdateImpactPossibleReason =
  | "law_article"
  | "rule_mapping"
  | (string & {});

/** 「可能相关」折叠区的一条旧结论（仅线索、未核实）。 */
export type LawUpdateImpactPossibleFinding = {
  finding_id: string;
  rule_id: string;
  rule_name: string;
  severity: string;
  law: string;
  article: string;
  decision_status: string;
  decision_note: string;
  match_reason: LawUpdateImpactPossibleReason;
  match_detail: string;
  matched_articles: string[];
};

/** 「可能相关」折叠区按审查分组的候选。 */
export type LawUpdateImpactPossibleReview = {
  review_id: string;
  document_filename: string;
  review_status: string;
  created_at: string;
  candidates: LawUpdateImpactPossibleFinding[];
};

/** 只读「可能相关」折叠区：不进入精确计数、不生成复查提示。 */
export type LawUpdateImpactPossibleRelated = {
  note: string;
  review_count: number;
  finding_count: number;
  truncated: boolean;
  reviews: LawUpdateImpactPossibleReview[];
};

/** GET /api/v1/law/updates/{update_id}/impact 的 data（只读）。 */
export type LawUpdateImpact = {
  update_id: string;
  law_code: string;
  law_name: string;
  update_status: string;
  summary: LawUpdateImpactSummary;
  reviews: LawUpdateImpactReview[];
  tasks: LawUpdateImpactTask[];
  possible_related: LawUpdateImpactPossibleRelated;
  notes: string[];
};

/** 法规变更复查提示的状态：open / review_scheduled / no_action / snoozed / withdrawn。 */
export type LawImpactNoticeStatus =
  | "open"
  | "review_scheduled"
  | "no_action"
  | "snoozed"
  | "withdrawn";

/** 复查提示中命中的规则摘要（来自审查时的引用快照）。 */
export type LawImpactNoticeRule = {
  rule_id: string;
  rule_name: string;
  article: string;
};

/** 一条按“更新单 + 项目（审查）”合并、去重后的法规变更复查提示。 */
export type LawImpactNotice = {
  id: string;
  update_id: string;
  law_code: string;
  law_name: string;
  corpus_version: string;
  previous_version: string;
  update_status: string;
  review_id: string;
  document_filename: string;
  finding_ids: string[];
  task_ids: string[];
  rule_summaries: LawImpactNoticeRule[];
  assignee_emails: string[];
  status: LawImpactNoticeStatus;
  note: string;
  acted_by: string;
  acted_at: string | null;
  remind_at: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
};

export type LawImpactNoticeList = {
  items: LawImpactNotice[];
  total: number;
};

export type LawImpactNoticeGenerateResult = {
  update_id: string;
  created: number;
  refreshed: number;
  unchanged: number;
  skipped: number;
  notices: LawImpactNotice[];
};

export type LawImpactNoticeAction = "schedule_review" | "no_action" | "snooze";

export type LawImpactNoticeActionPayload = {
  action: LawImpactNoticeAction;
  note?: string;
  remind_at?: string | null;
};

export type LawSource = {
  id: string;
  law_code: string;
  law_name: string;
  url: string;
  status: "ok" | "changed" | "error";
  error: string;
  check_interval_minutes: number;
  consecutive_failures: number;
  enabled: boolean;
  last_checked_at: string | null;
  last_changed_at: string | null;
  next_attempt_at: string | null;
  segment_count: number;
  changed_sections: string[];
  draft_update_id: string;
  created_at: string;
};

export type LawSourcePage = {
  items: LawSource[];
  total: number;
  limit: number;
  offset: number;
};

export type LawSourceDiffSegment = {
  // equal 未变 / delete 旧文 / insert 新文
  op: "equal" | "delete" | "insert" | string;
  text: string;
};

export type LawSourceStructuredChange = {
  // paragraph 款 / item 项
  kind: "paragraph" | "item" | string;
  type: "added" | "removed" | "updated" | string;
  old_index: number | null;
  new_index: number | null;
  old_label: string;
  new_label: string;
  old: string;
  new: string;
};

export type LawSourceStructuredDiff = {
  summary?: {
    paragraphs_old: number;
    paragraphs_new: number;
    items_old: number;
    items_new: number;
    added: number;
    removed: number;
    updated: number;
  };
  changes?: LawSourceStructuredChange[];
  // 单条号内变化条数超出上限被截断
  truncated?: boolean;
};

export type LawSourceDiffSection = {
  article_no: string;
  // added 新增条 / removed 删除条 / updated 修订
  status: "added" | "removed" | "updated" | string;
  segments: LawSourceDiffSegment[];
  // 修订条号的款/项结构化差异；历史记录可能没有该字段
  structured?: LawSourceStructuredDiff;
};

export type LawSourceChangeDiff = {
  sections?: LawSourceDiffSection[];
  // 条数或片段过多被截断
  truncated?: boolean;
  // 结构化差异因总载荷上限被摘除部分条号
  structured_truncated?: boolean;
};

export type LawSourceChange = {
  id: string;
  source_id: string;
  law_code: string;
  changed_sections: string[];
  // 逐字差异（有上限）；无旧正文快照或超限时为空对象
  diff: LawSourceChangeDiff;
  trigger: "auto" | "manual" | string;
  detected_at: string;
  acknowledged_at: string | null;
  acknowledged_by: string;
};

export type LawSourceChangePage = {
  items: LawSourceChange[];
  total: number;
  limit: number;
  offset: number;
  // 该来源待确认总数，不随筛选变化
  pending_total: number;
};

export type LawSourceChangeAckResult = {
  // 本次新置为已确认的条数（此前已确认的不重复计数）
  acknowledged: number;
  // 该来源剩余待确认条数：为 0 时来源状态回到 ok
  pending_total: number;
  source: LawSource;
};

export type LawSourceCheckResult = {
  source: LawSource;
  changed: boolean;
  first_baseline: boolean;
  previous_status: string;
};

export type DpiaOption = {
  key: string;
  label: string;
  score: number;
};

export type DpiaQuestion = {
  id: string;
  text: string;
  required: boolean;
  advice: string;
  options: DpiaOption[];
};

export type DpiaScenario = {
  code: string;
  name: string;
  base_score: number;
  questions: string[];
};

export type DpiaTemplate = {
  version: string;
  thresholds: Record<string, number>;
  scenarios: DpiaScenario[];
  questions: DpiaQuestion[];
};

export type DpiaAssessment = {
  id: string;
  title: string;
  scenario: string;
  scenario_name: string;
  answers: Record<string, string>;
  score: number;
  risk_level: "high" | "medium" | "low";
  mandatory_missing: { id: string; text: string }[];
  conclusion: string;
  status: "draft" | "completed";
  previous_id: string | null;
  version: number;
  created_by: string;
  created_at: string;
};

export type DpiaPage = {
  items: DpiaAssessment[];
  total: number;
  limit: number;
  offset: number;
};

export type DpiaVersionBrief = {
  id: string;
  title: string;
  version: number;
  score: number;
  risk_level: "high" | "medium" | "low";
  status: "draft" | "completed";
  created_at: string;
};

export type DpiaAnswerChange = {
  id: string;
  text: string;
  base_key: string;
  base_label: string;
  target_key: string;
  target_label: string;
  base_score: number;
  target_score: number;
};

export type DpiaCompare = {
  base: DpiaVersionBrief;
  target: DpiaVersionBrief;
  score_delta: number;
  risk_changed: boolean;
  risk_direction: "up" | "down" | "same";
  changes: DpiaAnswerChange[];
  unchanged: number;
};

export type ProductObservation = {
  key: string;
  label: string;
  status: "present" | "absent" | "unknown" | "warning";
  severity: "info" | "low" | "medium" | "high";
  evidence: string;
  detail: Record<string, unknown>;
  heuristic: string;
  false_positive_hint: string;
};

export type ProductReviewerNote = {
  id: string;
  run_id: string;
  model: string;
  prompt_version: string;
  target_type: "conclusion" | "observation" | "finding" | "report";
  target_key: string;
  stance: "support" | "question" | "supplement";
  comment: string;
  quote: string;
  acknowledged_at: string | null;
  acknowledged_by: string;
  acknowledged_reason: string;
  ignored_at: string | null;
  ignored_by: string;
  ignored_reason: string;
  created_at: string;
};

export type ProductContentReviewSummary = {
  review_id: string;
  status: string;
  findings_count: number;
  high: number;
  medium: number;
  low: number;
  gap_count: number;
  semantic_status: string;
  rule_set_version: string;
  error: string | null;
};

export type ProductReviewSummary = {
  id: string;
  title: string;
  input_url: string;
  source_kind: string;
  fetch_status: string;
  policy_status: string;
  status: "pending" | "running" | "completed" | "failed";
  verdict: string;
  verdict_label: string;
  reviewer_status: string;
  created_at: string;
};

export type ProductReviewDetail = {
  id: string;
  title: string;
  input_url: string;
  final_url: string;
  source_kind: string;
  fetch_status: string;
  fetch_error: string;
  http_status: number;
  fetched_at: string | null;
  html_sha256: string;
  snapshot_bytes: number;
  page_title: string;
  page_text_chars: number;
  content_warning: string;
  policy_found: boolean;
  policy_url: string;
  policy_status: string;
  document_id: string | null;
  review_id: string | null;
  status: "pending" | "running" | "completed" | "failed";
  verdict: string;
  verdict_label: string;
  verdict_basis: Record<string, unknown>;
  reviewer_status: string;
  reviewer_model: string;
  reviewer_prompt_version: string;
  reviewer_error: string;
  reviewer_reviewed_at: string | null;
  observations: ProductObservation[];
  review_summary: ProductContentReviewSummary | null;
  reviewer_notes: ProductReviewerNote[];
  created_by: string;
  created_at: string;
  updated_at: string;
};

export type ProductReviewPage = {
  items: ProductReviewSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type ProductReviewerRun = {
  run_id: string;
  model: string;
  prompt_version: string;
  notes: ProductReviewerNote[];
};

export type CrossBorderQuestionOption = {
  key: string;
  label: string;
};

export type CrossBorderQuestion = {
  id: string;
  text: string;
  required: boolean;
  type: "single" | "multi" | "text";
  options: CrossBorderQuestionOption[];
  advice: string;
  max_length?: number | null;
};

export type CrossBorderExemption = {
  key: string;
  text: string;
  citation: string;
};

export type CrossBorderTemplate = {
  questionnaire_version: string;
  rule_version: string;
  questions: CrossBorderQuestion[];
  exemptions: CrossBorderExemption[];
};

export type CrossBorderObligation = {
  id: string;
  title: string;
  requirement: string;
  citation: { code: string; law: string; article: string; note: string };
  applicable: boolean;
  kind: "mandatory" | "recommended";
  status: "done" | "partial" | "missing" | "todo" | "na";
  advice: string;
};

export type CrossBorderCitation = {
  code: string;
  law: string;
  article: string;
  note: string;
};

export type CrossBorderAssessment = {
  id: string;
  title: string;
  questionnaire_version: string;
  rule_version: string;
  answers: Record<string, string | string[]>;
  route: string;
  route_label: string;
  obligations: CrossBorderObligation[];
  missing: { id: string; text: string }[];
  citations: CrossBorderCitation[];
  boundary_notes: string[];
  conclusion: string;
  status: "completed" | "draft";
  previous_id: string | null;
  version: number;
  created_by: string;
  created_at: string;
  updated_at: string;
};

export type CrossBorderPage = {
  items: CrossBorderAssessment[];
  total: number;
  limit: number;
  offset: number;
};

export type CrossBorderVersionBrief = {
  id: string;
  title: string;
  version: number;
  route: string;
  route_label: string;
  status: "completed" | "draft";
  created_at: string;
};

export type CrossBorderAnswerChange = {
  id: string;
  text: string;
  base_value: string;
  target_value: string;
};

export type CrossBorderCompare = {
  base: CrossBorderVersionBrief;
  target: CrossBorderVersionBrief;
  route_changed: boolean;
  changes: CrossBorderAnswerChange[];
  unchanged: number;
};

export type IncidentSla = {
  deadline: string;
  hours_left: number;
  overdue: boolean;
  regulator_notified: boolean;
  notified_at: string;
};

export type Incident = {
  id: string;
  title: string;
  discovered_at: string;
  occurred_at: string | null;
  categories: string[];
  affected_count: number;
  severity: "high" | "medium" | "low";
  description: string;
  measures: string;
  status: "reported" | "assessing" | "notifying" | "closed";
  notify_regulator: boolean;
  notify_individuals: boolean;
  notified_regulator_at: string | null;
  notified_individuals_at: string | null;
  created_by: string;
  created_at: string;
  sla: IncidentSla;
};

export type IncidentPage = {
  items: Incident[];
  total: number;
  limit: number;
  offset: number;
};

export type IncidentStats = {
  total: number;
  by_status: Record<string, number>;
  by_severity: Record<string, number>;
  by_category: Record<string, number>;
  notify_required: number;
  notified_regulator: number;
  overdue_regulator: number;
  remediation_tasks: number;
  incidents_with_remediation: number;
  trend: { date: string; count: number }[];
};

export type IncidentNotifyChannel = {
  channel: string;
  delivered: boolean;
  error: string;
};

export type IncidentNotifyResult = {
  channels: IncidentNotifyChannel[];
};

export type RemediationEvent = {
  id: string;
  action: string;
  from_status: string;
  to_status: string;
  actor_email: string;
  note: string;
  created_at: string;
};

export type RemediationApproval = {
  id: string;
  approver_email: string;
  decision: "pending" | "approved" | "rejected";
  note: string;
  decided_at: string | null;
};

export type AlertDelivery = {
  id: string;
  channel: string;
  event: string;
  target: string;
  status: "sent" | "failed";
  attempts: number;
  last_error: string;
  related_id: string;
  payload_digest: string;
  next_attempt_at: string | null;
  created_at: string;
  updated_at: string;
};

export type AlertDeliveryDetail = AlertDelivery & {
  payload: Record<string, unknown>;
};

export type AlertDeliveryRetryResult = {
  id: string;
  delivered: boolean;
  attempts: number;
  error: string;
};

export type AlertDeliveryRetryBatch = {
  attempted: number;
  succeeded: number;
  failed: number;
  items: AlertDeliveryRetryResult[];
};

export type AlertDeliveryPage = {
  items: AlertDelivery[];
  total: number;
  limit: number;
  offset: number;
};

export type AlertDeliveryEventStat = {
  event: string;
  sent: number;
  failed: number;
  total: number;
};

export type AlertDeliveryChannelStat = {
  channel: string;
  sent: number;
  failed: number;
  total: number;
};

export type AlertDeliveryDailyPoint = {
  date: string;
  sent: number;
  failed: number;
  total: number;
};

export type AlertDeliveryReasonStat = {
  reason: string;
  count: number;
};

export type AlertDeliveryStats = {
  window_days: number;
  since: string | null;
  until: string | null;
  total: number;
  sent: number;
  failed: number;
  success_rate: number | null;
  by_event: AlertDeliveryEventStat[];
  by_channel: AlertDeliveryChannelStat[];
  daily: AlertDeliveryDailyPoint[];
  by_reason: AlertDeliveryReasonStat[];
};

export type RemediationAttachment = {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  uploaded_by: string;
  created_at: string;
};

export type RemediationReopenRequest = {
  id: string;
  task_id: string;
  requested_by: string;
  reason: string;
  status: "pending" | "approved" | "rejected";
  decided_by: string;
  decided_at: string | null;
  decision_note: string;
  created_at: string;
};

export type RemediationTask = {
  id: string;
  title: string;
  source: string;
  source_id: string;
  /** 由审查结论生成时记录风险项 id，可回跳审查详情 */
  finding_id?: string;
  severity: "high" | "medium" | "low";
  owner_email: string;
  due_at: string | null;
  description: string;
  status: "open" | "in_progress" | "pending_review" | "verified" | "closed";
  verification_note: string;
  verified_by: string;
  verified_at: string | null;
  approvers: string[];
  approval_threshold: number;
  reminder_sent_at: string | null;
  escalated_at: string | null;
  reopen_count: number;
  pending_reopen: boolean;
  pending_reopen_request: RemediationReopenRequest | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  overdue: boolean;
  events: RemediationEvent[];
  approvals: RemediationApproval[];
  attachments: RemediationAttachment[];
};

export type RemediationPage = {
  items: RemediationTask[];
  total: number;
  limit: number;
  offset: number;
};

export type RemediationBatchTransferItem = {
  task_id: string;
  result: "updated" | "skipped";
  reason: string;
  previous_owner: string;
  owner_email: string;
};

export type RemediationBatchTransferResult = {
  requested: number;
  updated: number;
  skipped: number;
  items: RemediationBatchTransferItem[];
};

export type RemediationStats = {
  open: number;
  in_progress: number;
  pending_review: number;
  verified: number;
  closed: number;
  overdue: number;
  due_soon: number;
  escalated: number;
  reopened: number;
  reopen_total: number;
  reopen_pending: number;
  by_source: Record<string, number>;
};

/** 修订稿复查中引用的审查摘要（原审查 / 修订稿审查）。 */
export type RevisionReviewInfo = {
  id: string;
  document_filename: string;
  status: string;
  rule_set_version: string;
};

/** 修订稿审查中的一条命中（用于 matched 与 new_findings 的证据展示）。 */
export type RevisionEvidenceFinding = {
  finding_id: string;
  rule_id: string;
  rule_name: string;
  category: string;
  severity: string;
  law: string;
  article: string;
  evidence_quote: string;
  segment_index: number | null;
};

/** 原审查中的一条问题；status 为原结论的复核状态。 */
export type RevisionOriginalFinding = {
  finding_id: string;
  rule_id: string;
  rule_name: string;
  category: string;
  severity: string;
  law: string;
  article: string;
  law_code: string;
  status: "pending" | "accepted" | "rejected";
  decision_note: string;
  evidence_quote: string;
  segment_index: number | null;
  /** 是否就是本整改任务对应的 finding */
  is_task_finding: boolean;
};

export type RevisionOldFindingOutcome =
  | "still_present"
  | "possibly_resolved"
  | "rule_unavailable";

/** 原问题在新稿中的比较结果；matched 仅当新稿再次命中时非空。 */
export type RevisionOldFindingResult = {
  original: RevisionOriginalFinding;
  outcome: RevisionOldFindingOutcome;
  outcome_label: string;
  note: string;
  matched: RevisionEvidenceFinding | null;
};

export type RevisionComparisonSummary = {
  original_total: number;
  still_present: number;
  possibly_resolved: number;
  rule_unavailable: number;
  new_total: number;
};

/** 只有新审查 completed 时后端才计算比较结果。 */
export type RevisionComparison = {
  rule_set_changed: boolean;
  rule_set_warning: string;
  summary: RevisionComparisonSummary;
  old_findings: RevisionOldFindingResult[];
  new_findings: RevisionEvidenceFinding[];
  disclaimer: string;
};

export type RevisionCheckStatus = "pending" | "ready" | "new_review_failed";

/** 人工确认的复查结论；与后端 Literal 保持一致。 */
export type RevisionConfirmationDecision =
  | "resolved"
  | "still_open"
  | "insufficient";

/**
 * 复查记录的人工确认（一次性保存，不可再次编辑）。
 * 仅记录结论并写入之后的审查报告，不改变整改任务状态、验收字段或原结论。
 */
export type RevisionCheckConfirmation = {
  decision: RevisionConfirmationDecision;
  decision_label: string;
  note: string;
  confirmed_by: string;
  confirmed_at: string;
};

/**
 * 整单确认的一次追加式更正记录（CR-20270101-002）：保留更正前后结论/意见与理由；
 * 当前有效确认始终看 confirmation，本列表只作追加历史（按更正时间正序）。
 */
export type RevisionCheckAmendment = {
  id: string;
  previous_decision: RevisionConfirmationDecision;
  previous_decision_label: string;
  previous_note: string;
  decision: RevisionConfirmationDecision;
  decision_label: string;
  note: string;
  reason: string;
  amended_by: string;
  created_at: string;
};

/** 逐项人工处置的结论；与整单确认共用同一枚举（resolved / still_open / insufficient）。 */
export type RevisionDispositionDecision = RevisionConfirmationDecision;

/**
 * 单个旧问题的人工处置（仅保存过的项由后端返回，按原问题顺序）。
 * 仅记录复查结论，不改变整改任务状态、验收字段、原 finding 决策或整单 confirmation。
 */
export type RevisionFindingDisposition = {
  finding_id: string;
  decision: RevisionDispositionDecision;
  decision_label: string;
  note: string;
  decided_by: string;
  decided_at: string;
};

/** 逐项处置汇总：total=旧问题总数，undisposed=未逐项处置数量，已处置=total-undisposed。 */
export type RevisionDispositionSummary = {
  total: number;
  resolved: number;
  still_open: number;
  insufficient: number;
  undisposed: number;
};

/**
 * 修订稿复查记录（只读比较，不自动改变整改任务状态）。
 * 后端 schema 名为 RevisionCheckRead，这里沿用前端命名 RevisionCheck。
 */
export type RevisionCheck = {
  id: string;
  task_id: string;
  task_finding_id: string;
  original_review: RevisionReviewInfo;
  new_review: RevisionReviewInfo;
  created_by: string;
  created_at: string;
  status: RevisionCheckStatus;
  message: string;
  comparison: RevisionComparison | null;
  /** 人工确认记录；未确认为 null。 */
  confirmation: RevisionCheckConfirmation | null;
  /** 整单确认的追加式更正记录（按更正时间正序）；无更正时为空数组或缺省。 */
  amendments?: RevisionCheckAmendment[];
  /** 逐项人工处置（仅已保存项，按原问题顺序）；不改变任务状态或整单 confirmation。 */
  dispositions: RevisionFindingDisposition[];
  /** 逐项处置汇总；已逐项处置数量 = total - undisposed。 */
  disposition_summary: RevisionDispositionSummary;
};

export type RevisionCheckPage = {
  items: RevisionCheck[];
  total: number;
};

/** 账号级助手偏好：优化提示词时参考的通用人设 / 个性 / 常用行为风格（CR-352）。 */
export type AssistantPrefs = {
  persona_prompt: string;
  personality: string;
  behavior_style: string;
};

/** 账号当日额度：优化提示词每日上限 / 已用 / 剩余（剩余 -1 表示不限额，CR-356）。 */
export type AccountQuota = {
  optimize_daily_quota: number;
  optimize_used_today: number;
  optimize_remaining: number;
};

/** 优化提示词的受限上下文：当前项目名与本次对话摘录（CR-354）。 */
export type PromptOptimizeContext = {
  project?: string;
  conversation?: { role: "user" | "assistant"; text: string }[];
};

/** 提示词优化结果：engine=llm 为元提示改写，engine=template 为模板兜底（CR-354）。 */
export type PromptOptimizeResult = {
  optimized: string;
  engine: "llm" | "template";
  changes: string[];
  questions: string[];
  intent: string;
  model: string;
  prompt_version: string;
  duration_ms: number;
  degraded_reason: string;
  context_turns: number;
  context_chars: number;
  preferences_used: boolean;
};
