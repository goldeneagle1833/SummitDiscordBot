import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

/**
 * Meta map: every Avatar placed by share of decks (across) and win rate (up).
 * Shared by the Meta Report and the Avatars page. Data is always our own saved
 * totals; this component only draws it.
 */

export const ELEMENT_COLORS = { Earth: '#a07a4a', Fire: '#d9553a', Water: '#4d8fd6', Air: '#b3b6d4' }
export const TIER_COLORS = { S: '#ffd700', A: '#e6c200', B: '#a8bcf0', C: '#8b949e' }

const panel = 'bg-bg-surface border border-border rounded-lg p-4'

export function ElementPair({ pair }) {
  const parts = String(pair || '').split(' / ').filter(Boolean)
  return (
    <span className="text-xs">
      {parts.map((e, i) => (
        <span key={e}>
          {i > 0 && <span className="text-text-muted"> / </span>}
          <span style={{ color: ELEMENT_COLORS[e] || 'inherit' }}>{e}</span>
        </span>
      ))}
    </span>
  )
}

// Place labels most-played first and skip any that would collide, so a
// crowded corner shows dots (with hover titles) instead of a pile of text.
// Each name tries right, left, above and below its dot before giving up.
function placeLabels(points, width, height, left = 2) {
  const placed = []
  const boxes = []
  const overlaps = (b) => boxes.some((o) => b.x1 < o.x2 && b.x2 > o.x1 && b.y1 < o.y2 && b.y2 > o.y1)
  const dots = points.map((p) => ({ x1: p.x - 7, x2: p.x + 7, y1: p.y - 7, y2: p.y + 7 }))
  ;[...points].sort((a, b) => b.games - a.games).forEach((p) => {
    const w = p.label.length * 6.2
    const sides = p.x > width - 120 ? ['left', 'right', 'above', 'below'] : ['right', 'left', 'above', 'below']
    for (const side of sides) {
      let box
      let spot
      if (side === 'right' || side === 'left') {
        const x1 = side === 'right' ? p.x + 9 : p.x - 9 - w
        box = { x1, x2: x1 + w, y1: p.y - 9, y2: p.y + 5 }
        spot = { lx: side === 'right' ? p.x + 9 : p.x - 9, ly: p.y + 4, anchor: side === 'right' ? 'start' : 'end' }
      } else {
        const base = side === 'above' ? p.y - 10 : p.y + 19
        box = { x1: p.x - w / 2, x2: p.x + w / 2, y1: base - 11, y2: base + 2 }
        spot = { lx: p.x, ly: base, anchor: 'middle' }
      }
      const hitsDot = dots.some((d, i) => points[i] !== p && box.x1 < d.x2 && box.x2 > d.x1 && box.y1 < d.y2 && box.y2 > d.y1)
      const inside = box.x1 >= left && box.x2 <= width - 2 && box.y1 >= 2 && box.y2 <= height - 2
      if (inside && !overlaps(box) && !hitsDot) {
        boxes.push(box)
        placed.push({ ...p, ...spot })
        return
      }
    }
  })
  return placed
}

function signed(v) {
  const r = Math.round(v * 10) / 10
  return `${r > 0 ? '+' : ''}${r}`
}

const reducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

const segBtn = (on) =>
  `px-2.5 py-1 text-xs rounded border ${on ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:border-secondary'}`

