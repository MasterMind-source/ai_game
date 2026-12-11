export type Side = "RED" | "BLACK";
export type ControllerKind = "human" | "scripted_ai" | "realtime_llm";
export type SessionMode = "human_vs_ai" | "ai_vs_ai";
export type SessionStatus = "waiting" | "running" | "paused" | "finished";
export type ThemeMode = "paper" | "obsidian";
export type ActivePage = "lobby" | "board" | "replays" | "tournament";

export interface SeatConfig {
  side: Side;
  name: string;
  kind: ControllerKind;
  strategy_id?: string | null;
  llm_profile?: string | null;
  prompt_mode?: "none" | "preset";
  decision_preset_id?: string | null;
  decision_prompt_override?: string | null;
  chat_enabled: boolean;
  persona_id?: string | null;
  chat_style_override?: string | null;
  move_time_budget_ms: number;
}

export interface SeatRuntimeState extends SeatConfig {
  total_time_ms: number;
  avg_ms: number;
  timeouts: number;
  fallbacks: number;
}

export interface MoveRecord {
  ply: number;
  side: Side;
  ucci: string;
  chinese: string;
  from_sq: number;
  to_sq: number;
  captured: number;
  in_check: boolean;
  elapsed_ms: number;
  eval_cp: number;
  fen_after: string;
  search_depth?: number | null;
  nodes_searched?: number | null;
  pv?: string[];
  used_fallback?: boolean;
  timed_out_soft?: boolean;
}

export interface LastMoveInfo {
  ucci: string;
  chinese: string;
  from_sq: number;
  to_sq: number;
  captured: number;
}

export interface ChatMessage {
  side: Side;
  name: string;
  text: string;
  ply: number;
  ts_ms?: number;
}

export interface PaceState {
  mode: "slow" | "fast";
  delay_ms: number;
  paused: boolean;
}

export interface SideSettlementStats {
  avg_ms: number;
  p99_ms: number;
  timeouts: number;
  fallbacks: number;
  prompt_tokens: number;
  completion_tokens: number;
}

export interface Settlement {
  winner: "RED" | "BLACK" | "DRAW";
  reason_code: string;
  reason_text: string;
  total_plies: number;
  cheated: boolean;
  replay_id: string | null;
  red_stats: SideSettlementStats;
  black_stats: SideSettlementStats;
}

export interface SessionSnapshot {
  schema_version: string;
  session_id: string;
  status: SessionStatus;
  mode: SessionMode;
  rule_id: string;
  resolved_options: Record<string, unknown>;
  allow_cheats: boolean;
  cheated: boolean;
  seq: number;
  ply: number;
  fen: string;
  squares: number[];
  side_to_move: Side;
  in_check: boolean;
  no_capture_plies: number;
  legal_moves_ucci: string[];
  last_move: LastMoveInfo | null;
  captured_by_red: number[];
  captured_by_black: number[];
  eval_cp: number;
  red: SeatRuntimeState;
  black: SeatRuntimeState;
  pace: PaceState;
  moves_history: MoveRecord[];
  chat_messages: ChatMessage[];
  settlement: Settlement | null;
}

export interface RulePresetInfo {
  rule_id: string;
  display_name: string;
  description: string;
  default_options: Record<string, unknown>;
}

export interface RuleOptionSchemaItem {
  key: string;
  group: string;
  label: string;
  description?: string;
  control: "toggle" | "select" | "number" | "text";
  default: unknown;
  options?: Array<{ value: string | number; label: string }>;
  min?: number;
  max?: number;
  step?: number;
}

export interface StrategyInfo {
  strategy_id: string;
  display_name: string;
  tier?: string;
  is_builtin: boolean;
  sha256?: string | null;
  description?: string;
}

export interface OpeningPreset {
  id: string;
  name: string;
  category?: string;
  fen: string;
  eval_cp?: number;
  moves_chinese?: string[];
}

export interface TacticPreset {
  id: string;
  name: string;
  difficulty?: string;
  fen: string;
  side_to_move?: Side;
  solution_ucci?: string[];
  description?: string;
}

export interface MetaResponse {
  schema_version: string;
  rules: RulePresetInfo[];
  rule_options_schema: RuleOptionSchemaItem[];
  strategies: StrategyInfo[];
  openings: OpeningPreset[];
  tactics: TacticPreset[];
}

export interface CreateSessionRequest {
  rule_id: string;
  rule_overrides?: Record<string, unknown>;
  mode: SessionMode;
  red: SeatConfig;
  black: SeatConfig;
  pace?: Partial<PaceState>;
  seed?: number | null;
  initial_fen?: string | null;
  allow_cheats?: boolean;
}

export interface AdvisorCandidate {
  ucci: string;
  chinese: string;
  eval_cp: number;
  pv?: string[];
}

export interface AdvisorSuggestion {
  request_id?: string;
  engine: string;
  best_ucci: string;
  best_chinese: string;
  eval_cp: number;
  pv: string[];
  candidates: AdvisorCandidate[];
  analysis_text?: string | null;
}

export interface ReplayListItem {
  replay_id: string;
  created_at?: string;
  rule_id: string;
  red_name: string;
  black_name: string;
  winner?: string;
  reason_code?: string;
  total_plies: number;
  size_bytes?: number;
}

export interface ReplayHeader {
  type: "replay_header";
  schema_version: string;
  replay_id: string;
  created_at?: string;
  seed?: number | null;
  rule_id: string;
  config_hash?: string;
  resolved_options?: Record<string, unknown>;
  initial_fen: string;
  red: Record<string, unknown>;
  black: Record<string, unknown>;
}

export interface GameEvent {
  schema_version?: string;
  seq: number;
  ts_ms?: number;
  type: string;
  payload: Record<string, unknown>;
}

export interface ReplayDetail {
  header: ReplayHeader;
  events: GameEvent[];
  pgn: string;
}

export interface ArenaLeaderboardRow {
  rank: number;
  strategy_id: string;
  display_name: string;
  faction?: string;
  elo: number;
  ci95?: number;
  games: number;
  wins: number;
  draws: number;
  losses: number;
  win_rate: number;
  avg_ms: number;
  p99_ms?: number;
  tags?: string[];
}

export interface ArenaSummary {
  available: boolean;
  updated_at: string | null;
  leaderboard: ArenaLeaderboardRow[];
  h2h_matrix: Array<Record<string, unknown>>;
  highlights: Array<{
    replay_id: string;
    title: string;
    tag: string;
    red: string;
    black: string;
    total_plies: number;
  }>;
}

export interface SavedLobbyPreset {
  id: string;
  name: string;
  savedAt: string;
  mode: SessionMode;
  rule_id: string;
  rule_overrides: Record<string, unknown>;
  red: SeatConfig;
  black: SeatConfig;
  delay_ms: number;
  allow_cheats: boolean;
  initial_fen: string;
}
