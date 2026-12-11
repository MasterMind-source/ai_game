import { useEffect, useState, type FormEvent } from 'react'
import { api, post } from './api'
import { characters, speeds, type AgentKind, type Character, type Health, type Run, type RunMode, type RunRequest, type Speed } from './contracts'
import { formatAgent, formatCharacter, formatSpeed, formatStatus, modeLabels } from './presentation'

export default function Lobby() {
  const [mode, setMode] = useState<RunMode>('live')
  const [takeover, setTakeover] = useState(false)
  const [agent, setAgent] = useState<AgentKind>('heuristic')
  const [health, setHealth] = useState<Health>()
  const [runs, setRuns] = useState<Run[]>([])
  const [pending, setPending] = useState(false)
  const [created, setCreated] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [refreshError, setRefreshError] = useState('')
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    let next: ReturnType<typeof setTimeout>
    async function load() {
      try {
        const [newHealth, newRuns] = await Promise.all([
          api<Health>('/api/health', options), api<Run[]>('/api/runs', options),
        ])
        if (controller.signal.aborted) return
        setHealth(newHealth)
        setRuns(newRuns.slice().reverse())
        setRefreshError('')
      } catch (reason) {
        if (controller.signal.aborted) return
        setRefreshError((reason as Error).message)
      }
      next = setTimeout(load, 1500)
    }
    void load()
    return () => {
      controller.abort()
      clearTimeout(next)
    }
  }, [refresh])

  function selectMode(value: RunMode) {
    setMode(value)
    if (value !== 'live') setTakeover(false)
    setAgent(value === 'replay' ? 'replay' : agent === 'replay' ? 'heuristic' : agent)
  }

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    const field = (name: string) => String(fields.get(name) ?? '').trim()
    const speed = Number(field('speed')) as Speed
    const body: RunRequest = mode === 'replay'
      ? { mode, speed, trace_path: field('trace_path') }
      : {
          mode, speed, seed: field('seed'), character: field('character') as Character, ascension: Number(field('ascension')),
          allow_human_takeover: mode === 'live' && takeover,
          agent_config: agent === 'llm' ? {
            type: 'llm', model: field('model') || undefined,
            base_url: field('base_url') || undefined, api_key: field('api_key') || undefined,
          } : { type: 'heuristic' },
        }
    setPending(true)
    setSubmitError('')
    setCreated('')
    try {
      const run = await post<Run>('/api/runs', body)
      const key = form.elements.namedItem('api_key')
      if (key instanceof HTMLInputElement) key.value = ''
      setCreated(run.run_id)
      setRefresh((version) => version + 1)
    } catch (reason) {
      setSubmitError((reason as Error).message)
    } finally {
      setPending(false)
    }
  }

  return (
    <main className="lobby">
      <header className="lobby-header">
        <div>
          <p className="eyebrow">杀戮尖塔2模拟 / AI 爬塔竞技场</p>
          <h1>控制大厅</h1>
        </div>
        <a className="ui-button ui-link" href="/hud">网页辅助面板</a>
      </header>
      <section className="health" aria-label="服务状态">
        <dl>
          <div><dt>服务</dt><dd>{refreshError ? '连接失败' : health?.status === 'ok' ? '在线' : health?.status === 'closing' ? '关闭中' : '连接中'}</dd></div>
          <div><dt>平台</dt><dd>{health?.platform ?? '—'}</dd></div>
          <div><dt>窗口适配器</dt><dd>{health ? `${health.window_adapter.name} · ${health.window_adapter.available ? '可用' : '不可用'}` : '—'}</dd></div>
          <div><dt>当前布局</dt><dd>{health ? (health.layout_mode === 'fullscreen' ? '全屏' : '分屏') : '—'}</dd></div>
          <div><dt>活动对局</dt><dd title={health?.active_run_id ?? undefined}>{health?.active_run_status ? formatStatus(health.active_run_status) : health ? '空闲' : '—'}</dd></div>
        </dl>
        {refreshError && <p className="feedback" role="alert">{refreshError}</p>}
      </section>
      <div className="lobby-grid">
        <section className="lobby-panel">
          <h2>创建对局</h2>
          <form onSubmit={start} className="run-form">
            <fieldset disabled={pending}>
              <label>模式
                <select name="mode" value={mode} onChange={(event) => selectMode(event.target.value as RunMode)}>
                  {Object.entries(modeLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </label>
              <label>初始倍速
                <select name="speed" defaultValue="1">
                  {speeds.map((speed) => <option key={speed} value={speed}>{formatSpeed(speed)}</option>)}
                </select>
              </label>
              <label className="takeover-field full-field">
                <input type="checkbox" name="allow_human_takeover" checked={takeover}
                  disabled={mode !== 'live'} onChange={(event) => setTakeover(event.target.checked)} />
                允许游戏内人工接管
              </label>
              {mode !== 'replay' && <>
                <label>种子<input name="seed" defaultValue="FLOWTEST" required /></label>
                <label>角色
                  <select name="character" defaultValue="IRONCLAD">
                    {Object.entries(characters).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                  </select>
                </label>
                <label>进阶
                  <select name="ascension" defaultValue="0">
                    {Array.from({ length: 11 }, (_, level) => <option key={level} value={level}>{level}</option>)}
                  </select>
                </label>
              </>}
              <label>选手
                <select name="agent" value={agent} onChange={(event) => {
                  const value = event.target.value as AgentKind
                  if (value === 'replay') selectMode('replay')
                  else {
                    if (mode === 'replay') setMode('live')
                    setAgent(value)
                  }
                }}>
                  {(['heuristic', 'llm', 'replay'] as const).map((kind) => <option key={kind} value={kind}>{formatAgent(kind)}</option>)}
                </select>
              </label>
              {mode === 'replay' && <label className="full-field">轨迹路径<input name="trace_path" placeholder="/path/to/trace.jsonl" required /></label>}
              {agent === 'llm' && <>
                <label className="full-field">模型<input name="model" placeholder="使用服务端默认值" /></label>
                <label className="full-field">Base URL<input name="base_url" type="url" placeholder="使用服务端默认值" /></label>
                <label className="full-field">API Key<input name="api_key" type="password" autoComplete="off" placeholder="可选" /></label>
              </>}
            </fieldset>
            <button className="ui-button highlight" disabled={pending || Boolean(health?.active_run_id)} type="submit">
              {pending ? '正在创建' : '启动对局'}
            </button>
            {submitError && <p className="feedback" role="alert">{submitError}</p>}
            {created && <p className="success" role="status">对局已创建</p>}
          </form>
        </section>
        <section className="lobby-panel">
          <h2>对局列表</h2>
          {runs.length ? (
            <ul className="run-list">
              {runs.map((run) => (
                <li key={run.run_id}>
                  <div className="run-details">
                    <div><strong>{run.model ?? formatAgent(run.agent)}</strong> <span className="mode-label">{modeLabels[run.mode]}</span></div>
                    <p>{formatCharacter(run.character)} · A{run.ascension} · {run.seed}</p>
                    {run.error && <p className="feedback">{run.error}</p>}
                    {run.trace_path && <p className="trace-path" title={run.trace_path}>{run.trace_path}</p>}
                  </div>
                  <span className="badge" data-status={run.status}>{formatStatus(run.status)}</span>
                  {health?.active_run_id === run.run_id && run.mode !== 'live' && <a className="ui-button ui-link" href="/hud">查看进度</a>}
                </li>
              ))}
            </ul>
          ) : <p className="empty">暂无对局</p>}
        </section>
      </div>
    </main>
  )
}
