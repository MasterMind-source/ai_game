import type {
  AdvisorSuggestion,
  ArenaSummary,
  CreateSessionRequest,
  MetaResponse,
  ReplayDetail,
  ReplayListItem,
  SessionSnapshot,
  Side,
} from "../types/xiangqi";

export class ApiError extends Error {
  code: string;
  status: number;
  details?: Record<string, unknown>;

  constructor(message: string, code: string, status: number, details?: Record<string, unknown>) {
    super(message);
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const errObj = (data as { error?: { code?: string; message?: string; details?: Record<string, unknown> } } | null)?.error;
    throw new ApiError(
      errObj?.message ?? `请求失败 (${res.status})`,
      errObj?.code ?? "HTTP_ERROR",
      res.status,
      errObj?.details,
    );
  }
  return data as T;
}

export const api = {
  getHealth: () => requestJson<{ status: string; version: string; python: string }>("/api/health"),

  getMeta: () => requestJson<MetaResponse>("/api/meta"),

  validateRules: (rule_id: string, rule_overrides: Record<string, unknown>) =>
    requestJson<{
      valid: boolean;
      resolved_options: Record<string, unknown>;
      warnings: string[];
      errors: string[];
    }>("/api/rules/validate", {
      method: "POST",
      body: JSON.stringify({ rule_id, rule_overrides }),
    }),

  createSession: (payload: CreateSessionRequest) =>
    requestJson<{ session_id: string; snapshot: SessionSnapshot }>("/api/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getSession: (sessionId: string) => requestJson<SessionSnapshot>(`/api/sessions/${sessionId}`),

  deleteSession: (sessionId: string) =>
    requestJson<{ deleted: boolean }>(`/api/sessions/${sessionId}`, { method: "DELETE" }),

  startSession: (sessionId: string) =>
    requestJson<{ status: string }>(`/api/sessions/${sessionId}/start`, { method: "POST" }),

  submitHumanMove: (sessionId: string, ucci: string, clientActionId: string) =>
    requestJson<{ accepted: boolean; seq: number }>(`/api/sessions/${sessionId}/move`, {
      method: "POST",
      body: JSON.stringify({ ucci, client_action_id: clientActionId }),
    }),

  undoMove: (sessionId: string, steps = 2) =>
    requestJson<{ snapshot: SessionSnapshot }>(`/api/sessions/${sessionId}/undo`, {
      method: "POST",
      body: JSON.stringify({ steps }),
    }),

  resign: (sessionId: string, side: Side) =>
    requestJson<{ snapshot: SessionSnapshot }>(`/api/sessions/${sessionId}/resign`, {
      method: "POST",
      body: JSON.stringify({ side }),
    }),

  requestAdvisor: (
    sessionId: string,
    payload: { engine?: string; candidate_ucci?: string | null; depth?: number },
  ) =>
    requestJson<AdvisorSuggestion>(`/api/sessions/${sessionId}/advisor`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listReplays: () => requestJson<{ replays: ReplayListItem[] }>("/api/replays"),

  getReplay: (replayId: string) => requestJson<ReplayDetail>(`/api/replays/${replayId}`),

  getArenaSummary: () => requestJson<ArenaSummary>("/api/arena/summary"),
};

export function buildWsUrl(sessionId: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/sessions/${sessionId}`;
}
