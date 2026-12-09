/*
 * Draws a Summit community token on a canvas (816 x 1110, 300 dpi poker).
 * Everything runs in the browser; uploaded art never leaves the device.
 * Looks come from tokenTemplates.js (placeholders for now).
 */
import {
  CARD_W, CARD_H, SAFE, FONTS, FORMATS, FRAME_COLORS, ELEMENTS,
  THRESHOLD_SYMBOLS, TEXT_LAYOUT, byId,
} from './tokenTemplates'

/** Where the art sits for a format (used for drawing and for dragging). */
export function artRect(token) {
  const fmt = byId(FORMATS, token.format)
  if (fmt.layout === 'window') {
    const a = TEXT_LAYOUT.window.arch
    return { x: a.x, y: a.y, w: a.w, h: a.h }
  }
  return { x: 0, y: 0, w: CARD_W, h: CARD_H }
}

/** Cover-fit the image in rect, then apply zoom and offset. */
export function artPlacement(img, rect, token) {
  const iw = img.naturalWidth || img.width
  const ih = img.naturalHeight || img.height
  const cover = Math.max(rect.w / iw, rect.h / ih)
  const s = cover * (token.zoom || 1)
  const w = iw * s
  const h = ih * s
  return {
    x: rect.x + (rect.w - w) / 2 + (token.offsetX || 0),
    y: rect.y + (rect.h - h) / 2 + (token.offsetY || 0),
    w,
    h,
  }
}

