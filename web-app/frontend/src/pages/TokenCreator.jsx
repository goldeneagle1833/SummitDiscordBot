import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import useTokenCreatorPilot from '@/hooks/useTokenCreatorPilot'
import Spinner from '@/components/ui/Spinner'
import {
  DEFAULT_TOKEN, ELEMENTS, FONT_FACES, FRAME_COLORS, MAX_THRESHOLD_EACH, MAX_THRESHOLD_TOTAL,
  POWER_BACKS, THRESHOLD_SYMBOLS,
} from '@/components/tokens/tokenTemplates'
import { cardDims, drawToken, minZoom, safeFileName } from '@/components/tokens/drawToken'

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

export default function TokenCreator() {
  usePageTitle('Summit Token Creator')
  const allowed = useTokenCreatorPilot()
  const [token, setToken] = useState(DEFAULT_TOKEN)
  const [art, setArt] = useState(null)
  const [logo, setLogo] = useState(null)
  // Summit's own threshold symbols + bursts, loaded once
  const [shared, setShared] = useState({ symbols: {}, bursts: {} })
  const [fontsLoaded, setFontsLoaded] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [guides, setGuides] = useState(false)
  const canvasRef = useRef(null)
  const fileRef = useRef(null)
  const logoRef = useRef(null)
  const pointers = useRef(new Map())
  const gesture = useRef(null)

  const set = useCallback((patch) => setToken((t) => ({ ...t, ...patch })), [])
  const dims = cardDims(token)
  const landscape = token.orientation === 'landscape'
  const setOrientation = (o) => set({ orientation: o, zoom: 1, offsetX: 0, offsetY: 0 })

  useEffect(() => {
    loadFonts().then(() => setFontsLoaded(true))
    THRESHOLD_SYMBOLS.forEach((sym) => loadImage(sym.src)
      .then((img) => setShared((a) => ({ ...a, symbols: { ...a.symbols, [sym.id]: img } }))).catch(() => {}))
    POWER_BACKS.filter((b) => b.src).forEach((b) => loadImage(b.src)
      .then((img) => setShared((a) => ({ ...a, bursts: { ...a.bursts, [b.id]: img } }))).catch(() => {}))
  }, [])

  // Redraw on every change
  useEffect(() => {
    if (canvasRef.current) drawToken(canvasRef.current, token, { art, logo, ...shared }, { guides })
  }, [token, art, logo, shared, guides, fontsLoaded, allowed])

  // Let go of the old pictures' memory when they change
  useEffect(() => () => { if (art?.src?.startsWith('blob:')) URL.revokeObjectURL(art.src) }, [art])
  useEffect(() => () => { if (logo?.src?.startsWith('blob:')) URL.revokeObjectURL(logo.src) }, [logo])

  const pickImage = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return null
    setError(null)
    if (!file.type.startsWith('image/')) { setError('That file is not an image.'); return null }
    if (file.size > MAX_FILE_MB * 1024 * 1024) { setError(`Pick an image under ${MAX_FILE_MB} MB.`); return null }
    try {
      return await loadImage(URL.createObjectURL(file))
    } catch {
      setError('Could not open that image. Try a JPG or PNG.')
      return null
    }
  }
  const onArtFile = async (e) => {
    const img = await pickImage(e)
    if (!img) return
    setArt(img)
    // A wide picture starts on a landscape card (site tokens); switchable below
    const wide = (img.naturalWidth || img.width) > (img.naturalHeight || img.height)
    set({ zoom: 1, offsetX: 0, offsetY: 0, orientation: wide ? 'landscape' : 'portrait' })
  }
  const onLogoFile = async (e) => {
    const img = await pickImage(e)
    if (img) setLogo(img)
  }

  // ---- drag to move, pinch / wheel to zoom (in card pixels) ----
  const toCard = () => {
    const r = canvasRef.current?.getBoundingClientRect()
    return r && r.width ? cardDims(token).W / r.width : 1
  }
  const zoomFloor = minZoom(art, token)
  const clampZoom = (z) => Math.min(MAX_ZOOM, Math.max(zoomFloor, z))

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
    drawToken(c, token, { art, logo, ...shared })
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

  return (
    <div className="max-w-6xl mx-auto px-3 sm:px-4 py-6">
      <div className="mb-4">
        <h1 className="text-3xl font-display text-text-primary">Summit Token Creator</h1>
        <p className="text-text-muted text-sm mt-1">
          Add your main image and your logo, pick colours, then download your community token.
          Your images stay on your device; nothing is uploaded to Summit.
        </p>
        <p className="mt-2 text-xs rounded-lg border border-secondary/40 bg-secondary/10 text-secondary px-3 py-2 inline-block">
          Pilot preview: the frame and text layout are placeholders until Summit&apos;s own are ready.
        </p>
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_400px]">
        {/* Preview */}
        <div className="lg:sticky lg:top-20 self-start">
          <div className="mx-auto" style={{ maxWidth: landscape ? 600 : 440 }}>
            <canvas
              ref={canvasRef}
              data-testid="token-canvas"
              className={`w-full h-auto rounded-xl shadow-harsh bg-bg-surface ${art ? 'cursor-grab active:cursor-grabbing' : ''}`}
              style={{ touchAction: art ? 'none' : 'auto', aspectRatio: `${dims.W} / ${dims.H}` }}
              onPointerDown={onPointerDown}
              onPointerMove={onPointerMove}
              onPointerUp={onPointerUp}
              onPointerCancel={onPointerUp}
            />
            <p className="text-xs text-text-muted text-center mt-2">
              {art ? 'Drag the picture to move it. Pinch or scroll to zoom.' : 'Upload a main image to start.'}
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
            <p className="text-xs text-text-muted text-center mt-1">{dims.W} × {dims.H} px, poker size with bleed at 300 dpi.</p>
          </div>
        </div>

        {/* Controls */}
        <div className="space-y-4">
          {error && <p className="text-sm text-accent-red" role="alert">{error}</p>}

          <Section title="Main image">
            <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={onArtFile} data-testid="token-file" />
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="w-full rounded-lg border border-dashed border-secondary/70 text-secondary font-semibold px-4 py-3 hover:bg-secondary/10"
            >
              {art ? 'Change main image' : 'Upload main image'}
            </button>
            {art && (
              <div className="mt-4 space-y-3">
                <Field label={`Zoom ${token.zoom.toFixed(2)}×`}>
                  <input
                    type="range" min={zoomFloor} max={MAX_ZOOM} step="0.01" value={token.zoom}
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

          <Section title="Logo">
            <p className="text-xs text-text-muted mb-2">
              Your logo sits behind the power number{token.powerBack && token.powerBack !== 'logo' ? ' when Power > Behind the number is set to My logo' : ''}. A PNG with a see-through background works best.
            </p>
            <input ref={logoRef} type="file" accept="image/*" className="hidden" onChange={onLogoFile} data-testid="token-logo-file" />
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => logoRef.current?.click()}
                className="flex-1 rounded-lg border border-dashed border-secondary/70 text-secondary font-semibold px-4 py-3 hover:bg-secondary/10"
              >
                {logo ? 'Change logo' : 'Upload logo'}
              </button>
              {logo && <Choice active={false} onClick={() => setLogo(null)}>Remove</Choice>}
            </div>
            {logo && (
              <div className="mt-4 space-y-3">
                <Field label={`Size ${token.logoSize}%`}>
                  <input
                    type="range" min="40" max="160" step="1" value={token.logoSize}
                    onChange={(e) => set({ logoSize: Number(e.target.value) })} className="w-full accent-secondary"
                  />
                </Field>
                <Field label={`Opacity ${token.logoOpacity}%`}>
                  <input
                    type="range" min="10" max="100" step="1" value={token.logoOpacity}
                    onChange={(e) => set({ logoOpacity: Number(e.target.value) })} className="w-full accent-secondary"
                  />
                </Field>
                <label className="flex items-center gap-2 text-sm text-text-primary">
                  <input type="checkbox" checked={token.logoTint} onChange={(e) => set({ logoTint: e.target.checked })} />
                  One colour (tint with the element colour below)
                </label>
              </div>
            )}
          </Section>

          <Section title="Card">
            <div className="grid grid-cols-2 gap-2">
              <Choice active={!landscape} onClick={() => setOrientation('portrait')}>Portrait</Choice>
              <Choice active={landscape} onClick={() => setOrientation('landscape')}>Landscape</Choice>
            </div>
            <p className="text-xs text-text-muted mt-2">Landscape is for site tokens. Zoom all the way out to fit a whole picture on the card.</p>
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
            <p className="text-xs text-text-muted mb-2">Element (colour for a one-colour logo)</p>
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
            <span className="block text-sm text-text-muted mt-3 mb-1">Behind the number</span>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {POWER_BACKS.map((b) => (
                <Choice key={b.id} active={(token.powerBack || 'logo') === b.id} onClick={() => set({ powerBack: b.id })}>
                  <span className="flex items-center justify-center gap-1.5">
                    {b.src && <img src={b.src} alt="" className="w-5 h-5 object-contain invert-0" style={{ filter: 'drop-shadow(0 0 1px #000)' }} />}
                    {b.label}
                  </span>
                </Choice>
              ))}
            </div>
            {token.powerBack !== 'logo' && token.powerBack !== 'none' && (
              <p className="text-xs text-text-muted mt-2">The burst takes the element colour (frame colour when the element is None).</p>
            )}
          </Section>

          <Section title="Threshold">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {THRESHOLD_SYMBOLS.map((sym) => {
                const n = token.threshold?.[sym.id] || 0
                const change = (d) => setToken((t) => {
                  const th = t.threshold || {}
                  const total = Object.values(th).reduce((a, v) => a + v, 0)
                  if (d > 0 && total >= MAX_THRESHOLD_TOTAL) return t
                  const next = Math.max(0, Math.min(MAX_THRESHOLD_EACH, (th[sym.id] || 0) + d))
                  return { ...t, threshold: { ...th, [sym.id]: next } }
                })
                return (
                  <div key={sym.id} className="flex items-center justify-between rounded-lg border border-border px-2 py-1.5">
                    <span className="flex items-center gap-2 text-sm text-text-primary">
                      <img src={sym.src} alt="" className="h-6 w-auto" />
                      {sym.label}
                    </span>
                    <span className="flex items-center gap-1">
                      <button type="button" aria-label={`Less ${sym.label}`} onClick={() => change(-1)} className="w-7 h-7 rounded border border-border text-text-primary">−</button>
                      <span className="w-5 text-center text-text-primary">{n}</span>
                      <button type="button" aria-label={`More ${sym.label}`} onClick={() => change(1)} className="w-7 h-7 rounded border border-border text-text-primary">+</button>
                    </span>
                  </div>
                )
              })}
            </div>
            <p className="text-xs text-text-muted mt-2">Up to {MAX_THRESHOLD_TOTAL} symbols, shown beside the power.</p>
          </Section>

          <button
            type="button"
            onClick={() => { setToken(DEFAULT_TOKEN); setArt(null); setLogo(null); setError(null) }}
            className="text-sm text-text-muted hover:text-accent-red"
          >
            Start over
          </button>
        </div>
      </div>
    </div>
  )
}
