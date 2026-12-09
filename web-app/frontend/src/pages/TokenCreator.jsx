import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import useTokenCreatorPilot from '@/hooks/useTokenCreatorPilot'
import Spinner from '@/components/ui/Spinner'
import {
  CARD_W, DEFAULT_TOKEN, ELEMENTS, FONT_FACES, FORMATS, FRAME_COLORS,
  SUMMIT_MARK, THRESHOLD_SYMBOLS, byId,
} from '@/components/tokens/tokenTemplates'
import { drawSymbol, drawToken, safeFileName } from '@/components/tokens/drawToken'

/*
 * Summit Token Creator (pilot token_creator, Admin > Pilots).
 * Proof of concept: the player's art is combined with Summit's (placeholder)
 * token frames on a canvas in the browser and exported as a PNG.
 * Nothing is uploaded to the server.
 */

const MAX_ZOOM = 4
const MAX_FILE_MB = 20

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = reject
    img.src = src
  })
}

let fontsReady = null
function loadFonts() {
  if (!fontsReady) {
    fontsReady = (typeof FontFace === 'undefined' || !document.fonts)
      ? Promise.resolve()
      : Promise.allSettled(FONT_FACES.map(async (f) => {
        const face = new FontFace(f.family, `url(${f.src})`, { weight: f.weight })
        await face.load()
        document.fonts.add(face)
      }))
  }
  return fontsReady
}

function Section({ title, children, right }) {
  return (
    <section className="bg-bg-surface border border-border rounded-lg p-4">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-text-muted">{title}</h2>
        {right}
      </div>
      {children}
    </section>
  )
}

function Choice({ active, onClick, children, title }) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      aria-pressed={active}
      className={`rounded-lg border px-3 py-2 text-sm transition-colors ${active
        ? 'border-secondary bg-secondary/15 text-secondary font-semibold'
        : 'border-border text-text-primary hover:border-secondary/60'}`}
    >
      {children}
    </button>
  )
}

function Field({ label, children }) {
  return (
    <label className="block text-sm">
      <span className="block text-text-muted mb-1">{label}</span>
      {children}
    </label>
  )
}

const inputCls = 'w-full rounded-lg bg-bg-primary border border-border px-3 py-2 text-text-primary focus:border-secondary focus:outline-none'

function SymbolIcon({ kind, size = 28 }) {
  const ref = useRef(null)
  useEffect(() => {
    const c = ref.current
    if (!c) return
    const ctx = c.getContext('2d')
    if (!ctx) return
    c.width = size * 2
    c.height = size * 2
    ctx.clearRect(0, 0, c.width, c.height)
    drawSymbol(ctx, kind, size, size, size * 1.8)
  }, [kind, size])
  return <canvas ref={ref} style={{ width: size, height: size }} aria-hidden="true" />
}

