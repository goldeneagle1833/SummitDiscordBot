// Threshold odds for the Deck Visualizer.
//
// Answers: "what are the chances my sites give me at least X <element>
// threshold by turn T?" using exact hypergeometric math over the deck's
// actual atlas.
//
// Sites seen by turn (on the play, mulligans included) follow the play-style
// assumptions in Kyle Blankenship's "Deckbuilder's Toolkit: The Atlas"
// (Scourge Alters blog): mid-range sees 5,6,7,7,8,8,9,9 sites on turns 1-8,
// aggro 5,6,6,6,7,8,8,9, Pathfinder 1,2,3,4,5,6,6,7. Seer adds one look at
// the atlas every other turn. You can only play one site per turn, so only
// your best T sites count by turn T.
//
// Site handling:
//   - Threshold comes from the card data (dual sites count for both elements).
//   - Valley of Delight picks its element when played, so it counts as a
//     source for every element (each element is worked out on its own).
//   - Annual Fair (costs mana) and Mirror Realm (copies a nearby site) are not
//     counted as sources.
//   - Elementalist gives one of every element, so it adds 1 to every total.

export const ELEMENTS = ['Air', 'Earth', 'Fire', 'Water']
export const MAX_TURN = 8
// Rows always show 1 to 4 threshold (hard limit; 5+ cards count in the 4 row).
export const MAX_ROW = 4

const ANY_ELEMENT_SITES = new Set(['valley of delight'])

function isSite(card) {
  return (card.type || '').toLowerCase() === 'site'
}

function thresholdOf(card, element) {
  const t = card.thresholds || {}
  return Number(t[element.toLowerCase()] ?? t[element] ?? 0) || 0
}

/** Value a site gives toward one element. */
export function siteValue(card, element) {
  const name = (card.name || '').toLowerCase()
  if (ANY_ELEMENT_SITES.has(name)) return 1
  return thresholdOf(card, element)
}

export const PLAY_STYLES = {
  midrange: { label: 'Mid-range', seen: [5, 6, 7, 7, 8, 8, 9, 9] },
  aggro: { label: 'Aggro', seen: [5, 6, 6, 6, 7, 8, 8, 9] },
  pathfinder: { label: 'Pathfinder', seen: [1, 2, 3, 4, 5, 6, 6, 7] },
}

/** Sites seen by turn T for a play style. */
export function sitesSeen(turn, { style = 'midrange', seerLooks = false } = {}) {
  const table = (PLAY_STYLES[style] || PLAY_STYLES.midrange).seen
  const base = table[Math.min(turn, table.length) - 1] + Math.max(0, turn - table.length)
  return base + (seerLooks ? Math.floor((turn - 1) / 2) : 0)
}

function binom(n, k) {
  if (k < 0 || k > n) return 0
  k = Math.min(k, n - k)
  let r = 1
  for (let i = 1; i <= k; i++) r = (r * (n - k + i)) / i
  return r
}

/**
 * Exact chance table for one element.
 * groups: [{ value, count }] for every site in the atlas (value 0 included).
 * seen: number of sites drawn. played: max sites that can be in play.
 * Returns probs where probs[x] = P(best `played` sites give >= x).
 */
export function chanceAtLeast(groups, seen, played, maxX) {
  const total = groups.reduce((s, g) => s + g.count, 0)
  const n = Math.min(seen, total)
  const out = new Array(maxX + 1).fill(0)
  if (total === 0) {
    out[0] = 1
    return out
  }
  // Highest value first, so the first `played` sites drawn are the best ones.
  const sorted = [...groups].filter((g) => g.count > 0).sort((a, b) => b.value - a.value)
  // state key: `${drawn}|${sum}` -> ways
  let states = new Map([['0|0', 1]])
  for (const g of sorted) {
    const next = new Map()
    for (const [key, ways] of states) {
      const [j, s] = key.split('|').map(Number)
      const maxI = Math.min(g.count, n - j)
      for (let i = 0; i <= maxI; i++) {
        const room = Math.max(0, played - Math.min(j, played))
        const taken = Math.min(i, room)
        const s2 = Math.min(maxX, s + g.value * taken)
        const k2 = `${j + i}|${s2}`
        next.set(k2, (next.get(k2) || 0) + ways * binom(g.count, i))
      }
    }
    states = next
  }
  const all = binom(total, n)
  const exact = new Array(maxX + 1).fill(0)
  for (const [key, ways] of states) {
    const [j, s] = key.split('|').map(Number)
    if (j === n) exact[s] += ways / all
  }
  let run = 0
  for (let x = maxX; x >= 0; x--) {
    run += exact[x]
    out[x] = Math.min(1, run)
  }
  return out
}

/**
 * Build the matrix for a deck.
 * Returns [{ element, sources, rows: [{ need, probs: [turn1..turnN], firstTurn }] }]
 * Only elements the spellbook asks for are included.
 */
export function buildThresholdOdds(cards, { avatarName = '', style = 'midrange', seerLooks = false, maxTurn = MAX_TURN } = {}) {
  const sites = []
  const demand = {}
  for (const card of cards || []) {
    const qty = card.quantity || 1
    if (isSite(card)) {
      sites.push({ card, qty })
      continue
    }
    for (const el of ELEMENTS) {
      const rawNeed = thresholdOf(card, el)
      if (rawNeed <= 0) continue
      const need = Math.min(MAX_ROW, rawNeed)
      const d = (demand[el] ||= { max: 0, firstCost: {} })
      d.max = Math.max(d.max, need)
      const cost = card.cost == null || card.cost === '' ? NaN : Number(card.cost)
      if (Number.isFinite(cost)) {
        const turn = Math.max(1, cost)
        if (!(need in d.firstCost) || turn < d.firstCost[need]) d.firstCost[need] = turn
      }
    }
  }
  const bonus = (avatarName || '').toLowerCase() === 'elementalist' ? 1 : 0
  const opts = { style, seerLooks }

  return ELEMENTS.filter((el) => demand[el]).map((el) => {
    const byValue = {}
    let sources = 0
    for (const { card, qty } of sites) {
      const v = siteValue(card, el)
      byValue[v] = (byValue[v] || 0) + qty
      if (v > 0) sources += qty
    }
    const groups = Object.entries(byValue).map(([value, count]) => ({ value: Number(value), count }))
    const maxNeed = MAX_ROW
    const perTurn = []
    for (let t = 1; t <= maxTurn; t++) {
      perTurn.push(chanceAtLeast(groups, sitesSeen(t, opts), Math.min(t, sitesSeen(t, opts)), maxNeed))
    }
    const rows = []
    for (let need = 1; need <= maxNeed; need++) {
      const siteNeed = need - bonus
      rows.push({
        need,
        probs: perTurn.map((p) => (siteNeed <= 0 ? 1 : p[siteNeed])),
        firstTurn: demand[el].firstCost[need] ?? null,
      })
    }
    return { element: el, sources, rows }
  })
}
