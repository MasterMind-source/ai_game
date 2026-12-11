import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import Hud from './Hud'
import Lobby from './Lobby'
import { useHud } from './use-hud'
import './styles.css'

function HudRoute() {
  const feed = useHud()
  return <Hud {...feed} />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>{window.location.pathname === '/hud' ? <HudRoute /> : <Lobby />}</StrictMode>,
)
