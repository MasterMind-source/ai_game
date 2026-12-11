import type {
  AppMeta,
  ArenaHighlightItem,
  BatchReport,
  CreateSessionPayload,
  LLMProfileMeta,
  LLMStatusMeta,
  LLMTelemetry,
  LLMTestResult,
  ReplayBundle,
  ReplayListItem,
  RoundReview,
  SessionSnapshot,
} from "../types/majiang";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const err = await res.json();
      if (err?.detail) detail = typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail);
    } catch {
      // ignore json error
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getMeta(): Promise<AppMeta> {
    return jsonFetch<AppMeta>("/api/meta");
  },

  listLLMProfiles(): Promise<{ llm_status: LLMStatusMeta; profiles: LLMProfileMeta[] }> {
    return jsonFetch("/api/llm/profiles");
  },

  upsertLLMProfile(payload: {
    profile_id: string;
    name?: string | null;
    provider?: string;
    base_url: string;
    model: string;
    api_key?: string | null;
    protocol?: string;
    temperature?: number;
    timeout_seconds?: number;
    fallback_strategy?: string;
  }): Promise<{ profile: LLMProfileMeta }> {
    return jsonFetch("/api/llm/profiles", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteLLMProfile(profileId: string): Promise<{ deleted: boolean }> {
    return jsonFetch(`/api/llm/profiles/${encodeURIComponent(profileId)}`, {
      method: "DELETE",
    });
  },

  importLLMEnv(payload: {
    env_path?: string | null;
    env_content?: string | null;
  }): Promise<{ imported: LLMProfileMeta[]; skipped: string[] }> {
    return jsonFetch("/api/llm/profiles/import-env", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  testLLMConnection(payload: {
    profile_id: string;
    timeout_seconds?: number;
  }): Promise<LLMTestResult> {
    return jsonFetch("/api/llm/test", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  createSession(
    payload: CreateSessionPayload
  ): Promise<{ session_id: string; snapshot: SessionSnapshot }> {
    return jsonFetch("/api/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteSession(sessionId: string): Promise<{ deleted: boolean }> {
    return jsonFetch(`/api/sessions/${sessionId}`, { method: "DELETE" });
  },

  requestRoundReview(
    sessionId: string,
    payload: { profile_id?: string | null; focus_seat?: number | null; custom_note?: string | null }
  ): Promise<{ review: RoundReview; llm_telemetry: LLMTelemetry }> {
    return jsonFetch(`/api/sessions/${sessionId}/review`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listReplays(): Promise<{ replays: ReplayListItem[] }> {
    return jsonFetch("/api/replays");
  },

  getReplay(filename: string): Promise<ReplayBundle> {
    return jsonFetch(`/api/replays/${encodeURIComponent(filename)}`);
  },

  listArenaHighlights(): Promise<{ available: boolean; highlights: ArenaHighlightItem[] }> {
    return jsonFetch("/api/arena/highlights");
  },

  runBatch(payload: {
    rule_id: string;
    rule_overrides?: Record<string, unknown>;
    seat_strategies: string[];
    num_rounds: number;
    base_seed: number;
    rotate_seats: boolean;
    export_report: boolean;
  }): Promise<{ report: BatchReport; exported: { json: string; markdown: string } | null }> {
    return jsonFetch("/api/batch", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
};

export function buildSessionWsUrl(sessionId: string, perspective: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/sessions/${sessionId}?perspective=${encodeURIComponent(
    perspective
  )}`;
}
