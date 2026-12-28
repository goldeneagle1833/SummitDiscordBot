import { useRef } from 'react'
import { QtyButtons, useDeckEdit } from './deckEdit'

/*
 * Read-only deck list laid out for easy reading: SPELLBOOK / ATLAS /
 * COLLECTION sections with totals, cards grouped by type (Atlas by element),
 * and one clean row per card: quantity, name, threshold icons, cost.
 */

const SPELL_TYPES = ['Minion', 'Magic', 'Artifact', 'Aura', 'Other']
const ELEMENT_ORDER = ['air', 'earth', 'fire', 'water']
const ELEMENT_LABEL = { air: 'Air', earth: 'Earth', fire: 'Fire', water: 'Water' }
const ELEMENT_FILE = { air: 'wind.png', earth: 'earth.png', fire: 'fire.png', water: 'water.png' }

export function cardType(card) {
  const t = (card.type || '').toLowerCase()
  if (t.includes('minion')) return 'Minion'
  if (t.includes('magic')) return 'Magic'
  if (t.includes('artifact')) return 'Artifact'
  if (t.includes('aura')) return 'Aura'
  if (t.includes('site')) return 'Site'
  return 'Other'
}

export function cardCost(card) {
  const c = card.cost ?? card.threshold ?? card.mana
  return typeof c === 'number' ? c : Number(c) || 0
}

const qtyOf = (card) => Number(card.qty) || 0
const sumQty = (cards) => cards.reduce((n, c) => n + qtyOf(c), 0)
const byCostThenName = (a, b) => cardCost(a) - cardCost(b) || (a.name || '').localeCompare(b.name || '')

/** Elements a site belongs to, from its threshold first, else its elements text. */
function siteElements(card) {
  const th = card.thresholds || {}
  const fromThreshold = ELEMENT_ORDER.filter((el) => th[el] > 0)
  if (fromThreshold.length) return fromThreshold
  const text = String(card.elements || '').toLowerCase()
  return ELEMENT_ORDER.filter((el) => text.includes(el))
}

/** Highest threshold of each element any card in the deck asks for. */
export function deckThreshold(cards) {
  const max = { air: 0, earth: 0, fire: 0, water: 0 }
  for (const card of cards || []) {
    if (cardType(card) === 'Site') continue
    const th = card.thresholds || {}
    for (const el of ELEMENT_ORDER) max[el] = Math.max(max[el], Number(th[el]) || 0)
  }
  return max
}

export function splitDeck(cards) {
  const spellbook = []
  const atlas = []
  for (const card of cards || []) (cardType(card) === 'Site' ? atlas : spellbook).push(card)
  return { spellbook, atlas }
}

export function ThresholdIcons({ thresholds, size = 'w-3.5 h-3.5' }) {
  if (!thresholds) return null
  const icons = []
  for (const el of ELEMENT_ORDER) {
    const n = Math.min(Number(thresholds[el]) || 0, 6)
    for (let i = 0; i < n; i++) {
      icons.push(
        <img key={`${el}${i}`} src={`/static/images/elements/${ELEMENT_FILE[el]}`} alt={ELEMENT_LABEL[el]}
          title={ELEMENT_LABEL[el]} className={size} loading="lazy" />,
      )
    }
  }
  if (!icons.length) return null
  return <span className="inline-flex items-center gap-0.5 shrink-0">{icons}</span>
}

function CardLine({ card, showCost, section, onHover, onLeave }) {
  const ref = useRef(null)
  const cost = cardCost(card)
  const editing = Boolean(useDeckEdit())
  return (
    <li
      ref={ref}
      className="flex items-center gap-3 px-2 py-1.5 border-b border-border/60 last:border-b-0 hover:bg-bg-raised/70 transition-colors"
      style={{ cursor: card.image ? 'pointer' : 'default' }}
      onMouseEnter={() => {
        if (card.image && ref.current) onHover?.(card.image, ref.current.getBoundingClientRect())
      }}
      onMouseLeave={onLeave}
    >
      {editing ? (
        <QtyButtons card={card} section={section} />
      ) : (
        <span className="w-5 text-right text-sm tabular-nums text-text-muted shrink-0">{card.qty}</span>
      )}
      <span className="flex-1 min-w-0 truncate text-[15px] text-text-primary">{card.name}</span>
      <ThresholdIcons thresholds={card.thresholds} />
      {showCost && (
        <span
          className="w-6 h-6 shrink-0 rounded-full border border-secondary/50 text-secondary text-xs font-semibold tabular-nums flex items-center justify-center"
          title="Mana cost"
        >
          {cost}
        </span>
      )}
    </li>
  )
}

