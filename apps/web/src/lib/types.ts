export type User = {
  id: string;
  tenant_id: string;
  email: string;
  display_name: string;
  roles: string[];
  is_superuser: boolean;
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
  evidences: Evidence[];
};

export type ReviewJob = {
  status: string;
  attempts: number;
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
  detail: Record<string, unknown>;
  created_at: string;
};

export type AuditLogPage = {
  items: AuditLogItem[];
  total: number;
  limit: number;
  offset: number;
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
