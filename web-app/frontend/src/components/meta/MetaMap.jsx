import { useEffect, useId, useMemo, useRef, useState } from 'react'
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

// Zoom: the view is a window onto the full map, stored as fractions (0..1)
// of the full share range (across) and win-rate range (up). Zooming changes
// the axes, not the picture, so dots spread apart while text stays readable.
const FULL_VIEW = { x0: 0, x1: 1, y0: 0, y1: 1 }
export const MAX_ZOOM = 8
const ZOOM_STEP = 1.6

function clampSpan(a, b) {
  const w = Math.min(1, Math.max(1 / MAX_ZOOM, b - a))
  let s = (a + b) / 2 - w / 2
  if (s < 0) s = 0
  if (s + w > 1) s = 1 - w
  return [s, s + w]
}

function clampView(v) {
  const [x0, x1] = clampSpan(v.x0, v.x1)
  const [y0, y1] = clampSpan(v.y0, v.y1)
  return { x0, x1, y0, y1 }
}

// Zoom by `factor` keeping the spot at (fx, fy) — fractions across and up the
// plot box — under the finger / cursor.
export function zoomView(v, factor, fx = 0.5, fy = 0.5) {
  const w = v.x1 - v.x0
  const h = v.y1 - v.y0
  const px = v.x0 + fx * w
  const py = v.y0 + fy * h
  const nw = w / factor
  const nh = h / factor
  return clampView({ x0: px - fx * nw, x1: px - fx * nw + nw, y0: py - fy * nh, y1: py - fy * nh + nh })
}

// Move the map with a drag of (dfx, dfy) plot-box fractions (up is positive).
export function panView(v, dfx, dfy) {
  const w = v.x1 - v.x0
  const h = v.y1 - v.y0
  const x0 = v.x0 - dfx * w
  const y0 = v.y0 - dfy * h
  return clampView({ x0, x1: x0 + w, y0, y1: y0 + h })
}

// Tap area around each dot and how far away a click on empty map still
// picks the nearest dot (both in chart units, about screen pixels on desktop).
const HIT_RADIUS = 12
const SNAP_RADIUS = 28

// The dot closest to (x, y), if one is within `radius`.
export function nearestDot(points, x, y, radius) {
  let best = null
  let bestD = radius * radius
  for (const p of points) {
    const d = (p.x - x) ** 2 + (p.y - y) ** 2
    if (d <= bestD) { best = p; bestD = d }
  }
  return best
}

