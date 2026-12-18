// Draws a player's Year in Review share card (1080x1350, portrait for phones
// and social posts) in the browser. Only headline numbers and the pet card go
// on it: no deck lists, no other cards, no other player's details.

export const SHARE_WIDTH = 1080
export const SHARE_HEIGHT = 1350

const GOLD = '#ffd700'
const TEXT = '#f0f6fc'
const MUTED = '#a7b0bb'

function loadImage(src) {
  return new Promise((resolve) => {
    if (!src) return resolve(null)
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => resolve(img)
    img.onerror = () => resolve(null)
    img.src = src
  })
}

function fmt(n) {
  return (n ?? 0).toLocaleString('en-US')
}

/** The headline facts the card shows, in order (also used by tests). */
export function shareFacts(review) {
  const facts = []
  const top = review?.avatars?.[0]
  if (top) facts.push({ label: 'Most played Avatar', value: top.name, sub: `${fmt(top.games)} games · ${top.win_rate ?? 0}% wins` })
  const pet = review?.cards?.pet
  if (pet) {
    facts.push({
      label: 'Pet card',
      value: pet.name,
      sub: pet.times_more ? `${pet.times_more}x more than others` : `${pet.my_rate}% of games`,
    })
  }
  const streak = review?.streaks?.best_win
  if (streak >= 2) facts.push({ label: 'Longest win streak', value: `${streak} wins` })
  const peak = review?.peak_rating
  if (peak) facts.push({ label: 'Peak Avatar rating', value: fmt(peak.rating), sub: peak.avatar || '' })
  const month = review?.calendar?.busiest_month
  if (month) {
    const name = new Date(Date.UTC(2000, month.month - 1, 1)).toLocaleString('en-US', { month: 'long', timeZone: 'UTC' })
    facts.push({ label: 'Busiest month', value: name, sub: `${fmt(month.games)} games` })
  }
  const opponents = review?.opponents?.unique
  if (opponents) facts.push({ label: 'Different opponents', value: fmt(opponents) })
  return facts.slice(0, 4)
}

function fitText(ctx, text, maxWidth, size, weight = '800', family = 'Figtree, sans-serif') {
  let s = size
  ctx.font = `${weight} ${s}px ${family}`
  while (s > 20 && ctx.measureText(text).width > maxWidth) {
    s -= 2
    ctx.font = `${weight} ${s}px ${family}`
  }
  return s
}

/**
 * Render the card. ``artUrl`` is the top Avatar's art (same-origin /img/... path).
 * Returns a canvas.
 */