function hexToRgb(hex) {
  const n = parseInt(hex.replace('#', ''), 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}
const rgba = (hex, a) => {
  const [r, g, b] = hexToRgb(hex)
  return `rgba(${r},${g},${b},${a})`
}

function archPath(ctx, r) {
  const rad = r.w / 2
  ctx.beginPath()
  ctx.moveTo(r.x, r.y + r.h)
  ctx.lineTo(r.x, r.y + rad)
  ctx.arc(r.x + rad, r.y + rad, rad, Math.PI, 0)
  ctx.lineTo(r.x + r.w, r.y + r.h)
  ctx.closePath()
}

function drawArt(ctx, img, token, clip) {
  const rect = artRect(token)
  ctx.save()
  if (clip) { clip(ctx, rect); ctx.clip() }
  if (img) {
    const p = artPlacement(img, rect, token)
    ctx.filter = token.brightness && token.brightness !== 100 ? `brightness(${token.brightness}%)` : 'none'
    if (token.flip) {
      ctx.translate(p.x + p.w / 2, 0)
      ctx.scale(-1, 1)
      ctx.drawImage(img, -p.w / 2, p.y, p.w, p.h)
    } else {
      ctx.drawImage(img, p.x, p.y, p.w, p.h)
    }
    ctx.filter = 'none'
  } else {
    const g = ctx.createLinearGradient(0, rect.y, 0, rect.y + rect.h)
    g.addColorStop(0, '#3b4660')
    g.addColorStop(1, '#1b2132')
    ctx.fillStyle = g
    ctx.fillRect(rect.x, rect.y, rect.w, rect.h)
    ctx.fillStyle = 'rgba(255,255,255,0.35)'
    ctx.font = `600 40px ${FONTS.body}`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText('Upload your art', rect.x + rect.w / 2, rect.y + rect.h * 0.42)
  }
  ctx.restore()
}

function text(ctx, str, x, y, { font, color, align = 'center', blur = 6, shadow = 'rgba(0,0,10,0.85)', baseline = 'middle' }) {
  if (!str) return
  ctx.save()
  ctx.font = font
  ctx.textAlign = align
  ctx.textBaseline = baseline
  ctx.shadowColor = shadow
  ctx.shadowBlur = blur
  ctx.fillStyle = color
  ctx.fillText(str, x, y)
  ctx.restore()
}

/** Shrink a font until the text fits maxWidth. */
function fitFont(ctx, str, weightFamily, size, maxWidth, min = 24) {
  let s = size
  ctx.save()
  for (; s > min; s -= 2) {
    ctx.font = `${weightFamily.replace('{s}', s)}`
    if (ctx.measureText(str).width <= maxWidth) break
  }
  ctx.restore()
  return weightFamily.replace('{s}', s)
}

function wrapLines(ctx, str, font, maxWidth, maxLines) {
  if (!str) return []
  ctx.save()
  ctx.font = font
  const out = []
  for (const para of String(str).split('\n')) {
    let line = ''
    for (const word of para.split(/\s+/).filter(Boolean)) {
      const t = line ? `${line} ${word}` : word
      if (ctx.measureText(t).width > maxWidth && line) {
        out.push(line)
        line = word
      } else {
        line = t
      }
    }
    out.push(line)
  }
  ctx.restore()
  if (out.length > maxLines) {
    const cut = out.slice(0, maxLines)
    cut[maxLines - 1] = `${cut[maxLines - 1].replace(/\s+\S*$/, '')}…`
    return cut
  }
  return out
}

/** Tinted silhouette of the Summit mark (behind the power number). */
function drawMark(ctx, mark, cx, cy, w, color, opacity) {
  if (!mark) return
  const h = Math.round((mark.naturalHeight || mark.height) * w / (mark.naturalWidth || mark.width))
  const off = document.createElement('canvas')
  off.width = w
  off.height = h
  const o = off.getContext('2d')
  o.drawImage(mark, 0, 0, w, h)
  o.globalCompositeOperation = 'source-in'
  o.fillStyle = color
  o.fillRect(0, 0, w, h)
  ctx.save()
  ctx.globalAlpha = opacity
  ctx.drawImage(off, Math.round(cx - w / 2), Math.round(cy - h / 2))
  ctx.restore()
  return h
}

/** PLACEHOLDER threshold symbol: simple original shapes, outlined so they read on any art. */
export function drawSymbol(ctx, kind, x, y, size, symImgs) {
  const sym = THRESHOLD_SYMBOLS[kind]
  if (!sym) return
  const img = symImgs?.[kind]
  if (img) { ctx.drawImage(img, x - size / 2, y - size / 2, size, size); return }
  const s = size
  const L = x - s / 2
  const T = y - s / 2
  ctx.save()
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  ctx.strokeStyle = 'rgba(16,22,40,0.95)'
  ctx.fillStyle = sym.color
  const outlineFill = () => { ctx.lineWidth = s / 9; ctx.stroke(); ctx.fill() }
  if (sym.shape === 'drop') {
    ctx.beginPath()
    ctx.moveTo(x, T + s * 0.06)
    ctx.bezierCurveTo(x + s * 0.18, T + s * 0.32, x + s * 0.32, T + s * 0.48, x + s * 0.32, T + s * 0.64)
    ctx.arc(x, T + s * 0.64, s * 0.32, 0, Math.PI)
    ctx.bezierCurveTo(L + s * 0.18, T + s * 0.48, x - s * 0.18, T + s * 0.32, x, T + s * 0.06)
    ctx.closePath()
    outlineFill()
    ctx.beginPath()
    ctx.strokeStyle = 'rgba(255,255,255,0.8)'
    ctx.lineWidth = s / 16
    ctx.arc(x, T + s * 0.64, s * 0.18, Math.PI * 0.6, Math.PI * 0.95)
    ctx.stroke()
  } else if (sym.shape === 'flame') {
    const pts = [[0.5, 0.04], [0.7, 0.32], [0.8, 0.58], [0.72, 0.82], [0.5, 0.96], [0.28, 0.82], [0.2, 0.58], [0.33, 0.4], [0.4, 0.55], [0.45, 0.3]]
    ctx.beginPath()
    pts.forEach(([px, py], i) => (i ? ctx.lineTo(L + px * s, T + py * s) : ctx.moveTo(L + px * s, T + py * s)))
    ctx.closePath()
    outlineFill()
    ctx.beginPath()
    ;[[0.52, 0.45], [0.64, 0.66], [0.6, 0.84], [0.5, 0.9], [0.4, 0.84], [0.38, 0.7]]
      .forEach(([px, py], i) => (i ? ctx.lineTo(L + px * s, T + py * s) : ctx.moveTo(L + px * s, T + py * s)))
    ctx.closePath()
    ctx.fillStyle = '#ffd678'
    ctx.fill()
  } else if (sym.shape === 'mountain') {
    ctx.beginPath()
    ;[[0.06, 0.86], [0.36, 0.3], [0.5, 0.52], [0.64, 0.18], [0.94, 0.86]]
      .forEach(([px, py], i) => (i ? ctx.lineTo(L + px * s, T + py * s) : ctx.moveTo(L + px * s, T + py * s)))
    ctx.closePath()
    outlineFill()
    ctx.beginPath()
    ;[[0.64, 0.18], [0.73, 0.39], [0.66, 0.34], [0.59, 0.4], [0.56, 0.36]]
      .forEach(([px, py], i) => (i ? ctx.lineTo(L + px * s, T + py * s) : ctx.moveTo(L + px * s, T + py * s)))
    ctx.closePath()
    ctx.fillStyle = '#f0e2c8'
    ctx.fill()
  } else if (sym.shape === 'wind') {
    const curls = [[0.3, 0.62, 0.11], [0.55, 0.8, 0.13], [0.78, 0.5, 0.09]]
    for (const pass of [0, 1]) {
      ctx.strokeStyle = pass ? sym.color : 'rgba(16,22,40,0.95)'
      ctx.lineWidth = pass ? s / 9 : s / 9 + s / 10
      for (const [py, w, r] of curls) {
        const x0 = L + 0.08 * s
        const xc = x0 + w * s
        const yy = T + py * s
        ctx.beginPath()
        ctx.moveTo(x0, yy)
        ctx.lineTo(xc, yy)
        ctx.arc(xc, yy - r * s, r * s, Math.PI / 2, -Math.PI * 0.9, true)
        ctx.stroke()
      }
    }
  }
  ctx.restore()
}

/** Power number over the faint Summit mark, threshold symbols beside it. */
function drawPower(ctx, token, assets, cfg, inkColor) {
  const elem = byId(ELEMENTS, token.element)
  const right = token.powerSide !== 'left'
  const cx = right ? CARD_W - cfg.inset : cfg.inset
  if (token.showPower) {
    const opacity = elem.id === 'none' ? 0.3 : 0.62
    const h = drawMark(ctx, assets.mark, cx, cfg.y, cfg.markWidth, elem.color, opacity) || 0
    ctx.save()
    ctx.font = `700 ${cfg.size}px ${FONTS.number}`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    const [r, g, b] = hexToRgb(inkColor)
    const darkInk = r * 0.3 + g * 0.59 + b * 0.11 < 128
    ctx.shadowColor = darkInk ? 'rgba(255,250,240,0.6)' : 'rgba(0,0,10,0.9)'
    ctx.shadowBlur = darkInk ? 6 : 10
    ctx.lineWidth = 3
    ctx.strokeStyle = inkColor
    ctx.fillStyle = inkColor
    ctx.fillText(String(token.power ?? ''), cx, cfg.y - h * 0.06)
    ctx.restore()
  }
  // Threshold: one symbol per point, on the inner side of the power
  const list = []
  for (const k of ['air', 'earth', 'fire', 'water']) {
    for (let i = 0; i < (token.threshold?.[k] || 0); i += 1) list.push(k)
  }
  if (!list.length) return
  const size = 54
  const gap = 6
  const startX = token.showPower ? (right ? cx - cfg.markWidth / 2 - 14 : cx + cfg.markWidth / 2 + 14) : (right ? SAFE.right - 10 : SAFE.left + 10)
  list.forEach((k, i) => {
    const off = i * (size + gap) + size / 2
    drawSymbol(ctx, k, right ? startX - off : startX + off, cfg.y, size, assets.symbols)
  })
}

function drawCredit(ctx, token, cfg, color = 'rgba(214,220,228,0.92)', labelColor = 'rgba(184,204,214,0.9)') {
  if (!token.artist) return
  text(ctx, 'ILLUS.', SAFE.right - 14, cfg.y1, { font: `400 15px ${FONTS.number}`, color: labelColor, align: 'right', blur: 2 })
  text(ctx, token.artist, SAFE.right - 14, cfg.y2, { font: `600 22px ${FONTS.bodyBold}`, color, align: 'right', blur: 2 })
}

function drawRules(ctx, token, cfg, color, x = CARD_W / 2, align = 'center', shadow) {
  const font = `600 ${cfg.size}px ${FONTS.bodyBold}`
  const lines = wrapLines(ctx, token.rules, font, cfg.width, cfg.maxLines)
  const lh = cfg.size * cfg.lineGap
  lines.forEach((ln, i) => text(ctx, ln, x, cfg.y + i * lh, { font, color, align, blur: 4, shadow }))
}

// ---------- layouts ----------

function fullArt(ctx, token, assets) {
  const L = TEXT_LAYOUT.fullArt
  const frame = byId(FRAME_COLORS, token.frameColor)
  drawArt(ctx, assets.art, token)
  // bottom fade into the frame colour
  const g = ctx.createLinearGradient(0, 640, 0, CARD_H)
  g.addColorStop(0, rgba(frame.fill, 0))
  g.addColorStop(0.35, rgba(frame.fill, 0.72))
  g.addColorStop(1, rgba(frame.fill, 0.96))
  ctx.fillStyle = g
  ctx.fillRect(0, 640, CARD_W, CARD_H - 640)
  // soft top shade so the power reads
  const t = ctx.createLinearGradient(0, 0, 0, 240)
  t.addColorStop(0, rgba(frame.fill, 0.55))
  t.addColorStop(1, rgba(frame.fill, 0))
  ctx.fillStyle = t
  ctx.fillRect(0, 0, CARD_W, 240)

  const nameFont = fitFont(ctx, token.name, `700 {s}px ${FONTS.title}`, L.name.size, SAFE.right - SAFE.left - 20)
  text(ctx, token.name, CARD_W / 2, L.name.y, { font: nameFont, color: frame.ink, blur: 8 })
  text(ctx, token.typeLine, CARD_W / 2, L.typeLine.y, { font: `500 ${L.typeLine.size}px ${FONTS.body}`, color: rgba(frame.ink, 0.85), blur: 3 })
  if (token.rules) {
    ctx.save()
    ctx.strokeStyle = rgba(frame.ink, 0.6)
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(CARD_W / 2 - L.divider.half, L.divider.y)
    ctx.lineTo(CARD_W / 2 + L.divider.half, L.divider.y)
    ctx.stroke()
    ctx.restore()
    drawRules(ctx, token, L.rules, frame.ink)
  }
  drawPower(ctx, token, assets, L.power, '#faf6ec')
  drawCredit(ctx, token, L.credit)
}

function windowLayout(ctx, token, assets) {
  const L = TEXT_LAYOUT.window
  const frame = byId(FRAME_COLORS, token.frameColor)
  ctx.fillStyle = frame.fill
  ctx.fillRect(0, 0, CARD_W, CARD_H)
  // subtle paper grain
  const v = ctx.createRadialGradient(CARD_W / 2, CARD_H / 2, 200, CARD_W / 2, CARD_H / 2, 760)
  v.addColorStop(0, 'rgba(255,255,255,0.05)')
  v.addColorStop(1, 'rgba(0,0,0,0.22)')
  ctx.fillStyle = v
  ctx.fillRect(0, 0, CARD_W, CARD_H)
  drawArt(ctx, assets.art, token, archPath)
  ctx.save()
  archPath(ctx, L.arch)
  ctx.lineWidth = 6
  ctx.strokeStyle = rgba(frame.ink, 0.75)
  ctx.stroke()
  ctx.restore()

  const shadow = 'rgba(0,0,0,0.25)'
  const nameFont = fitFont(ctx, token.name, `700 {s}px ${FONTS.title}`, L.name.size, SAFE.right - SAFE.left - 20)
  text(ctx, token.name, CARD_W / 2, L.name.y, { font: nameFont, color: frame.ink, blur: 2, shadow })
  text(ctx, token.typeLine, CARD_W / 2, L.typeLine.y, { font: `500 ${L.typeLine.size}px ${FONTS.body}`, color: rgba(frame.ink, 0.85), blur: 0, shadow })
  ctx.save()
  ctx.strokeStyle = rgba(frame.ink, 0.5)
  ctx.lineWidth = 2
  ctx.beginPath()
  ctx.moveTo(CARD_W / 2 - L.divider.half, L.divider.y)
  ctx.lineTo(CARD_W / 2 + L.divider.half, L.divider.y)
  ctx.stroke()
  ctx.restore()
  drawRules(ctx, token, L.rules, frame.ink, CARD_W / 2, 'center', shadow)
  drawPower(ctx, token, assets, L.power, frame.ink)
  drawCredit(ctx, token, L.credit, rgba(frame.ink, 0.9), rgba(frame.ink, 0.7))
}

function sideBand(ctx, token, assets) {
  const L = TEXT_LAYOUT.sideBand
  const frame = byId(FRAME_COLORS, token.frameColor)
  drawArt(ctx, assets.art, token)
  // bottom fade for rules text
  const g = ctx.createLinearGradient(0, 760, 0, CARD_H)
  g.addColorStop(0, rgba(frame.fill, 0))
  g.addColorStop(0.5, rgba(frame.fill, 0.7))
  g.addColorStop(1, rgba(frame.fill, 0.92))
  ctx.fillStyle = g
  ctx.fillRect(0, 760, CARD_W, CARD_H - 760)
  // the band (on the side away from the power)
  // The band runs off the card edge (through the bleed); text stays inside the safe line
  const left = token.powerSide !== 'left'
  const bandW = L.band.w + SAFE.left
  const bx = left ? 0 : CARD_W - bandW
  ctx.fillStyle = rgba(frame.fill, 0.9)
  ctx.fillRect(bx, 0, bandW, CARD_H)
  ctx.fillStyle = rgba(frame.ink, 0.5)
  ctx.fillRect(left ? bx + bandW - 3 : bx, 0, 3, CARD_H)
  const bandMid = left ? SAFE.left + L.band.w / 2 : SAFE.right - L.band.w / 2
  // name + type line read bottom to top
  ctx.save()
  ctx.translate(bandMid, CARD_H / 2)
  ctx.rotate(-Math.PI / 2)
  const nameFont = fitFont(ctx, token.name, `700 {s}px ${FONTS.title}`, L.name.size, CARD_H - 260)
  text(ctx, token.name, 0, -16, { font: nameFont, color: frame.ink, blur: 4 })
  text(ctx, token.typeLine, 0, 46, { font: `500 ${L.typeLine.size}px ${FONTS.body}`, color: rgba(frame.ink, 0.85), blur: 2 })
  ctx.restore()
  // rules in the open side
  const textX = left ? (bandW + SAFE.right) / 2 : (SAFE.left + bx) / 2
  drawRules(ctx, token, { ...L.rules, width: Math.min(L.rules.width, SAFE.right - SAFE.left - L.band.w - 30) }, frame.ink, textX)
  drawPower(ctx, token, assets, L.power, '#faf6ec')
  if (token.artist) {
    const x = left ? SAFE.right - 14 : bx - 14
    text(ctx, 'ILLUS.', x, L.credit.y1, { font: `400 15px ${FONTS.number}`, color: 'rgba(184,204,214,0.9)', align: 'right', blur: 2 })
    text(ctx, token.artist, x, L.credit.y2, { font: `600 22px ${FONTS.bodyBold}`, color: 'rgba(214,220,228,0.92)', align: 'right', blur: 2 })
  }
}

const LAYOUTS = { fullArt, window: windowLayout, sideBand }

/**
 * Draw the whole token. assets = { art: HTMLImageElement|null, mark, symbols, overlay }
 * guides = true adds the print safe line (preview only, never exported).
 */
export function drawToken(canvas, token, assets = {}, { guides = false } = {}) {
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  canvas.width = CARD_W
  canvas.height = CARD_H
  ctx.clearRect(0, 0, CARD_W, CARD_H)
  const fmt = byId(FORMATS, token.format)
  ;(LAYOUTS[fmt.layout] || fullArt)(ctx, token, assets)
  if (assets.overlay) ctx.drawImage(assets.overlay, 0, 0, CARD_W, CARD_H)
  if (guides) {
    ctx.save()
    ctx.setLineDash([10, 8])
    ctx.strokeStyle = 'rgba(255,255,255,0.35)'
    ctx.lineWidth = 2
    ctx.strokeRect(SAFE.left, SAFE.top, SAFE.right - SAFE.left, SAFE.bottom - SAFE.top)
    ctx.restore()
  }
}

export function safeFileName(name) {
  const base = String(name || 'token').trim().replace(/[^A-Za-z0-9 _-]+/g, '').replace(/\s+/g, '-').slice(0, 60)
  return `${base || 'token'}-summit-token.png`
}
