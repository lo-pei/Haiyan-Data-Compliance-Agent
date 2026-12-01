import type { DocumentItem, Finding, Review, ReviewPage, Segment, User } from "@/lib/types";

const BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";
const TOKEN_KEY = "idca.token";
const USER_KEY = "idca.user";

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

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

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
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(USER_KEY);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init?.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${BASE}${path}`, { ...init, headers });
  const payload = (await response.json().catch(() => null)) as Envelope<T> | null;

  if (!response.ok || !payload || payload.code !== 0) {
    const isLogin = path.startsWith("/api/v1/auth/login");
    if (response.status === 401 && !isLogin && typeof window !== "undefined") {
      clearSession();
      window.location.href = "/login";
    }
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
  window.localStorage.setItem(TOKEN_KEY, data.access_token);
  window.localStorage.setItem(USER_KEY, JSON.stringify(data.user));
  return data.user;
}

export function listDocuments(): Promise<DocumentItem[]> {
  return request<DocumentItem[]>("/api/v1/documents");
}

export function listReviews(limit = 10, offset = 0): Promise<ReviewPage> {
  return request<ReviewPage>(`/api/v1/reviews?limit=${limit}&offset=${offset}`);
}

export function getRuleSetVersion(): Promise<string> {
  return request<{ version: string }>("/api/v1/rules").then((data) => data.version);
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

export async function downloadReport(reviewId: string, format: "md" | "docx"): Promise<void> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(
    `${BASE}/api/v1/reviews/${reviewId}/report?format=${format}`,
    { headers },
  );
  if (!response.ok) {
    throw new ApiError(response.status, "报告导出失败", response.status);
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `合规审查报告.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