export async function drawShareCard(review, { artUrl, petImageUrl, logoUrl = '/static/images/favicon-512.png' } = {}) {
  const canvas = document.createElement('canvas')
  canvas.width = SHARE_WIDTH
  canvas.height = SHARE_HEIGHT
  const ctx = canvas.getContext('2d')
  if (document.fonts?.ready) {
    try { await document.fonts.ready } catch { /* draw with fallback fonts */ }
  }
  const [art, logo, petImg] = await Promise.all([loadImage(artUrl), loadImage(logoUrl), loadImage(petImageUrl)])

  // Background: deep panel, the Avatar's art faded across the top
  ctx.fillStyle = '#0d1117'
  ctx.fillRect(0, 0, SHARE_WIDTH, SHARE_HEIGHT)
  if (art) {
    const h = 760
    const scale = Math.max(SHARE_WIDTH / art.width, h / art.height)
    const w = art.width * scale
    const ih = art.height * scale
    // Card art is portrait: show only its top (the picture, not the rules text)
    ctx.save()
    ctx.beginPath()
    ctx.rect(0, 0, SHARE_WIDTH, h)
    ctx.clip()
    ctx.globalAlpha = 0.55
    // Skip the card's name band at the very top
    ctx.drawImage(art, (SHARE_WIDTH - w) / 2, -ih * 0.1, w, ih)
    ctx.restore()
    ctx.globalAlpha = 1
  }
  const fade = ctx.createLinearGradient(0, 0, 0, 820)
  fade.addColorStop(0, 'rgba(13,17,23,0.35)')
  fade.addColorStop(0.7, 'rgba(13,17,23,0.85)')
  fade.addColorStop(1, 'rgba(13,17,23,1)')
  ctx.fillStyle = fade
  ctx.fillRect(0, 0, SHARE_WIDTH, 820)

  const pad = 72
  ctx.textBaseline = 'alphabetic'

  // Header
  if (logo) ctx.drawImage(logo, pad, 64, 64, 64)
  ctx.fillStyle = TEXT
  ctx.font = '600 34px Almendra, Georgia, serif'
  ctx.fillText('Sorcerers Summit', pad + (logo ? 84 : 0), 108)

  ctx.fillStyle = GOLD
  ctx.font = '700 120px Almendra, Georgia, serif'
  ctx.fillText(String(review.year), pad, 300)
  ctx.fillStyle = TEXT
  ctx.font = '600 52px Almendra, Georgia, serif'
  ctx.fillText(review.complete ? 'Year in Review' : 'Year in Review so far', pad, 372)

  // Pet card picture, top right, framed in gold
  const petW = 250
  const petH = Math.round(petW * 88 / 63)
  const petX = SHARE_WIDTH - pad - petW
  const petY = 150
  if (petImg) {
    ctx.save()
    ctx.shadowColor = 'rgba(0,0,0,0.6)'
    ctx.shadowBlur = 30
    ctx.fillStyle = GOLD
    ctx.beginPath()
    if (ctx.roundRect) ctx.roundRect(petX - 6, petY - 6, petW + 12, petH + 12, 18)
    else ctx.rect(petX - 6, petY - 6, petW + 12, petH + 12)
    ctx.fill()
    ctx.restore()
    ctx.save()
    ctx.beginPath()
    if (ctx.roundRect) ctx.roundRect(petX, petY, petW, petH, 12)
    else ctx.rect(petX, petY, petW, petH)
    ctx.clip()
    // Cover the frame (landscape sites get cropped, not squashed)
    const scale = Math.max(petW / petImg.width, petH / petImg.height)
    const iw = petImg.width * scale
    const ih = petImg.height * scale
    ctx.drawImage(petImg, petX + (petW - iw) / 2, petY + (petH - ih) / 2, iw, ih)
    ctx.restore()
    ctx.fillStyle = GOLD
    ctx.font = '700 24px Figtree, sans-serif'
    const tag = 'PET CARD'
    ctx.fillText(tag, petX + (petW - ctx.measureText(tag).width) / 2, petY - 22)
  }
  const textMax = (petImg ? petX - 24 : SHARE_WIDTH - pad) - pad

  const name = review.player?.name || 'Player'
  ctx.fillStyle = MUTED
  fitText(ctx, name, textMax, 44, '600')
  ctx.fillText(name, pad, 440)

  // Big numbers
  const totals = review.totals || {}
  const big = [
    { value: fmt(totals.games), label: 'games' },
    { value: `${fmt(totals.wins)}-${fmt(totals.losses)}`, label: 'record' },
    { value: totals.win_rate != null ? `${totals.win_rate}%` : '–', label: 'win rate' },
  ]
  const colW = (SHARE_WIDTH - pad * 2) / 3
  big.forEach((b, i) => {
    const x = pad + i * colW
    ctx.fillStyle = i === 0 ? GOLD : TEXT
    fitText(ctx, b.value, colW - 48, 92)
    ctx.fillText(b.value, x, 600)
    ctx.fillStyle = MUTED
    ctx.font = '600 30px Figtree, sans-serif'
    ctx.fillText(b.label, x, 645)
  })

  // Fact rows
  let y = 740
  const facts = shareFacts(review)
  for (const f of facts) {
    ctx.fillStyle = 'rgba(255,255,255,0.06)'
    ctx.beginPath()
    if (ctx.roundRect) ctx.roundRect(pad, y, SHARE_WIDTH - pad * 2, 112, 18)
    else ctx.rect(pad, y, SHARE_WIDTH - pad * 2, 112)
    ctx.fill()
    ctx.fillStyle = MUTED
    ctx.font = '600 26px Figtree, sans-serif'
    ctx.fillText(f.label.toUpperCase(), pad + 32, y + 42)
    ctx.fillStyle = TEXT
    const valueSize = fitText(ctx, f.value, SHARE_WIDTH - pad * 2 - 64 - (f.sub ? 300 : 0), 44)
    ctx.font = `800 ${valueSize}px Figtree, sans-serif`
    ctx.fillText(f.value, pad + 32, y + 92)
    if (f.sub) {
      ctx.fillStyle = GOLD
      ctx.font = '600 28px Figtree, sans-serif'
      const w = ctx.measureText(f.sub).width
      ctx.fillText(f.sub, SHARE_WIDTH - pad - 32 - w, y + 90)
    }
    y += 132
  }

  // Footer
  ctx.fillStyle = MUTED
  ctx.font = '600 30px Figtree, sans-serif'
  const footer = 'sorcererssummit.com'
  ctx.fillText(footer, (SHARE_WIDTH - ctx.measureText(footer).width) / 2, SHARE_HEIGHT - 56)
  return canvas
}

/** Turn the drawn card into a PNG File (or Blob where File is missing). */
export async function canvasToFile(canvas, filename) {
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'))
  if (!blob) throw new Error('Could not make the image')
  return typeof File === 'function' ? new File([blob], filename, { type: 'image/png' }) : blob
}

/**
 * Open the phone share sheet with a ready-made PNG. Must be called straight
 * from the tap, with no waiting before it: phones (iPhone Safari above all)
 * refuse navigator.share once the tap is a few moments old.
 * Returns 'shared', 'cancelled' or 'unsupported' (show the preview instead).
 */
export async function shareFile(file) {
  if (!file || typeof navigator === 'undefined' || !navigator.share) return 'unsupported'
  let ok = false
  try { ok = !!navigator.canShare?.({ files: [file] }) } catch { ok = false }
  if (!ok) return 'unsupported'
  try {
    await navigator.share({ files: [file], title: 'My Year in Review' })
    return 'shared'
  } catch (e) {
    if (e?.name === 'AbortError') return 'cancelled'
    return 'unsupported'
  }
}

/** Download the PNG (desktop). */
export function downloadFile(file, filename) {
  const url = URL.createObjectURL(file)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 60000)
}
