import type {
  AccountQuota,
  AlertDelivery,
  AlertDeliveryDetail,
  AlertDeliveryPage,
  AlertDeliveryRetryBatch,
  AlertDeliveryStats,
  ApiKeyCreated,
  ApiKeyItem,
  ApiKeyListItem,
  ApiKeyUsagePoint,
  ApprovalGroups,
  AssetField,
  AssetFieldPage,
  AssetImportResult,
  AssetStats,
  AssistantPrefs,
  AttachmentLimits,
  AttachmentUsage,
  AuditEventCount,
  AuditLogPage,
  BatchReviewResult,
  ClassificationLevel,
  ClassificationCustomRule,
  ClassificationRuleTestResult,
  ClassificationRestorePreview,
  ClassificationRuleVersionPage,
  ClassificationSettings,
  CitationComparison,
  CrossBorderAssessment,
  CrossBorderCompare,
  CrossBorderPage,
  CrossBorderTemplate,
  DataMap,
  DataSourceDetail,
  DataSourceItem,
  DataSourceSyncResult,
  DocumentItem,
  DpiaAssessment,
  DpiaCompare,
  DpiaPage,
  DpiaTemplate,
  Finding,
  FindingDecisionPage,
  Incident,
  IncidentEmailTemplatePreview,
  IncidentEmailTemplateSettings,
  IncidentEmailTemplateTestResult,
  IncidentNotifyResult,
  IncidentPage,
  IncidentStats,
  LawApprovers,
  LawArticle,
  LawArticlePage,
  LawAskResult,
  LawCatalogItem,
  LawCorpusApplyResult,
  LawCorpusRollbackResult,
  LawCorpusUpdate,
  LawCorpusUpdatePage,
  LawImpactNotice,
  LawImpactNoticeActionPayload,
  LawImpactNoticeGenerateResult,
  LawImpactNoticeList,
  LawQaCitationSnapshot,
  LawQaFeedbackStats,
  LawQaRecord,
  LawQaRecordPage,
  LawQaSession,
  LawQaSessionPage,
  LawSource,
  LawSourceChangeAckResult,
  LawSourceChangePage,
  LawSourceCheckResult,
  LawSourcePage,
  LawUpdateImpact,
  OpenApiMeta,
  OpenApiRequestLogPage,
  ProductReviewDetail,
  ProductReviewPage,
  ProductReviewerNote,
  ProductReviewerRun,
  PromptOptimizeContext,
  PromptOptimizeResult,
  Review,
  ReviewPage,
  ReviewRemediationResult,
  ReviewStats,
  ReportCoverSettings,
  ReportFormat,
  ReportSettings,
  ReportSnapshot,
  ReportSnapshotPage,
  ReportWordLayoutSettings,
  RemediationAlertRecipients,
  RemediationApprovers,
  RemediationAttachment,
  RemediationBatchTransferResult,
  RemediationEmailTemplatePreview,
  RemediationEmailTemplates,
  RemediationEmailTemplateTestResult,
  RemediationPage,
  RemediationReopenApproval,
  RemediationReopenLimit,
  RemediationReopenRequest,
  RemediationStats,
  RemediationTask,
  RevisionCheck,
  RevisionCheckPage,
  RevisionConfirmationDecision,
  RevisionDispositionDecision,
  Segment,
  SourceSyncPage,
  SyncAlert,
  User,
  AdminUser,
  AdminUserPage,
  RoleOption,
  WorkbenchContinue,
} from "@/lib/types";

const CONFIGURED_BASE = process.env.NEXT_PUBLIC_API_BASE;
const USER_KEY = "idca.user";

/** 默认跟随页面主机名，保证 Cookie 同站，避免 SameSite 拦截。 */
export function baseUrl(): string {
  if (CONFIGURED_BASE) return CONFIGURED_BASE;
  if (typeof window === "undefined") return "http://127.0.0.1:8000";
  return `http://${window.location.hostname}:8000`;
}

export function assistantArtifactFileUrl(path: string): string {
  return `${baseUrl()}/api/v1/assistant/artifacts/file?path=${encodeURIComponent(path)}`;
}

type Envelope<T> = {
  code: number;
  message: string;
  data: T;
  trace_id: string;
};