export const isZoomed = (v) => v.x1 - v.x0 < 0.999 || v.y1 - v.y0 < 0.999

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
export default function MetaMap({ archetypes, linkAvatars = false, noun = 'deck', fluid = false, history = null, pickLabel = 'Avatars' }) {
  const [picked, setPicked] = useState(null)
  const boxRef = useRef(null)
  const [boxWidth, setBoxWidth] = useState(0)
  const frames = history && history.length >= 2 ? history : null
  const last = frames ? frames.length - 1 : 0
  const [frame, setFrame] = useState(last)
  const [trails, setTrails] = useState('off')
  const [playing, setPlaying] = useState(false)
  // Trail filter: tiers and/or Avatars picked. Nothing picked = every Avatar.
  // A deck shows its trail if its tier OR its name is picked.
  const [tierPick, setTierPick] = useState([])
  const [avatarPick, setAvatarPick] = useState([])
  const [avatarMenu, setAvatarMenu] = useState(false)
  const [view, setView] = useState(FULL_VIEW)
  const svgRef = useRef(null)
  const geo = useRef(null)
  const dragged = useRef(false)
  const clipId = `metamap-clip-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`
  const zoomed = isZoomed(view)
  const zoomedRef = useRef(zoomed)
  zoomedRef.current = zoomed

  useEffect(() => {
    if (!fluid || !boxRef.current || typeof ResizeObserver === 'undefined') return undefined
    const el = boxRef.current
    const ro = new ResizeObserver(([entry]) => setBoxWidth(Math.round(entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [fluid, archetypes.length])

  // A new report (or new history) starts back on the report itself.
  useEffect(() => { setFrame(last); setPlaying(false); setPicked(null); setView(FULL_VIEW) }, [history, last])

  // Pinch (two fingers) zooms, one finger drags once zoomed in; one finger on
  // the full map still scrolls the page. Ctrl/Cmd + wheel (and trackpad
  // pinch, which browsers send as ctrl + wheel) zooms on desktop; a plain
  // wheel keeps scrolling the page. Listeners are added by hand because
  // React's touch/wheel handlers are passive and can't stop page zoom.
  const hasMap = archetypes.length > 0
  useEffect(() => {
    const svg = svgRef.current
    if (!svg) return undefined
    const toPlot = (cx, cy) => {
      const g = geo.current
      const r = svg.getBoundingClientRect()
      if (!g || !r.width) return null
      const k = g.W / r.width
      const sx = (cx - r.left) * k
      const sy = (cy - r.top) * k
      return { fx: (sx - g.L) / (g.W - g.L - g.R), fy: 1 - (sy - g.T) / (g.H - g.T - g.B), k }
    }
    const mid = (t) => ({ x: (t[0].clientX + t[1].clientX) / 2, y: (t[0].clientY + t[1].clientY) / 2 })
    const dist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY)
    let gest = null

    const onTouchStart = (e) => {
      dragged.current = false
      if (e.touches.length >= 2) {
        e.preventDefault()
        gest = { mode: 'pinch', d: dist(e.touches), m: mid(e.touches) }
      } else if (e.touches.length === 1 && zoomedRef.current) {
        gest = { mode: 'pan', x: e.touches[0].clientX, y: e.touches[0].clientY, moved: 0 }
      } else {
        gest = null
      }
    }
    const onTouchMove = (e) => {
      if (!gest) return
      if (gest.mode === 'pinch' && e.touches.length >= 2) {
        e.preventDefault()
        const d = dist(e.touches)
        const m = mid(e.touches)
        const a = toPlot(gest.m.x, gest.m.y)
        const b = toPlot(m.x, m.y)
        if (a && b && gest.d > 0) {
          const factor = d / gest.d
          setView((v) => zoomView(panView(v, b.fx - a.fx, b.fy - a.fy), factor, b.fx, b.fy))
        }
        gest.d = d
        gest.m = m
        dragged.current = true
      } else if (gest.mode === 'pan' && e.touches.length === 1) {
        e.preventDefault()
        const t = e.touches[0]
        const a = toPlot(gest.x, gest.y)
        const b = toPlot(t.clientX, t.clientY)
        gest.moved += Math.abs(t.clientX - gest.x) + Math.abs(t.clientY - gest.y)
        if (gest.moved > 6) dragged.current = true
        if (a && b) setView((v) => panView(v, b.fx - a.fx, b.fy - a.fy))
        gest.x = t.clientX
        gest.y = t.clientY
      }
    }
    const onTouchEnd = (e) => {
      if (e.touches.length === 0) gest = null
      else if (e.touches.length === 1 && zoomedRef.current) {
        gest = { mode: 'pan', x: e.touches[0].clientX, y: e.touches[0].clientY, moved: 99 }
      } else gest = null
    }
    const onWheel = (e) => {
      if (!(e.ctrlKey || e.metaKey)) return
      e.preventDefault()
      const p = toPlot(e.clientX, e.clientY)
      if (!p) return
      const factor = Math.min(2, Math.max(0.5, Math.exp(-e.deltaY * 0.01)))
      setView((v) => zoomView(v, factor, p.fx, p.fy))
    }
    // Mouse drag pans once zoomed in.
    let mouse = null
    const onPointerDown = (e) => {
      if (e.pointerType !== 'mouse' || e.button !== 0) return
      dragged.current = false
      if (zoomedRef.current) mouse = { x: e.clientX, y: e.clientY, moved: 0, id: e.pointerId }
    }
    const onPointerMove = (e) => {
      if (!mouse || e.pointerId !== mouse.id) return
      const a = toPlot(mouse.x, mouse.y)
      const b = toPlot(e.clientX, e.clientY)
      mouse.moved += Math.abs(e.clientX - mouse.x) + Math.abs(e.clientY - mouse.y)
      if (mouse.moved > 4) {
        dragged.current = true
        if (!svg.hasPointerCapture?.(e.pointerId)) svg.setPointerCapture?.(e.pointerId)
      }
      if (a && b && dragged.current) setView((v) => panView(v, b.fx - a.fx, b.fy - a.fy))
      mouse.x = e.clientX
      mouse.y = e.clientY
    }
    const onPointerUp = (e) => {
      if (mouse && svg.hasPointerCapture?.(e.pointerId)) svg.releasePointerCapture?.(e.pointerId)
      mouse = null
    }
    const opts = { passive: false }
    svg.addEventListener('touchstart', onTouchStart, opts)
    svg.addEventListener('touchmove', onTouchMove, opts)
    svg.addEventListener('touchend', onTouchEnd)
    svg.addEventListener('touchcancel', onTouchEnd)
    svg.addEventListener('wheel', onWheel, opts)
    svg.addEventListener('pointerdown', onPointerDown)
    svg.addEventListener('pointermove', onPointerMove)
    svg.addEventListener('pointerup', onPointerUp)
    svg.addEventListener('pointercancel', onPointerUp)
    return () => {
      svg.removeEventListener('touchstart', onTouchStart, opts)
      svg.removeEventListener('touchmove', onTouchMove, opts)
      svg.removeEventListener('touchend', onTouchEnd)
      svg.removeEventListener('touchcancel', onTouchEnd)
      svg.removeEventListener('wheel', onWheel, opts)
      svg.removeEventListener('pointerdown', onPointerDown)
      svg.removeEventListener('pointermove', onPointerMove)
      svg.removeEventListener('pointerup', onPointerUp)
      svg.removeEventListener('pointercancel', onPointerUp)
    }
  }, [hasMap])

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

  // Dots glide between reports, but follow a zoom or drag straight away.
  const lastView = useRef(view)
  const viewMoved = lastView.current !== view
  useEffect(() => { lastView.current = view })

  if (!archetypes.length) return null
  const W = fluid && boxWidth ? Math.max(320, boxWidth) : 460
  const H = fluid && boxWidth ? Math.round(Math.min(560, Math.max(320, W * 0.55))) : 300
  const L = 40, R = 12, T = 14, B = 34
  const pool = domain.length ? domain : archetypes
  geo.current = { W, H, L, R, T, B }
  const maxShare = Math.max(4, Math.ceil(Math.max(...pool.map((a) => a.share)) / 2) * 2)
  const wrs = pool.map((a) => a.winRate)
  const lo = Math.min(45, Math.floor(Math.min(...wrs) / 5) * 5)
  const hi = Math.max(55, Math.ceil(Math.max(...wrs) / 5) * 5)
  // The part of the map on screen (the whole map unless zoomed in).
  const xa = view.x0 * maxShare
  const xb = view.x1 * maxShare
  const ya = lo + view.y0 * (hi - lo)
  const yb = lo + view.y1 * (hi - lo)
  const X = (v) => L + ((v - xa) / (xb - xa)) * (W - L - R)
  const Y = (v) => T + (1 - (v - ya) / (yb - ya)) * (H - T - B)
  const yTicks = []
  let xTicks
  let xFmt = (v) => (Number.isInteger(v) ? v : v.toFixed(1))
  if (!zoomed) {
    const step = (hi - lo) > 30 ? 10 : 5
    for (let v = lo; v <= hi; v += step) yTicks.push(v)
    xTicks = [0, maxShare / 4, maxShare / 2, (3 * maxShare) / 4, maxShare]
  } else {
    const span = yb - ya
    const step = span > 30 ? 10 : span > 12 ? 5 : span > 5 ? 2 : span > 2 ? 1 : 0.5
    for (let v = Math.ceil(ya / step - 1e-9) * step; v <= yb + 1e-9; v += step) yTicks.push(Math.round(v * 10) / 10)
    xTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => xa + f * (xb - xa))
    const dec = xb - xa < 2 ? 2 : xb - xa < 10 ? 1 : 0
    xFmt = (v) => String(Number(v.toFixed(dec)))
  }
  const points = shown.map((a) => ({ ...a, x: X(a.share), y: Y(a.winRate), label: a.avatar }))
  const onMap = (p) => p.x >= L - 4 && p.x <= W - R + 4 && p.y >= T - 4 && p.y <= H - B + 4
  const labelPool = zoomed ? points.filter(onMap) : points
  const animate = !reducedMotion() && !viewMoved
  const move = (x, y) => ({ transform: `translate(${x}px, ${y}px)`, transition: animate ? 'transform 900ms ease-in-out' : undefined })
  const pickedName = picked?.avatar
  const filtering = tierPick.length > 0 || avatarPick.length > 0
  const matches = (a) => !filtering || tierPick.includes(a.tier) || avatarPick.includes(a.avatar)
  const tiersOnMap = Object.keys(TIER_COLORS).filter((t) => points.some((p) => p.tier === t))
  const avatarNames = [...new Set(points.map((p) => p.avatar))].sort((a, b) => a.localeCompare(b))
  // Turning a filter on with trails Off would show nothing, so show all trails.
  const startFilter = () => { if (trails === 'off') setTrails('all') }
  const toggleTier = (t) => { startFilter(); setTierPick((cur) => (cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t])) }
  const toggleAvatar = (n) => { startFilter(); setAvatarPick((cur) => (cur.includes(n) ? cur.filter((x) => x !== n) : [...cur, n])) }
  const clearFilter = () => { setTierPick([]); setAvatarPick([]) }
  // While filtering, only the picked decks get names, so the map stays readable.
  const labels = placeLabels(filtering ? labelPool.filter(matches) : labelPool, W, H, L)
  const pickDot = (a) => {
    if (dragged.current) { dragged.current = false; return }
    setPicked(pickedName === a.avatar ? null : a)
  }
  // The dots are small, so a click near one (not just on it) picks it. The
  // click heat map showed many misses landing a short way from a dot.
  const onMapClick = (e) => {
    if (e.defaultPrevented) return
    const svg = svgRef.current
    const rect = svg?.getBoundingClientRect?.()
    if (!rect || !rect.width || !rect.height) return
    const vx = (e.clientX - rect.left) * (W / rect.width)
    const vy = (e.clientY - rect.top) * (H / rect.height)
    const hit = nearestDot(points.filter(onMap), vx, vy, SNAP_RADIUS)
    if (hit) { e.preventDefault(); pickDot(hit) }
  }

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
      if (!matches(p)) return null
      if (trails === 'last') pts = pts.filter((t) => t.i >= fi - 1)
    }
    if (pts.length < 2) return null
    return { avatar: p.avatar, tier: p.tier, pts, isPicked }
  }).filter(Boolean) : []

  const pickedRow = pickedName ? shown.find((x) => x.avatar === pickedName) : null
  const pickedPrev = pickedRow && frames && fi > 0 ? frames[fi - 1].archetypes.find((x) => x.avatar === pickedName) : null
  const dim = (avatar) => {
    if (pickedName) return avatar === pickedName ? 1 : 0.35
    if (filtering) return points.some((p) => p.avatar === avatar && matches(p)) ? 1 : 0.3
    return 1
  }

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
        <div className="mb-3 text-sm">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Show trails for">
            <span className="text-xs uppercase tracking-wider text-text-muted mr-1">Show</span>
            {tiersOnMap.map((t) => (
              <button key={t} type="button" onClick={() => toggleTier(t)} aria-pressed={tierPick.includes(t)}
                      aria-label={`${t} tier`} className={`${segBtn(tierPick.includes(t))} min-w-[2rem] font-semibold`}
                      style={tierPick.includes(t) ? undefined : { color: TIER_COLORS[t] }}>{t}</button>
            ))}
            <button type="button" onClick={() => setAvatarMenu((o) => !o)} aria-expanded={avatarMenu}
                    className={segBtn(avatarMenu || avatarPick.length > 0)}>
              {pickLabel}{avatarPick.length ? ` (${avatarPick.length})` : ''} {avatarMenu ? '▴' : '▾'}
            </button>
            {filtering && (
              <button type="button" onClick={clearFilter} className="px-2 py-1 text-xs text-primary hover:underline">Show all</button>
            )}
          </div>
          {avatarMenu && (
            <div className="mt-2 flex flex-wrap gap-1.5 max-h-40 overflow-y-auto p-2 rounded border border-border" role="group" aria-label={`Pick ${pickLabel}`}>
              {avatarNames.map((n) => (
                <button key={n} type="button" onClick={() => toggleAvatar(n)} aria-pressed={avatarPick.includes(n)}
                        className={segBtn(avatarPick.includes(n))}>{n}</button>
              ))}
            </div>
          )}
          {filtering && (
            <p className="text-xs text-text-muted mt-1.5">
              Trails for {[
                tierPick.length ? `${[...tierPick].sort().join(', ')} tier` : null,
                avatarPick.length ? [...avatarPick].sort().join(', ') : null,
              ].filter(Boolean).join(' + ')}. Other decks are faded.
            </p>
          )}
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
      <div className="flex items-center justify-end gap-1.5 mb-1" role="group" aria-label="Zoom">
        <span className="text-xs uppercase tracking-wider text-text-muted mr-1">Zoom</span>
        <button type="button" onClick={() => setView((v) => zoomView(v, 1 / ZOOM_STEP))} disabled={!zoomed}
                aria-label="Zoom out" className={`${segBtn(false)} min-w-[2rem] disabled:opacity-40 disabled:hover:border-border`}>−</button>
        <button type="button" onClick={() => setView((v) => zoomView(v, ZOOM_STEP))} disabled={view.x1 - view.x0 <= 1 / MAX_ZOOM + 1e-6}
                aria-label="Zoom in" className={`${segBtn(false)} min-w-[2rem] disabled:opacity-40 disabled:hover:border-border`}>+</button>
        {zoomed && (
          <button type="button" onClick={() => setView(FULL_VIEW)} className={segBtn(false)}>Reset</button>
        )}
      </div>
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="w-full h-auto block select-none" role="img" onClick={onMapClick} data-track-label="Meta map (between dots)"
           aria-label="Archetypes by share of decks and win rate"
           style={{ touchAction: zoomed ? 'none' : 'pan-x pan-y', cursor: zoomed ? 'grab' : undefined }}>
        <defs>
          <clipPath id={clipId}>
            <rect x={L} y={T - 6} width={W - L - R} height={H - T - B + 12} />
          </clipPath>
        </defs>
        {yTicks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="#30363d" />
            <text x={L - 6} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#8b949e">{v}%</text>
          </g>
        ))}
        {xTicks.map((v) => (
          <text key={v} x={X(v)} y={H - B + 16} textAnchor="middle" fontSize="11" fill="#8b949e">{xFmt(v)}%</text>
        ))}
        {ya <= 50 && yb >= 50 && (
          <line x1={L} x2={W - R} y1={Y(50)} y2={Y(50)} stroke="#8b949e" strokeDasharray="3 4" />
        )}
        {!zoomed && (
        <g fontSize="10" fill="#8b949e" opacity="0.8" style={{ letterSpacing: '0.06em' }}>
          <text x={L + 6} y={T + 12}>SLEEPERS</text>
          <text x={W - R - 6} y={T + 12} textAnchor="end">DECK TO BEAT</text>
          <text x={L + 6} y={H - B - 8}>STRUGGLING</text>
          <text x={W - R - 6} y={H - B - 8} textAnchor="end">OVERPLAYED</text>
        </g>
        )}
        <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle" fontSize="11" fill="#8b949e">Share of decks</text>
        <g clipPath={zoomed ? `url(#${clipId})` : undefined}>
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
            {/* Bigger see-through tap area so the small dot is easy to hit */}
            <circle cx={0} cy={0} r={HIT_RADIUS} fill="transparent" className="cursor-pointer" data-dot-hit={a.avatar} data-track-label="Meta map dot"
                    onClick={(e) => { e.preventDefault(); pickDot(a) }} />
            <circle cx={0} cy={0} r="5.5" fill={TIER_COLORS[a.tier]}
                    stroke={pickedName === a.avatar ? '#f0f6fc' : '#0d1117'} strokeWidth="1.5" className="cursor-pointer" data-track-label="Meta map dot"
                    onClick={(e) => { e.preventDefault(); pickDot(a) }}>
              <title>{`${a.avatar}: ${a.share}% of decks, ${a.winRate}% win rate, ${a.games} games`}</title>
            </circle>
          </g>
        ))}
        </g>
        {labels.map((a) => (
          <g key={`l-${a.avatar}|${a.elements || ''}`} style={move(a.lx, a.ly)} opacity={dim(a.avatar)}
             className="cursor-pointer" data-dot-label={a.avatar} data-track-label="Meta map label"
             onClick={(e) => { e.preventDefault(); const p = points.find((q) => q.avatar === a.avatar && q.elements === a.elements); if (p) pickDot(p) }}>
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
          {filtering ? `Labels show the picked ${noun}s. Tap a faded dot for any ${noun}`
            : labels.length < points.length ? `Labels show the most-played ${noun}s. Tap a dot for any ${noun}` : `Tap a dot for its numbers`}
          {frames ? ' and its full trail.' : '.'}
          {zoomed ? ' Drag to move around the zoomed map.' : ' Pinch or use + to zoom in.'}
        </p>
      )}
    </div>
  )
}
