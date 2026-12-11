import { create } from "zustand";
import { api, buildSessionWsUrl } from "../services/api";
import type {
  AppMeta,
  CheatPermissions,
  CreateSessionPayload,
  GameEventRecord,
  SessionSnapshot,
} from "../types/majiang";
import type { WinCutInPayload } from "../components/table/WinEffectOverlay";

export type AppTab = "lobby" | "tournament" | "table" | "replay";

interface AdviceRequestOptions {
  omniscient?: boolean;
  questionTile?: string | null;
  questionText?: string | null;
}

interface GameStore {
  tab: AppTab;
  meta: AppMeta | null;
  metaLoading: boolean;
  error: string | null;
  llmHubOpen: boolean;
  recordingStudioOpen: boolean;
  cleanRecordMode: boolean;
  skipDiceOverlayNext: boolean;
  previewWinCutIn: WinCutInPayload | null;

  sessionId: string | null;
  snapshot: SessionSnapshot | null;
  events: GameEventRecord[];
  wsConnected: boolean;
  perspective: string;
  selectedReplayFile: string | null;

  _ws: WebSocket | null;
  _wsGen: number;
  _reconnectTimer: number | null;
  _reconnectAttempts: number;
  _intentionalClose: boolean;

  setTab: (tab: AppTab) => void;
  setLlmHubOpen: (open: boolean) => void;
  setRecordingStudioOpen: (open: boolean) => void;
  setCleanRecordMode: (on: boolean) => void;
  setSkipDiceOverlayNext: (skip: boolean) => void;
  triggerPreviewWinCutIn: (payload: WinCutInPayload | null) => void;
  setSelectedReplayFile: (filename: string | null) => void;
  clearError: () => void;
  loadMeta: () => Promise<void>;
  startSession: (payload: CreateSessionPayload) => Promise<void>;
  disconnectSession: (deleteRemote?: boolean) => void;
  sendCommand: (msg: Record<string, unknown>) => void;
  setPerspective: (perspective: string) => void;
  submitHumanAction: (actionIndex: number) => void;
  updateCheats: (permissions: Partial<CheatPermissions>) => void;
  requestAdvice: (options?: AdviceRequestOptions | boolean) => void;
}

