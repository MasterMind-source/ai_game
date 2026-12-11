import type {
  CallLogAppend, ChosenAction, DeckRelicDiff, DecisionCommitted, DriftAlert,
  HudEvent, LayoutState, LeaderboardUpdate, Observation, Run, ThinkingDelta,
} from './contracts.ts'

interface CallRow extends CallLogAppend {
  actor: string
  description: string
}

interface HudState {
  layout: LayoutState | null
  run: Run | null
  observation: Observation | null
  thinking: ThinkingDelta | null
  decision: DecisionCommitted | null
  calls: CallRow[]
  changes: DeckRelicDiff[]
  leaderboard: LeaderboardUpdate | null
  drift: DriftAlert | null
}

export const initialHud: HudState = {
  layout: null,
  run: null,
  observation: null,
  thinking: null,
  decision: null,
  calls: [],
  changes: [],
  leaderboard: null,
  drift: null,
}

export const isActive = (run: Run | null) =>
  run !== null && ['starting', 'running', 'paused', 'aborting'].includes(run.status)

export function describeAction(action?: ChosenAction, observation?: Observation | null) {
  if (!action) return '—'
  if ('indices' in action) return `选择 [${action.indices.join(', ')}]`
  if ('mode' in action) return '取消选择'
  const legal = observation?.legalActions?.find(({ handle }) => handle === action.handle)
  const label = legal?.params.title ?? legal?.params.cardId
  return typeof label === 'string' ? `${legal?.kind} · ${label}` : action.handle
}

export function reduceHud(
  state: HudState,
  event: HudEvent | { type: 'reconnected' } | { type: 'layout_response'; layout: LayoutState },
): HudState {
  if (event.type === 'reconnected') return { ...initialHud, layout: state.layout }
  if (event.type === 'layout_response') {
    if (event.layout.layout_version < (state.layout?.layout_version ?? 0)) return state
    return { ...state, layout: event.layout }
  }
  // The initial WS messages are snapshots, and remain authoritative across server restarts.
  if (event.type === 'layout_changed') return { ...state, layout: event }
  if (event.type === 'leaderboard_update') {
    return Array.isArray(event.leaders) ? { ...state, leaderboard: event } : state
  }
  if (event.type === 'run_meta') {
    if (event.run_id === state.run?.run_id) return { ...state, run: event }
    return { ...initialHud, layout: state.layout, leaderboard: state.leaderboard, run: event }
  }
  if (event.run_id !== state.run?.run_id) return state

  switch (event.type) {
    case 'state_snapshot':
      return { ...state, observation: event.state }
    case 'thinking_delta': {
      const current = state.thinking?.decision_seq === event.decision_seq ? state.thinking : null
      return {
        ...state,
        thinking: {
          ...event,
          delta: ((current?.delta ?? '') + event.delta).slice(-12_000),
          summary: event.summary || current?.summary || '',
        },
      }
    }
    case 'decision_committed':
      return { ...state, decision: event }
    case 'call_log_append':
      return {
        ...state,
        calls: [{
          ...event,
          actor: state.run.model ?? state.run.agent,
          description: describeAction(event.action, state.observation),
        }, ...state.calls.slice(0, 79)],
      }
    case 'deck_relic_diff':
      return { ...state, changes: [event, ...state.changes.slice(0, 19)] }
    case 'drift_alert':
      return { ...state, drift: event }
    case 'run_finished':
      return {
        ...state,
        run: {
          ...state.run,
          status: event.status,
          terminal: event.terminal,
          decisions: event.decisions,
          trace_path: event.trace_path,
          error: event.error,
          paused: false,
        },
      }
    default:
      return state
  }
}