export default function TokenCreator() {
  usePageTitle('Summit Token Creator')
  const allowed = useTokenCreatorPilot()
  const [token, setToken] = useState(DEFAULT_TOKEN)
  const [art, setArt] = useState(null)
  const [assets, setAssets] = useState({ mark: null })
  const [fontsLoaded, setFontsLoaded] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [guides, setGuides] = useState(false)
  const canvasRef = useRef(null)
  const fileRef = useRef(null)
  const pointers = useRef(new Map())
  const gesture = useRef(null)

  const set = useCallback((patch) => setToken((t) => ({ ...t, ...patch })), [])

  useEffect(() => {
    loadFonts().then(() => setFontsLoaded(true))
    loadImage(SUMMIT_MARK).then((mark) => setAssets((a) => ({ ...a, mark }))).catch(() => {})
  }, [])

  // Redraw on every change
  useEffect(() => {
    if (canvasRef.current) drawToken(canvasRef.current, token, { ...assets, art }, { guides })
  }, [token, assets, art, guides, fontsLoaded, allowed])

  // Let go of the old picture's memory when it changes
  useEffect(() => () => { if (art?.src?.startsWith('blob:')) URL.revokeObjectURL(art.src) }, [art])

  const onFile = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setError(null)
    if (!file.type.startsWith('image/')) { setError('That file is not an image.'); return }
    if (file.size > MAX_FILE_MB * 1024 * 1024) { setError(`Pick an image under ${MAX_FILE_MB} MB.`); return }
    try {
      const img = await loadImage(URL.createObjectURL(file))
      setArt(img)
      set({ zoom: 1, offsetX: 0, offsetY: 0 })
    } catch {
      setError('Could not open that image. Try a JPG or PNG.')
    }
  }

  // ---- drag to move, pinch / wheel to zoom (in card pixels) ----
  const toCard = () => {
    const r = canvasRef.current?.getBoundingClientRect()
    return r && r.width ? CARD_W / r.width : 1
  }
  const clampZoom = (z) => Math.min(MAX_ZOOM, Math.max(1, z))

  const onPointerDown = (e) => {
    if (!art) return
    e.currentTarget.setPointerCapture?.(e.pointerId)
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    gesture.current = null
  }
  const onPointerMove = (e) => {
    const pts = pointers.current
    if (!pts.has(e.pointerId)) return
    const prev = pts.get(e.pointerId)
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const k = toCard()
    if (pts.size === 1) {
      const dx = (e.clientX - prev.x) * k
      const dy = (e.clientY - prev.y) * k
      setToken((t) => ({ ...t, offsetX: t.offsetX + dx, offsetY: t.offsetY + dy }))
    } else if (pts.size === 2) {
      const [a, b] = [...pts.values()]
      const dist = Math.hypot(a.x - b.x, a.y - b.y)
      if (gesture.current) {
        const ratio = dist / gesture.current
        setToken((t) => ({ ...t, zoom: clampZoom(t.zoom * ratio) }))
      }
      gesture.current = dist
    }
  }
  const onPointerUp = (e) => {
    pointers.current.delete(e.pointerId)
    if (pointers.current.size < 2) gesture.current = null
  }
  const onWheel = (e) => {
    if (!art) return
    e.preventDefault()
    setToken((t) => ({ ...t, zoom: clampZoom(t.zoom * (e.deltaY < 0 ? 1.06 : 1 / 1.06)) }))
  }
  // React's onWheel is passive; attach our own so the page doesn't scroll
  useEffect(() => {
    const c = canvasRef.current
    if (!c) return undefined
    c.addEventListener('wheel', onWheel, { passive: false })
    return () => c.removeEventListener('wheel', onWheel)
  })

  const renderBlob = () => new Promise((resolve, reject) => {
    const c = document.createElement('canvas')
    drawToken(c, token, { ...assets, art })
    c.toBlob((b) => (b ? resolve(b) : reject(new Error('Export failed'))), 'image/png')
  })

  const download = async () => {
    setBusy(true)
    setError(null)
    try {
      const blob = await renderBlob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = safeFileName(token.name)
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 4000)
    } catch (err) {
      setError(err.message || 'Export failed')
    } finally {
      setBusy(false)
    }
  }

  const canShare = typeof navigator !== 'undefined' && typeof navigator.canShare === 'function'
  const share = async () => {
    setBusy(true)
    setError(null)
    try {
      const blob = await renderBlob()
      const file = new File([blob], safeFileName(token.name), { type: 'image/png' })
      if (navigator.canShare({ files: [file] })) {
        await navigator.share({ files: [file], title: token.name })
      } else {
        await download()
      }
    } catch (err) {
      if (err?.name !== 'AbortError') setError(err.message || 'Could not share')
    } finally {
      setBusy(false)
    }
  }

  if (allowed === null) return <Spinner className="py-20" />
  if (!allowed) {
    return (
      <div className="max-w-xl mx-auto text-center py-16 px-4">
        <h1 className="text-3xl font-display text-text-primary mb-3">Summit Token Creator</h1>
        <p className="text-text-muted">This page is being tested by a few players right now. Check back soon.</p>
        <p className="mt-6 text-sm"><Link to="/" className="text-secondary hover:underline">Back home</Link></p>
      </div>
    )
  }

  const thresholdTotal = Object.values(token.threshold).reduce((s, n) => s + n, 0)

  return (
    <div className="max-w-6xl mx-auto px-3 sm:px-4 py-6">
      <div className="mb-4">
        <h1 className="text-3xl font-display text-text-primary">Summit Token Creator</h1>
        <p className="text-text-muted text-sm mt-1">
          Add your own art, pick a format and colours, then download your community token.
          Your picture stays on your device; nothing is uploaded.
        </p>
        <p className="mt-2 text-xs rounded-lg border border-secondary/40 bg-secondary/10 text-secondary px-3 py-2 inline-block">
          Pilot preview: the frames, threshold symbols and text layout are placeholders until Summit&apos;s own are ready.
        </p>
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_400px]">
        {/* Preview */}
        <div className="lg:sticky lg:top-20 self-start">
          <div className="mx-auto" style={{ maxWidth: 440 }}>
            <canvas
              ref={canvasRef}
              data-testid="token-canvas"
              className={`w-full h-auto rounded-xl shadow-harsh bg-bg-surface ${art ? 'cursor-grab active:cursor-grabbing' : ''}`}
              style={{ touchAction: art ? 'none' : 'auto', aspectRatio: '816 / 1110' }}
              onPointerDown={onPointerDown}
              onPointerMove={onPointerMove}
              onPointerUp={onPointerUp}
              onPointerCancel={onPointerUp}
            />
            <p className="text-xs text-text-muted text-center mt-2">
              {art ? 'Drag the picture to move it. Pinch or scroll to zoom.' : 'Upload a picture to start.'}
            </p>
            <div className="flex flex-wrap gap-2 justify-center mt-3">
              <button
                type="button"
                onClick={download}
                disabled={busy}
                className="rounded-lg bg-secondary text-black font-semibold px-5 py-2.5 hover:bg-secondary/80 disabled:opacity-50"
              >
                Download PNG
              </button>
              {canShare && (
                <button
                  type="button"
                  onClick={share}
                  disabled={busy}
                  className="rounded-lg border border-secondary text-secondary font-semibold px-5 py-2.5 hover:bg-secondary/10 disabled:opacity-50"
                >
                  Share / Save to photos
                </button>
              )}
            </div>
            <label className="flex items-center justify-center gap-2 text-xs text-text-muted mt-3">
              <input type="checkbox" checked={guides} onChange={(e) => setGuides(e.target.checked)} />
              Show print safe line (not in the download)
            </label>
            <p className="text-xs text-text-muted text-center mt-1">816 × 1110 px, poker size with bleed at 300 dpi.</p>
          </div>
        </div>

        {/* Controls */}
        <div className="space-y-4">
          {error && <p className="text-sm text-accent-red" role="alert">{error}</p>}

          <Section title="Art">
            <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={onFile} data-testid="token-file" />
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="w-full rounded-lg border border-dashed border-secondary/70 text-secondary font-semibold px-4 py-3 hover:bg-secondary/10"
            >
              {art ? 'Change picture' : 'Upload picture'}
            </button>
            {art && (
              <div className="mt-4 space-y-3">
                <Field label={`Zoom ${token.zoom.toFixed(2)}×`}>
                  <input
                    type="range" min="1" max={MAX_ZOOM} step="0.01" value={token.zoom}
                    onChange={(e) => set({ zoom: Number(e.target.value) })} className="w-full accent-secondary"
                  />
                </Field>
                <Field label={`Brightness ${token.brightness}%`}>
                  <input
                    type="range" min="50" max="150" step="1" value={token.brightness}
                    onChange={(e) => set({ brightness: Number(e.target.value) })} className="w-full accent-secondary"
                  />
                </Field>
                <div className="flex flex-wrap gap-2">
                  <Choice active={token.flip} onClick={() => set({ flip: !token.flip })}>Mirror</Choice>
                  <Choice active={false} onClick={() => set({ zoom: 1, offsetX: 0, offsetY: 0, brightness: 100, flip: false })}>Reset art</Choice>
                </div>
              </div>
            )}
          </Section>

          <Section title="Format">
            <div className="grid grid-cols-3 gap-2">
              {FORMATS.map((f) => (
                <Choice key={f.id} active={token.format === f.id} onClick={() => set({ format: f.id })} title={f.hint}>
                  {f.label}
                </Choice>
              ))}
            </div>
            <p className="text-xs text-text-muted mt-2">{byId(FORMATS, token.format).hint}</p>
          </Section>

          <Section title="Colours">
            <p className="text-xs text-text-muted mb-2">Frame</p>
            <div className="flex flex-wrap gap-2 mb-4">
              {FRAME_COLORS.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => set({ frameColor: c.id })}
                  aria-pressed={token.frameColor === c.id}
                  className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-sm ${token.frameColor === c.id ? 'border-secondary text-secondary' : 'border-border text-text-primary'}`}
                >
                  <span className="w-5 h-5 rounded-full border border-white/30" style={{ background: c.fill }} />
                  {c.label}
                </button>
              ))}
            </div>
            <p className="text-xs text-text-muted mb-2">Element (tints the Summit mark behind the power)</p>
            <div className="flex flex-wrap gap-2">
              {ELEMENTS.map((el) => (
                <button
                  key={el.id}
                  type="button"
                  onClick={() => set({ element: el.id })}
                  aria-pressed={token.element === el.id}
                  className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-sm ${token.element === el.id ? 'border-secondary text-secondary' : 'border-border text-text-primary'}`}
                >
                  <span className="w-5 h-5 rounded-full border border-white/30" style={{ background: el.color }} />
                  {el.label}
                </button>
              ))}
            </div>
          </Section>

          <Section title="Text">
            <div className="space-y-3">
              <Field label="Name">
                <input className={inputCls} value={token.name} maxLength={40} onChange={(e) => set({ name: e.target.value })} />
              </Field>
              <Field label="Type line">
                <input className={inputCls} value={token.typeLine} maxLength={60} onChange={(e) => set({ typeLine: e.target.value })} />
              </Field>
              <Field label="Rules text">
                <textarea className={inputCls} rows={2} value={token.rules} maxLength={160} onChange={(e) => set({ rules: e.target.value })} placeholder="e.g. Submerge" />
              </Field>
              <Field label="Artist credit">
                <input className={inputCls} value={token.artist} maxLength={40} onChange={(e) => set({ artist: e.target.value })} placeholder="Your name or handle" />
              </Field>
            </div>
          </Section>

          <Section
            title="Power"
            right={(
              <label className="flex items-center gap-2 text-sm text-text-muted">
                <input type="checkbox" checked={token.showPower} onChange={(e) => set({ showPower: e.target.checked })} />
                Show
              </label>
            )}
          >
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Power">
                <input className={`${inputCls} w-24`} value={token.power} maxLength={3} disabled={!token.showPower} onChange={(e) => set({ power: e.target.value })} />
              </Field>
              <div>
                <span className="block text-sm text-text-muted mb-1">Corner</span>
                <div className="flex gap-2">
                  <Choice active={token.powerSide === 'left'} onClick={() => set({ powerSide: 'left' })}>Top left</Choice>
                  <Choice active={token.powerSide !== 'left'} onClick={() => set({ powerSide: 'right' })}>Top right</Choice>
                </div>
              </div>
            </div>
          </Section>

          <Section title="Threshold (placeholder symbols)">
            <div className="grid grid-cols-2 gap-2">
              {Object.keys(THRESHOLD_SYMBOLS).map((k) => {
                const n = token.threshold[k]
                const change = (d) => setToken((t) => {
                  const total = Object.values(t.threshold).reduce((s, v) => s + v, 0)
                  const next = Math.max(0, Math.min(3, n + d))
                  if (d > 0 && total >= 5) return t
                  return { ...t, threshold: { ...t.threshold, [k]: next } }
                })
                return (
                  <div key={k} className="flex items-center justify-between rounded-lg border border-border px-2 py-1.5">
                    <span className="flex items-center gap-2 text-sm capitalize text-text-primary">
                      <SymbolIcon kind={k} size={22} />
                      {k}
                    </span>
                    <span className="flex items-center gap-1">
                      <button type="button" aria-label={`Less ${k}`} onClick={() => change(-1)} className="w-7 h-7 rounded border border-border text-text-primary">−</button>
                      <span className="w-5 text-center text-text-primary">{n}</span>
                      <button type="button" aria-label={`More ${k}`} onClick={() => change(1)} className="w-7 h-7 rounded border border-border text-text-primary">+</button>
                    </span>
                  </div>
                )
              })}
            </div>
            <p className="text-xs text-text-muted mt-2">
              {thresholdTotal ? `${thresholdTotal} of 5 symbols` : 'Up to 5 symbols, shown beside the power.'}
            </p>
          </Section>

          <button
            type="button"
            onClick={() => { setToken(DEFAULT_TOKEN); setArt(null); setError(null) }}
            className="text-sm text-text-muted hover:text-accent-red"
          >
            Start over
          </button>
        </div>
      </div>
    </div>
  )
}
