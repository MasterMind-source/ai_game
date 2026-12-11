import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { post } from './api'
import { speeds, type DeckRelicDiff, type LayoutMode, type LayoutState, type Run, type RunControl } from './contracts'
import { describeAction, isActive } from './hud-state'
import { formatAgent, formatCharacter, formatSpeed, formatStatus } from './presentation'
import type { useHud } from './use-hud'

type HudFeed = ReturnType<typeof useHud>
type HudState = HudFeed['state']

function Panel({ title, children, className = '' }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section className={`hud-panel ${className}`}>
      <h2 className="panel-title">{title}</h2>
      <div className="panel-content">{children}</div>
    </section>
  )
}

function Player({ run, observation }: Pick<HudState, 'run' | 'observation'>) {
  const player = observation?.player
  const hp = player?.hp
  const maxHp = player?.maxHp
  const health = hp != null && maxHp ? Math.max(0, Math.min(1, hp / maxHp)) : 0
  const stats = [
    ['格挡', player?.block], ['能量', player?.energy], ['金币', player?.gold],
  ] as const

  return (
    <section className="identity" aria-label="选手状态">
      <div className="flex items-center justify-between gap-2">
        <span className="eyebrow">杀戮尖塔2模拟 / 观战</span>
        {run && <span className="badge" data-status={run.status}>{formatStatus(run.status)}</span>}
      </div>
      <h1 className="agent-name" title={run?.model}>
        {run ? run.model ?? formatAgent(run.agent) : '等待选手'}
      </h1>
      {run?.model && <p className="model-kind">{formatAgent(run.agent)}</p>}
      <dl className="identity-meta">
        <div><dt>角色</dt><dd>{formatCharacter(run?.character)}</dd></div>
        <div><dt>进阶</dt><dd>{run ? `A${run.ascension}` : '—'}</dd></div>
        <div><dt>种子</dt><dd title={run?.seed}>{run?.seed ?? '—'}</dd></div>
        <div><dt>楼层</dt><dd>{observation?.totalFloor ?? '—'}</dd></div>
      </dl>
      <div className="hp-line"><span>生命</span><strong>{hp ?? '—'} / {maxHp ?? '—'}</strong></div>
      <div className="hp-track" role="meter" aria-label="生命" aria-valuenow={hp ?? 0} aria-valuemax={maxHp || 1}>
        <div style={{ width: `${health * 100}%` }} />
      </div>
      <dl className="resources">
        {stats.map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{amount ?? '—'}</dd></div>)}
      </dl>
      <dl className="host-phase"><dt>宿主阶段</dt><dd>{observation?.hostPhase ?? '—'}</dd></dl>
    </section>
  )
}

function Leaderboard({ leaderboard, run, observation }: HudState) {
  const rows = leaderboard && (!leaderboard.seed || leaderboard.seed === run?.seed)
    ? leaderboard.leaders : []
  return (
    <Panel title="同种子爬塔榜">
      {rows.length ? (
        <ol className="standing">
          {rows.map((row, i) => (
            <li key={row.run_id}>
              <span className="rank">{row.rank ?? i + 1}</span>
              <strong>{row.model ?? formatAgent(row.agent)}</strong>
              <span>{row.total_floor} 层</span>
              <span className="badge" data-status={row.status}>{formatStatus(row.status)}</span>
            </li>
          ))}
        </ol>
      ) : run ? (
        <ul className="standing">
          <li><span className="rank">本局</span><strong>{run.model ?? formatAgent(run.agent)}</strong><span>{observation?.totalFloor ?? '—'} 层</span></li>
        </ul>
      ) : <p className="empty">等待对局数据</p>}
    </Panel>
  )
}

