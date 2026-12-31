import { useEffect, useState } from 'react'
import OverlayCardPanel from './OverlayCardPanel'

// The scene is laid out on a 1920x1080 canvas and scaled to the Browser
// Source size. The PSO board and the webcam show through the two holes.
export const SCENE = {
  w: 1920,
  h: 1080,
  board: { x: 335, y: 20, w: 1565, h: 1000 },
  card: { x: 20, y: 20, w: 295, h: 600 },
  cam: { x: 20, y: 640, w: 295, h: 240 },
  match: { x: 20, y: 900, w: 295, h: 160 },
}

function useScale() {
  const get = () => Math.min(window.innerWidth / SCENE.w, window.innerHeight / SCENE.h) || 1
  const [scale, setScale] = useState(get)
  useEffect(() => {
    const on = () => setScale(get())
    window.addEventListener('resize', on)
    return () => window.removeEventListener('resize', on)
  }, [])
  return scale
}

const box = (r) => ({ position: 'absolute', left: r.x, top: r.y, width: r.w, height: r.h })

/** Full 1920x1080 stream frame: card slot, webcam hole, match box, board hole. */
export default function OverlayScene({ state, cardVisible, fixedScale }) {
  const autoScale = useScale()
  const scale = fixedScale ?? autoScale
  const { board, cam } = SCENE
  const cardName = state?.card?.name
  const showCard = cardVisible && !!cardName

  return (
    <div style={{ width: SCENE.w * scale, height: SCENE.h * scale, overflow: 'hidden' }} data-testid="overlay-scene">
      <div style={{ width: SCENE.w, height: SCENE.h, transform: `scale(${scale})`, transformOrigin: '0 0', position: 'relative' }}>
        {/* Background with the board and webcam cut out */}
        <svg width={SCENE.w} height={SCENE.h} style={{ position: 'absolute', inset: 0 }} aria-hidden="true">
          <defs>
            <linearGradient id="scene-bg" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#0d1117" />
              <stop offset="1" stopColor="#16213f" />
            </linearGradient>
            <mask id="scene-holes">
              <rect width={SCENE.w} height={SCENE.h} fill="white" />
              <rect x={board.x} y={board.y} width={board.w} height={board.h} fill="black" />
              <rect x={cam.x} y={cam.y} width={cam.w} height={cam.h} rx="16" fill="black" />
            </mask>
          </defs>
          <rect width={SCENE.w} height={SCENE.h} fill="url(#scene-bg)" mask="url(#scene-holes)" />
          <rect x={board.x - 2} y={board.y - 2} width={board.w + 4} height={board.h + 4} fill="none" stroke="#ffd700" strokeWidth="3" />
          <rect x={cam.x} y={cam.y} width={cam.w} height={cam.h} rx="16" fill="none" stroke="#ffd700" strokeWidth="3" />
        </svg>

        {/* Card slot */}
        <div style={box(SCENE.card)} className="rounded-2xl border-[3px] border-secondary/90 bg-brand-panel/60 overflow-hidden">
          {!showCard && (
            <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
              <img src="/static/images/favicon-32.png" alt="" className="h-16 w-16 rounded opacity-80" />
              <div className="font-display text-3xl text-secondary">Sorcerers Summit</div>
              <div className="text-sm uppercase tracking-[0.2em] text-brand-sky">sorcererssummit.com</div>
            </div>
          )}
          <div className={showCard ? 'p-3' : 'hidden'} style={{ fontSize: 13 }}>
            <OverlayCardPanel name={cardName} visible={showCard} settings={state?.settings} bare />
          </div>
        </div>

        <MatchBox state={state} />

        <div style={{ position: 'absolute', left: board.x, top: board.y + board.h + 12, width: board.w }}
          className="flex justify-between text-sm uppercase tracking-[0.2em] text-brand-sky">
          <span>{state?.title || ''}</span>
          <span>Stats: sorcererssummit.com</span>
        </div>
      </div>
    </div>
  )
}

function MatchBox({ state }) {
  const m = state?.match || { game: 1, best_of: 3, score: [0, 0] }
  const [a, b] = state?.players || []
  const name = (p, i) => p?.name || `Player ${i + 1}`
  return (
    <div style={box(SCENE.match)} className="rounded-2xl border-[3px] border-secondary/90 bg-brand-panel/90 px-4 py-3 flex flex-col justify-between">
      <div className="text-center">
        <div className="font-display text-2xl leading-tight text-secondary truncate">{state?.title || 'Live match'}</div>
        <div className="text-sm text-text-muted">Game {m.game}{m.best_of > 1 ? ` · Best of ${m.best_of}` : ''}</div>
      </div>
      <div className="space-y-1">
        {[a, b].map((p, i) => (
          <div key={i} className="flex items-center gap-2">
            <div className="min-w-0 flex-1 truncate text-lg font-semibold text-text-primary">{name(p, i)}</div>
            <div className="w-9 rounded-md bg-[#0d1117] text-center text-xl font-bold text-secondary tabular-nums">{m.score[i]}</div>
          </div>
        ))}
      </div>
    </div>
  )
}
