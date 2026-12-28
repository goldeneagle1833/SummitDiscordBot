/**
 * Every badge a profile's hero card can show, best first, each with the key
 * the player's "Profile badges" setting stores.
 *
 * The hero card shows the player's best 3 by default, so it never gets
 * crowded; the rest are one tap away in the Postseason tab, which always
 * lists everything. A player can pick their own set instead.
 */

export const DEFAULT_SHOWN = 3

const CUTS = [4, 8, 16, 32, 64, 128, 256]

function ordinal(n) {
  const tens = n % 100
  if (tens >= 11 && tens <= 13) return `${n}th`
  return `${n}${{ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th'}`
}

/** The top cut a place falls in: 3 -> 4, 5 -> 8, 9 -> 16 (null for 1st and 2nd). */
export function cutOf(place) {
  if (!place || place <= 2) return null
  return CUTS.find((c) => place <= c) || null
}

/**
 * Where a player finished, in words: "1st of 48 players", "5th-8th of 16
 * players", or "1st place" when the field size isn't known. Places that
 * share a cut share a range (both semi-final losers finished 3rd-4th).
 */
export function finishPlace(place, players = null) {
  if (!place) return null
  const cut = cutOf(place)
  let text = ordinal(place)
  if (cut) {
    const lo = cut / 2 + 1
    const hi = players ? Math.min(cut, players) : cut
    text = hi > lo ? `${ordinal(lo)}\u2013${ordinal(hi)}` : ordinal(lo)
  }
  return players ? `${text} of ${players} players` : `${text} place`
}

const FINISH_WEIGHT = { Champion: 10, Winner: 12, Finalist: 20, 'Top 4': 30, 'Top 8': 40, 'Top 16': 50 }
const finishWeight = (label) => FINISH_WEIGHT[label] ?? (/^Top \d+/.test(label || '') ? 55 : 60)

// "Summit Gothic Season 4" -> { set: 'gothic', num: '4' }
function seasonOf(name) {
  const m = /(?:([a-z]+)\s+)?season\s+(\d+)/i.exec(name || '')
  return m ? { set: (m[1] || '').toLowerCase(), num: m[2] } : null
}

/**
 * A paper result for one of Summit's own seasons (an event on the Top 8 page
 * like "Summit Gothic Season 4" or "Gothic Season 7 Postseason Bracket") repeats the postseason bracket finish the
 * player already has for that season, so the badges show it only once.
 */
function repeatsPostseason(finish, marks) {
  if (!/summit|tts|postseason/i.test(finish.event || '')) return false
  const season = seasonOf(finish.event)
  if (!season) return false
  return (marks?.entries || []).some((e) => {
    const s = seasonOf(e.name)
    return s && s.num === season.num && (!s.set || !season.set || s.set === season.set)
  })
}

export function profileBadges({ marks, honours = [], paperFinishes = [], eventBadges = [] }) {
  const out = []
  if (marks?.best_label) {
    out.push({ kind: 'postseason', key: 'postseason', group: 'Postseason', label: marks.best_label, detail: 'Best postseason finish', weight: finishWeight(marks.best_label) })
  }
  if (marks?.limited_best_label) {
    out.push({ kind: 'postseason', key: 'postseason_limited', group: 'Postseason', label: marks.limited_best_label, detail: 'Best Limited postseason finish', weight: finishWeight(marks.limited_best_label) + 2 })
  }
  if (marks?.underdog_best_label) {
    out.push({ kind: 'postseason', key: 'postseason_underdog', group: 'Postseason', label: marks.underdog_best_label, detail: 'Best Underdog bracket finish', weight: finishWeight(marks.underdog_best_label) + 4 })
  }
  if (honours.length) {
    const best = honours.reduce((a, b) => (b.place < a.place ? b : a))
    out.push({
      kind: 'honour',
      place: best.place,
      title: honours.map((h) => h.title).filter(Boolean).join('\n') || `${best.season} ${best.label}`,
      key: 'avatar_honours',
      group: 'Season avatar honours',
      label: best.label,
      detail: `${best.season}${honours.length > 1 ? ` (+${honours.length - 1} more)` : ''}`,
      weight: 5 + best.place * 10,
    })
  }
  for (const b of eventBadges) {
    out.push({ kind: 'event', avatar: b.avatar, title: b.title, key: eventBadgeKey(b), group: 'Top avatar at an event', label: b.label, detail: b.event, weight: 18 })
  }
  for (const f of paperFinishes) {
    if (repeatsPostseason(f, marks)) continue
    out.push({ kind: 'paper', title: f.title || `${f.label} · ${f.event}`, key: paperBadgeKey(f), group: 'Paper tournament finishes', label: f.label, detail: f.event, weight: finishWeight(f.label) + 1 })
  }
  // Best first; ties keep the order above (newest first within each kind)
  return out
    .map((b, i) => ({ ...b, order: i }))
    .sort((a, b) => a.weight - b.weight || a.order - b.order)
}

/**
 * The keys the hero card shows.
 * shown: the player's own pick (a list), or null for the default best 3.
 * hidden: an older setting (badges switched off); still honoured with the default.
 */
export function heroBadgeKeys(badges, shown = null, hidden = []) {
  if (Array.isArray(shown)) {
    const have = new Set(badges.map((b) => b.key))
    return new Set(shown.filter((k) => have.has(k)))
  }
  const off = new Set(hidden || [])
  return new Set(badges.filter((b) => !off.has(b.key)).slice(0, DEFAULT_SHOWN).map((b) => b.key))
}

export function eventBadgeKey(b) {
  return `event_avatar:${b.folder}:${b.avatar}`
}

export function paperBadgeKey(f) {
  return `paper:${f.folder}`
}