function Thinking({ thinking, decision, drift }: HudState) {
  const stream = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const box = stream.current
    if (box) box.scrollTop = box.scrollHeight
  }, [thinking])
  return (
    <Panel title="实时思考" className="thinking">
      {drift && (
        <div className="drift" role="alert">
          <strong>重放漂移 · 决策 #{drift.decision_seq}</strong>
          <pre>{JSON.stringify(drift.diff, null, 2)}</pre>
        </div>
      )}
      <div className="thinking-body" ref={stream}>
        {thinking?.delta ? <p>{thinking.delta}</p> : <p className="empty">等待思考数据</p>}
      </div>
      {(decision || thinking?.summary) && (
        <div className="decision" aria-live="polite">
          <span className="eyebrow">{decision ? `最近已提交 · #${decision.decision_seq}` : `当前决策 · #${thinking?.decision_seq}`}</span>
          <p>{decision ? decision.summary || describeAction(decision.action) : thinking?.summary}</p>
        </div>
      )}
    </Panel>
  )
}

function CallLog({ calls }: Pick<HudState, 'calls'>) {
  const callStatus = { ok: '成功', fallback: '回退', failed: '失败' }
  return (
    <Panel title="模型调用记录">
      {calls.length ? (
        <table className="hud-table">
          <thead><tr><th>决策</th><th>模型 / 选手</th><th>延迟</th><th>Token</th><th>动作</th><th>状态</th></tr></thead>
          <tbody>
            {calls.map((call) => {
              const { total_tokens, prompt_tokens, completion_tokens } = call.tokens ?? {}
              const tokenCount = total_tokens ?? (prompt_tokens != null || completion_tokens != null
                ? (prompt_tokens ?? 0) + (completion_tokens ?? 0) : '—')
              return (
                <tr key={call.seq}>
                  <td>#{call.decision_seq}</td>
                  <td title={call.actor}>{formatAgent(call.actor)}</td>
                  <td>{call.latency_ms} ms</td>
                  <td title={Object.entries(call.tokens ?? {}).map(([key, value]) => `${key}: ${value}`).join(' / ')}>{tokenCount}</td>
                  <td title={call.description}>{call.description}</td>
                  <td><span className="badge" data-status={call.status}>{callStatus[call.status]}</span>{call.fallback_used && call.status !== 'fallback' && ' 回退'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      ) : <p className="empty">等待调用记录</p>}
    </Panel>
  )
}

function DiffRow({ diff }: { diff: DeckRelicDiff }) {
  const card = ({ id, upgrade }: { id: string; upgrade: number }) => upgrade ? `${id} +${upgrade}` : id
  const groups = [
    ['新增卡牌', diff.added_cards.map(card), 'added'],
    ['升级卡牌', diff.upgraded_cards.map(({ id, from_upgrade, to_upgrade }) => `${id} +${from_upgrade} → +${to_upgrade}`), 'upgraded'],
    ['移除卡牌', diff.removed_cards.map(card), 'removed'],
    ['新增遗物', diff.added_relics, 'added'],
    ['移除遗物', diff.removed_relics, 'removed'],
  ] as const
  return (
    <li className="diff-row">
      <span className="rank">#{diff.decision_seq}</span>
      <div>
        {groups.filter(([, items]) => items.length).map(([label, items, tone]) => (
          <p key={label} data-tone={tone}><strong>{label}</strong> {items.join('、')}</p>
        ))}
      </div>
    </li>
  )
}

export default function Hud({ state, connection, dispatch }: HudFeed) {
  const { run, layout } = state
  const layoutMode = layout?.layout_mode ?? 'split'
  const [layoutPending, setLayoutPending] = useState(false)
  const [controlPending, setControlPending] = useState(false)
  const [error, setError] = useState('')
  const layoutRequest = useRef(false)
  const canFullscreen = connection === 'connected' && run?.mode === 'live' && layout?.run_id === run.run_id && run.status !== 'aborting'
  const canControl = connection === 'connected' && isActive(run) && run?.status !== 'aborting'

  useEffect(() => setError(''), [run?.run_id])

  async function changeLayout(mode: LayoutMode) {
    if (layoutRequest.current || (mode === 'fullscreen' && !canFullscreen)) return
    layoutRequest.current = true
    setLayoutPending(true)
    setError('')
    try {
      const result = await post<LayoutState>('/api/ui/layout', { mode })
      dispatch({ type: 'layout_response', layout: result })
    } catch (reason) {
      setError((reason as Error).message)
    } finally {
      layoutRequest.current = false
      setLayoutPending(false)
    }
  }

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target
      if (event.key.toLowerCase() !== 'f' || event.repeat || event.isComposing
        || event.altKey || event.ctrlKey || event.metaKey
        || (target instanceof HTMLElement && (target.isContentEditable || target.closest('input, textarea, select')))) return
      event.preventDefault()
      void changeLayout(layoutMode === 'split' ? 'fullscreen' : 'split')
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  async function control(body: RunControl) {
    if (!run || controlPending || !canControl) return
    setControlPending(true)
    setError('')
    try {
      await post<Run>(`/api/runs/${run.run_id}/control`, body)
    } catch (reason) {
      setError((reason as Error).message)
    } finally {
      setControlPending(false)
    }
  }

  if (layoutMode === 'fullscreen') {
    return (
      <main className="hud-fullscreen" data-layout="fullscreen">
        <button className="ui-button" disabled={layoutPending} onClick={() => void changeLayout('split')}>展开面板 [F] · 游戏内按 F11</button>
        {(error || layout?.diagnostic) && <p className="feedback" role="alert">{error || layout?.diagnostic}</p>}
      </main>
    )
  }

  const dockStatus = connection === 'connected'
    ? run ? formatStatus(run.status) : '等待对局'
    : connection === 'connecting' ? '正在连接' : '正在重连'
  const dockOffset = layout?.window?.floating ? Math.max(0, layout.window.y ?? 0) : 0
  return (
    <main className="hud-grid" data-layout="split" style={{ '--dock-offset': `${dockOffset}px` } as CSSProperties}>
      <section className="game-dock" aria-label="原生游戏视口">
        {!layout?.window && <div className="dock-status"><span>游戏视口</span><strong>{dockStatus}</strong></div>}
      </section>
      <aside className="hud-sidebar" aria-label="观战面板">
        <Player run={run} observation={state.observation} />
        <section className="controls" aria-label="对局控制">
          <div className="control-row speeds" aria-label="倍速">
            {speeds.map((speed) => (
              <button className="ui-button" key={speed} aria-pressed={run?.speed === speed}
                disabled={!canControl || controlPending} onClick={() => void control({ action: 'speed', speed })}>
                {formatSpeed(speed)}
              </button>
            ))}
          </div>
          <div className="control-row">
            <button className="ui-button" disabled={!canControl || controlPending} onClick={() => void control({ action: run?.paused ? 'resume' : 'pause' })}>
              {run?.paused ? '继续' : '暂停'}
            </button>
            <button className="ui-button danger" disabled={!canControl || controlPending} onClick={() => void control({ action: 'abort' })}>中止</button>
          </div>
          <div className="control-row">
            <button className="ui-button highlight" disabled={!canFullscreen || layoutPending} onClick={() => void changeLayout('fullscreen')}>全屏观战 [F]</button>
            <a className="ui-button ui-link" href="/lobby">控制大厅</a>
          </div>
          {(error || layout?.diagnostic || run?.error) && <p className="feedback" role="alert">{error || layout?.diagnostic || run?.error}</p>}
          {connection !== 'connected' && <p className="empty" role="status">{dockStatus}</p>}
        </section>
        <Leaderboard {...state} />
        <Thinking {...state} />
      </aside>
      <section className="hud-bottom" aria-label="对局记录">
        <CallLog calls={state.calls} />
        <Panel title="构筑变动">
          {state.changes.length
            ? <ul>{state.changes.map((diff) => <DiffRow key={diff.seq} diff={diff} />)}</ul>
            : <p className="empty">暂无卡牌或遗物变动</p>}
        </Panel>
        <div className="subtitle-lane" aria-hidden="true" />
      </section>
    </main>
  )
}
