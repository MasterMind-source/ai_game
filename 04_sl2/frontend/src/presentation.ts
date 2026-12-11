import { characters, type AgentKind, type RunMode, type RunStatus } from './contracts'

export const modeLabels: Record<RunMode, string> = { live: '实况', headless: '无界面', replay: '回放' }
export const agentLabels: Record<AgentKind, string> = { heuristic: '启发式', llm: '大语言模型', replay: '轨迹回放' }
export const statusLabels: Record<RunStatus, string> = {
  starting: '启动中', running: '运行中', paused: '已暂停', aborting: '结束中',
  aborted: '已中止', stopped: '已停止', completed: '已完成', failed: '失败', drift: '发生漂移',
}
export const formatStatus = (status: string) => statusLabels[status as RunStatus] ?? status
export const formatAgent = (agent: string) => agentLabels[agent as AgentKind] ?? agent
export const formatCharacter = (character?: keyof typeof characters) => character ? characters[character] : '—'
export const formatSpeed = (speed: number) => `${speed.toFixed(1)}×`
