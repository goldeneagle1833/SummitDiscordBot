// Deck Builder helpers (deck_builder pilot): Sorcery constructed rules,
// pasted-list import and Curiosa-style text export.
//
// Rules checked (Sorcery: Contested Realm constructed):
//   - exactly one Avatar
//   - Spellbook at least 60 cards, Atlas (Sites) at least 30
//   - Collection at most 10 cards
//   - copies of one card across Spellbook, Atlas and Collection:
//     Ordinary 4, Exceptional 3, Elite 2, Unique 1

export const SPELLBOOK_MIN = 60
export const ATLAS_MIN = 30
export const COLLECTION_MAX = 10
export const RARITY_COPY_LIMITS = { Ordinary: 4, Exceptional: 3, Elite: 2, Unique: 1 }

const qty = (c) => c.quantity || 1
export const countCards = (cards) => (cards || []).reduce((s, c) => s + qty(c), 0)

export function isSite(card) {
  return (card?.type || '').toLowerCase().includes('site')
}

export function isAvatar(card) {
  return (card?.type || '').toLowerCase().includes('avatar')
}

/** The deck's main cards split into Spellbook (non-sites) and Atlas (sites). */
export function splitMainboard(mainboard) {
  const spellbook = []
  const atlas = []
  for (const c of mainboard || []) (isSite(c) ? atlas : spellbook).push(c)
  return { spellbook, atlas }
}

/**
 * Check a deck. Returns { legal, counts, problems: [string] }.
 * Cards with an unknown rarity are not copy-checked.
 */
export function checkDeck({ avatar, mainboard, sideboard }) {
  const { spellbook, atlas } = splitMainboard(mainboard)
  const counts = {
    spellbook: countCards(spellbook),
    atlas: countCards(atlas),
    collection: countCards(sideboard),
  }
  const problems = []
  if (!avatar) problems.push('Pick an Avatar.')
  const strayAvatars = [...(mainboard || []), ...(sideboard || [])].filter(isAvatar)
  if (strayAvatars.length) {
    problems.push(`Only one Avatar is allowed: remove ${strayAvatars.map((c) => c.name).join(', ')} from the deck.`)
  }
  if (counts.spellbook < SPELLBOOK_MIN) {
    problems.push(`Spellbook needs at least ${SPELLBOOK_MIN} cards (${counts.spellbook} now).`)
  }
  if (counts.atlas < ATLAS_MIN) {
    problems.push(`Atlas needs at least ${ATLAS_MIN} Sites (${counts.atlas} now).`)
  }
  if (counts.collection > COLLECTION_MAX) {
    problems.push(`Collection can hold at most ${COLLECTION_MAX} cards (${counts.collection} now).`)
  }

  const byName = new Map()
  for (const c of [...(mainboard || []), ...(sideboard || [])]) {
    const prev = byName.get(c.name)
    byName.set(c.name, { card: c, n: (prev?.n || 0) + qty(c) })
  }
  for (const { card, n } of byName.values()) {
    const limit = RARITY_COPY_LIMITS[card.rarity]
    if (limit && n > limit) {
      problems.push(`${card.name}: ${n} copies, ${card.rarity} cards allow ${limit}.`)
    }
  }
  return { legal: problems.length === 0, counts, problems }
}

const normName = (s) => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '')

// A heading is the whole line: "Atlas", "Atlas (30)", "Collection:". Card
// names that start with these words ("Avatar of Air") are not headings.
const HEADING = /^(avatars?|spellbook|atlas|collection|sideboard|maybeboard)\s*(\(\d+\))?\s*:?$/i
const HEADING_SECTION = { avatar: 'avatar', avatars: 'avatar', spellbook: 'mainboard', atlas: 'mainboard' }

/**
 * Parse a pasted deck list ("4 Card Name", "4x Card Name" or "Card Name",
 * optional "Avatar" / "Spellbook" / "Atlas" / "Collection" headings) against
 * the card list. Returns { avatar, mainboard, sideboard, unknown: [line] }.
 * Cards keep the catalog's details; Avatars found anywhere become the Avatar.
 */
export function parseDeckText(text, allCards) {
  const index = new Map((allCards || []).map((c) => [normName(c.name), c]))
  const result = { avatar: null, mainboard: [], sideboard: [], unknown: [] }
  let section = 'mainboard'

  const add = (list, card, n) => {
    const existing = list.find((c) => c.name === card.name)
    if (existing) existing.quantity = (existing.quantity || 1) + n
    else list.push({ ...card, quantity: n })
  }

  for (const raw of (text || '').split(/\r?\n/)) {
    const line = raw.trim().replace(/^[-*•]\s*/, '')
    if (!line || line.startsWith('#') || line.startsWith('//')) continue
    const heading = line.match(HEADING)
    if (heading) {
      section = HEADING_SECTION[heading[1].toLowerCase()] || 'sideboard'
      continue
    }
    const m = line.match(/^(\d+)\s*x?\s+(.+)$/i)
    const n = m ? parseInt(m[1], 10) : 1
    const name = (m ? m[2] : line).replace(/\s*\(.*\)\s*$/, '').trim()
    const card = index.get(normName(name))
    if (!card || n < 1) {
      result.unknown.push(raw.trim())
      continue
    }
    if (isAvatar(card) || section === 'avatar') {
      if (isAvatar(card)) result.avatar = { ...card, quantity: 1 }
      else add(result.mainboard, card, n)
      continue
    }
    add(section === 'sideboard' ? result.sideboard : result.mainboard, card, n)
  }
  return result
}

/**
 * Curiosa bulk format: one "qty Name" per line, Avatar first, then Spellbook
 * and Atlas. The Collection is left out, like the old Export List button.
 */
export function buildDeckText({ avatar, mainboard }) {
  const { spellbook, atlas } = splitMainboard(mainboard)
  const out = []
  if (avatar) out.push(`1 ${avatar.name}`)
  for (const c of [...spellbook, ...atlas]) out.push(`${qty(c)} ${c.name}`)
  return out.join('\n')
}
