/*
 * Draws a Summit community token on a canvas: portrait 816 x 1110 or
 * landscape 1110 x 816 (site tokens), poker size with bleed at 300 dpi.
 * Everything runs in the browser; uploaded art never leaves the device.
 * Looks come from tokenTemplates.js (placeholders for now).
 */
import {
  CARD_W, CARD_H, SAFE, FONTS, FORMATS, FRAME_COLORS, ELEMENTS, TEXT_LAYOUT,
  THRESHOLD_SYMBOLS, byId, getAdjust,
} from './tokenTemplates'

/** Draw one part moved/resized by the player, scaled around (ax, ay). */
function withAdjust(ctx, token, part, ax, ay, fn) {
  const a = getAdjust(token, part)
  if (!a.x && !a.y && a.size === 100) { fn(); return }
  const s = a.size / 100
  ctx.save()
  ctx.translate(ax + a.x, ay + a.y)
  ctx.scale(s, s)
  ctx.translate(-ax, -ay)
  fn()
  ctx.restore()
}

/** Card size for the token's orientation, plus its print safe line. */
export function cardDims(token) {
  const land = token?.orientation === 'landscape'
  const W = land ? CARD_H : CARD_W
  const H = land ? CARD_W : CARD_H
  const m = SAFE.left
  return { W, H, safe: { left: m, top: m, right: W - m, bottom: H - m } }
}

/** Where the art sits (whole card; also used for dragging). */
export function artRect(token) {
  const { W, H } = cardDims(token)
  return { x: 0, y: 0, w: W, h: H }
}

