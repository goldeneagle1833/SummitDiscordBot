import { useEffect, useRef, useState } from 'react'

// Width each device is shown at. Clicks are saved as pixels from the middle
// of the window, so they line up on centred pages at any screen width.
export const DEVICE_WIDTH = { desktop: 1366, tablet: 820, phone: 390 }
const MAX_HEIGHT = 6000
const RADIUS = 22

// Transparent -> blue -> green -> yellow -> red by how many clicks overlap
function colorFor(a) {
  const stops = [[0, [0, 0, 255]], [0.35, [0, 200, 255]], [0.55, [0, 220, 0]], [0.75, [255, 230, 0]], [1, [255, 0, 0]]]
  for (let i = 1; i < stops.length; i += 1) {
    if (a <= stops[i][0]) {
      const [p0, c0] = stops[i - 1]
      const [p1, c1] = stops[i]
      const t = (a - p0) / (p1 - p0 || 1)
      return c0.map((v, k) => Math.round(v + (c1[k] - v) * t))
    }
  }
  return stops[stops.length - 1][1]
}

export function drawHeat(canvas, points, width) {
  const ctx = canvas?.getContext?.('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  if (!points.length) return
  // More clicks: fainter each, so busy pages don't turn solid red
  const alpha = Math.max(0.04, Math.min(0.35, 6 / Math.sqrt(points.length)))
  for (const [x, y] of points) {
    const cx = width / 2 + x
    if (y > canvas.height) continue
    const g = ctx.createRadialGradient(cx, y, 0, cx, y, RADIUS)
    g.addColorStop(0, `rgba(0,0,0,${alpha})`)
    g.addColorStop(1, 'rgba(0,0,0,0)')
    ctx.fillStyle = g
    ctx.fillRect(cx - RADIUS, y - RADIUS, RADIUS * 2, RADIUS * 2)
  }
  const img = ctx.getImageData(0, 0, canvas.width, canvas.height)
  const d = img.data
  let max = 0
  for (let i = 3; i < d.length; i += 4) if (d[i] > max) max = d[i]
  for (let i = 0; i < d.length; i += 4) {
    const a = d[i + 3]
    if (!a) continue
    const level = a / (max || 255)
    const [r, gr, b] = colorFor(level)
    d[i] = r; d[i + 1] = gr; d[i + 2] = b
    d[i + 3] = Math.round(70 + level * 150)
  }
  ctx.putImageData(img, 0, 0)
}

/** The page itself (live, in a frame) with its clicks drawn over it as a heat map. */
export default function ClickHeatMap({ page, points, docH, device }) {
  const width = DEVICE_WIDTH[device] || DEVICE_WIDTH.desktop
  const height = Math.min(MAX_HEIGHT, Math.max(docH || 0, 900))
  const boxRef = useRef(null)
  const canvasRef = useRef(null)
  const [boxWidth, setBoxWidth] = useState(width)
  const [showPage, setShowPage] = useState(true)

  useEffect(() => {
    const el = boxRef.current
    if (!el) return undefined
    const measure = () => setBoxWidth(el.clientWidth || width)
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [width])

  useEffect(() => { drawHeat(canvasRef.current, points, width) }, [points, width, height])

  const scale = Math.min(1, boxWidth / width)
  return (
    <div>
      <label className="flex items-center gap-2 text-xs text-text-muted mb-2">
        <input type="checkbox" checked={showPage} onChange={(e) => setShowPage(e.target.checked)} className="accent-secondary" />
        Show the page under the clicks
      </label>
      <div ref={boxRef} className="w-full min-w-0 overflow-hidden rounded border border-border bg-bg-elevated">
        <div style={{ width: width * scale, height: height * scale }} className="relative mx-auto">
          <div style={{ width, height, transform: `scale(${scale})`, transformOrigin: 'top left' }} className="absolute left-0 top-0">
            {showPage && (
              <iframe
                title={`${page} as visitors see it`}
                src={page}
                width={width}
                height={height}
                scrolling="no"
                tabIndex={-1}
                className="absolute inset-0 border-0 pointer-events-none bg-bg"
              />
            )}
            <canvas ref={canvasRef} width={width} height={height} className="absolute inset-0 pointer-events-none" aria-label={`${points.length} clicks`} />
          </div>
        </div>
      </div>
    </div>
  )
}
