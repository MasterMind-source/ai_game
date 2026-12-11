import { create } from "zustand";
import { api, buildWsUrl } from "../lib/api";
import { xiangqiSfx } from "../lib/xiangqi";
import type {
  ActivePage,
  AdvisorSuggestion,
  ArenaSummary,
  ChatMessage,
  CreateSessionRequest,
  MetaResponse,
  MoveRecord,
  ReplayDetail,
  ReplayListItem,
  SavedLobbyPreset,
  SessionSnapshot,
  Side,
  ThemeMode,
} from "../types/xiangqi";

const PRESETS_STORAGE_KEY = "master_xiangqi_lobby_presets_v1";

function loadSavedPresets(): SavedLobbyPreset[] {
  try {
    const raw = localStorage.getItem(PRESETS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function savePresetsToStorage(presets: SavedLobbyPreset[]): void {
  try {
    localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(presets));
  } catch {
    // ignore quota errors
  }
}

interface XiangqiStoreState {
  activePage: ActivePage;
  theme: ThemeMode;
  muted: boolean;
  flipped: boolean;
  broadcastMode: boolean;

  meta: MetaResponse | null;
  metaLoading: boolean;
  backendOnline: boolean;
  errorBanner: string | null;

  session: SessionSnapshot | null;
  wsConnected: boolean;
  thinkingSide: Side | null;
  inspectPly: number | null;
  advisorLoading: boolean;
  advisorSuggestion: AdvisorSuggestion | null;
  showAdvisorArrow: boolean;

  replays: ReplayListItem[];
  activeReplay: ReplayDetail | null;
  arenaSummary: ArenaSummary | null;
  savedPresets: SavedLobbyPreset[];

  setActivePage: (page: ActivePage) => void;
  setTheme: (theme: ThemeMode) => void;
  toggleMuted: () => void;
  toggleFlipped: () => void;
  setBroadcastMode: (enabled: boolean) => void;
  setInspectPly: (ply: number | null) => void;
  setShowAdvisorArrow: (show: boolean) => void;
  clearError: () => void;

  fetchMeta: () => Promise<void>;
  createAndJoinSession: (req: CreateSessionRequest) => Promise<void>;
  connectSessionWs: (sessionId: string) => void;
  disconnectSessionWs: () => void;
  leaveSession: () => Promise<void>;

  sendWsCommand: (cmd: Record<string, unknown>) => void;
  submitMove: (ucci: string) => Promise<void>;
  undoMove: (steps?: number) => Promise<void>;
  resignGame: (side: Side) => Promise<void>;
  pauseSession: () => void;
  resumeSession: () => void;
  stepOnce: () => void;
  setPaceDelay: (delayMs: number) => void;
  askAdvisor: (candidateUcci?: string | null) => Promise<void>;

  fetchReplaysAndArena: () => Promise<void>;
  loadReplay: (replayId: string) => Promise<void>;

  savePreset: (preset: Omit<SavedLobbyPreset, "id" | "savedAt">) => void;
  deletePreset: (id: string) => void;
}

let activeWs: WebSocket | null = null;
let reconnectTimer: number | null = null;
let lastConnectedSessionId: string | null = null;

function clearWsTimers() {
  if (reconnectTimer !== null) {
    window.clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

export const useXiangqiStore = create<XiangqiStoreState>((set, get) => ({
  activePage: "lobby",
  theme: "paper",
  muted: false,
  flipped: false,
  broadcastMode: false,

  meta: null,
  metaLoading: false,
  backendOnline: false,
  errorBanner: null,

  session: null,
  wsConnected: false,
  thinkingSide: null,
  inspectPly: null,
  advisorLoading: false,
  advisorSuggestion: null,
  showAdvisorArrow: true,

  replays: [],
  activeReplay: null,
  arenaSummary: null,
  savedPresets: loadSavedPresets(),

  setActivePage: (page) => set({ activePage: page }),
  setTheme: (theme) => set({ theme }),
  toggleMuted: () => set((s) => ({ muted: !s.muted })),
  toggleFlipped: () => set((s) => ({ flipped: !s.flipped })),
  setBroadcastMode: (enabled) => set({ broadcastMode: enabled }),
  setInspectPly: (ply) => set({ inspectPly: ply }),
  setShowAdvisorArrow: (show) => set({ showAdvisorArrow: show }),
  clearError: () => set({ errorBanner: null }),

  fetchMeta: async () => {
    set({ metaLoading: true });
    try {
      const meta = await api.getMeta();
      set({ meta, metaLoading: false, backendOnline: true, errorBanner: null });
    } catch (err) {
      set({
        metaLoading: false,
        backendOnline: false,
        errorBanner: err instanceof Error ? `后端未连接：${err.message}` : "无法连接后端服务",
      });
    }
  },

  createAndJoinSession: async (req) => {
    set({ errorBanner: null, advisorSuggestion: null, inspectPly: null });
    try {
      const { session_id, snapshot } = await api.createSession(req);
      // Auto-flip if human plays Black
      const humanPlaysBlack = req.mode === "human_vs_ai" && req.black.kind === "human" && req.red.kind !== "human";
      set({
        session: snapshot,
        activePage: "board",
        flipped: humanPlaysBlack,
        thinkingSide: null,
        inspectPly: null,
      });
      get().connectSessionWs(session_id);
      await api.startSession(session_id);
    } catch (err) {
      set({
        errorBanner: err instanceof Error ? err.message : "创建对局失败",
      });
      throw err;
    }
  },

  connectSessionWs: (sessionId) => {
    get().disconnectSessionWs();
    lastConnectedSessionId = sessionId;
    const ws = new WebSocket(buildWsUrl(sessionId));
    activeWs = ws;

    ws.onopen = () => {
      set({ wsConnected: true });
    };

    ws.onclose = () => {
      set({ wsConnected: false });
      const current = get().session;
      if (lastConnectedSessionId === sessionId && current && current.status !== "finished") {
        clearWsTimers();
        reconnectTimer = window.setTimeout(() => {
          if (lastConnectedSessionId === sessionId) {
            get().connectSessionWs(sessionId);
          }
        }, 1500);
      }
    };

    ws.onerror = () => {
      set({ wsConnected: false });
    };

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data) as {
          type: string;
          seq?: number;
          payload: Record<string, unknown>;
        };
        const state = get();
        if (msg.type === "snapshot") {
          const snap = msg.payload as unknown as SessionSnapshot;
          set({
            session: snap,
            thinkingSide: null,
            inspectPly: null,
          });
          return;
        }
        if (msg.type === "thinking_started") {
          set({ thinkingSide: (msg.payload.side as Side) ?? null });
          return;
        }
        if (msg.type === "pace_updated") {
          if (!state.session) return;
          set({
            session: {
              ...state.session,
              status: msg.payload.paused ? "paused" : state.session.status === "finished" ? "finished" : "running",
              pace: {
                mode: (msg.payload.mode as "slow" | "fast") ?? state.session.pace.mode,
                delay_ms: Number(msg.payload.delay_ms ?? state.session.pace.delay_ms),
                paused: Boolean(msg.payload.paused),
              },
            },
          });
          return;
        }
        if (msg.type === "move_applied") {
          if (!state.session) return;
          const moveRecord = msg.payload.move_record as MoveRecord | undefined;
          const nextHistory = moveRecord
            ? [...state.session.moves_history.filter((m) => m.ply !== moveRecord.ply), moveRecord]
            : state.session.moves_history;
          if (!state.muted && moveRecord) {
            if (moveRecord.in_check) {
              xiangqiSfx.playCheck(moveRecord.side);
            } else {
              xiangqiSfx.playMove(moveRecord.captured !== 0, moveRecord.side);
            }
          }
          set({
            thinkingSide: null,
            advisorSuggestion: null,
            session: {
              ...state.session,
              seq: msg.seq ?? state.session.seq + 1,
              ply: moveRecord?.ply ?? state.session.ply + 1,
              fen: (msg.payload.fen as string) ?? state.session.fen,
              squares: (msg.payload.squares as number[]) ?? state.session.squares,
              side_to_move: (msg.payload.side_to_move as Side) ?? state.session.side_to_move,
              in_check: Boolean(msg.payload.in_check),
              no_capture_plies: Number(msg.payload.no_capture_plies ?? state.session.no_capture_plies),
              legal_moves_ucci: (msg.payload.legal_moves_ucci as string[]) ?? [],
              last_move: moveRecord
                ? {
                    ucci: moveRecord.ucci,
                    chinese: moveRecord.chinese,
                    from_sq: moveRecord.from_sq,
                    to_sq: moveRecord.to_sq,
                    captured: moveRecord.captured,
                  }
                : state.session.last_move,
              captured_by_red: (msg.payload.captured_by_red as number[]) ?? state.session.captured_by_red,
              captured_by_black: (msg.payload.captured_by_black as number[]) ?? state.session.captured_by_black,
              eval_cp: Number(msg.payload.eval_cp ?? state.session.eval_cp),
              red: (msg.payload.red as SessionSnapshot["red"]) ?? state.session.red,
              black: (msg.payload.black as SessionSnapshot["black"]) ?? state.session.black,
              moves_history: nextHistory,
            },
          });
          return;
        }
        if (msg.type === "chat_message") {
          if (!state.session) return;
          const chatMsg = msg.payload as unknown as ChatMessage;
          set({
            session: {
              ...state.session,
              chat_messages: [...state.session.chat_messages, chatMsg],
            },
          });
          return;
        }
        if (msg.type === "advisor_result") {
          set({
            advisorLoading: false,
            advisorSuggestion: msg.payload as unknown as AdvisorSuggestion,
          });
          return;
        }
        if (msg.type === "cheat_event") {
          if (!state.session) return;
          set({
            session: { ...state.session, cheated: true },
          });
          return;
        }
        if (msg.type === "game_finished") {
          if (!state.session) return;
          const settlement = msg.payload.settlement as SessionSnapshot["settlement"];
          if (!state.muted) {
            xiangqiSfx.playGameEnd(settlement?.winner, settlement?.reason_code);
          }
          set({
            thinkingSide: null,
            session: {
              ...state.session,
              status: "finished",
              legal_moves_ucci: [],
              settlement,
            },
          });
          return;
        }
        if (msg.type === "error") {
          set({
            advisorLoading: false,
            errorBanner: `${msg.payload.code ?? "ERROR"}: ${msg.payload.message ?? "操作失败"}`,
          });
        }
      } catch {
        // ignore malformed frame
      }
    };
  },

  disconnectSessionWs: () => {
    clearWsTimers();
    lastConnectedSessionId = null;
    if (activeWs) {
      activeWs.onclose = null;
      activeWs.close();
      activeWs = null;
    }
    set({ wsConnected: false });
  },

  leaveSession: async () => {
    const sess = get().session;
    get().disconnectSessionWs();
    if (sess) {
      api.deleteSession(sess.session_id).catch(() => {});
    }
    set({
      session: null,
      activePage: "lobby",
      thinkingSide: null,
      inspectPly: null,
      advisorSuggestion: null,
      broadcastMode: false,
    });
  },

  sendWsCommand: (cmd) => {
    if (activeWs && activeWs.readyState === WebSocket.OPEN) {
      activeWs.send(JSON.stringify(cmd));
    }
  },

  submitMove: async (ucci) => {
    const sess = get().session;
    if (!sess) return;
    const actionId = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
    set({ errorBanner: null, inspectPly: null });
    try {
      await api.submitHumanMove(sess.session_id, ucci, actionId);
    } catch (err) {
      set({ errorBanner: err instanceof Error ? err.message : "落子被拒绝" });
    }
  },

  undoMove: async (steps = 2) => {
    const sess = get().session;
    if (!sess) return;
    set({ errorBanner: null, inspectPly: null, advisorSuggestion: null });
    try {
      const { snapshot } = await api.undoMove(sess.session_id, steps);
      set({ session: snapshot, thinkingSide: null });
    } catch (err) {
      set({ errorBanner: err instanceof Error ? err.message : "当前不可悔棋" });
    }
  },

  resignGame: async (side) => {
    const sess = get().session;
    if (!sess) return;
    try {
      const { snapshot } = await api.resign(sess.session_id, side);
      set({ session: snapshot, thinkingSide: null });
    } catch (err) {
      set({ errorBanner: err instanceof Error ? err.message : "认输失败" });
    }
  },

  pauseSession: () => get().sendWsCommand({ type: "pause" }),
  resumeSession: () => get().sendWsCommand({ type: "resume" }),
  stepOnce: () => get().sendWsCommand({ type: "step_once" }),
  setPaceDelay: (delayMs) => get().sendWsCommand({ type: "set_pace", delay_ms: delayMs }),

  askAdvisor: async (candidateUcci = null) => {
    const sess = get().session;
    if (!sess) return;
    set({ advisorLoading: true, errorBanner: null });
    try {
      const res = await api.requestAdvisor(sess.session_id, {
        engine: "local_algo",
        candidate_ucci: candidateUcci,
        depth: 3,
      });
      set({ advisorLoading: false, advisorSuggestion: res, showAdvisorArrow: true });
    } catch (err) {
      set({
        advisorLoading: false,
        errorBanner: err instanceof Error ? err.message : "军师推演失败",
      });
    }
  },

  fetchReplaysAndArena: async () => {
    try {
      const [replayRes, arenaRes] = await Promise.all([api.listReplays(), api.getArenaSummary()]);
      set({ replays: replayRes.replays, arenaSummary: arenaRes });
    } catch (err) {
      set({ errorBanner: err instanceof Error ? err.message : "加载录像与战报失败" });
    }
  },

  loadReplay: async (replayId) => {
    try {
      const detail = await api.getReplay(replayId);
      set({ activeReplay: detail, errorBanner: null });
    } catch (err) {
      set({ errorBanner: err instanceof Error ? err.message : "加载对局回放失败" });
    }
  },

  savePreset: (preset) => {
    const item: SavedLobbyPreset = {
      ...preset,
      id: `preset_${Date.now()}`,
      savedAt: new Date().toISOString(),
    };
    const next = [item, ...get().savedPresets].slice(0, 12);
    savePresetsToStorage(next);
    set({ savedPresets: next });
  },

  deletePreset: (id) => {
    const next = get().savedPresets.filter((p) => p.id !== id);
    savePresetsToStorage(next);
    set({ savedPresets: next });
  },
}));
