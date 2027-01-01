import { useEffect, useState } from 'react'
import OverlayCardPanel from './OverlayCardPanel'

// The scene is laid out on a 1920x1080 canvas and scaled to the Browser
// Source size. The PSO board shows through the hole on the right. Colors are
// kept low-contrast so the board stays the focus.
export const SCENE = {
  w: 1920,
  h: 1080,
  board: { x: 335, y: 20, w: 1565, h: 1000 },
  card: { x: 20, y: 20, w: 295, h: 830 },
  match: { x: 20, y: 870, w: 295, h: 190 },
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

/** Full 1920x1080 stream frame: card slot, match box, board hole. */
export default function OverlayScene({ state, cardVisible, fixedScale }) {
  const autoScale = useScale()
  const scale = fixedScale ?? autoScale
  const { board } = SCENE
  const cardName = state?.card?.name
  const showCard = cardVisible && !!cardName

  return (
    <div style={{ width: SCENE.w * scale, height: SCENE.h * scale, overflow: 'hidden' }} data-testid="overlay-scene">
      <div style={{ width: SCENE.w, height: SCENE.h, transform: `scale(${scale})`, transformOrigin: '0 0', position: 'relative' }}>
        {/* Background with the board cut out */}
        <svg width={SCENE.w} height={SCENE.h} style={{ position: 'absolute', inset: 0 }} aria-hidden="true">
          <defs>
            <mask id="scene-holes">
              <rect width={SCENE.w} height={SCENE.h} fill="white" />
              <rect x={board.x} y={board.y} width={board.w} height={board.h} fill="black" />
            </mask>
          </defs>
          <rect width={SCENE.w} height={SCENE.h} fill="#0f1319" mask="url(#scene-holes)" />
          <rect x={board.x - 1} y={board.y - 1} width={board.w + 2} height={board.h + 2} fill="none" stroke="rgba(255,255,255,0.12)" strokeWidth="2" />
        </svg>

        {/* Card slot */}
        <div style={box(SCENE.card)} className="rounded-xl border border-white/10 bg-white/[0.03] overflow-hidden flex flex-col justify-center">
          {!showCard && (
            <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
              <img src="/static/images/favicon-32.png" alt="" className="h-12 w-12 rounded opacity-50" />
              <div className="font-display text-2xl text-text-muted">Sorcerers Summit</div>
            </div>
          )}
          <div className={showCard ? 'p-3' : 'hidden'} style={{ fontSize: 13 }}>
            <OverlayCardPanel name={cardName} visible={showCard} settings={state?.settings} bare />
          </div>
        </div>

        <MatchBox state={state} />

        <div style={{ position: 'absolute', left: board.x, top: board.y + board.h + 12, width: board.w }}
          className="flex justify-between text-xs uppercase tracking-[0.2em] text-text-muted/70">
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
    <div style={box(SCENE.match)} className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 flex flex-col justify-between">
      <div className="text-center">
        <div className="font-display text-2xl leading-tight text-secondary/85 truncate">{state?.title || 'Live match'}</div>
        <div className="text-sm text-text-muted">Game {m.game}{m.best_of > 1 ? ` · Best of ${m.best_of}` : ''}</div>
      </div>
      <div className="space-y-1">
        {[a, b].map((p, i) => (
          <div key={i} className="flex items-center gap-2">
            <div className="min-w-0 flex-1 truncate text-lg font-semibold text-text-primary/90">{name(p, i)}</div>
            <div className="w-9 rounded-md bg-white/5 text-center text-xl font-bold text-text-primary tabular-nums">{m.score[i]}</div>
          </div>
        ))}
      </div>
    </div>
  )
}