export class ApiError extends Error {
  constructor(
    readonly code: number,
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** 只缓存展示用的用户信息；访问令牌改由 httpOnly Cookie 承载。 */
export function getUser(): User | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export function clearSession(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(USER_KEY);
}

async function refreshSession(): Promise<boolean> {
  try {
    const response = await fetch(`${baseUrl()}/api/v1/auth/refresh`, {
      method: "POST",
      credentials: "include",
    });
    return response.ok;
  } catch {
    return false;
  }
}

function isAuthPath(path: string): boolean {
  return path === "/api/v1/auth/login" || path === "/api/v1/auth/refresh";
}

async function request<T>(path: string, init?: RequestInit, retry = true): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${baseUrl()}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  const payload = (await response.json().catch(() => null)) as Envelope<T> | null;

  // 访问令牌过期：用刷新令牌换一次，仍失败才回登录页
  if (response.status === 401 && retry && !isAuthPath(path)) {
    if (await refreshSession()) return request<T>(path, init, false);
    clearSession();
    if (typeof window !== "undefined" && window.location.pathname !== "/login") {
      window.location.href = "/login";
    }
    throw new ApiError(payload?.code ?? 401, "登录状态已失效，请重新登录", 401);
  }

  if (!response.ok || !payload || payload.code !== 0) {
    throw new ApiError(
      payload?.code ?? response.status,
      payload?.message ?? "请求失败，请稍后重试",
      response.status,
    );
  }

  return payload.data;
}

export async function login(email: string, password: string): Promise<User> {
  const data = await request<{ access_token: string; user: User }>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  window.localStorage.setItem(USER_KEY, JSON.stringify(data.user));
  return data.user;
}

export async function logout(): Promise<void> {
  try {
    await request<{ logged_out: boolean }>("/api/v1/auth/logout", { method: "POST" }, false);
  } catch {
    // 服务端清理失败也要让本地立即退出，Cookie 交给下次请求的 401 处理
  }
  clearSession();
}

export function fetchMe(): Promise<User> {
  return request<User>("/api/v1/auth/me");
}

export async function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  await request<{ changed: boolean }>("/api/v1/auth/change-password", {
    method: "POST",
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
}

/** 删除自己的账号并清理个人数据（需当前密码 + 确认短语「删除账号」）。 */
export async function deleteMyAccount(
  password: string,
  confirmText: string,
): Promise<{ deleted: boolean; sessions_deleted?: number }> {
  return request<{ deleted: boolean; sessions_deleted?: number }>(
    "/api/v1/auth/me",
    {
      method: "DELETE",
      body: JSON.stringify({ password, confirm_text: confirmText }),
    },
  );
}

/** 写入本地缓存的用户信息并通知页面外壳即时刷新（显示名 / 头像等）。 */
function storeUser(user: User): User {
  window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  window.dispatchEvent(new CustomEvent("idca:user-updated"));
  return user;
}

/** 更新自己的资料（账号名称 / 邮箱 / 手机号 / 微信），仅改传入的字段（CR-331/CR-356）。 */
export async function updateProfile(payload: {
  display_name?: string;
  email?: string;
  phone?: string;
  wechat?: string;
}): Promise<User> {
  const user = await request<User>("/api/v1/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return storeUser(user);
}

/** 上传 / 替换头像（data URL，PNG/JPEG/WebP，≤200KB；CR-356）。 */
export async function updateAvatar(avatar: string): Promise<User> {
  const user = await request<User>("/api/v1/auth/me/avatar", {
    method: "PUT",
    body: JSON.stringify({ avatar }),
  });
  return storeUser(user);
}

/** 移除头像（CR-356）。 */
export async function clearAvatar(): Promise<User> {
  const user = await request<User>("/api/v1/auth/me/avatar", { method: "DELETE" });
  return storeUser(user);
}

/** 账号当日额度：优化提示词每日上限 / 已用 / 剩余（CR-356）。 */
export function getMyQuota(): Promise<AccountQuota> {
  return request<AccountQuota>("/api/v1/auth/me/quota");
}

/** 读取自己的助手偏好（人设提示词 / 个性 / 常用行为风格，CR-352）。 */
export function getMyPreferences(): Promise<AssistantPrefs> {
  return request<AssistantPrefs>("/api/v1/auth/me/preferences");
}

/** 保存自己的助手偏好；只作用于当前账号（CR-352）。 */
export function updateMyPreferences(payload: AssistantPrefs): Promise<AssistantPrefs> {
  return request<AssistantPrefs>("/api/v1/auth/me/preferences", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

/** 优化输入框草稿：服务端元提示改写，模型未启用/失败时由后端模板兜底（CR-354）。 */
export function optimizePrompt(
  content: string,
  context?: PromptOptimizeContext,
): Promise<PromptOptimizeResult> {
  return request<PromptOptimizeResult>("/api/v1/prompts/optimize", {
    method: "POST",
    body: JSON.stringify({ content, context }),
  });
}

// 对话页合规助手：服务端 SSE（CR-368）。事件形状对齐 Agent SDK 的核心消息类型：
// system(init) → assistant(thinking/tool_use) → user(tool_result) → stream_event →
// assistant(text) → result。`reply` / `title` / `actions` 是给对话页的扩展字段。
export type AssistantStreamBlock = {
  type: string;
  thinking?: string;
  text?: string;
  id?: string;
  name?: string;
  title?: string;
  input?: Record<string, unknown>;
};

export type AssistantToolResult = {
  type: "tool_result";
  tool_use_id: string;
  name?: string;
  title?: string;
  content: string;
  is_error?: boolean;
  code?: string;
  data?: unknown;
};

export type AssistantArtifact = {
  name: string;
  title?: string;
  path?: string;
  content?: string;
};

export type AssistantStreamReply = {
  title: string;
  body: string;
  actions: { label: string; href: string }[];
  artifacts?: AssistantArtifact[];
};

export type AssistantUsage = {
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  calls?: number;
  [key: string]: unknown;
};

export type AssistantStreamEvent = {
  type: "system" | "assistant" | "user" | "stream_event" | "result" | "artifact";
  artifacts?: AssistantArtifact[];
  subtype?: string;
  is_error?: boolean;
  run_id?: string;
  session_id?: string;
  model?: string;
  provider?: string;
  permission_mode?: string;
  permission_profile?: string;
  tools?: string[];
  mcp_servers?: {
    id: string;
    connector: string;
    connected: boolean;
    tools: number;
    error?: string;
  }[];
  duration_ms?: number;
  num_turns?: number;
  result?: string;
  reply?: AssistantStreamReply | null;
  errors?: string[];
  engine?: string;
  intent?: string;
  usage?: AssistantUsage | null;
  message?: {
    role?: string;
    content?: (AssistantStreamBlock | AssistantToolResult)[];
  };
  event?: {
    type?: string;
    index?: number;
    delta?: { type?: string; text?: string };
  };
};

export async function streamAssistantRun(
  text: string,
  options: {
    sessionId?: string | null;
    project?: string;
    /**
     * P0-2b：本次提问要使用的已解析文档 ID（仅 parsed 且 char_count>0 的 document.id）。
     * 带 document_ids 时服务端只读取这些文档，用本地原文摘录问答并在回答中标注依据。
     */
    documentIds?: string[];
    signal?: AbortSignal;
    onEvent: (event: AssistantStreamEvent) => void;
  },
): Promise<void> {
  const body = JSON.stringify({
    text,
    session_id: options.sessionId ?? null,
    project: options.project ?? "",
    // P0-2b：仅有可用已解析附件时才上送可选字段 document_ids；为空时省略，
    // 兼容尚未升级请求契约的后端（其请求模型仍可能拒绝未知字段）。
    ...(options.documentIds?.length ? { document_ids: options.documentIds } : {}),
  });
  const start = async (retry: boolean): Promise<void> => {
    const response = await fetch(`${baseUrl()}/api/v1/assistant/runs`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body,
      signal: options.signal,
    });
    if (response.status === 401 && retry) {
      if (await refreshSession()) return start(false);
      clearSession();
      if (typeof window !== "undefined" && window.location.pathname !== "/login") {
        window.location.href = "/login";
      }
      throw new ApiError(401, "登录状态已失效，请重新登录", 401);
    }
    if (!response.ok) {
      const payload = (await response.json().catch(() => null)) as
        | Envelope<unknown>
        | { detail?: unknown }
        | null;
      const message =
        payload && "message" in payload && typeof payload.message === "string"
          ? payload.message
          : "请求失败，请稍后重试";
      const code = payload && "code" in payload && typeof payload.code === "number"
        ? payload.code
        : response.status;
      throw new ApiError(code, message, response.status);
    }
    if (!response.body) throw new ApiError(0, "当前浏览器不支持流式响应", 0);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
        let split = buffer.indexOf("\n\n");
        while (split >= 0) {
          const block = buffer.slice(0, split);
          buffer = buffer.slice(split + 2);
          const data = block
            .split("\n")
            .filter((line) => line.startsWith("data:"))
            .map((line) => line.slice(5).trimStart())
            .join("\n");
          if (data) {
            try {
              options.onEvent(JSON.parse(data) as AssistantStreamEvent);
            } catch {
              // 单个坏事件不终止整条流；后续事件仍可送达。
            }
          }
          split = buffer.indexOf("\n\n");
        }
      }
    } finally {
      reader.releaseLock();
    }
  };
  await start(true);
}

// 对话助手服务端运行配置 / 会话（CR-369）。权限四档、模型、MCP 开关与
// 会话历史全部来自服务端；前端不再用 localStorage 决定助手能力。
export type AssistantPermissionMode = {
  id: "view" | "workspace" | "full" | "auto_review";
  label: string;
  description: string;
  effect: string;
  allows_write: boolean;
  warning?: boolean;
  experimental?: boolean;
};

export type AssistantModelOption = {
  id: string;
  name: string;
  provider: string;
  available: boolean;
  description: string;
  reason: string;
  badge?: string;
};

export type AssistantProjectFolder = {
  name: string;
  folder_name: string;
  created_at: string;
  kind?: string;
  path?: string;
};

export type AssistantMcpConnectorOption = {
  id: string;
  name: string;
  logo: string;
  configured: boolean;
  available: boolean;
  read_only: boolean;
  server_id: string;
  reason: string;
};

export type AssistantOptions = {
  permission_modes: AssistantPermissionMode[];
  models: AssistantModelOption[];
  mcp_connectors: AssistantMcpConnectorOption[];
  defaults: {
    permission_mode: string;
    model_id: string;
    mcp_connectors: string[];
  };
  context_window_tokens: number;
  features: {
    mcp_enabled: boolean;
    hooks: Record<string, string[]>;
    subagents: { name: string; title: string; description: string }[];
  };
};

export type AssistantPreferences = {
  permission_mode: string;
  model_id: string;
  mcp_connectors: string[];
  updated_at?: string | null;
};

export type AssistantTraceStep = {
  id: string;
  kind: "thinking" | "tool";
  text?: string;
  name?: string;
  title?: string;
  input?: string;
  status?: "running" | "done" | "error";
  summary?: string;
};

export type AssistantSessionMessage = {
  id: number;
  role: "user" | "assistant";
  text: string;
  reply?: AssistantStreamReply;
  trace?: AssistantTraceStep[];
  error?: string;
  usage?: AssistantUsage | null;
  durationMs?: number;
  createdAt?: string | null;
  artifacts?: AssistantArtifact[];
};

export type AssistantSessionSummary = {
  id: string;
  title: string;
  project: string;
  forked_from_id: string | null;
  message_count: number;
  created_at: string | null;
  updated_at: string | null;
};

export type AssistantSessionDetail = {
  id: string;
  title: string;
  project: string;
  forked_from_id: string | null;
  created_at: string | null;
  updated_at: string | null;
  history_summary?: string;
  messages: AssistantSessionMessage[];
};

export function getAssistantOptions(): Promise<AssistantOptions> {
  return request<AssistantOptions>("/api/v1/assistant/options");
}

export function getAssistantPreferences(): Promise<AssistantPreferences> {
  return request<AssistantPreferences>("/api/v1/assistant/preferences");
}

export function updateAssistantPreferences(
  payload: Pick<AssistantPreferences, "permission_mode" | "model_id" | "mcp_connectors">,
): Promise<AssistantPreferences> {
  return request<AssistantPreferences>("/api/v1/assistant/preferences", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

// MCP 服务器管理（CR-377 服务端租户级注册表）：仅租户管理员可写，token 只在请求体传入、不回显。
export type AssistantMcpServer = {
  id: string;
  connector: string;
  name: string;
  url: string;
  permission: string;
  read_only: boolean;
  enabled: boolean;
  allowed_tools: string[];
  allow_private_networks: boolean;
  timeout_seconds: number;
  has_token: boolean;
  created_at?: string | null;
  updated_at?: string | null;
};

export type AssistantMcpServerCreate = {
  connector: string;
  name: string;
  url: string;
  token?: string;
  permission?: string;
  read_only?: boolean;
  enabled?: boolean;
  allowed_tools?: string[];
  allow_private_networks?: boolean;
  timeout_seconds?: number;
};

export type AssistantMcpServerPatch = Partial<Omit<AssistantMcpServerCreate, "connector">>;

export type AssistantMcpServerTestResult = {
  connected: boolean;
  tools: string[];
  error: string;
};

export function listAssistantMcpServers(): Promise<AssistantMcpServer[]> {
  return request<AssistantMcpServer[]>("/api/v1/assistant/mcp-servers");
}

export function createAssistantMcpServer(
  payload: AssistantMcpServerCreate,
): Promise<AssistantMcpServer> {
  return request<AssistantMcpServer>("/api/v1/assistant/mcp-servers", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateAssistantMcpServer(
  serverId: string,
  payload: AssistantMcpServerPatch,
): Promise<AssistantMcpServer> {
  return request<AssistantMcpServer>(
    `/api/v1/assistant/mcp-servers/${encodeURIComponent(serverId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}

export function deleteAssistantMcpServer(serverId: string): Promise<{ deleted: boolean }> {
  return request<{ deleted: boolean }>(
    `/api/v1/assistant/mcp-servers/${encodeURIComponent(serverId)}`,
    { method: "DELETE" },
  );
}

export function testAssistantMcpServer(
  serverId: string,
): Promise<AssistantMcpServerTestResult> {
  return request<AssistantMcpServerTestResult>(
    `/api/v1/assistant/mcp-servers/${encodeURIComponent(serverId)}/test`,
    { method: "POST" },
  );
}

// 对话助手技能（CR-382）：内置技能启停 + 用户自定义技能（云端）。
export type AssistantSkill = {
  id: string;
  key: string;
  name: string;
  description: string;
  prompt: string;
  triggers: string[];
  builtin: boolean;
  enabled: boolean;
  cloud: boolean;
  created_at?: string | null;
  updated_at?: string | null;
};

export type AssistantSkillCreate = {
  name: string;
  description: string;
  prompt: string;
  triggers: string[];
  enabled: boolean;
};

export type AssistantSkillPatch = Partial<AssistantSkillCreate>;

export function listAssistantSkills(): Promise<AssistantSkill[]> {
  return request<AssistantSkill[]>("/api/v1/assistant/skills");
}

export function createAssistantSkill(payload: AssistantSkillCreate): Promise<AssistantSkill> {
  return request<AssistantSkill>("/api/v1/assistant/skills", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateAssistantSkill(
  skillId: string,
  payload: AssistantSkillPatch,
): Promise<AssistantSkill> {
  return request<AssistantSkill>(
    `/api/v1/assistant/skills/${encodeURIComponent(skillId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
}

export function deleteAssistantSkill(skillId: string): Promise<{ deleted: boolean }> {
  return request<{ deleted: boolean }>(
    `/api/v1/assistant/skills/${encodeURIComponent(skillId)}`,
    { method: "DELETE" },
  );
}

export function listAssistantSessions(
  limit = 20,
  offset = 0,
): Promise<{
  items: AssistantSessionSummary[];
  total: number;
  limit: number;
  offset: number;
}> {
  return request(`/api/v1/assistant/sessions?limit=${limit}&offset=${offset}`);
}

export function ensureAssistantProjectFolder(
  name: string,
  path?: string,
): Promise<AssistantProjectFolder> {
  return request<AssistantProjectFolder>("/api/v1/assistant/projects", {
    method: "POST",
    body: JSON.stringify(path ? { name, path } : { name }),
  });
}

export function renameAssistantProjectFolder(
  oldName: string,
  newName: string,
): Promise<AssistantProjectFolder> {
  return request<AssistantProjectFolder>("/api/v1/assistant/projects", {
    method: "PATCH",
    body: JSON.stringify({ old_name: oldName, new_name: newName }),
  });
}

export function getAssistantSession(id: string): Promise<AssistantSessionDetail> {
  return request<AssistantSessionDetail>(
    `/api/v1/assistant/sessions/${encodeURIComponent(id)}`,
  );
}

export function updateAssistantArtifactFile(
  path: string,
  content: string,
): Promise<{ path: string; bytes: number; updated_session_artifact: boolean }> {
  return request("/api/v1/assistant/artifacts/file", {
    method: "PUT",
    body: JSON.stringify({ path, content }),
  });
}

export function forkAssistantSession(
  id: string,
  title?: string,
): Promise<AssistantSessionDetail> {
  return request<AssistantSessionDetail>(
    `/api/v1/assistant/sessions/${encodeURIComponent(id)}/fork`,
    { method: "POST", body: JSON.stringify(title ? { title } : {}) },
  );
}

export function deleteAssistantSession(id: string): Promise<{ deleted: boolean }> {
  return request(`/api/v1/assistant/sessions/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export type AssistantSessionCompressResult = {
  compressed: boolean;
  summarized_runs: number;
  kept_runs: number;
  method: string;
  summary: string;
  usage: AssistantUsage | null;
  summary_chars: number;
  session: AssistantSessionDetail;
};

export function compressAssistantSession(
  id: string,
  keepLast = 6,
): Promise<AssistantSessionCompressResult> {
  return request<AssistantSessionCompressResult>(
    `/api/v1/assistant/sessions/${encodeURIComponent(id)}/compress`,
    { method: "POST", body: JSON.stringify({ keep_last: keepLast }) },
  );
}

export function cancelAssistantRun(
  runId: string,
): Promise<{ cancelled: boolean; status: string }> {
  return request(`/api/v1/assistant/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
  });
}

export type AssistantUsageSummary = {
  day: string;
  runs: number;
  tool_calls: number;
  compressions: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  quota_tokens: number;
  remaining_tokens: number;
  rate_limit_per_minute: number;
};

export function getAssistantUsage(): Promise<AssistantUsageSummary> {
  return request<AssistantUsageSummary>("/api/v1/assistant/usage");
}

export type AssistantUsagePoint = {
  day: string;
  runs: number;
  tool_calls: number;
  compressions: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
};

export function getAssistantUsageHistory(
  days = 14,
): Promise<AssistantUsagePoint[]> {
  return request<AssistantUsagePoint[]>(
    `/api/v1/assistant/usage-history?days=${days}`,
  );
}

export type AssistantCustomModel = {
  id: string;
  model_id: string;
  name: string;
  base_url: string;
  model: string;
  has_key: boolean;
  enabled: boolean;
  created_at: string | null;
  updated_at: string | null;
};

export function listAssistantCustomModels(): Promise<AssistantCustomModel[]> {
  return request<AssistantCustomModel[]>("/api/v1/assistant/custom-models");
}

export function createAssistantCustomModel(payload: {
  name: string;
  base_url: string;
  model: string;
  api_key: string;
}): Promise<AssistantCustomModel> {
  return request<AssistantCustomModel>("/api/v1/assistant/custom-models", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteAssistantCustomModel(modelId: string): Promise<{
  deleted: boolean;
  model_id: string;
  reset_selection: boolean;
}> {
  return request(`/api/v1/assistant/custom-models/${encodeURIComponent(modelId)}`, {
    method: "DELETE",
  });
}

export type UiPreferencesUpdate = {
  theme_mode: "light" | "dark" | "system";
  theme_accent: "default" | "warm" | "forest" | "violet";
  font_size: "sm" | "md" | "lg" | "xl" | "xxl";
  link_open_mode: "same" | "new_tab";
  tool_content_guard: boolean;
  /** 应用背景板：default 跟随主题 / color 纯色 / image 图片（CR-20261225-465） */
  background_mode: "default" | "color" | "image";
  background_color: string;
  background_image: string;
  background_dim: number;
};

export type UiPreferences = UiPreferencesUpdate & {
  language: string;
  options: {
    theme_modes: { id: string; label: string }[];
    theme_accents: { id: string; label: string }[];
    font_sizes: { id: string; label: string }[];
    link_open_modes: { id: string; label: string }[];
    background_modes: { id: string; label: string }[];
    background_presets: { id: string; label: string; color: string }[];
    languages: { id: string; label: string; available: boolean }[];
  };
  updated_at?: string | null;
};

export function getUiPreferences(): Promise<UiPreferences> {
  return request<UiPreferences>("/api/v1/me/ui-preferences");
}

export function updateUiPreferences(payload: UiPreferencesUpdate): Promise<UiPreferences> {
  return request<UiPreferences>("/api/v1/me/ui-preferences", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getHealth(): Promise<{
  status: string;
  version: string;
  edition: string;
  env: string;
}> {
  return request("/healthz");
}

export function listUserRoles(): Promise<RoleOption[]> {
  return request<RoleOption[]>("/api/v1/users/roles");
}

export function listUsers(
  params: { keyword?: string; limit?: number; offset?: number } = {},
): Promise<AdminUserPage> {
  const query = new URLSearchParams();
  if (params.keyword) query.set("keyword", params.keyword);
  query.set("limit", String(params.limit ?? 20));
  query.set("offset", String(params.offset ?? 0));
  return request<AdminUserPage>(`/api/v1/users?${query.toString()}`);
}

export function createUser(payload: {
  email: string;
  display_name?: string;
  password: string;
  role_codes: string[];
}): Promise<AdminUser> {
  return request<AdminUser>("/api/v1/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateUser(
  userId: string,
  payload: { display_name?: string; role_codes?: string[]; is_active?: boolean },
): Promise<AdminUser> {
  return request<AdminUser>(`/api/v1/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function resetUserPassword(
  userId: string,
  newPassword: string,
): Promise<AdminUser> {
  return request<AdminUser>(`/api/v1/users/${userId}/reset-password`, {
    method: "POST",
    body: JSON.stringify({ new_password: newPassword }),
  });
}

export function listDocuments(
  limit = 20,
  offset = 0,
  keyword = "",
): Promise<DocumentItem[]> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (keyword) query.set("keyword", keyword);
  return request<DocumentItem[]>(`/api/v1/documents?${query.toString()}`);
}

export function listReviews(
  limit = 10,
  offset = 0,
  status = "",
  keyword = "",
  documentId = "",
): Promise<ReviewPage> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (status) query.set("status", status);
  if (keyword) query.set("keyword", keyword);
  if (documentId) query.set("document_id", documentId);
  return request<ReviewPage>(`/api/v1/reviews?${query.toString()}`);
}

export function getReviewStats(): Promise<ReviewStats> {
  return request<ReviewStats>("/api/v1/reviews/stats");
}

/** 工作台「继续处理」：后端已按 review → remediation → assistant 筛选并最多 3 项。 */
export function getWorkbenchContinue(): Promise<WorkbenchContinue> {
  return request<WorkbenchContinue>("/api/v1/workbench/continue");
}

export function listFindingDecisions(
  reviewId: string,
  limit = 10,
  offset = 0,
  filters: { decision?: string; actor?: string; since?: string; until?: string } = {},
): Promise<FindingDecisionPage> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (filters.decision) params.set("decision", filters.decision);
  if (filters.actor) params.set("actor", filters.actor);
  if (filters.since) params.set("since", `${filters.since}T00:00:00`);
  if (filters.until) params.set("until", `${filters.until}T23:59:59`);
  return request<FindingDecisionPage>(
    `/api/v1/reviews/${reviewId}/decisions?${params.toString()}`,
  );
}

export function restoreFindingDecision(
  reviewId: string,
  decisionId: string,
): Promise<Review> {
  return request<Review>(
    `/api/v1/reviews/${reviewId}/decisions/${decisionId}/restore`,
    { method: "POST" },
  );
}

export function restoreFindingDecisionsBatch(
  reviewId: string,
  decisionIds: string[],
): Promise<Review> {
  return request<Review>(
    `/api/v1/reviews/${reviewId}/decisions/restore-batch`,
    { method: "POST", body: JSON.stringify({ decision_ids: decisionIds }) },
  );
}

export function batchCreateReviews(documentIds: string[]): Promise<BatchReviewResult> {
  return request<BatchReviewResult>("/api/v1/reviews/batch", {
    method: "POST",
    body: JSON.stringify({ document_ids: documentIds }),
  });
}

export function getRuleSetMeta(): Promise<{ version: string; count: number }> {
  return request<{ version: string; count: number }>("/api/v1/rules").then(
    (data) => ({ version: data.version, count: data.count }),
  );
}

export function getDocument(documentId: string): Promise<DocumentItem> {
  return request<DocumentItem>(`/api/v1/documents/${documentId}`);
}

export function uploadDocument(file: File, scope = "auto"): Promise<DocumentItem> {
  const body = new FormData();
  body.append("file", file);
  body.append("scope", scope);
  return request<DocumentItem>("/api/v1/documents", { method: "POST", body });
}

export function createReview(documentId: string): Promise<Review> {
  return request<Review>("/api/v1/reviews", {
    method: "POST",
    body: JSON.stringify({ document_id: documentId }),
  });
}

export function getReview(reviewId: string): Promise<Review> {
  return request<Review>(`/api/v1/reviews/${reviewId}`);
}

/** 读取某条结论的审查时引用快照与现行条文对比；只读，不改变复核结论。 */
export function getFindingCitation(
  reviewId: string,
  findingId: string,
): Promise<CitationComparison> {
  return request<CitationComparison>(
    `/api/v1/reviews/${reviewId}/findings/${findingId}/citation`,
  );
}

export function retryReview(reviewId: string): Promise<Review> {
  return request<Review>(`/api/v1/reviews/${reviewId}/retry`, { method: "POST" });
}

export function getReportSettings(): Promise<ReportSettings> {
  return request<ReportSettings>("/api/v1/settings/report");
}

export function updateReportSettings(payload: {
  report_org_name: string;
  report_title: string;
  report_confidential: string;
  default_template: string;
  template_branding: Record<string, { title: string; confidential: string }>;
}): Promise<ReportSettings> {
  return request<ReportSettings>("/api/v1/settings/report", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getAttachmentLimits(): Promise<AttachmentLimits> {
  return request<AttachmentLimits>("/api/v1/settings/attachments");
}

export function getAttachmentUsage(): Promise<AttachmentUsage> {
  return request<AttachmentUsage>("/api/v1/remediation/attachments/usage");
}

export function updateAttachmentLimits(payload: {
  quota_mb: number | null;
  limit: number | null;
}): Promise<AttachmentLimits> {
  return request<AttachmentLimits>("/api/v1/settings/attachments", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getRemediationReopenLimit(): Promise<RemediationReopenLimit> {
  return request<RemediationReopenLimit>("/api/v1/settings/remediation-reopen");
}

export function updateRemediationReopenLimit(payload: {
  limit: number | null;
}): Promise<RemediationReopenLimit> {
  return request<RemediationReopenLimit>("/api/v1/settings/remediation-reopen", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getRemediationReopenApproval(): Promise<RemediationReopenApproval> {
  return request<RemediationReopenApproval>(
    "/api/v1/settings/remediation-reopen-approval",
  );
}

export function updateRemediationReopenApproval(payload: {
  required: boolean | null;
}): Promise<RemediationReopenApproval> {
  return request<RemediationReopenApproval>(
    "/api/v1/settings/remediation-reopen-approval",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
  );
}

export function getRemediationApprovers(): Promise<RemediationApprovers> {
  return request<RemediationApprovers>("/api/v1/settings/remediation-approvers");
}

export function updateRemediationApprovers(payload: {
  by_severity: Record<string, string[]> | null;
}): Promise<RemediationApprovers> {
  return request<RemediationApprovers>("/api/v1/settings/remediation-approvers", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getLawApprovers(): Promise<LawApprovers> {
  return request<LawApprovers>("/api/v1/settings/law-approvers");
}

export function updateLawApprovers(payload: {
  by_law: Record<string, string[]> | null;
}): Promise<LawApprovers> {
  return request<LawApprovers>("/api/v1/settings/law-approvers", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getApprovalGroups(): Promise<ApprovalGroups> {
  return request<ApprovalGroups>("/api/v1/settings/approval-groups");
}

export function updateApprovalGroups(payload: {
  groups: { name: string; members: string[] }[] | null;
}): Promise<ApprovalGroups> {
  return request<ApprovalGroups>("/api/v1/settings/approval-groups", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getReportCover(): Promise<ReportCoverSettings> {
  return request<ReportCoverSettings>("/api/v1/settings/report-cover");
}

export function updateReportCover(payload: {
  cover: { recipient: string; note: string } | null;
}): Promise<ReportCoverSettings> {
  return request<ReportCoverSettings>("/api/v1/settings/report-cover", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getReportWordLayout(): Promise<ReportWordLayoutSettings> {
  return request<ReportWordLayoutSettings>("/api/v1/settings/report-word-layout");
}

export function updateReportWordLayout(payload: {
  layout: string | null;
}): Promise<ReportWordLayoutSettings> {
  return request<ReportWordLayoutSettings>("/api/v1/settings/report-word-layout", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getRemediationAlertRecipients(): Promise<RemediationAlertRecipients> {
  return request<RemediationAlertRecipients>(
    "/api/v1/settings/remediation-alert-recipients",
  );
}

export function updateRemediationAlertRecipients(payload: {
  by_severity: Record<string, string[]> | null;
}): Promise<RemediationAlertRecipients> {
  return request<RemediationAlertRecipients>(
    "/api/v1/settings/remediation-alert-recipients",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
  );
}

export function getRemediationEmailTemplates(): Promise<RemediationEmailTemplates> {
  return request<RemediationEmailTemplates>(
    "/api/v1/settings/remediation-email-templates",
  );
}

export function updateRemediationEmailTemplates(payload: {
  templates: Record<string, { subject: string; body: string }> | null;
}): Promise<RemediationEmailTemplates> {
  return request<RemediationEmailTemplates>(
    "/api/v1/settings/remediation-email-templates",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
  );
}

export function previewRemediationEmailTemplate(payload: {
  event: string;
  subject: string;
  body: string;
}): Promise<RemediationEmailTemplatePreview> {
  return request<RemediationEmailTemplatePreview>(
    "/api/v1/settings/remediation-email-templates/preview",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function testRemediationEmailTemplate(payload: {
  event: string;
  to: string;
}): Promise<RemediationEmailTemplateTestResult> {
  return request<RemediationEmailTemplateTestResult>(
    "/api/v1/settings/remediation-email-templates/test",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function getIncidentEmailTemplate(): Promise<IncidentEmailTemplateSettings> {
  return request<IncidentEmailTemplateSettings>(
    "/api/v1/settings/incident-email-template",
  );
}

export function updateIncidentEmailTemplate(payload: {
  template: { subject: string; body: string } | null;
}): Promise<IncidentEmailTemplateSettings> {
  return request<IncidentEmailTemplateSettings>(
    "/api/v1/settings/incident-email-template",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
  );
}

export function testIncidentEmailTemplate(to: string): Promise<IncidentEmailTemplateTestResult> {
  return request<IncidentEmailTemplateTestResult>(
    "/api/v1/settings/incident-email-template/test",
    {
      method: "POST",
      body: JSON.stringify({ to }),
    },
  );
}

export function previewIncidentEmailTemplate(payload: {
  subject: string;
  body: string;
}): Promise<IncidentEmailTemplatePreview> {
  return request<IncidentEmailTemplatePreview>(
    "/api/v1/settings/incident-email-template/preview",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function listAuditLogs(params: {
  event?: string;
  actorEmail?: string;
  ip?: string;
  traceId?: string;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
}): Promise<AuditLogPage> {
  const query = new URLSearchParams();
  if (params.event) query.set("event", params.event);
  if (params.actorEmail) query.set("actor_email", params.actorEmail);
  if (params.ip) query.set("ip", params.ip);
  if (params.traceId) query.set("trace_id", params.traceId);
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  query.set("limit", String(params.limit ?? 20));
  query.set("offset", String(params.offset ?? 0));
  return request<AuditLogPage>(`/api/v1/audit-logs?${query.toString()}`);
}

export function listAuditEvents(): Promise<AuditEventCount[]> {
  return request<AuditEventCount[]>("/api/v1/audit-logs/events");
}

export async function exportAuditLogs(params: {
  event?: string;
  actorEmail?: string;
  ip?: string;
  traceId?: string;
  since?: string;
  until?: string;
}): Promise<void> {
  const query = new URLSearchParams();
  if (params.event) query.set("event", params.event);
  if (params.actorEmail) query.set("actor_email", params.actorEmail);
  if (params.ip) query.set("ip", params.ip);
  if (params.traceId) query.set("trace_id", params.traceId);
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  const url = `${baseUrl()}/api/v1/audit-logs/export?${query.toString()}`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw new ApiError(response.status, "导出审计日志失败", response.status);
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = "审计日志.csv";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export function getSegments(documentId: string): Promise<Segment[]> {
  return request<Segment[]>(`/api/v1/documents/${documentId}/segments`);
}

export function decideFinding(
  findingId: string,
  decision: "accepted" | "rejected" | "pending",
  note = "",
): Promise<Finding> {
  return request<Finding>(`/api/v1/findings/${findingId}/decisions`, {
    method: "POST",
    body: JSON.stringify({ decision, note }),
  });
}

export function decideFindings(
  reviewId: string,
  findingIds: string[],
  decision: "accepted" | "rejected" | "pending",
  note = "",
): Promise<Review> {
  return request<Review>(`/api/v1/reviews/${reviewId}/decisions`, {
    method: "POST",
    body: JSON.stringify({ finding_ids: findingIds, decision, note }),
  });
}

export type RemediationLinkOptions = {
  owner_email?: string;
  due_at?: string | null;
  note?: string;
};

/** 单条复核结论转整改任务；重复调用返回已有任务（幂等）。 */
export function createFindingRemediation(
  reviewId: string,
  findingId: string,
  options: RemediationLinkOptions = {},
): Promise<ReviewRemediationResult> {
  return request<ReviewRemediationResult>(
    `/api/v1/reviews/${reviewId}/findings/${findingId}/remediation`,
    { method: "POST", body: JSON.stringify(options) },
  );
}

/** 批量转整改：只处理已采纳的结论，返回逐条结果。 */
export function createFindingsRemediationBatch(
  reviewId: string,
  findingIds: string[],
  options: RemediationLinkOptions = {},
): Promise<ReviewRemediationResult> {
  return request<ReviewRemediationResult>(
    `/api/v1/reviews/${reviewId}/findings/remediation-batch`,
    {
      method: "POST",
      body: JSON.stringify({ finding_ids: findingIds, ...options }),
    },
  );
}

const REPORT_TEMPLATE_LABEL: Record<string, string> = {  standard: "标准报告",
  executive: "管理层摘要",
  audit: "监管举证",
};

export async function downloadReport(
  reviewId: string,
  format: "md" | "docx" | "pdf",
  template = "standard",
): Promise<void> {
  const url = `${baseUrl()}/api/v1/reviews/${reviewId}/report?format=${format}&template=${template}`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw new ApiError(response.status, "报告导出失败", response.status);
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = `合规审查报告-${REPORT_TEMPLATE_LABEL[template] ?? template}.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

/** 读取 Content-Disposition 中的文件名：优先 RFC 5987 的 filename*，其次普通 filename。 */
function filenameFromContentDisposition(header: string | null): string {
  if (!header) return "";
  const extended = /filename\*\s*=\s*(?:"([^"]*)"|([^;]*))/i.exec(header);
  if (extended) {
    const raw = (extended[1] ?? extended[2] ?? "").trim();
    const match = /^([^']*)'[^']*'(.*)$/.exec(raw);
    const charset = (match?.[1] ?? "utf-8").trim().toLowerCase();
    const encoded = match ? match[2] : raw;
    if (charset && charset !== "utf-8" && charset !== "utf8") return encoded;
    try {
      return decodeURIComponent(encoded);
    } catch {
      return encoded;
    }
  }
  const plain = /(?:^|;)\s*filename\s*=\s*(?:"((?:\\.|[^"])*)"|([^;]*))/i.exec(header);
  if (!plain) return "";
  return (plain[1] ?? plain[2] ?? "").trim().replace(/\\(.)/g, "$1");
}

/** 只保留文件名本身，去掉路径分隔符与控制字符。 */
function safeDownloadFilename(value: string): string {
  const leaf = value.replace(/\\/g, "/").split("/").pop() ?? "";
  return leaf.replace(/[\u0000-\u001f\u007f]/g, "").trim();
}

/** 从失败响应中解析可读错误；非 JSON 或缺少 message 时回落通用文案。 */
async function downloadResponseError(response: Response, fallback: string): Promise<ApiError> {
  const payload = (await response.json().catch(() => null)) as Envelope<unknown> | null;
  const message =
    payload && typeof payload.message === "string" && payload.message.trim()
      ? payload.message
      : fallback;
  const code = payload && typeof payload.code === "number" ? payload.code : response.status;
  return new ApiError(code, message, response.status);
}

/** 将当前模板与当前状态冻结为报告版本；template 取页面当前模板（standard/executive/audit）。 */
export function createReportSnapshot(
  reviewId: string,
  format: ReportFormat,
  template: string,
): Promise<ReportSnapshot> {
  return request<ReportSnapshot>(
    `/api/v1/reviews/${encodeURIComponent(reviewId)}/report-snapshots`,
    {
      method: "POST",
      body: JSON.stringify({ format, template }),
    },
  );
}

/** 读取该审查已冻结的报告版本（version 降序，分页）。 */
export function listReportSnapshots(
  reviewId: string,
  limit = 20,
  offset = 0,
): Promise<ReportSnapshotPage> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  return request<ReportSnapshotPage>(
    `/api/v1/reviews/${encodeURIComponent(reviewId)}/report-snapshots?${query.toString()}`,
  );
}

/**
 * 下载已冻结版本的原始字节（不重新渲染）。
 * 优先使用响应 Content-Disposition 中的服务端保存文件名，缺失时回退到元数据 filename，
 * 最后使用通用文件名；返回实际用于下载的文件名。支持 401 刷新后重试一次。
 */
export async function downloadReportSnapshot(
  reviewId: string,
  snapshotId: string,
  fallbackFilename = "",
): Promise<string> {
  const url = `${baseUrl()}/api/v1/reviews/${encodeURIComponent(reviewId)}/report-snapshots/${encodeURIComponent(snapshotId)}/download`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw await downloadResponseError(response, "下载报告版本失败，请稍后重试");
  }

  const filename =
    safeDownloadFilename(filenameFromContentDisposition(response.headers.get("Content-Disposition"))) ||
    safeDownloadFilename(fallbackFilename) ||
    `报告版本-${safeDownloadFilename(snapshotId).slice(0, 8) || "download"}`;

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
  return filename;
}

export function getAssetStats(): Promise<AssetStats> {
  return request<AssetStats>("/api/v1/assets/stats");
}

export function listAssetSources(): Promise<DataSourceItem[]> {
  return request<DataSourceItem[]>("/api/v1/assets/sources");
}

export function createAssetSource(payload: {
  name: string;
  description: string;
  kind: "csv" | "manual" | "postgresql" | "mysql" | "sqlite";
  config?: {
    dsn_env: string;
    schema?: string;
    max_tables: number;
    sample_rows: number;
    sync_interval_minutes?: number;
  };
}): Promise<DataSourceItem> {
  return request<DataSourceItem>("/api/v1/assets/sources", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getAssetMap(): Promise<DataMap> {
  return request<DataMap>("/api/v1/assets/map");
}

export function testAssetSource(sourceId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/v1/assets/sources/${sourceId}/test`, {
    method: "POST",
  });
}

export function syncAssetSource(
  sourceId: string,
  full = false,
): Promise<DataSourceSyncResult> {
  const query = full ? "?full=true" : "";
  return request<DataSourceSyncResult>(
    `/api/v1/assets/sources/${sourceId}/sync${query}`,
    { method: "POST" },
  );
}

export function getSourceSyncs(
  sourceId: string,
  limit = 5,
): Promise<SourceSyncPage> {
  return request<SourceSyncPage>(
    `/api/v1/assets/sources/${sourceId}/syncs?limit=${limit}`,
  );
}

export function getSyncAlerts(includeSilenced = false): Promise<SyncAlert[]> {
  const query = includeSilenced ? "?include_silenced=true" : "";
  return request<SyncAlert[]>(`/api/v1/assets/sync-alerts${query}`);
}

export function acknowledgeSyncAlert(sourceId: string): Promise<SyncAlert> {
  return request<SyncAlert>(`/api/v1/assets/sources/${sourceId}/alert/ack`, {
    method: "POST",
  });
}

export function silenceSyncAlert(
  sourceId: string,
  hours: number,
): Promise<SyncAlert> {
  return request<SyncAlert>(`/api/v1/assets/sources/${sourceId}/alert/silence`, {
    method: "POST",
    body: JSON.stringify({ hours }),
  });
}

export function getClassificationSettings(): Promise<ClassificationSettings> {
  return request<ClassificationSettings>("/api/v1/settings/classification");
}

export function listClassificationRuleVersions(
  limit = 10,
  offset = 0,
): Promise<ClassificationRuleVersionPage> {
  return request<ClassificationRuleVersionPage>(
    `/api/v1/settings/classification/history?limit=${limit}&offset=${offset}`,
  );
}

export function previewClassificationRuleVersion(
  version: number,
): Promise<ClassificationRestorePreview> {
  return request<ClassificationRestorePreview>(
    `/api/v1/settings/classification/history/${version}/preview`,
  );
}

export function restoreClassificationRuleVersion(
  version: number,
): Promise<ClassificationSettings> {
  return request<ClassificationSettings>(
    `/api/v1/settings/classification/history/${version}/restore`,
    { method: "POST" },
  );
}

export function testClassificationRule(payload: {
  name: string;
  comment?: string;
  sample?: string;
}): Promise<ClassificationRuleTestResult> {
  return request<ClassificationRuleTestResult>("/api/v1/settings/classification/test", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateClassificationSettings(
  matrix: string,
  customRules?: ClassificationCustomRule[],
): Promise<ClassificationSettings> {
  const body: Record<string, unknown> = { matrix };
  // 不传表示保留现有自定义规则；传数组（可为空）表示覆盖
  if (customRules) body.custom_rules = customRules;
  return request<ClassificationSettings>("/api/v1/settings/classification", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function getAssetSource(sourceId: string): Promise<DataSourceDetail> {
  return request<DataSourceDetail>(`/api/v1/assets/sources/${sourceId}`);
}

export async function importAssetFields(
  sourceId: string,
  file: File,
): Promise<AssetImportResult> {
  const body = new FormData();
  body.append("file", file);
  return request<AssetImportResult>(`/api/v1/assets/sources/${sourceId}/import`, {
    method: "POST",
    body,
  });
}

export function listAssetFields(params: {
  level?: string;
  status?: string;
  sourceId?: string;
  assetId?: string;
  limit?: number;
  offset?: number;
}): Promise<AssetFieldPage> {
  const query = new URLSearchParams();
  if (params.level) query.set("level", params.level);
  if (params.status) query.set("status", params.status);
  if (params.sourceId) query.set("source_id", params.sourceId);
  if (params.assetId) query.set("asset_id", params.assetId);
  query.set("limit", String(params.limit ?? 50));
  query.set("offset", String(params.offset ?? 0));
  return request<AssetFieldPage>(`/api/v1/assets/fields?${query.toString()}`);
}

export function reclassifyAssetField(
  fieldId: string,
  level: ClassificationLevel,
  category = "",
): Promise<AssetField> {
  return request<AssetField>(`/api/v1/assets/fields/${fieldId}`, {
    method: "PATCH",
    body: JSON.stringify({ level, category }),
  });
}

export function batchReclassifyAssetFields(
  fieldIds: string[],
  level: ClassificationLevel,
  category = "",
): Promise<{ updated: number; level: string }> {
  return request<{ updated: number; level: string }>("/api/v1/assets/fields/decisions", {
    method: "POST",
    body: JSON.stringify({ field_ids: fieldIds, level, category }),
  });
}

export async function exportAssetFields(params: {
  level?: string;
  status?: string;
  sourceId?: string;
  assetId?: string;
  format?: "csv" | "xlsx";
}): Promise<void> {
  const format = params.format ?? "csv";
  const query = new URLSearchParams();
  if (params.level) query.set("level", params.level);
  if (params.status) query.set("status", params.status);
  if (params.sourceId) query.set("source_id", params.sourceId);
  if (params.assetId) query.set("asset_id", params.assetId);
  query.set("format", format);
  const url = `${baseUrl()}/api/v1/assets/fields/export?${query.toString()}`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw new ApiError(response.status, "导出台账失败", response.status);
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = `数据资产分级台账.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export async function exportAssetMap(
  format: "csv" | "xlsx" = "csv",
  options: { granularity?: "asset" | "field"; keyword?: string } = {},
): Promise<void> {
  const params = new URLSearchParams({ format });
  if (options.granularity === "field") params.set("granularity", "field");
  if (options.keyword) params.set("keyword", options.keyword);
  const url = `${baseUrl()}/api/v1/assets/map/export?${params.toString()}`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw new ApiError(response.status, "导出数据地图失败", response.status);
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download =
    options.granularity === "field"
      ? `数据地图字段明细.${format}`
      : `数据地图.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export function listLaws(): Promise<LawCatalogItem[]> {
  return request<LawCatalogItem[]>("/api/v1/law/laws");
}

export function listLawArticles(params: {
  q?: string;
  law?: string;
  article?: string;
  limit?: number;
  offset?: number;
}): Promise<LawArticlePage> {
  const query = new URLSearchParams();
  if (params.q) query.set("q", params.q);
  if (params.law) query.set("law", params.law);
  if (params.article) query.set("article", params.article);
  query.set("limit", String(params.limit ?? 10));
  query.set("offset", String(params.offset ?? 0));
  return request<LawArticlePage>(`/api/v1/law/articles?${query.toString()}`);
}

export function getLawArticle(articleId: string): Promise<LawArticle> {
  return request<LawArticle>(`/api/v1/law/articles/${articleId}`);
}

export function askLaw(payload: {
  question: string;
  law: string;
  topK: number;
  sessionId?: string;
}): Promise<LawAskResult> {
  return request<LawAskResult>("/api/v1/law/ask", {
    method: "POST",
    body: JSON.stringify({
      question: payload.question,
      law: payload.law,
      top_k: payload.topK,
      session_id: payload.sessionId ?? "",
    }),
  });
}

export function getAlertDeliveryStats(
  params: { days?: number; since?: string; until?: string } = {},
): Promise<AlertDeliveryStats> {
  const query = new URLSearchParams();
  if (params.days) query.set("days", String(params.days));
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  return request<AlertDeliveryStats>(
    `/api/v1/alert-deliveries/stats?${query.toString()}`,
  );
}

export function listAlertDeliveries(params: {
  status?: string;
  event?: string;
  reason?: string;
  channel?: string;
  related_id?: string;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<AlertDeliveryPage> {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  if (params.event) search.set("event", params.event);
  if (params.reason) search.set("reason", params.reason);
  if (params.channel) search.set("channel", params.channel);
  if (params.related_id) search.set("related_id", params.related_id);
  if (params.since) search.set("since", params.since);
  if (params.until) search.set("until", params.until);
  search.set("limit", String(params.limit ?? 15));
  search.set("offset", String(params.offset ?? 0));
  return request<AlertDeliveryPage>(`/api/v1/alert-deliveries?${search}`);
}

export function getAlertDelivery(deliveryId: string): Promise<AlertDeliveryDetail> {
  return request<AlertDeliveryDetail>(`/api/v1/alert-deliveries/${deliveryId}`);
}

export function retryAlertDelivery(deliveryId: string): Promise<AlertDelivery> {
  return request<AlertDelivery>(
    `/api/v1/alert-deliveries/${deliveryId}/retry`,
    { method: "POST" },
  );
}

export function retryAlertDeliveries(ids: string[]): Promise<AlertDeliveryRetryBatch> {
  return request<AlertDeliveryRetryBatch>("/api/v1/alert-deliveries/retry-batch", {
    method: "POST",
    body: JSON.stringify({ ids }),
  });
}

export function listLawQaRecords(
  params: {
    limit?: number;
    offset?: number;
    status?: string;
    lawCode?: string;
    keyword?: string;
    since?: string;
    until?: string;
  } = {},
): Promise<LawQaRecordPage> {
  const search = new URLSearchParams();
  search.set("limit", String(params.limit ?? 5));
  search.set("offset", String(params.offset ?? 0));
  if (params.status) search.set("status", params.status);
  if (params.lawCode) search.set("law_code", params.lawCode);
  const keyword = params.keyword?.trim();
  if (keyword) search.set("keyword", keyword);
  if (params.since) search.set("since", params.since);
  if (params.until) search.set("until", params.until);
  return request<LawQaRecordPage>(`/api/v1/law/qa-records?${search}`);
}

export function getLawQaSession(sessionId: string): Promise<LawQaSession> {
  return request<LawQaSession>(
    `/api/v1/law/qa-sessions/${encodeURIComponent(sessionId)}`,
  );
}

/** 读取问答记录的引用快照、与现行语料的对比结果及 basis 原句核验。 */
export function getLawQaCitations(recordId: string): Promise<LawQaCitationSnapshot> {
  return request<LawQaCitationSnapshot>(
    `/api/v1/law/qa-records/${encodeURIComponent(recordId)}/citations`,
  );
}

export function listLawQaSessions(
  params: { limit?: number; offset?: number } = {},
): Promise<LawQaSessionPage> {
  const search = new URLSearchParams();
  search.set("limit", String(params.limit ?? 10));
  search.set("offset", String(params.offset ?? 0));
  return request<LawQaSessionPage>(`/api/v1/law/qa-sessions?${search}`);
}

export function getLawQaFeedbackStats(
  params: { since?: string; until?: string } = {},
): Promise<LawQaFeedbackStats> {
  const search = new URLSearchParams();
  if (params.since) search.set("since", params.since);
  if (params.until) search.set("until", params.until);
  const query = search.toString();
  return request<LawQaFeedbackStats>(
    `/api/v1/law/qa-records/feedback-stats${query ? `?${query}` : ""}`,
  );
}

export function submitLawQaFeedback(
  recordId: string,
  params: { useful: boolean; note?: string; reason?: string },
): Promise<LawQaRecord> {
  return request<LawQaRecord>(`/api/v1/law/qa-records/${recordId}/feedback`, {
    method: "POST",
    body: JSON.stringify({
      useful: params.useful,
      note: params.note ?? "",
      reason: params.reason ?? "",
    }),
  });
}

export function downloadLawQaReport(recordId: string): Promise<void> {
  return downloadFile(
    `/api/v1/law/qa-records/${recordId}/report`,
    `法规问答-${recordId.slice(0, 8)}.md`,
    "导出问答记录失败",
  );
}

export function renameLawQaSession(
  sessionId: string,
  title: string,
): Promise<{ session_id: string; title: string }> {
  return request<{ session_id: string; title: string }>(
    `/api/v1/law/qa-sessions/${sessionId}/title`,
    { method: "PUT", body: JSON.stringify({ title }) },
  );
}

export function clearLawQaSessionTitle(
  sessionId: string,
): Promise<{ session_id: string; cleared: boolean }> {
  return request<{ session_id: string; cleared: boolean }>(
    `/api/v1/law/qa-sessions/${sessionId}/title`,
    { method: "DELETE" },
  );
}

export function deleteLawQaSession(
  sessionId: string,
): Promise<{ deleted: boolean; session_id: string; records: number }> {
  return request<{ deleted: boolean; session_id: string; records: number }>(
    `/api/v1/law/qa-sessions/${sessionId}`,
    { method: "DELETE" },
  );
}

export function downloadLawQaSessionReport(sessionId: string): Promise<void> {
  return downloadFile(
    `/api/v1/law/qa-sessions/${sessionId}/report`,
    `法规问答会话-${sessionId.slice(0, 8)}.md`,
    "导出会话失败",
  );
}

export function deleteLawQaRecord(
  recordId: string,
): Promise<{ deleted: boolean; record_id: string }> {
  return request<{ deleted: boolean; record_id: string }>(
    `/api/v1/law/qa-records/${recordId}`,
    { method: "DELETE" },
  );
}

export function listLawCorpusUpdates(params: {
  status?: string;
  law?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<LawCorpusUpdatePage> {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.law) query.set("law", params.law);
  query.set("limit", String(params.limit ?? 10));
  query.set("offset", String(params.offset ?? 0));
  return request<LawCorpusUpdatePage>(`/api/v1/law/updates?${query.toString()}`);
}

export function createLawCorpusUpdate(payload: {
  yaml?: string;
  note?: string;
  approvers?: string[];
  approval_threshold?: number | null;
}): Promise<LawCorpusUpdate> {
  return request<LawCorpusUpdate>("/api/v1/law/updates", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getLawCorpusUpdate(updateId: string): Promise<LawCorpusUpdate> {
  return request<LawCorpusUpdate>(`/api/v1/law/updates/${updateId}`);
}

/** 读取法规更新单的受影响历史工作（只读；仅按已保存的引用快照精确匹配）。 */
export function getLawUpdateImpact(
  updateId: string,
  params: {
    reviewLimit?: number;
    reviewOffset?: number;
    taskLimit?: number;
    taskOffset?: number;
    possibleLimit?: number;
    possibleOffset?: number;
    findingLimit?: number;
  } = {},
): Promise<LawUpdateImpact> {
  const search = new URLSearchParams();
  if (params.reviewLimit !== undefined) {
    search.set("review_limit", String(params.reviewLimit));
  }
  if (params.reviewOffset !== undefined) {
    search.set("review_offset", String(params.reviewOffset));
  }
  if (params.taskLimit !== undefined) {
    search.set("task_limit", String(params.taskLimit));
  }
  if (params.taskOffset !== undefined) {
    search.set("task_offset", String(params.taskOffset));
  }
  if (params.possibleLimit !== undefined) {
    search.set("possible_limit", String(params.possibleLimit));
  }
  if (params.possibleOffset !== undefined) {
    search.set("possible_offset", String(params.possibleOffset));
  }
  if (params.findingLimit !== undefined) {
    search.set("finding_limit", String(params.findingLimit));
  }
  const query = search.toString();
  return request<LawUpdateImpact>(
    `/api/v1/law/updates/${encodeURIComponent(updateId)}/impact${query ? `?${query}` : ""}`,
  );
}

/**
 * 读取法规变更复查提示。
 * `scope=active` 只返回待处理或已到提醒时间的稍后提醒；`scope=all` 含全部状态。
 */
export function listLawImpactNotices(
  params: {
    updateId?: string;
    scope?: "active" | "all";
    limit?: number;
    offset?: number;
  } = {},
): Promise<LawImpactNoticeList> {
  const search = new URLSearchParams();
  if (params.updateId) search.set("update_id", params.updateId);
  if (params.scope) search.set("scope", params.scope);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const query = search.toString();
  return request<LawImpactNoticeList>(
    `/api/v1/law/impact-notices${query ? `?${query}` : ""}`,
  );
}

/** 按更新单为当前租户生成/刷新复查提示（同一更新单 + 项目去重，需法规维护权限）。 */
export function generateLawImpactNotices(
  updateId: string,
): Promise<LawImpactNoticeGenerateResult> {
  return request<LawImpactNoticeGenerateResult>(
    `/api/v1/law/updates/${encodeURIComponent(updateId)}/impact-notices`,
    { method: "POST" },
  );
}

/** 负责人对复查提示做一次性处理：安排复查 / 无需处理（需理由）/ 稍后提醒。 */
export function actLawImpactNotice(
  noticeId: string,
  payload: LawImpactNoticeActionPayload,
): Promise<LawImpactNotice> {
  return request<LawImpactNotice>(
    `/api/v1/law/impact-notices/${encodeURIComponent(noticeId)}/action`,
    {
      method: "POST",
      body: JSON.stringify({
        action: payload.action,
        note: payload.note ?? "",
        remind_at: payload.remind_at ?? null,
      }),
    },
  );
}

export function applyLawCorpusUpdate(updateId: string): Promise<LawCorpusApplyResult> {
  return request<LawCorpusApplyResult>(`/api/v1/law/updates/${updateId}/apply`, {
    method: "POST",
  });
}

export function discardLawCorpusUpdate(updateId: string, note = ""): Promise<LawCorpusUpdate> {
  return request<LawCorpusUpdate>(`/api/v1/law/updates/${updateId}/discard`, {
    method: "POST",
    body: JSON.stringify({ note }),
  });
}

export function approveLawCorpusUpdate(
  updateId: string,
  action: "approve" | "reject",
  note = "",
): Promise<LawCorpusUpdate> {
  return request<LawCorpusUpdate>(`/api/v1/law/updates/${updateId}/approve`, {
    method: "POST",
    body: JSON.stringify({ action, note }),
  });
}

export function rollbackLawCorpusUpdate(
  updateId: string,
): Promise<LawCorpusRollbackResult> {
  return request<LawCorpusRollbackResult>(`/api/v1/law/updates/${updateId}/rollback`, {
    method: "POST",
  });
}

export function decideLawCorpusRollback(
  updateId: string,
  action: "approve" | "reject",
  note = "",
): Promise<LawCorpusRollbackResult> {
  return request<LawCorpusRollbackResult>(
    `/api/v1/law/updates/${updateId}/rollback/approve`,
    { method: "POST", body: JSON.stringify({ action, note }) },
  );
}

export function cancelLawCorpusRollback(updateId: string): Promise<LawCorpusUpdate> {
  return request<LawCorpusUpdate>(`/api/v1/law/updates/${updateId}/rollback/cancel`, {
    method: "POST",
  });
}

export function listLawSources(params: {
  status?: string;
  law?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<LawSourcePage> {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.law) query.set("law", params.law);
  query.set("limit", String(params.limit ?? 20));
  query.set("offset", String(params.offset ?? 0));
  return request<LawSourcePage>(`/api/v1/law/sources?${query.toString()}`);
}

export function createLawSource(payload: {
  law_code: string;
  law_name?: string;
  url: string;
  check_interval_minutes?: number;
}): Promise<LawSource> {
  return request<LawSource>("/api/v1/law/sources", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateLawSource(
  sourceId: string,
  payload: {
    law_name?: string;
    url?: string;
    check_interval_minutes?: number;
    enabled?: boolean;
  },
): Promise<LawSource> {
  return request<LawSource>(`/api/v1/law/sources/${sourceId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function checkLawSource(sourceId: string): Promise<LawSourceCheckResult> {
  return request<LawSourceCheckResult>(`/api/v1/law/sources/${sourceId}/check`, {
    method: "POST",
  });
}

export function acknowledgeLawSource(sourceId: string): Promise<LawSource> {
  return request<LawSource>(`/api/v1/law/sources/${sourceId}/ack`, {
    method: "POST",
  });
}

export function acknowledgeLawSourceChanges(
  sourceId: string,
  ids: string[],
): Promise<LawSourceChangeAckResult> {
  return request<LawSourceChangeAckResult>(
    `/api/v1/law/sources/${sourceId}/changes/ack`,
    { method: "POST", body: JSON.stringify({ ids }) },
  );
}

export function acknowledgeAllLawSourceChanges(
  sourceId: string,
): Promise<LawSourceChangeAckResult> {
  return request<LawSourceChangeAckResult>(
    `/api/v1/law/sources/${sourceId}/changes/ack-all`,
    { method: "POST" },
  );
}

export function listLawSourceChanges(
  sourceId: string,
  params: {
    limit?: number;
    offset?: number;
    acknowledged?: boolean;
    since?: string;
    until?: string;
  } = {},
): Promise<LawSourceChangePage> {
  const query = new URLSearchParams();
  query.set("limit", String(params.limit ?? 20));
  query.set("offset", String(params.offset ?? 0));
  if (params.acknowledged !== undefined) {
    query.set("acknowledged", String(params.acknowledged));
  }
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  return request<LawSourceChangePage>(
    `/api/v1/law/sources/${sourceId}/changes?${query.toString()}`,
  );
}

export async function downloadFile(
  path: string,
  filename: string,
  errorMessage = "下载文件失败",
): Promise<void> {
  const url = `${baseUrl()}${path}`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw new ApiError(response.status, errorMessage, response.status);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

async function downloadMarkdown(path: string, filename: string): Promise<void> {
  return downloadFile(path, filename, "导出报告失败");
}

export function getDpiaTemplate(): Promise<DpiaTemplate> {
  return request<DpiaTemplate>("/api/v1/dpia/template");
}

export function listDpia(limit = 10, offset = 0): Promise<DpiaPage> {
  return request<DpiaPage>(`/api/v1/dpia?limit=${limit}&offset=${offset}`);
}

export function getDpia(assessmentId: string): Promise<DpiaAssessment> {
  return request<DpiaAssessment>(`/api/v1/dpia/${assessmentId}`);
}

export function createDpia(payload: {
  title: string;
  scenario: string;
  answers: Record<string, string>;
  previous_id?: string;
}): Promise<DpiaAssessment> {
  return request<DpiaAssessment>("/api/v1/dpia", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function compareDpia(
  assessmentId: string,
  withId: string,
): Promise<DpiaCompare> {
  return request<DpiaCompare>(
    `/api/v1/dpia/${assessmentId}/compare?with=${encodeURIComponent(withId)}`,
  );
}

export function downloadDpiaReport(
  assessmentId: string,
  title: string,
  format: "md" | "docx" | "pdf" = "md",
): Promise<void> {
  return downloadFile(
    `/api/v1/dpia/${assessmentId}/report?format=${format}`,
    `DPIA-${title}.${format}`,
    "导出报告失败",
  );
}

export function listProductReviews(
  limit = 10,
  offset = 0,
  filters: {
    status?: string;
    keyword?: string;
    verdict?: string;
    fetchStatus?: string;
    reviewerStatus?: string;
  } = {},
): Promise<ProductReviewPage> {
  const search = new URLSearchParams();
  search.set("limit", String(limit));
  search.set("offset", String(offset));
  if (filters.status) search.set("status", filters.status);
  if (filters.keyword?.trim()) search.set("keyword", filters.keyword.trim());
  if (filters.verdict) search.set("verdict", filters.verdict);
  if (filters.fetchStatus) search.set("fetch_status", filters.fetchStatus);
  if (filters.reviewerStatus) search.set("reviewer_status", filters.reviewerStatus);
  return request<ProductReviewPage>(`/api/v1/product-reviews?${search}`);
}

export function createProductReview(payload: {
  title: string;
  url?: string;
  pasted_text?: string;
}): Promise<ProductReviewDetail> {
  return request<ProductReviewDetail>("/api/v1/product-reviews", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getProductReview(productId: string): Promise<ProductReviewDetail> {
  return request<ProductReviewDetail>(`/api/v1/product-reviews/${productId}`);
}

export function triggerProductReviewer(productId: string): Promise<ProductReviewerRun> {
  return request<ProductReviewerRun>(
    `/api/v1/product-reviews/${productId}/reviewer-notes`,
    { method: "POST" },
  );
}

export function retryProductReview(productId: string): Promise<ProductReviewDetail> {
  return request<ProductReviewDetail>(`/api/v1/product-reviews/${productId}/retry`, {
    method: "POST",
  });
}

export function acknowledgeProductReviewerNote(
  productId: string,
  noteId: string,
  reason = "",
): Promise<ProductReviewerNote> {
  return request<ProductReviewerNote>(
    `/api/v1/product-reviews/${productId}/reviewer-notes/${noteId}/acknowledge`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}

export function acknowledgeProductReviewerNotes(
  productId: string,
  noteIds: string[],
  reason = "",
): Promise<ProductReviewerNote[]> {
  return request<ProductReviewerNote[]>(
    `/api/v1/product-reviews/${productId}/reviewer-notes/acknowledge-batch`,
    { method: "POST", body: JSON.stringify({ note_ids: noteIds, reason }) },
  );
}

export function ignoreProductReviewerNotes(
  productId: string,
  noteIds: string[],
  reason = "",
): Promise<ProductReviewerNote[]> {
  return request<ProductReviewerNote[]>(
    `/api/v1/product-reviews/${productId}/reviewer-notes/ignore-batch`,
    { method: "POST", body: JSON.stringify({ note_ids: noteIds, reason }) },
  );
}

export function unacknowledgeProductReviewerNotes(
  productId: string,
  noteIds: string[],
): Promise<ProductReviewerNote[]> {
  return request<ProductReviewerNote[]>(
    `/api/v1/product-reviews/${productId}/reviewer-notes/unacknowledge-batch`,
    { method: "POST", body: JSON.stringify({ note_ids: noteIds }) },
  );
}

export function unignoreProductReviewerNotes(
  productId: string,
  noteIds: string[],
): Promise<ProductReviewerNote[]> {
  return request<ProductReviewerNote[]>(
    `/api/v1/product-reviews/${productId}/reviewer-notes/unignore-batch`,
    { method: "POST", body: JSON.stringify({ note_ids: noteIds }) },
  );
}

export function downloadProductReviewReport(
  productId: string,
  title: string,
  format: "md" | "docx" | "pdf" = "md",
): Promise<void> {
  return downloadFile(
    `/api/v1/product-reviews/${productId}/report?format=${format}`,
    `产品审查-${title}.${format}`,
    "导出报告失败",
  );
}

export function getCrossBorderTemplate(): Promise<CrossBorderTemplate> {
  return request<CrossBorderTemplate>("/api/v1/cross-border/template");
}

export function createCrossBorder(payload: {
  title: string;
  answers: Record<string, string | string[]>;
  previous_id?: string;
}): Promise<CrossBorderAssessment> {
  return request<CrossBorderAssessment>("/api/v1/cross-border", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function compareCrossBorder(
  assessmentId: string,
  withId: string,
): Promise<CrossBorderCompare> {
  return request<CrossBorderCompare>(
    `/api/v1/cross-border/${assessmentId}/compare?with=${encodeURIComponent(withId)}`,
  );
}

export function listCrossBorder(
  limit = 10,
  offset = 0,
  filters: { status?: string; route?: string } = {},
): Promise<CrossBorderPage> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (filters.status) params.set("status", filters.status);
  if (filters.route) params.set("route", filters.route);
  return request<CrossBorderPage>(`/api/v1/cross-border?${params.toString()}`);
}

export function getCrossBorder(assessmentId: string): Promise<CrossBorderAssessment> {
  return request<CrossBorderAssessment>(`/api/v1/cross-border/${assessmentId}`);
}

export function downloadCrossBorderReport(
  assessmentId: string,
  title: string,
  format: "md" | "docx" | "pdf" = "md",
): Promise<void> {
  return downloadFile(
    `/api/v1/cross-border/${assessmentId}/report?format=${format}`,
    `数据出境评估-${title}.${format}`,
    "导出报告失败",
  );
}

export function listIncidents(params: {
  status?: string;
  category?: string;
  limit?: number;
  offset?: number;
}): Promise<IncidentPage> {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.category) query.set("category", params.category);
  query.set("limit", String(params.limit ?? 10));
  query.set("offset", String(params.offset ?? 0));
  return request<IncidentPage>(`/api/v1/incidents?${query.toString()}`);
}

export function getIncidentStats(days = 7): Promise<IncidentStats> {
  return request<IncidentStats>(`/api/v1/incidents/stats?days=${days}`);
}

export function getIncident(incidentId: string): Promise<Incident> {
  return request<Incident>(`/api/v1/incidents/${incidentId}`);
}

export function createIncident(payload: {
  title: string;
  discovered_at: string;
  occurred_at?: string | null;
  categories: string[];
  affected_count: number;
  severity: "high" | "medium" | "low";
  description: string;
  measures: string;
}): Promise<Incident> {
  return request<Incident>("/api/v1/incidents", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateIncident(
  incidentId: string,
  payload: {
    status?: string;
    measures?: string;
    description?: string;
    notified_regulator?: boolean;
    notified_individuals?: boolean;
  },
): Promise<Incident> {
  return request<Incident>(`/api/v1/incidents/${incidentId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function notifyIncident(incidentId: string): Promise<IncidentNotifyResult> {
  return request<IncidentNotifyResult>(`/api/v1/incidents/${incidentId}/notify`, {
    method: "POST",
  });
}

export function downloadIncidentReport(incidentId: string, title: string): Promise<void> {
  return downloadMarkdown(`/api/v1/incidents/${incidentId}/report`, `事件报告-${title}.md`);
}

export function getOpenApiMeta(): Promise<OpenApiMeta> {
  return request<OpenApiMeta>("/open/v1/meta");
}

export function listApiKeys(): Promise<ApiKeyListItem[]> {
  return request<ApiKeyListItem[]>("/api/v1/api-keys");
}

export function getApiKeyUsageHistory(
  keyId: string,
  days = 30,
): Promise<ApiKeyUsagePoint[]> {
  return request<ApiKeyUsagePoint[]>(
    `/api/v1/api-keys/${encodeURIComponent(keyId)}/usage-history?days=${days}`,
  );
}

export function createApiKey(payload: {
  name?: string;
  permissions?: string[];
  expires_at?: string | null;
  rate_limit_qps?: number | null;
  daily_quota?: number | null;
}): Promise<ApiKeyCreated> {
  return request<ApiKeyCreated>("/api/v1/api-keys", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function revokeApiKey(keyId: string): Promise<ApiKeyItem> {
  return request<ApiKeyItem>(`/api/v1/api-keys/${keyId}/revoke`, { method: "POST" });
}

export function updateApiKeyLimits(
  keyId: string,
  payload: { rate_limit_qps?: number | null; daily_quota?: number | null },
): Promise<ApiKeyItem> {
  return request<ApiKeyItem>(`/api/v1/api-keys/${keyId}/limits`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listOpenApiRequestLogs(params: {
  apiKeyId?: string;
  statusCode?: number;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
}): Promise<OpenApiRequestLogPage> {
  const query = new URLSearchParams();
  if (params.apiKeyId) query.set("api_key_id", params.apiKeyId);
  if (params.statusCode) query.set("status_code", String(params.statusCode));
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  query.set("limit", String(params.limit ?? 20));
  query.set("offset", String(params.offset ?? 0));
  return request<OpenApiRequestLogPage>(`/api/v1/open-api-request-logs?${query.toString()}`);
}

export async function exportOpenApiRequestLogs(params: {
  apiKeyId?: string;
  statusCode?: number;
  since?: string;
  until?: string;
}): Promise<void> {
  const query = new URLSearchParams();
  if (params.apiKeyId) query.set("api_key_id", params.apiKeyId);
  if (params.statusCode) query.set("status_code", String(params.statusCode));
  if (params.since) query.set("since", params.since);
  if (params.until) query.set("until", params.until);
  const url = `${baseUrl()}/api/v1/open-api-request-logs/export?${query.toString()}`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw new ApiError(response.status, "导出请求流水失败", response.status);
  }

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = "开放接口请求流水.csv";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export function listRemediationTasks(params: {
  status?: string;
  ownerEmail?: string;
  source?: string;
  sourceId?: string;
  overdue?: boolean;
  reopenPending?: boolean;
  limit?: number;
  offset?: number;
}): Promise<RemediationPage> {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.ownerEmail) query.set("owner_email", params.ownerEmail);
  if (params.source) query.set("source", params.source);
  if (params.sourceId) query.set("source_id", params.sourceId);
  if (params.overdue) query.set("overdue", "true");
  if (params.reopenPending) query.set("reopen_pending", "true");
  query.set("limit", String(params.limit ?? 10));
  query.set("offset", String(params.offset ?? 0));
  return request<RemediationPage>(`/api/v1/remediation/tasks?${query.toString()}`);
}

export async function exportRemediationTasks(params: {
  status?: string;
  ownerEmail?: string;
  overdue?: boolean;
  reopenPending?: boolean;
  format?: "csv" | "xlsx";
}): Promise<void> {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.ownerEmail) query.set("owner_email", params.ownerEmail);
  if (params.overdue) query.set("overdue", "true");
  if (params.reopenPending) query.set("reopen_pending", "true");
  if (params.format === "xlsx") query.set("format", "xlsx");
  const url = `${baseUrl()}/api/v1/remediation/tasks/export?${query.toString()}`;
  let response = await fetch(url, { credentials: "include" });
  if (response.status === 401 && (await refreshSession())) {
    response = await fetch(url, { credentials: "include" });
  }
  if (!response.ok) {
    throw new ApiError(response.status, "导出整改任务失败", response.status);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = params.format === "xlsx" ? "整改任务.xlsx" : "整改任务.csv";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

export function getRemediationStats(): Promise<RemediationStats> {
  return request<RemediationStats>("/api/v1/remediation/tasks/stats");
}

export function getRemediationTask(taskId: string): Promise<RemediationTask> {
  return request<RemediationTask>(`/api/v1/remediation/tasks/${taskId}`);
}

/** 用修订稿的新审查发起复查；任务须由审查结论生成（source=review 且 source_id 非空）。 */
export function createRevisionCheck(
  taskId: string,
  newReviewId: string,
): Promise<RevisionCheck> {
  return request<RevisionCheck>(
    `/api/v1/remediation/tasks/${encodeURIComponent(taskId)}/revision-checks`,
    { method: "POST", body: JSON.stringify({ new_review_id: newReviewId }) },
  );
}

/** 读取某整改任务最近的复查记录（新→旧，默认只取 1 条）。 */
export function listRevisionChecks(
  taskId: string,
  limit = 1,
): Promise<RevisionCheckPage> {
  const query = new URLSearchParams({ limit: String(limit) });
  return request<RevisionCheckPage>(
    `/api/v1/remediation/tasks/${encodeURIComponent(taskId)}/revision-checks?${query.toString()}`,
  );
}

/** 查询单条复查记录；pending 时由调用方轮询至 ready / new_review_failed。 */
export function getRevisionCheck(checkId: string): Promise<RevisionCheck> {
  return request<RevisionCheck>(
    `/api/v1/remediation/revision-checks/${encodeURIComponent(checkId)}`,
  );
}

/**
 * 保存复查记录的人工确认（一次性）：仅记录结论与意见，供之后的审查报告引用；
 * 不会流转整改任务状态、验收字段或原结论。需要 review:write + workflow:write。
 */
export function confirmRevisionCheck(
  checkId: string,
  decision: RevisionConfirmationDecision,
  note: string,
): Promise<RevisionCheck> {
  return request<RevisionCheck>(
    `/api/v1/remediation/revision-checks/${encodeURIComponent(checkId)}/confirm`,
    { method: "POST", body: JSON.stringify({ decision, note }) },
  );
}

/**
 * 整单确认的追加式更正：仅已确认且 ready 的复查可更正，必须填写理由；
 * 每次更正追加一条记录并把当前有效确认更新为最新值，不改任务状态或原结论。
 */
export function amendRevisionCheck(
  checkId: string,
  decision: RevisionConfirmationDecision,
  note: string,
  reason: string,
): Promise<RevisionCheck> {
  return request<RevisionCheck>(
    `/api/v1/remediation/revision-checks/${encodeURIComponent(checkId)}/amend`,
    { method: "POST", body: JSON.stringify({ decision, note, reason }) },
  );
}

/**
 * 保存或更新单个旧问题的人工处置（upsert）：仅 ready 且整单尚未确认时可写；
 * 只记录复查结论与可选备注，不会更改整改任务状态、验收或原 finding 决策。
 */
export function saveRevisionDisposition(
  checkId: string,
  findingId: string,
  decision: RevisionDispositionDecision,
  note = "",
): Promise<RevisionCheck> {
  return request<RevisionCheck>(
    `/api/v1/remediation/revision-checks/${encodeURIComponent(
      checkId,
    )}/dispositions/${encodeURIComponent(findingId)}`,
    { method: "PUT", body: JSON.stringify({ decision, note }) },
  );
}

/**
 * 清除单个旧问题的人工处置；幂等，返回最新 RevisionCheck。
 * 已整单确认或非 ready 时由后端按 409 语义拒绝。
 */
export function clearRevisionDisposition(
  checkId: string,
  findingId: string,
): Promise<RevisionCheck> {
  return request<RevisionCheck>(
    `/api/v1/remediation/revision-checks/${encodeURIComponent(
      checkId,
    )}/dispositions/${encodeURIComponent(findingId)}`,
    { method: "DELETE" },
  );
}

export function createRemediationTask(payload: {
  title: string;
  source: "manual" | "review" | "dpia" | "incident";
  source_id?: string;
  severity: "high" | "medium" | "low";
  owner_email: string;
  due_at?: string | null;
  description: string;
  approvers?: string[];
  approval_threshold?: number | null;
}): Promise<RemediationTask> {
  return request<RemediationTask>("/api/v1/remediation/tasks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function transitionRemediationTask(
  taskId: string,
  action: "start" | "submit" | "approve" | "reject" | "close" | "reopen",
  note = "",
): Promise<RemediationTask> {
  return request<RemediationTask>(`/api/v1/remediation/tasks/${taskId}/transition`, {
    method: "POST",
    body: JSON.stringify({ action, note }),
  });
}

export function approveRemediationReopenRequest(
  requestId: string,
  note = "",
): Promise<RemediationTask> {
  return request<RemediationTask>(
    `/api/v1/remediation/reopen-requests/${requestId}/approve`,
    {
      method: "POST",
      body: JSON.stringify({ note }),
    },
  );
}

export function rejectRemediationReopenRequest(
  requestId: string,
  note: string,
): Promise<RemediationTask> {
  return request<RemediationTask>(
    `/api/v1/remediation/reopen-requests/${requestId}/reject`,
    {
      method: "POST",
      body: JSON.stringify({ note }),
    },
  );
}

export function updateRemediationTask(
  taskId: string,
  payload: { owner_email?: string; due_at?: string | null; note?: string },
): Promise<RemediationTask> {
  return request<RemediationTask>(`/api/v1/remediation/tasks/${taskId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function batchTransferRemediationTasks(payload: {
  task_ids: string[];
  owner_email: string;
  note?: string;
}): Promise<RemediationBatchTransferResult> {
  return request<RemediationBatchTransferResult>(
    "/api/v1/remediation/tasks/batch-transfer",
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function uploadRemediationAttachment(
  taskId: string,
  file: File,
): Promise<RemediationAttachment> {
  const body = new FormData();
  body.append("file", file);
  return request<RemediationAttachment>(
    `/api/v1/remediation/tasks/${taskId}/attachments`,
    { method: "POST", body },
  );
}

export function deleteRemediationAttachment(
  taskId: string,
  attachmentId: string,
): Promise<{ deleted: boolean; attachment_id: string }> {
  return request<{ deleted: boolean; attachment_id: string }>(
    `/api/v1/remediation/tasks/${taskId}/attachments/${attachmentId}`,
    { method: "DELETE" },
  );
}

export function downloadRemediationAttachment(
  taskId: string,
  attachmentId: string,
  filename: string,
): Promise<void> {
  return downloadFile(
    `/api/v1/remediation/tasks/${taskId}/attachments/${attachmentId}`,
    filename,
    "下载附件失败",
  );
}

/** 附件在线预览地址：服务端按扩展名白名单内联返回（PDF/图片/纯文本）。 */
export function remediationAttachmentPreviewUrl(
  taskId: string,
  attachmentId: string,
): string {
  return `${baseUrl()}/api/v1/remediation/tasks/${taskId}/attachments/${attachmentId}?inline=1`;
}

// 知识库云端接口独立拆分到 knowledgeApi.ts；这里仅导出通用请求器（含 Cookie 与 401 刷新）。
export { request as apiRequest };
