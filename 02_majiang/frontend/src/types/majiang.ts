export type ControllerKind = "human" | "scripted_ai" | "realtime_llm";
export type PaceMode = "fast" | "slow";
export type PromptMode = "none" | "preset";
export type ContextMode = "structured_context" | "math_assisted";
export type AdvisorEngine = "local_algo" | "strategy_algo" | "llm" | "hybrid";
export type AdvisorTriggerMode = "always_on" | "on_demand";

export interface RulePresetMeta {
  rule_id: string;
  display_name: string;
  description: string;
  tile_set: string;
  setup_phases: string[];
  options: Record<string, unknown>;
  is_default: boolean;
}

export interface LLMProfileMeta {
  profile_id: string;
  name?: string;
  provider?: string;
  model: string;
  base_url?: string;
  protocol?: string;
  fallback_strategy: string;
  api_key_env?: string;
  api_key_configured?: boolean;
  api_key_masked?: string | null;
  temperature?: number;
  timeout_seconds?: number;
  source?: string;
  is_mock?: boolean;
  family_id?: string;
  family_label?: string;
  display_model?: string;
}

export interface LLMStatusMeta {
  connected: boolean;
  configured_profiles: string[];
  required_env_vars: string[];
  notice: string;
}

export interface LLMTestResult {
  ok: boolean;
  profile_id?: string | null;
  model: string;
  base_url: string;
  latency_ms: number;
  json_mode_used: boolean;
  prompt_tokens?: number;
  completion_tokens?: number;
  response_preview?: Record<string, unknown> | null;
  error?: string | null;
}

export interface PromptPresetMeta {
  preset_id: string;
  name: string;
  description: string;
  filename: string;
  preview: string;
}

export interface PersonaMeta {
  persona_id: string;
  name: string;
  style: string;
  cooldown_turns: number;
}

export interface RuleOptionField {
  key: string;
  label: string;
  type: "boolean" | "select" | "number";
  default: boolean | string | number;
  depends_on?: string;
  min?: number;
  max?: number;
  options?: Array<{ value: string | number; label: string }>;
}

export interface RuleOptionGroup {
  group_id: string;
  title: string;
  fields: RuleOptionField[];
}

export interface SpeechBankMeta {
  bank_id: string;
  name: string;
  description: string;
  utterances: string[];
}

export interface AIPresetMeta {
  preset_id: string;
  name: string;
  kind?: ControllerKind;
  strategy_id?: string | null;
  llm_profile?: string | null;
  prompt_mode?: PromptMode;
  decision_preset_id?: string | null;
  context_mode?: ContextMode;
  chat_enabled?: boolean;
  ignore_table_chat?: boolean;
  persona_id?: string | null;
  speech_bank_id?: string | null;
  custom_utterances?: string[];
}

export interface StrategyItemMeta {
  strategy_id: string;
  label: string;
  source: string;
  family_id?: string;
  family_label?: string;
  model_label?: string;
  tier_note?: string;
}

export interface AppMeta {
  default_rule_id: string;
  rules: RulePresetMeta[];
  rule_option_schemas?: Record<string, RuleOptionGroup[]>;
  rule_components: Record<string, string[]>;
  ai_defaults?: Record<string, unknown>;
  ai_presets?: AIPresetMeta[];
  decision_presets?: PromptPresetMeta[];
  advisor_presets?: PromptPresetMeta[];
  strategies: string[];
  strategy_items?: StrategyItemMeta[];
  llm_status?: LLMStatusMeta;
  llm_profiles: LLMProfileMeta[];
  speech_banks?: SpeechBankMeta[];
  personas: PersonaMeta[];
}

export interface SeatSpec {
  seat: number;
  name: string;
  kind: ControllerKind;
  preset_id?: string | null;
  strategy_id?: string | null;
  llm_profile?: string | null;
  prompt_mode?: PromptMode;
  decision_preset_id?: string | null;
  context_mode?: ContextMode;
  decision_prompt_override?: string | null;
  chat_enabled: boolean;
  ignore_table_chat?: boolean;
  persona_id?: string | null;
  chat_style_override?: string | null;
  speech_bank_id?: string | null;
  custom_utterances?: string[];
  chat_cooldown_turns?: number | null;
}

export interface AdvisorInitConfig {
  decision_advisor: boolean;
  advisor_omniscient: boolean;
  advisor_engine: AdvisorEngine;
  advisor_strategy_id?: string | null;
  advisor_profile: string | null;
  advisor_prompt_mode: PromptMode;
  advisor_preset_id: string | null;
  advisor_prompt_override?: string | null;
  advisor_trigger_mode: AdvisorTriggerMode;
  deal_in_warning?: boolean;
}

