import { useEffect, useReducer, useState } from 'react'
import type { HudEvent } from './contracts'
import { initialHud, reduceHud } from './hud-state'

export type Connection = 'connecting' | 'connected' | 'reconnecting'

export function useHud() {
  const [state, dispatch] = useReducer(reduceHud, initialHud)
  const [connection, setConnection] = useState<Connection>('connecting')

  useEffect(() => {
    let socket: WebSocket
    let retry: ReturnType<typeof setTimeout>
    let attempts = 0
    let opened = false
    let disposed = false

    function connect() {
      const url = new URL('/ws/hud', window.location.href)
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
      socket = new WebSocket(url)
      socket.onopen = () => {
        if (disposed) return
        if (opened) dispatch({ type: 'reconnected' })
        opened = true
        setConnection('connected')
      }
      socket.onmessage = ({ data }) => {
        if (disposed || typeof data !== 'string') return
        try {
          const event = JSON.parse(data) as HudEvent
          if (typeof event?.type === 'string' && Number.isInteger(event.seq)) {
            attempts = 0
            dispatch(event)
          }
        } catch {
          socket.close()
        }
      }
      socket.onerror = () => socket.close()
      socket.onclose = () => {
        if (disposed) return
        setConnection('reconnecting')
        retry = setTimeout(connect, Math.min(500 * 2 ** attempts++, 8000))
      }
    }

    connect()
    return () => {
      disposed = true
      clearTimeout(retry)
      socket.close()
    }
  }, [])

  return { state, dispatch, connection }
}
