import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import useTokenCreatorPilot from '@/hooks/useTokenCreatorPilot'
import Spinner from '@/components/ui/Spinner'
import {
  DEFAULT_TOKEN, ELEMENTS, FONT_FACES, FORMATS, FRAME_COLORS, MAX_THRESHOLD_EACH, MAX_THRESHOLD_TOTAL,
  POWER_BACKS, THRESHOLD_SYMBOLS, LAYOUT_PARTS, ADJUST_SIZE_MIN, ADJUST_SIZE_MAX, getAdjust,
} from '@/components/tokens/tokenTemplates'
import { cardDims, drawToken, minZoom, safeFileName } from '@/components/tokens/drawToken'
import { exportSettings, importSettings, settingsFileName } from '@/components/tokens/tokenSettings'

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
  // Layout: which part dragging on the card moves (null = the picture)
  const [part, setPart] = useState(null)
  const [notice, setNotice] = useState(null)
  const settingsRef = useRef(null)
  const canvasRef = useRef(null)
  const fileRef = useRef(null)
  const logoRef = useRef(null)
  const pointers = useRef(new Map())
  const gesture = useRef(null)

  const set = useCallback((patch) => setToken((t) => ({ ...t, ...patch })), [])
  const partInfo = LAYOUT_PARTS.find((p) => p.id === part) || null
  // Move / resize one part; fn gets its current {x, y, size}
  const adjustPart = useCallback((id, fn) => setToken((t) => {
    const info = LAYOUT_PARTS.find((p) => p.id === id)
    const cur = getAdjust(t, id)
    const next = { ...cur, ...fn(cur) }
    if (info?.noX) next.x = 0
    next.size = info?.noSize ? 100 : Math.min(ADJUST_SIZE_MAX, Math.max(ADJUST_SIZE_MIN, next.size))
    return { ...t, adjust: { ...(t.adjust || {}), [id]: next } }
  }), [])
  const resetPart = (id) => setToken((t) => {
    const rest = { ...(t.adjust || {}) }
    delete rest[id]
    return { ...t, adjust: rest }
  })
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
    if (!art && !part) return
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
      if (part) { adjustPart(part, (a) => ({ x: a.x + dx, y: a.y + dy })); return }
      setToken((t) => ({ ...t, offsetX: t.offsetX + dx, offsetY: t.offsetY + dy }))
    } else if (pts.size === 2) {
      const [a, b] = [...pts.values()]
      const dist = Math.hypot(a.x - b.x, a.y - b.y)
      if (gesture.current) {
        const ratio = dist / gesture.current
        if (part) adjustPart(part, (a) => ({ size: a.size * ratio }))
        else setToken((t) => ({ ...t, zoom: clampZoom(t.zoom * ratio) }))
      }
      gesture.current = dist
    }
  }
  const onPointerUp = (e) => {
    pointers.current.delete(e.pointerId)
    if (pointers.current.size < 2) gesture.current = null
  }
  const onWheel = (e) => {
    if (!art && !part) return
    e.preventDefault()
    if (part) { adjustPart(part, (a) => ({ size: a.size * (e.deltaY < 0 ? 1.04 : 1 / 1.04) })); return }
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

  const saveSettings = () => {
    const blob = new Blob([exportSettings(token)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = settingsFileName(token.name)
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 4000)
    setNotice('Settings saved. Your pictures are not in the file; add them again after loading.')
  }
  const onSettingsFile = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setError(null)
    setNotice(null)
    if (file.size > 200 * 1024) { setError('That file is too big to be token settings.'); return }
    try {
      setToken(importSettings(await file.text()))
      setNotice('Settings loaded.')
    } catch (err) {
      setError(err.message || 'Could not read that file.')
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
              className={`w-full h-auto rounded-xl shadow-harsh bg-bg-surface ${art || part ? 'cursor-grab active:cursor-grabbing' : ''}`}
              style={{ touchAction: art || part ? 'none' : 'auto', aspectRatio: `${dims.W} / ${dims.H}` }}
              onPointerDown={onPointerDown}
              onPointerMove={onPointerMove}
              onPointerUp={onPointerUp}
              onPointerCancel={onPointerUp}
            />
            <p className="text-xs text-text-muted text-center mt-2">
              {partInfo
                ? `Moving: ${partInfo.label}. Drag to move${partInfo.noSize ? '' : ', pinch or scroll to resize'}.`
                : art ? 'Drag the picture to move it. Pinch or scroll to zoom.' : 'Upload a main image to start.'}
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
            <span className="block text-sm text-text-muted mb-1">Frame</span>
            <div className="grid grid-cols-2 gap-2 mb-3">
              {FORMATS.map((f) => (
                <Choice key={f.id} active={token.format === f.id} title={f.hint} onClick={() => set({ format: f.id })}>{f.label}</Choice>
              ))}
            </div>
            <span className="block text-sm text-text-muted mb-1">Shape</span>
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

          <Section
            title="Layout"
            right={token.adjust && Object.keys(token.adjust).length > 0 && (
              <button type="button" onClick={() => set({ adjust: {} })} className="text-xs text-text-muted hover:text-accent-red">Reset all</button>
            )}
          >
            <p className="text-xs text-text-muted mb-2">Pick a part, then drag it on the card or use the sliders.</p>
            <div className="grid grid-cols-3 gap-2" role="group" aria-label="Part to move">
              <Choice active={!part} onClick={() => setPart(null)}>Picture</Choice>
              {LAYOUT_PARTS.map((p) => (
                <Choice key={p.id} active={part === p.id} onClick={() => setPart(p.id)}>{p.label}</Choice>
              ))}
            </div>
            {partInfo && (() => {
              const a = getAdjust(token, partInfo.id)
              const r = (v) => Math.round(v)
              return (
                <div className="mt-4 space-y-3" data-testid="layout-controls">
                  {!partInfo.noX && (
                    <Field label={`Left / right ${r(a.x)}`}>
                      <input
                        type="range" min={-dims.W / 2} max={dims.W / 2} step="1" value={r(a.x)} aria-label={`${partInfo.label} left / right`}
                        onChange={(e) => adjustPart(partInfo.id, () => ({ x: Number(e.target.value) }))} className="w-full accent-secondary"
                      />
                    </Field>
                  )}
                  <Field label={`Up / down ${r(a.y)}`}>
                    <input
                      type="range" min={-dims.H / 2} max={dims.H / 2} step="1" value={r(a.y)} aria-label={`${partInfo.label} up / down`}
                      onChange={(e) => adjustPart(partInfo.id, () => ({ y: Number(e.target.value) }))} className="w-full accent-secondary"
                    />
                  </Field>
                  {!partInfo.noSize && (
                    <Field label={`Size ${r(a.size)}%`}>
                      <input
                        type="range" min={ADJUST_SIZE_MIN} max={ADJUST_SIZE_MAX} step="1" value={r(a.size)} aria-label={`${partInfo.label} size`}
                        onChange={(e) => adjustPart(partInfo.id, () => ({ size: Number(e.target.value) }))} className="w-full accent-secondary"
                      />
                    </Field>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {[['←', -4, 0, 'left'], ['↑', 0, -4, 'up'], ['↓', 0, 4, 'down'], ['→', 4, 0, 'right']]
                      .filter(([, dx]) => !(partInfo.noX && dx))
                      .map(([sym, dx, dy, word]) => (
                        <Choice key={word} active={false} title={`Nudge ${word}`} onClick={() => adjustPart(partInfo.id, (c) => ({ x: c.x + dx, y: c.y + dy }))}>{sym}</Choice>
                      ))}
                    <Choice active={false} onClick={() => resetPart(partInfo.id)}>Reset {partInfo.label.toLowerCase()}</Choice>
                  </div>
                </div>
              )
            })()}
          </Section>

          <Section title="Settings">
            <p className="text-xs text-text-muted mb-2">
              Save everything you set up here (colours, text, power, threshold, layout) to a file and load it again later
              to make matching tokens. Your pictures are not in the file.
            </p>
            <input ref={settingsRef} type="file" accept="application/json,.json" className="hidden" onChange={onSettingsFile} data-testid="token-settings-file" />
            <div className="grid grid-cols-2 gap-2">
              <Choice active={false} onClick={saveSettings}>Save settings</Choice>
              <Choice active={false} onClick={() => settingsRef.current?.click()}>Load settings</Choice>
            </div>
            {notice && <p className="text-xs text-secondary mt-2" role="status">{notice}</p>}
          </Section>

          <button
            type="button"
            onClick={() => { setToken(DEFAULT_TOKEN); setArt(null); setLogo(null); setError(null); setNotice(null); setPart(null) }}
            className="text-sm text-text-muted hover:text-accent-red"
          >
            Start over
          </button>
        </div>
      </div>
    </div>
  )
}