export interface UserMatchPreset {
  schemaVersion: 1;
  id: string;
  name: string;
  savedAt: string;
  ruleId: string;
  ruleOverrides: Record<string, unknown>;
  matchPreset: "human_vs_ai" | "full_ai";
  delaySeconds: number;
  startPaused: boolean;
  allowCheats: boolean;
  advisorConfig: AdvisorInitConfig;
  seats: SeatSpec[];
}

export interface CreateSessionPayload {
  rule_id: string;
  rule_overrides?: Record<string, unknown>;
  pace_mode: PaceMode;
  delay_seconds: number;
  start_paused: boolean;
  allow_cheats: boolean;
  advisor_config?: Partial<AdvisorInitConfig> | null;
  seats: SeatSpec[];
  seed?: number | null;
  dealer_seat: number;
  save_replay: boolean;
}

export interface MeldData {
  type: "chi" | "peng" | "gang_ming" | "gang_an" | "gang_bu";
  tiles: string[];
  from_seat?: number;
  claimed_tile?: string;
}

export interface ChatMessage {
  seat: number;
  name: string;
  turn: number;
  text: string;
}

export interface FanItem {
  name: string;
  fan: number;
}

export interface WinRecord {
  winner_seat: number;
  win_tile: string;
  win_kind: string;
  from_seat: number | null;
  call_transfer_amount?: number;
  total_fan: number;
  multiplier: number;
  points: number;
  items: FanItem[];
}

export interface RoundSettlement {
  round_id: string;
  rule_id: string;
  seed: number;
  winners: number[];
  score_deltas: Record<string, number>;
  final_scores: Record<string, number>;
  fan_breakdown: Record<string, FanItem[]>;
  win_records: WinRecord[];
  gang_records: Array<Record<string, unknown>>;
  exhaustive_draw_info: Record<string, unknown> | null;
  total_turns: number;
  is_draw: boolean;
  cheated: boolean;
}

export interface TableStateView {
  round_id: string;
  dealer_seat: number;
  current_seat: number;
  turn_index: number;
  wall_remaining: number;
  hands: Record<string, string[]>;
  melds: Record<string, MeldData[]>;
  discards: Record<string, string[]>;
  scores: Record<string, number>;
  ding_que: Record<string, string>;
  winners: number[];
  win_records: WinRecord[];
  chat_history: ChatMessage[];
  dice?: number[];
  open_seat?: number | null;
  open_stack?: number | null;
  last_drawn_seat?: number | null;
  last_drawn_tile?: string | null;
  finished: boolean;
}

export interface LegalActionItem {
  index: number;
  seat: number;
  action_type: string;
  tiles: string[];
  target_seat: number | null;
  metadata: Record<string, unknown>;
}

export interface PendingHumanAction {
  seat: number;
  legal_actions: LegalActionItem[];
}

export interface DealInTarget {
  seat: number;
  name: string;
  relation: string;
}

export interface CheatPermissions {
  enabled: boolean;
  peek_opponent_hands: boolean;
  peek_seats: number[];
  peek_wall_count: number;
  decision_advisor: boolean;
  advisor_omniscient: boolean;
  deal_in_warning?: boolean;
  advisor_strategy_id?: string | null;
  advisor_engine?: AdvisorEngine;
  advisor_profile?: string | null;
  advisor_prompt_mode?: PromptMode;
  advisor_preset_id?: string | null;
  advisor_prompt_override?: string | null;
  advisor_trigger_mode?: AdvisorTriggerMode;
}

export interface CheatOverlay {
  enabled: boolean;
  opponent_hands: Record<string, string[]>;
  next_wall_tiles: string[];
  back_wall_tiles?: string[];
  next_draw_from_back?: boolean;
  deal_in_map?: Record<string, DealInTarget[]>;
}

export interface DiscardAnalysisItem {
  action_index: number;
  tile: string;
  tile_zh: string;
  shanten: number;
  ukeire: number;
  waits: string[];
  deal_in_seats: number[];
  upcoming_hits: number;
}

export interface AdvisorResult {
  available: boolean;
  omniscient: boolean;
  engine_requested?: AdvisorEngine;
  engine_actual?: AdvisorEngine;
  advisor_strategy_id?: string | null;
  advisor_source_label?: string | null;
  visibility_scope?: "fair" | "omniscient";
  model?: string;
  profile_id?: string;
  latency_ms?: number;
  token_usage?: { prompt_tokens: number; completion_tokens: number } | null;
  used_fallback?: boolean;
  fallback_reason?: string | null;
  prompt_mode?: PromptMode;
  advisor_preset_id?: string | null;
  question_tile?: string | null;
  tile_verdict?: string | null;
  win_rate_hint?: string | null;
  alternatives?: string[];
  current_shanten: number;
  current_waits: string[];
  recommended_action_index: number;
  recommended_action_type: string;
  recommended_tiles: string[];
  explanation: string;
  action_headline?: string | null;
  why_plain?: string | null;
  next_plan?: string | null;
  danger_map: Record<string, number[]>;
  top_discards: DiscardAnalysisItem[];
  upcoming_wall_hits: string[];
}