function Group({ label, cards, showCost, section, onHover, onLeave }) {
  return (
    <div className="break-inside-avoid mb-5">
      <div className="flex items-center gap-3 mb-1 px-2">
        <span className="text-[11px] uppercase tracking-[0.2em] text-text-muted font-semibold">{label}</span>
        <span className="flex-1 h-px bg-border" />
        <span className="text-[11px] tabular-nums text-text-muted">{sumQty(cards)}</span>
      </div>
      <ul className="bg-bg-surface/60 rounded-lg border border-border/60">
        {cards.map((card) => (
          <CardLine key={card.name} card={card} showCost={showCost} section={section} onHover={onHover} onLeave={onLeave} />
        ))}
      </ul>
    </div>
  )
}

function Section({ title, total, groups, showCost, section = 'main', narrow = false, onHover, onLeave }) {
  if (!groups.length) return null
  return (
    <section className="mb-6">
      <div className="flex items-center gap-3 mb-3">
        <h3 className="font-display text-lg sm:text-xl uppercase tracking-[0.25em] text-secondary" data-pill={title}>{title}</h3>
        <span className="flex-1 h-px bg-secondary/30" />
        <span className="text-sm tabular-nums text-secondary font-semibold">{total}</span>
      </div>
      <div className={narrow ? '' : 'md:columns-2 md:gap-6'}>
        {groups.map((g) => (
          <Group key={g.key} label={g.label} cards={g.cards} showCost={showCost} section={section} onHover={onHover} onLeave={onLeave} />
        ))}
      </div>
    </section>
  )
}

function spellbookGroups(cards) {
  const buckets = Object.fromEntries(SPELL_TYPES.map((t) => [t, []]))
  for (const card of cards) (buckets[cardType(card)] || buckets.Other).push(card)
  return SPELL_TYPES.filter((t) => buckets[t].length).map((t) => ({
    key: t,
    label: t === 'Magic' ? 'Magics' : t === 'Other' ? 'Other' : `${t}s`,
    cards: [...buckets[t]].sort(byCostThenName),
  }))
}

function atlasGroups(cards) {
  const buckets = new Map()
  for (const card of cards) {
    const els = siteElements(card)
    const key = els.length ? els.join('+') : 'none'
    if (!buckets.has(key)) buckets.set(key, [])
    buckets.get(key).push(card)
  }
  const rank = (key) => (key === 'none' ? 99 : key.split('+').length * 10 + ELEMENT_ORDER.indexOf(key.split('+')[0]))
  return [...buckets.keys()].sort((a, b) => rank(a) - rank(b)).map((key) => ({
    key,
    label: key === 'none' ? 'Other sites' : key.split('+').map((el) => ELEMENT_LABEL[el]).join(' / '),
    cards: [...buckets.get(key)].sort((a, b) => (a.name || '').localeCompare(b.name || '')),
  }))
}

function collectionGroups(cards) {
  if (!cards?.length) return []
  return [{ key: 'collection', label: 'Cards', cards: [...cards].sort(byCostThenName) }]
}

/** narrow: one column (the builder's side list). */
export default function DeckList({ cards, sideboard, onHover, onLeave, narrow = false }) {
  const { spellbook, atlas } = splitDeck(cards)
  return (
    <div data-testid="deck-list">
      <Section title="Spellbook" total={sumQty(spellbook)} groups={spellbookGroups(spellbook)} showCost narrow={narrow} onHover={onHover} onLeave={onLeave} />
      <Section title="Atlas" total={sumQty(atlas)} groups={atlasGroups(atlas)} narrow={narrow} onHover={onHover} onLeave={onLeave} />
      <Section title="Collection" total={sumQty(sideboard || [])} groups={collectionGroups(sideboard)} showCost section="collection" narrow={narrow} onHover={onHover} onLeave={onLeave} />
    </div>
  )
}
