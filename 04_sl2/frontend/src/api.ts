export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: 'no-store', ...init })
  const data = await response.json()
  if (!response.ok) {
    const detail = data.detail
    const message = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map(({ loc, msg }) => `${loc.join('.')} · ${msg}`).join(' / ')
      : detail?.diagnostic
    throw new Error(message || `请求失败 (${response.status})`)
  }
  return data as T
}

export function post<T>(path: string, body: unknown) {
  return api<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}