/** Smallest zoom: the whole picture fits on the card (zoom 1 = fills it). */
export function minZoom(img, token) {
  if (!img) return 1
  const iw = img.naturalWidth || img.width
  const ih = img.naturalHeight || img.height
  if (!iw || !ih) return 1
  const r = artRect(token)
  const cover = Math.max(r.w / iw, r.h / ih)
  const contain = Math.min(r.w / iw, r.h / ih)
  return Math.min(1, contain / cover)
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

function drawArt(ctx, img, token) {
  const rect = artRect(token)
  ctx.save()
  if (img) {
    // Behind a zoomed-out picture: the frame colour
    ctx.fillStyle = byId(FRAME_COLORS, token.frameColor).fill
    ctx.fillRect(rect.x, rect.y, rect.w, rect.h)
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

/** The player's logo behind the power number: fitted inside a box x box
 *  square, in its own colours or (tint) as a one-colour silhouette. */
function drawLogo(ctx, logo, cx, cy, box, tint, opacity) {
  if (!logo) return
  const iw = logo.naturalWidth || logo.width
  const ih = logo.naturalHeight || logo.height
  if (!iw || !ih) return
  const k = Math.min(box / iw, box / ih)
  const w = Math.max(1, Math.round(iw * k))
  const h = Math.max(1, Math.round(ih * k))
  const off = document.createElement('canvas')
  off.width = w
  off.height = h
  const o = off.getContext('2d')
  if (!o) return
  o.drawImage(logo, 0, 0, w, h)
  if (tint) {
    o.globalCompositeOperation = 'source-in'
    o.fillStyle = tint
    o.fillRect(0, 0, w, h)
  }
  ctx.save()
  ctx.globalAlpha = opacity
  ctx.drawImage(off, Math.round(cx - w / 2), Math.round(cy - h / 2))
  ctx.restore()
}

/** Power number over the player's logo or a Summit burst, threshold under it. */
function drawPower(ctx, token, assets, cfg, inkColor, D) {
  const elem = byId(ELEMENTS, token.element)
  const frame = byId(FRAME_COLORS, token.frameColor)
  const right = token.powerSide !== 'left'
  const cx = right ? D.W - cfg.inset : cfg.inset
  const back = token.powerBack || 'logo'
  withAdjust(ctx, token, 'power', cx, cfg.y, () => {
  if (token.showPower) {
    withAdjust(ctx, token, 'back', cx, cfg.y, () => {
    if (back === 'logo') {
      const box = cfg.markWidth * ((token.logoSize || 100) / 100)
      const opacity = (token.logoOpacity ?? 70) / 100
      drawLogo(ctx, assets.logo, cx, cfg.y, box, token.logoTint ? elem.color : null, opacity)
    } else if (assets.bursts?.[back]) {
      // Element colour; with no element, the frame colour
      const tint = elem.id === 'none' ? frame.fill : elem.color
      drawLogo(ctx, assets.bursts[back], cx, cfg.y, cfg.markWidth * 1.15, tint, 0.95)
    }
    })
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
    ctx.fillText(String(token.power ?? ''), cx, cfg.y)
    ctx.restore()
  }
  drawThreshold(ctx, token, assets, cfg, D, cx, right)
  })
}

/** Summit threshold symbols in a neat column under the power, same corner. */
function drawThreshold(ctx, token, assets, cfg, D, cx, right) {
  const list = []
  for (const sym of THRESHOLD_SYMBOLS) {
    for (let i = 0; i < (token.threshold?.[sym.id] || 0); i += 1) list.push(sym.id)
  }
  if (!list.length) return
  const { size: h, gap } = cfg.threshold
  const colX = token.showPower ? cx : (right ? D.safe.right - h * 0.6 : D.safe.left + h * 0.6)
  const top = token.showPower ? cfg.y + cfg.markWidth * 0.62 + 8 : D.safe.top
  withAdjust(ctx, token, 'threshold', colX, top, () => {
    ctx.save()
    ctx.shadowColor = 'rgba(0,0,10,0.75)'
    ctx.shadowBlur = 6
    let y = top
    for (const id of list) {
      const img = assets.symbols?.[id]
      if (!img) continue
      const w = (img.naturalWidth || img.width) * h / (img.naturalHeight || img.height)
      ctx.drawImage(img, colX - w / 2, y, w, h)
      y += h + gap
    }
    ctx.restore()
  })
}

/** "ILLUS. Name" on one centred line at the very bottom of the card. */
function drawCredit(ctx, token, cfg, D, color = 'rgba(214,220,228,0.92)', labelColor = 'rgba(184,204,214,0.85)') {
  if (!token.artist) return
  const cx = D.W / 2
  const label = 'ILLUS.'
  const labelFont = `400 ${Math.round(cfg.size * 0.72)}px ${FONTS.number}`
  const nameFont = `600 ${cfg.size}px ${FONTS.bodyBold}`
  ctx.save()
  ctx.font = labelFont
  const lw = ctx.measureText(label).width
  ctx.font = nameFont
  const nw = ctx.measureText(token.artist).width
  ctx.restore()
  const space = cfg.size * 0.45
  const left = cx - (lw + space + nw) / 2
  withAdjust(ctx, token, 'credit', cx, cfg.y, () => {
    text(ctx, label, left, cfg.y, { font: labelFont, color: labelColor, align: 'left', blur: 2 })
    text(ctx, token.artist, left + lw + space, cfg.y, { font: nameFont, color, align: 'left', blur: 2 })
  })
}

function drawRules(ctx, token, cfg, color, x, y, align = 'center', shadow) {
  const font = `600 ${cfg.size}px ${FONTS.bodyBold}`
  const lines = wrapLines(ctx, token.rules, font, cfg.width, cfg.maxLines)
  const lh = cfg.size * cfg.lineGap
  lines.forEach((ln, i) => text(ctx, ln, x, y + i * lh, { font, color, align, blur: 4, shadow }))
}

// ---------- layouts ----------

function fullArt(ctx, token, assets) {
  const D = cardDims(token)
  const { W, H } = D
  const L = token.orientation === 'landscape' ? TEXT_LAYOUT.fullArtLandscape : TEXT_LAYOUT.fullArt
  const cx = W / 2
  const frame = byId(FRAME_COLORS, token.frameColor)
  drawArt(ctx, assets.art, token)
  // bottom fade into the frame colour
  const fadeTop = Math.max(0, Math.min(H - 40, L.fadeTop + getAdjust(token, 'fade').y))
  const g = ctx.createLinearGradient(0, fadeTop, 0, H)
  g.addColorStop(0, rgba(frame.fill, 0))
  g.addColorStop(0.35, rgba(frame.fill, 0.72))
  g.addColorStop(1, rgba(frame.fill, 0.96))
  ctx.fillStyle = g
  ctx.fillRect(0, fadeTop, W, H - fadeTop)
  // soft top shade so the power reads
  const t = ctx.createLinearGradient(0, 0, 0, 240)
  t.addColorStop(0, rgba(frame.fill, 0.55))
  t.addColorStop(1, rgba(frame.fill, 0))
  ctx.fillStyle = t
  ctx.fillRect(0, 0, W, 240)

  const nameFont = fitFont(ctx, token.name, `400 {s}px ${FONTS.title}`, L.name.size, D.safe.right - D.safe.left - 20)
  withAdjust(ctx, token, 'name', cx, L.name.y, () => (
    text(ctx, token.name, cx, L.name.y, { font: nameFont, color: frame.ink, blur: 8 })))
  withAdjust(ctx, token, 'typeLine', cx, L.typeLine.y, () => (
    text(ctx, token.typeLine, cx, L.typeLine.y, { font: `500 ${L.typeLine.size}px ${FONTS.body}`, color: rgba(frame.ink, 0.85), blur: 3 })))
  if (token.rules) withAdjust(ctx, token, 'rules', cx, L.rules.y, () => {
    ctx.save()
    ctx.strokeStyle = rgba(frame.ink, 0.6)
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(cx - L.divider.half, L.divider.y)
    ctx.lineTo(cx + L.divider.half, L.divider.y)
    ctx.stroke()
    ctx.restore()
    drawRules(ctx, token, L.rules, frame.ink, cx, L.rules.y)
  })
  drawPower(ctx, token, assets, L.power, '#faf6ec', D)
  drawCredit(ctx, token, L.credit, D)
}

// ---------- banner frame (Bruce 2026-12-10 pick, idea C) ----------

function roundRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

function shade(hex, k) {
  const [r, g, b] = hexToRgb(hex)
  const f = (v) => Math.max(0, Math.min(255, Math.round(k < 0 ? v * (1 + k) : v + (255 - v) * k)))
  return `rgb(${f(r)},${f(g)},${f(b)})`
}

const GOLD = '#d6b068'
const BANNER_RED = '#7a1614'

/** Banner hanging from the top edge: power, then threshold stacked under it. */
function drawBanner(ctx, token, assets, B, D) {
  const elem = byId(ELEMENTS, token.element)
  const right = token.powerSide !== 'left'
  const x = right ? D.W - B.inset - B.width : B.inset
  const cx = x + B.width / 2
  const syms = []
  for (const sym of THRESHOLD_SYMBOLS) {
    for (let i = 0; i < (token.threshold?.[sym.id] || 0); i += 1) syms.push(sym.id)
  }
  if (!token.showPower && !syms.length) return
  const powerH = token.showPower ? B.powerBlock : 0
  const bottom = B.top + powerH + syms.length * (B.sym + B.symGap) + B.tail + 24
  const base = elem.id === 'none' ? BANNER_RED : shade(elem.color, -0.45)
  withAdjust(ctx, token, 'power', cx, B.numberY, () => {
    // cloth
    ctx.save()
    ctx.beginPath()
    ctx.moveTo(x, 0)
    ctx.lineTo(x + B.width, 0)
    ctx.lineTo(x + B.width, bottom)
    ctx.lineTo(cx, bottom - B.tail)
    ctx.lineTo(x, bottom)
    ctx.closePath()
    ctx.shadowColor = 'rgba(0,0,0,0.6)'
    ctx.shadowBlur = 16
    ctx.shadowOffsetX = right ? -5 : 5
    ctx.shadowOffsetY = 8
    const g = ctx.createLinearGradient(x, 0, x + B.width, 0)
    g.addColorStop(0, base)
    g.addColorStop(0.5, elem.id === 'none' ? '#9a201c' : shade(elem.color, -0.25))
    g.addColorStop(1, base)
    ctx.fillStyle = g
    ctx.fill()
    ctx.restore()
    // gold trim
    ctx.save()
    ctx.strokeStyle = GOLD
    ctx.lineWidth = 3
    ctx.beginPath()
    ctx.moveTo(x + 10, 0)
    ctx.lineTo(x + 10, bottom - 14)
    ctx.lineTo(cx, bottom - B.tail - 10)
    ctx.lineTo(x + B.width - 10, bottom - 14)
    ctx.lineTo(x + B.width - 10, 0)
    ctx.stroke()
    // hanging rod
    ctx.fillStyle = '#463420'
    ctx.fillRect(x - 10, B.rodY, B.width + 20, 14)
    ctx.fillStyle = GOLD
    ctx.fillRect(x - 10, B.rodY, B.width + 20, 4)
    ctx.restore()
    let y = B.top
    if (token.showPower) {
      const back = token.powerBack || 'logo'
      withAdjust(ctx, token, 'back', cx, B.numberY, () => {
        if (back === 'logo') {
          const box = B.width * 0.9 * ((token.logoSize || 100) / 100)
          drawLogo(ctx, assets.logo, cx, B.numberY, box, token.logoTint ? elem.color : null, ((token.logoOpacity ?? 70) / 100) * 0.6)
        } else if (assets.bursts?.[back]) {
          drawLogo(ctx, assets.bursts[back], cx, B.numberY, B.width * 1.05, shade(GOLD, -0.1), 0.55)
        }
      })
      text(ctx, String(token.power ?? ''), cx, B.numberY, { font: `700 ${B.size}px ${FONTS.number}`, color: '#faf0dc', blur: 8 })
      ctx.save()
      ctx.strokeStyle = GOLD
      ctx.lineWidth = 2
      ctx.beginPath()
      ctx.moveTo(x + 26, B.top + powerH - 14)
      ctx.lineTo(x + B.width - 26, B.top + powerH - 14)
      ctx.stroke()
      ctx.restore()
      y += powerH
    }
    if (syms.length) {
      withAdjust(ctx, token, 'threshold', cx, y, () => {
        ctx.save()
        ctx.shadowColor = 'rgba(0,0,10,0.6)'
        ctx.shadowBlur = 4
        let yy = y
        for (const id of syms) {
          const img = assets.symbols?.[id]
          if (img) {
            const w = (img.naturalWidth || img.width) * B.sym / (img.naturalHeight || img.height)
            ctx.drawImage(img, cx - w / 2, yy, w, B.sym)
          }
          yy += B.sym + B.symGap
        }
        ctx.restore()
      })
    }
  })
}

function banner(ctx, token, assets) {
  const D = cardDims(token)
  const { W } = D
  const L = token.orientation === 'landscape' ? TEXT_LAYOUT.bannerLandscape : TEXT_LAYOUT.banner
  const cx = W / 2
  const frame = byId(FRAME_COLORS, token.frameColor)
  drawArt(ctx, assets.art, token)
  // glass text panel (moves with "Text box")
  const P = L.panel
  const pa = getAdjust(token, 'fade')
  const py = P.y + pa.y
  const px = (W - P.w) / 2
  const snap = document.createElement('canvas')
  snap.width = ctx.canvas.width
  snap.height = ctx.canvas.height
  snap.getContext('2d')?.drawImage(ctx.canvas, 0, 0)
  ctx.save()
  ctx.shadowColor = 'rgba(0,0,0,0.55)'
  ctx.shadowBlur = 18
  ctx.shadowOffsetY = 8
  roundRectPath(ctx, px, py, P.w, P.h, 18)
  ctx.fillStyle = rgba(frame.fill, 0.5)
  ctx.fill()
  ctx.restore()
  ctx.save()
  roundRectPath(ctx, px, py, P.w, P.h, 18)
  ctx.clip()
  ctx.filter = 'blur(10px)'
  ctx.drawImage(snap, 0, 0)
  ctx.filter = 'none'
  ctx.fillStyle = rgba(frame.fill, 0.74)
  ctx.fillRect(px, py, P.w, P.h)
  ctx.restore()
  ctx.save()
  ctx.strokeStyle = GOLD
  ctx.lineWidth = 3
  roundRectPath(ctx, px, py, P.w, P.h, 18)
  ctx.stroke()
  ctx.globalAlpha = 0.45
  ctx.lineWidth = 1
  roundRectPath(ctx, px + 10, py + 10, P.w - 20, P.h - 20, 12)
  ctx.stroke()
  ctx.restore()

  const ty = (v) => py + v
  const nameFont = fitFont(ctx, token.name, `400 {s}px ${FONTS.title}`, L.name.size, D.safe.right - D.safe.left - 20)
  withAdjust(ctx, token, 'name', cx, ty(L.name.y), () => (
    text(ctx, token.name, cx, ty(L.name.y), { font: nameFont, color: '#faf4e4', blur: 10, shadow: 'rgba(0,0,0,0.95)' })))
  withAdjust(ctx, token, 'typeLine', cx, ty(L.typeLine.y), () => (
    text(ctx, token.typeLine, cx, ty(L.typeLine.y), { font: `600 ${L.typeLine.size}px ${FONTS.bodyBold}`, color: GOLD, blur: 2 })))
  if (token.rules) withAdjust(ctx, token, 'rules', cx, ty(L.rules.y), () => {
    ctx.save()
    ctx.strokeStyle = rgba(GOLD, 0.6)
    ctx.lineWidth = 1.5
    ctx.beginPath()
    ctx.moveTo(cx - L.divider.half, ty(L.divider.y))
    ctx.lineTo(cx + L.divider.half, ty(L.divider.y))
    ctx.stroke()
    ctx.restore()
    drawRules(ctx, token, L.rules, frame.ink, cx, ty(L.rules.y))
  })
  drawCredit(ctx, token, { ...L.credit, y: ty(L.credit.y) }, D)
  drawBanner(ctx, token, assets, L.banner, D)
}

const LAYOUTS = { fullArt, banner }

/**
 * Draw the whole token. assets = { art, logo, symbols: {air..}, bursts: {id: img}, overlay }
 * guides = true adds the print safe line (preview only, never exported).
 */
export function drawToken(canvas, token, assets = {}, { guides = false } = {}) {
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  const D = cardDims(token)
  canvas.width = D.W
  canvas.height = D.H
  ctx.clearRect(0, 0, D.W, D.H)
  const fmt = byId(FORMATS, token.format)
  ;(LAYOUTS[fmt.layout] || fullArt)(ctx, token, assets)
  if (assets.overlay) ctx.drawImage(assets.overlay, 0, 0, D.W, D.H)
  if (guides) {
    const sf = D.safe
    ctx.save()
    ctx.setLineDash([10, 8])
    ctx.strokeStyle = 'rgba(255,255,255,0.35)'
    ctx.lineWidth = 2
    ctx.strokeRect(sf.left, sf.top, sf.right - sf.left, sf.bottom - sf.top)
    ctx.restore()
  }
}

export function safeFileName(name) {
  const base = String(name || 'token').trim().replace(/[^A-Za-z0-9 _-]+/g, '').replace(/\s+/g, '-').slice(0, 60)
  return `${base || 'token'}-summit-token.png`
}