export const useGameStore = create<GameStore>((set, get) => {
  const detachSocket = (ws: WebSocket | null) => {
    if (!ws) return;
    ws.onopen = null;
    ws.onmessage = null;
    ws.onerror = null;
    ws.onclose = null;
    ws.close();
  };

  const connectWs = (sessionId: string, initialPersp: string) => {
    const prev = get();
    if (prev._reconnectTimer !== null) {
      window.clearTimeout(prev._reconnectTimer);
    }
    detachSocket(prev._ws);

    const gen = prev._wsGen + 1;
    const ws = new WebSocket(buildSessionWsUrl(sessionId, initialPersp));
    set({ _ws: ws, _wsGen: gen, _reconnectTimer: null });

    const isCurrent = () => {
      const cur = get();
      return cur._wsGen === gen && cur.sessionId === sessionId;
    };

    ws.onopen = () => {
      if (!isCurrent()) return;
      set({ wsConnected: true, _reconnectAttempts: 0, error: null });
    };

    ws.onerror = () => {
      if (!isCurrent()) return;
      // onclose handles reconnect/error state transition cleanly
    };

    ws.onclose = () => {
      if (!isCurrent()) return;
      const st = get();
      set({ wsConnected: false });
      if (
        st._intentionalClose ||
        st.snapshot?.status === "finished" ||
        st.snapshot?.status === "cancelled"
      ) {
        return;
      }
      if (st._reconnectAttempts < 5) {
        const delayMs = Math.min(8000, 800 * 2 ** st._reconnectAttempts);
        const timer = window.setTimeout(() => {
          const latest = get();
          if (
            latest._wsGen === gen &&
            latest.sessionId === sessionId &&
            !latest._intentionalClose
          ) {
            set({ _reconnectAttempts: latest._reconnectAttempts + 1, _reconnectTimer: null });
            connectWs(sessionId, latest.perspective || initialPersp);
          }
        }, delayMs);
        set({ _reconnectTimer: timer });
      } else {
        set({ error: "WebSocket 多次重连失败，请确认后端服务正在运行" });
      }
    };

    ws.onmessage = (ev) => {
      if (!isCurrent()) return;
      try {
        const msg = JSON.parse(ev.data);
        if (!isCurrent()) return;
        if (msg.type === "init") {
          set({
            snapshot: msg.snapshot,
            perspective: msg.snapshot?.perspective ?? initialPersp,
            events: msg.recent_events ?? [],
          });
        } else if (msg.type === "event") {
          set((state) => ({
            snapshot: msg.snapshot,
            events: [...state.events.slice(-200), msg.event],
          }));
        } else if (msg.type === "snapshot") {
          set((state) => ({
            snapshot: msg.snapshot,
            perspective: msg.snapshot?.perspective ?? state.perspective,
            events: msg.recent_events ?? state.events,
          }));
        } else if (msg.type === "error") {
          set({ error: msg.message || "操作失败" });
        }
      } catch {
        // ignore malformed ws frame
      }
    };
  };

  return {
    tab: "lobby",
    meta: null,
    metaLoading: false,
    error: null,
    llmHubOpen: false,
    recordingStudioOpen: false,
    cleanRecordMode: false,
    skipDiceOverlayNext: false,
    previewWinCutIn: null,

    sessionId: null,
    snapshot: null,
    events: [],
    wsConnected: false,
    perspective: "god",
    selectedReplayFile: null,
    _ws: null,
    _wsGen: 0,
    _reconnectTimer: null,
    _reconnectAttempts: 0,
    _intentionalClose: false,

    setTab: (tab) => set({ tab }),
    setLlmHubOpen: (open) => set({ llmHubOpen: open }),
    setRecordingStudioOpen: (open) => set({ recordingStudioOpen: open }),
    setCleanRecordMode: (on) => set({ cleanRecordMode: on }),
    setSkipDiceOverlayNext: (skip) => set({ skipDiceOverlayNext: skip }),
    triggerPreviewWinCutIn: (payload) => set({ previewWinCutIn: payload }),
    setSelectedReplayFile: (filename) => set({ selectedReplayFile: filename }),
    clearError: () => set({ error: null }),

    loadMeta: async () => {
      set({ metaLoading: true, error: null });
      try {
        const meta = await api.getMeta();
        set({ meta, metaLoading: false });
      } catch (err) {
        set({
          metaLoading: false,
          error: err instanceof Error ? err.message : "加载系统配置失败",
        });
      }
    },

    disconnectSession: (deleteRemote = false) => {
      const { _ws, _wsGen, _reconnectTimer, sessionId } = get();
      if (_reconnectTimer !== null) {
        window.clearTimeout(_reconnectTimer);
      }
      detachSocket(_ws);
      set({
        _ws: null,
        _wsGen: _wsGen + 1,
        _reconnectTimer: null,
        _reconnectAttempts: 0,
        _intentionalClose: true,
        wsConnected: false,
        sessionId: deleteRemote ? null : sessionId,
      });
      if (deleteRemote && sessionId) {
        api.deleteSession(sessionId).catch(() => {});
      }
    },

    startSession: async (payload) => {
      const prevId = get().sessionId;
      get().disconnectSession(Boolean(prevId));
      const startGen = get()._wsGen;
      set({
        error: null,
        events: [],
        snapshot: null,
        sessionId: null,
        _intentionalClose: false,
        _reconnectAttempts: 0,
      });
      try {
        const { session_id, snapshot } = await api.createSession(payload);
        if (get()._wsGen !== startGen) {
          // Superseded by another startSession or disconnectSession call while creating
          api.deleteSession(session_id).catch(() => {});
          return;
        }
        const initialPersp =
          snapshot.perspective ||
          (snapshot.human_seat !== null ? `seat_${snapshot.human_seat}` : "god");

        set({
          sessionId: session_id,
          snapshot,
          perspective: initialPersp,
          tab: "table",
        });
        connectWs(session_id, initialPersp);
      } catch (err) {
        if (get()._wsGen !== startGen) return;
        set({
          error: err instanceof Error ? err.message : "创建对局失败",
        });
      }
    },

    sendCommand: (msg) => {
      const ws = get()._ws;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(msg));
      }
    },

    setPerspective: (perspective) => {
      set({ perspective });
      get().sendCommand({ type: "set_perspective", perspective });
    },

    submitHumanAction: (actionIndex) => {
      get().sendCommand({ type: "human_action", action_index: actionIndex });
    },

    updateCheats: (permissions) => {
      const cur = get().snapshot?.cheat_permissions;
      get().sendCommand({
        type: "set_cheats",
        permissions: { ...(cur ?? {}), ...permissions },
      });
    },

    requestAdvice: (options) => {
      const cur = get().snapshot?.cheat_permissions;
      const opts: AdviceRequestOptions =
        typeof options === "boolean" ? { omniscient: options } : (options ?? {});
      const targetOmni =
        opts.omniscient !== undefined ? opts.omniscient : Boolean(cur?.advisor_omniscient);

      // Ensure advisor permission is authorized first, then trigger explicit request_advice
      if (!cur?.enabled || !cur?.decision_advisor || (targetOmni && !cur?.advisor_omniscient)) {
        get().sendCommand({
          type: "set_cheats",
          permissions: {
            ...(cur ?? {}),
            enabled: true,
            decision_advisor: true,
            advisor_omniscient: targetOmni || Boolean(cur?.advisor_omniscient),
          },
        });
      }
      get().sendCommand({
        type: "request_advice",
        omniscient: targetOmni,
        question_tile: opts.questionTile ?? null,
        question_text: opts.questionText ?? null,
      });
    },
  };
});
