export const speeds = [1, 1.5, 2] as const
export const characters = {
  IRONCLAD: '铁甲战士',
  SILENT: '静默猎手',
  REGENT: '储君',
  NECROBINDER: '亡灵契约师',
  DEFECT: '故障机器人',
  FOOL: '愚者',
} as const

export type Speed = (typeof speeds)[number]
export type Character = keyof typeof characters
export type RunMode = 'live' | 'headless' | 'replay'
export type AgentKind = 'heuristic' | 'llm' | 'replay'
export type LayoutMode = 'split' | 'fullscreen'
export type RunStatus = 'starting' | 'running' | 'paused' | 'aborting'
  | 'aborted' | 'stopped' | 'completed' | 'failed' | 'drift'

export type RunRequest =
  | { mode: 'replay'; trace_path: string; speed: Speed }
  | {
      allow_human_takeover?: boolean
  mode: 'live' | 'headless'
      seed: string
      character: Character
      ascension: number
      speed: Speed
      agent_config: { type: 'heuristic' }
        | { type: 'llm'; model?: string; base_url?: string; api_key?: string }
    }

export type RunControl = { action: 'speed'; speed: Speed } | { action: 'pause' | 'resume' | 'abort' }

export interface Health {
  status: 'ok' | 'closing'
  platform: string
  pid: number
  game_pid: number | null
  window_adapter: { name: string; available: boolean }
  active_run_id: string | null
  active_run_status: RunStatus | null
  layout_mode: LayoutMode
}

export interface EffectiveConfig {
  rawSeed: string
  stringSeed: string
  numericSeed: number
  character: Character
  acts: number[]
  ascension: number
  startRoomMode: string
  fastMode: string
}

export interface Observation {
  hostPhase: string
  decisionSeq: number
  totalFloor: number
  player?: { hp: number; maxHp: number; block: number; energy: number; gold: number } | null
  legalActions?: { handle: string; kind: string; params: Record<string, unknown> }[]
  terminal: Terminal | null
}

interface Terminal {
  outcome: 'victory' | 'defeat' | 'abandoned'
  totalFloor: number
  bossesDefeated: number
}

export interface Run {
  run_id: string
  mode: RunMode
  agent: AgentKind
  model?: string
  seed: string
  character: Character
  ascension: number
  speed: Speed
  paused: boolean
  status: RunStatus
  pid?: number
  engine_run_id?: string
  effective_config?: EffectiveConfig
  state?: Observation
  terminal?: Terminal
  decisions?: number
  trace_path?: string
  error?: string
}

export interface LayoutState {
  layout_mode: LayoutMode
  layout_version: number
  run_id: string | null
  diagnostic: string | null
  window: {
    handle: { pid: number; id: number; app_id: string | null; title: string | null }
    width: number
    height: number
    x: number | null
    y: number | null
    floating: boolean | null
    focused: boolean | null
    outer_rect: [number, number, number, number] | null
    output_size: [number, number] | null
    work_origin: [number, number] | null
  } | null
}

type Envelope<T extends string> = { type: T; seq: number; elapsed_ms: number }
type RunEvent<T extends string> = Envelope<T> & { run_id: string }
export type ChosenAction = { handle: string } | { indices: number[] } | { mode: 'cancel' }

export type LayoutChanged = Envelope<'layout_changed'> & LayoutState & {
  source: 'initial' | 'rest' | 'run_start' | 'run_end' | 'mod_hotkey' | 'system_hotkey'
}
export type ThinkingDelta = RunEvent<'thinking_delta'> & { decision_seq: number; delta: string; summary: string }
export type DecisionCommitted = RunEvent<'decision_committed'> & {
  decision_seq: number
  action_seq: number
  action: ChosenAction
  status: string
  summary: string
}
export type CallLogAppend = RunEvent<'call_log_append'> & {
  decision_seq: number
  latency_ms: number
  tokens?: Record<string, number>
  fallback_used?: boolean
  action?: ChosenAction
  status: 'ok' | 'fallback' | 'failed'
}
export type DeckRelicDiff = RunEvent<'deck_relic_diff'> & {
  decision_seq: number
  added_cards: { id: string; upgrade: number }[]
  removed_cards: { id: string; upgrade: number }[]
  upgraded_cards: { id: string; from_upgrade: number; to_upgrade: number }[]
  added_relics: string[]
  removed_relics: string[]
}
export type DriftAlert = RunEvent<'drift_alert'> & { decision_seq: number; diff: Record<string, unknown> }

// Phase 3 can supply ranked rows once the tournament event has a producer.
export interface Standing {
  rank?: number
  run_id: string
  agent: string
  model?: string
  total_floor: number
  status: string
}
export type LeaderboardUpdate = Envelope<'leaderboard_update'> & { seed?: string; leaders: Standing[] }

export type HudEvent = LayoutChanged | ThinkingDelta | DecisionCommitted | CallLogAppend
  | DeckRelicDiff | DriftAlert | LeaderboardUpdate
  | (RunEvent<'run_meta'> & Run)
  | (RunEvent<'state_snapshot'> & { state: Observation })
  | (RunEvent<'run_finished'> & Pick<Run, 'status' | 'trace_path' | 'terminal' | 'decisions' | 'error'>)