// fluid: the chart is drawn at the panel's real pixel width, so a wider panel
// spreads the dots out instead of just scaling everything (text included) up.
//
// history (optional, Meta Report only): [{slug, label, publishLabel, archetypes}]
// oldest first, the last entry being the report on screen. With two or more
// reports the map gets trails (where each Avatar sat before), a report slider
// and a Play button that walks the dots through every saved report.
export default function MetaMap({ archetypes, linkAvatars = false, noun = 'deck', fluid = false, history = null }) {
  const [picked, setPicked] = useState(null)
  const boxRef = useRef(null)
  const [boxWidth, setBoxWidth] = useState(0)
  const frames = history && history.length >= 2 ? history : null
  const last = frames ? frames.length - 1 : 0
  const [frame, setFrame] = useState(last)
  const [trails, setTrails] = useState('last')
  const [playing, setPlaying] = useState(false)

  useEffect(() => {
    if (!fluid || !boxRef.current || typeof ResizeObserver === 'undefined') return undefined
    const el = boxRef.current
    const ro = new ResizeObserver(([entry]) => setBoxWidth(Math.round(entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [fluid, archetypes.length])

  // A new report (or new history) starts back on the report itself.
  useEffect(() => { setFrame(last); setPlaying(false); setPicked(null) }, [history, last])

  useEffect(() => {
    if (!playing) return undefined
    if (frame >= last) { setPlaying(false); return undefined }
    const t = setTimeout(() => setFrame((f) => Math.min(last, f + 1)), 1300)
    return () => clearTimeout(t)
  }, [playing, frame, last])

  const fi = frames ? Math.min(frame, last) : 0
  const shown = frames && fi !== last ? frames[fi].archetypes : archetypes
  // Axes cover every report in the history, so dots move and the grid stays put.
  const domain = useMemo(
    () => (frames ? frames.flatMap((f) => f.archetypes) : archetypes),
    [frames, archetypes],
  )

  if (!archetypes.length) return null
  const W = fluid && boxWidth ? Math.max(320, boxWidth) : 460
  const H = fluid && boxWidth ? Math.round(Math.min(560, Math.max(320, W * 0.55))) : 300
  const L = 40, R = 12, T = 14, B = 34
  const pool = domain.length ? domain : archetypes
  const maxShare = Math.max(4, Math.ceil(Math.max(...pool.map((a) => a.share)) / 2) * 2)
  const wrs = pool.map((a) => a.winRate)
  const lo = Math.min(45, Math.floor(Math.min(...wrs) / 5) * 5)
  const hi = Math.max(55, Math.ceil(Math.max(...wrs) / 5) * 5)
  const X = (v) => L + (v / maxShare) * (W - L - R)
  const Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B)
  const step = (hi - lo) > 30 ? 10 : 5
  const yTicks = []
  for (let v = lo; v <= hi; v += step) yTicks.push(v)
  const xTicks = [0, maxShare / 4, maxShare / 2, (3 * maxShare) / 4, maxShare]
  const points = shown.map((a) => ({ ...a, x: X(a.share), y: Y(a.winRate), label: a.avatar }))
  const labels = placeLabels(points, W, H, L)
  const animate = !reducedMotion()
  const move = (x, y) => ({ transform: `translate(${x}px, ${y}px)`, transition: animate ? 'transform 900ms ease-in-out' : undefined })
  const pickedName = picked?.avatar

  // Where each Avatar on screen sat in the reports up to the one shown.
  const trailFor = (avatar) => {
    if (!frames) return []
    const out = []
    for (let i = 0; i <= fi; i += 1) {
      const a = frames[i].archetypes.find((r) => r.avatar === avatar)
      if (a) out.push({ i, x: X(a.share), y: Y(a.winRate), label: frames[i].label, a })
    }
    return out
  }
  const trailLines = frames ? points.map((p) => {
    let pts = trailFor(p.avatar)
    const isPicked = p.avatar === pickedName
    if (!isPicked) {
      if (trails === 'off') return null
      if (trails === 'last') pts = pts.filter((t) => t.i >= fi - 1)
    }
    if (pts.length < 2) return null
    return { avatar: p.avatar, tier: p.tier, pts, isPicked }
  }).filter(Boolean) : []

  const pickedRow = pickedName ? shown.find((x) => x.avatar === pickedName) : null
  const pickedPrev = pickedRow && frames && fi > 0 ? frames[fi - 1].archetypes.find((x) => x.avatar === pickedName) : null
  const dim = (avatar) => (pickedName && avatar !== pickedName ? 0.35 : 1)

  const togglePlay = () => {
    if (playing) { setPlaying(false); return }
    if (fi >= last) setFrame(0)
    setPlaying(true)
  }

  return (
    <div className={panel} ref={boxRef}>
      {frames && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 mb-3 text-sm">
          <div className="flex items-center gap-1.5" role="group" aria-label="Trails">
            <span className="text-xs uppercase tracking-wider text-text-muted mr-1">Trails</span>
            {[['off', 'Off'], ['last', 'Last report'], ['all', 'All reports']].map(([k, label]) => (
              <button key={k} type="button" onClick={() => setTrails(k)} aria-pressed={trails === k} className={segBtn(trails === k)}>{label}</button>
            ))}
          </div>
          <div className="flex items-center gap-2 flex-1 min-w-[240px]">
            <button type="button" onClick={togglePlay}
                    className="shrink-0 px-3 py-1 text-xs rounded bg-secondary text-black font-medium hover:bg-secondary/80"
                    aria-label={playing ? 'Pause' : 'Play every report'}>
              {playing ? '❚❚ Pause' : '▶ Play'}
            </button>
            <input type="range" min={0} max={last} step={1} value={fi}
                   onChange={(e) => { setPlaying(false); setFrame(Number(e.target.value)) }}
                   aria-label="Report shown on the map" aria-valuetext={frames[fi].label}
                   className="flex-1 accent-[#ffd700] min-w-0" />
          </div>
        </div>
      )}
      {frames && (
        <p className="text-xs text-text-muted -mt-1 mb-2">
          {fi === last ? (
            <>Showing this report ({frames[fi].label}). Slide back or press Play to see the {last} report{last === 1 ? '' : 's'} before it.</>
          ) : (
            <>
              <span className="text-secondary font-medium">Showing {frames[fi].publishLabel} report · covers {frames[fi].label}</span>{' '}
              <button type="button" className="text-primary hover:underline" onClick={() => { setPlaying(false); setFrame(last) }}>Back to this report</button>
            </>
          )}
        </p>
      )}
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto block" role="img" aria-label="Archetypes by share of decks and win rate">
        {yTicks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="#30363d" />
            <text x={L - 6} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#8b949e">{v}%</text>
          </g>
        ))}
        {xTicks.map((v) => (
          <text key={v} x={X(v)} y={H - B + 16} textAnchor="middle" fontSize="11" fill="#8b949e">{Number.isInteger(v) ? v : v.toFixed(1)}%</text>
        ))}
        <line x1={L} x2={W - R} y1={Y(50)} y2={Y(50)} stroke="#8b949e" strokeDasharray="3 4" />
        <g fontSize="10" fill="#8b949e" opacity="0.8" style={{ letterSpacing: '0.06em' }}>
          <text x={L + 6} y={T + 12}>SLEEPERS</text>
          <text x={W - R - 6} y={T + 12} textAnchor="end">DECK TO BEAT</text>
          <text x={L + 6} y={H - B - 8}>STRUGGLING</text>
          <text x={W - R - 6} y={H - B - 8} textAnchor="end">OVERPLAYED</text>
        </g>
        <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle" fontSize="11" fill="#8b949e">Share of decks</text>
        {trailLines.map((t) => (
          <g key={`t-${t.avatar}`} data-trail={t.avatar} opacity={t.isPicked ? 1 : pickedName ? 0.15 : 0.55} pointerEvents="none">
            <polyline points={t.pts.map((q) => `${q.x},${q.y}`).join(' ')} fill="none"
                      stroke={TIER_COLORS[t.tier]} strokeWidth={t.isPicked ? 2 : 1.25} strokeLinejoin="round" strokeLinecap="round" />
            {t.pts.slice(0, -1).map((q) => (
              <circle key={q.i} cx={q.x} cy={q.y} r={t.isPicked ? 3.5 : 2.5} fill="#0d1117" stroke={TIER_COLORS[q.a.tier] || TIER_COLORS[t.tier]} strokeWidth="1.25" />
            ))}
            {t.isPicked && t.pts.slice(0, -1).map((q) => (
              <text key={`d-${q.i}`} x={q.x} y={q.y - 7} textAnchor="middle" fontSize="10" fill="#c9d1d9">{q.label.replace(/,\s*\d{4}$/, '')}</text>
            ))}
          </g>
        ))}
        {points.map((a) => (
          <g key={`${a.avatar}|${a.elements || ''}`} style={move(a.x, a.y)} opacity={dim(a.avatar)}>
            <circle cx={0} cy={0} r="5.5" fill={TIER_COLORS[a.tier]}
                    stroke={pickedName === a.avatar ? '#f0f6fc' : '#0d1117'} strokeWidth="1.5" className="cursor-pointer"
                    onClick={() => setPicked(pickedName === a.avatar ? null : a)}>
              <title>{`${a.avatar}: ${a.share}% of decks, ${a.winRate}% win rate, ${a.games} games`}</title>
            </circle>
          </g>
        ))}
        {labels.map((a) => (
          <g key={`l-${a.avatar}|${a.elements || ''}`} style={move(a.lx, a.ly)} opacity={dim(a.avatar)} pointerEvents="none">
            <text x={0} y={0} textAnchor={a.anchor} fontSize="11" fill="#f0f6fc"
                  stroke="#161b22" strokeWidth="3" strokeLinejoin="round" paintOrder="stroke">{a.label}</text>
          </g>
        ))}
      </svg>
      {pickedRow ? (
        <p className="text-sm mt-1">
          {pickedRow.avatar} {pickedRow.elements ? <ElementPair pair={pickedRow.elements} /> : null}{' '}
          <span className="text-text-muted">{pickedRow.share}% of decks · {pickedRow.winRate}% win rate · {pickedRow.games} games · {pickedRow.tier} tier</span>
          {pickedPrev && (
            <span className="text-text-muted"> · since {frames[fi - 1].label}: {signed(pickedRow.share - pickedPrev.share)} pts play rate, {signed(pickedRow.winRate - pickedPrev.winRate)} pts win rate</span>
          )}
          {frames && fi > 0 && !pickedPrev && <span className="text-text-muted"> · new since {frames[fi - 1].label}</span>}
          {linkAvatars && (
            <>
              {' '}
              <Link to={`/avatar/${encodeURIComponent(pickedRow.avatar)}`} className="text-primary hover:underline">View Avatar</Link>
            </>
          )}
        </p>
      ) : (
        <p className="text-xs text-text-muted mt-1">
          {labels.length < points.length ? `Labels show the most-played ${noun}s. Tap a dot for any ${noun}` : `Tap a dot for its numbers`}
          {frames ? ' and its full trail.' : '.'}
        </p>
      )}
    </div>
  )
}
