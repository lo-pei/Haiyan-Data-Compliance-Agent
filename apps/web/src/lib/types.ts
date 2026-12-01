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
  severity: "high" | "medium" | "low";
  law: string;
  article: string;
  source: string;
  confidence: number;
  suggestion: string;
  segment_index: number | null;
  char_start: number;
  char_end: number;
  evidences: Evidence[];
};

export type Review = {
  id: string;
  document_id: string;
  status: string;
  rule_set_version: string;
  findings_count: number;
  created_at: string;
  findings: Finding[];
};
