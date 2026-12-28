/*
 * Constructed deck rules for the deck builder's legal / not legal badge.
 * Copies per card (spellbook + atlas + collection together) by rarity:
 * Ordinary 4, Exceptional 3, Elite 2, Unique 1 (fewer is fine).
 * Minimum sizes: 60 spellbook, 30 atlas, 10 collection (more is fine).
 */

export const COPY_LIMITS = { ordinary: 4, exceptional: 3, elite: 2, unique: 1 }
export const MIN_SIZES = { spellbook: 60, atlas: 30, collection: 10 }

const qtyOf = (c) => Number(c?.qty ?? c?.quantity) || 0
const isSite = (c) => /site/i.test(c?.type || '')

/**
 * cards: spellbook + atlas rows; sideboard: collection rows.
 * rarityOf(name): the card's rarity when the row itself doesn't carry one.
 * Returns { legal, problems: [text], totals }.
 */
export function checkLegality(cards = [], sideboard = [], rarityOf = () => '') {
  const totals = { spellbook: 0, atlas: 0, collection: 0 }
  const copies = new Map()
  for (const c of cards) {
    const n = qtyOf(c)
    if (isSite(c)) totals.atlas += n
    else totals.spellbook += n
    copies.set(c.name, (copies.get(c.name) || { n: 0, card: c }))
    copies.get(c.name).n += n
  }
  for (const c of sideboard) {
    const n = qtyOf(c)
    totals.collection += n
    copies.set(c.name, (copies.get(c.name) || { n: 0, card: c }))
    copies.get(c.name).n += n
  }

  const problems = []
  if (totals.spellbook < MIN_SIZES.spellbook) problems.push(`Spellbook needs ${MIN_SIZES.spellbook}+ cards (has ${totals.spellbook})`)
  if (totals.atlas < MIN_SIZES.atlas) problems.push(`Atlas needs ${MIN_SIZES.atlas}+ sites (has ${totals.atlas})`)
  if (totals.collection < MIN_SIZES.collection) problems.push(`Collection needs ${MIN_SIZES.collection}+ cards (has ${totals.collection})`)

  for (const [name, { n, card }] of copies) {
    const rarity = String(card.rarity || rarityOf(name) || '').toLowerCase()
    const limit = COPY_LIMITS[rarity]
    if (limit && n > limit) {
      problems.push(`${name}: ${n} copies, ${rarity.charAt(0).toUpperCase() + rarity.slice(1)} max ${limit}`)
    }
  }
  return { legal: problems.length === 0, problems, totals }
}

/** Plain-text deck list (Avatar, Spellbook, Atlas, Collection) for export. */
export function deckListText({ name = '', avatarName = '', cards = [], sideboard = [] }) {
  const line = (c) => `${qtyOf(c)} ${c.name}`
  const spells = cards.filter((c) => !isSite(c))
  const sites = cards.filter(isSite)
  const parts = []
  if (name) parts.push(name, '')
  if (avatarName) parts.push('Avatar', `1 ${avatarName}`, '')
  if (spells.length) parts.push('Spellbook', ...spells.map(line), '')
  if (sites.length) parts.push('Atlas', ...sites.map(line), '')
  if (sideboard.length) parts.push('Collection', ...sideboard.map(line), '')
  return parts.join('\n').trim() + '\n'
}