export interface SeatTelemetryItem {
  seat: number;
  name: string;
  kind: string;
  llm_profile?: string | null;
  model: string;
  prompt_mode?: string;
  chat_enabled?: boolean;
  decisions: number;
  llm_calls: number;
  retries: number;
  fallbacks: number;
  skipped_single_action: number;
  chat_messages: number;
  avg_latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
}

export interface AdvisorTelemetry {
  calls: number;
  llm_calls: number;
  fallbacks: number;
  cancelled: number;
  avg_latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
}

export interface LLMTelemetry {
  seats: SeatTelemetryItem[];
  advisor: AdvisorTelemetry;
  totals: {
    llm_calls: number;
    fallbacks: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
  };
}

export interface RoundReview {
  headline: string;
  overall_summary: string;
  key_turning_points: string[];
  seat_highlights: string[];
  advice_for_next_round: string;
  focus_seat: number;
  profile_id: string;
  model: string;
  latency_ms: number;
  token_usage: { prompt_tokens: number; completion_tokens: number };
}

export interface TenpaiWaitItem {
  tile: string;
  tile_zh: string;
  remaining: number;
}

export interface TenpaiHint {
  seat: number;
  is_tenpai: boolean;
  waits: TenpaiWaitItem[];
  total_remaining: number;
  discard_waits: Record<string, TenpaiWaitItem[]>;
}

export interface SeatTenpaiWait {
  tile: string;
  tile_zh: string;
  in_wall: number;
  in_other_hands: number;
  live_total: number;
}

export interface SeatTenpaiEntry {
  seat: number;
  is_tenpai: boolean;
  waits: SeatTenpaiWait[];
  total_in_wall: number;
  total_live: number;
}

export interface SessionSnapshot {
  session_id: string;
  status: "created" | "running" | "finished" | "cancelled" | "error";
  error?: string | null;
  rule_id: string;
  display_name: string;
  rule_options?: Record<string, unknown>;
  seed: number;
  perspective: string;
  human_seat: number | null;
  allow_cheats: boolean;
  cheat_used: boolean;
  cheat_permissions: CheatPermissions;
  cheat_overlay: CheatOverlay | null;
  pending_human_action: PendingHumanAction | null;
  advisor: AdvisorResult | null;
  advisor_thinking?: boolean;
  llm_telemetry?: LLMTelemetry | null;
  tenpai_hint?: TenpaiHint | null;
  seat_tenpai?: Record<string, SeatTenpaiEntry>;
  pace: {
    mode: PaceMode;
    delay_seconds: number;
    paused: boolean;
  };
  seats: SeatSpec[];
  state: TableStateView | null;
  settlement: RoundSettlement | null;
  replay_filename?: string | null;
}

export interface GameEventRecord {
  seq: number;
  event_type: string;
  round_id: string;
  seat: number | null;
  payload: Record<string, unknown>;
  timestamp: string;
}

export interface ReplayListItem {
  filename: string;
  size_bytes: number;
  modified_at: number;
  header: Record<string, unknown>;
}

export interface ReplayBundle {
  header: Record<string, unknown>;
  events: GameEventRecord[];
  total_events?: number;
  truncated?: boolean;
  corrupted_lines?: number;
  settlements: RoundSettlement[];
}

export interface StrategyMetrics {
  rounds_played: number;
  wins: number;
  win_rate: number;
  zimo_wins: number;
  zimo_rate: number;
  dianpao_wins: number;
  deal_ins: number;
  deal_in_rate: number;
  gangs: number;
  flower_pigs: number;
  net_score: number;
  avg_score: number;
  max_round_delta: number;
  min_round_delta: number;
}

export interface BatchRoundResult {
  round_index: number;
  seed: number;
  dealer_seat: number;
  seat_strategies: string[];
  score_deltas: number[];
  winners: number[];
  gang_count: number;
  total_turns: number;
  is_draw: boolean;
}

export interface BatchReport {
  rule_id: string;
  rule_overrides?: Record<string, unknown>;
  display_name: string;
  num_rounds: number;
  base_seed: number;
  rotate_seats: boolean;
  seat_strategies: string[];
  elapsed_seconds: number;
  ms_per_round: number;
  summary: {
    total_wins: number;
    avg_wins_per_round: number;
    zero_win_draws: number;
    draw_rate: number;
    total_gangs: number;
    avg_turns: number;
  };
  by_seat: Record<string, StrategyMetrics>;
  by_strategy: Record<string, StrategyMetrics>;
  round_results?: BatchRoundResult[];
}

export interface ArenaHighlightItem {
  rank: number;
  filename: string;
  seed: number;
  rot: number;
  dealer_seat: number;
  drama_score: number;
  reasons: string[];
  seats: string[];
  seat_strategies: string[];
  score_deltas: Record<string, number>;
  total_turns: number;
  total_events: number;
}
