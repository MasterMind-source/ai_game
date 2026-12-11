import assert from 'node:assert/strict'
import { test } from 'node:test'
import { initialHud, isActive, reduceHud } from './hud-state.ts'

const envelope = { seq: 1, elapsed_ms: 0 }
const run = { run_id: 'test', mode: 'live', status: 'running', model: 'arena-model', agent: 'llm' }

test('layout follows backend confirmation and the Mod hotkey, including across reconnects', () => {
  const full = { type: 'layout_changed', ...envelope, layout_mode: 'fullscreen', layout_version: 2, source: 'rest' }
  const split = { ...full, layout_mode: 'split', layout_version: 3, source: 'mod_hotkey' }
  let hud = reduceHud(initialHud, full)
  assert.equal(hud.layout.layout_mode, 'fullscreen')
  hud = reduceHud(hud, split)
  assert.equal(hud.layout.layout_mode, 'split')
  assert.equal(reduceHud(hud, { type: 'layout_response', layout: full }), hud)
  hud = reduceHud(hud, { type: 'reconnected' })
  assert.equal(reduceHud(hud, { ...full, layout_version: 0 }).layout.layout_mode, 'fullscreen')
})

test('run updates retain data through control changes and clear it for a new run', () => {
  const events = [
    { type: 'run_meta', ...run },
    { type: 'state_snapshot', state: { decisionSeq: 2 } },
    { type: 'thinking_delta', decision_seq: 2, delta: 'choose ', summary: 'play card' },
    { type: 'thinking_delta', decision_seq: 2, delta: 'strike', summary: '' },
    { type: 'call_log_append', decision_seq: 2, action: { handle: 'strike' }, status: 'ok' },
    { type: 'decision_committed', decision_seq: 2, summary: 'played strike' },
    { type: 'deck_relic_diff', added_relics: ['R'] },
    { type: 'leaderboard_update', leaders: [{ run_id: run.run_id }] },
    { type: 'run_meta', ...run, status: 'paused' },
  ]
  let hud = events.reduce(
    (state, event, i) => reduceHud(state, { ...envelope, seq: i + 1, run_id: run.run_id, ...event }),
    initialHud,
  )
  assert.ok(isActive(hud.run))
  assert.equal(hud.run.status, 'paused')
  assert.equal(hud.observation.decisionSeq, 2)
  assert.equal(hud.thinking.delta, 'choose strike')
  assert.equal(hud.thinking.summary, 'play card')
  assert.equal(hud.decision.summary, 'played strike')
  assert.equal(hud.calls[0].actor, run.model)
  assert.deepEqual(hud.changes[0].added_relics, ['R'])
  assert.equal(hud.leaderboard.leaders[0].run_id, run.run_id)

  hud = reduceHud(hud, { ...envelope, type: 'drift_alert', run_id: run.run_id, diff: { state: 'mismatch' } })
  hud = reduceHud(hud, { ...envelope, type: 'run_finished', run_id: run.run_id, status: 'drift' })
  assert.ok(!isActive(hud.run))
  assert.deepEqual(hud.drift.diff, { state: 'mismatch' })
  hud = reduceHud(hud, { ...envelope, type: 'run_meta', ...run, run_id: 'next' })
  assert.equal(hud.observation, null)
  assert.equal(hud.drift, null)
  assert.deepEqual(hud.calls, [])
})
