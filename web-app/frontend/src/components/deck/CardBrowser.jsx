import { useMemo, useState } from 'react'
import { ThresholdIcons, cardType, cardCost } from './DeckList'
import { QtyStepper } from './deckEdit'
import { COPY_LIMITS } from '../../utils/deckLegality'

/*
 * Deck builder "Add cards" tab: every card, searchable, with − / + under each.
 * Counts show how many copies are already in the deck.
 */

const TYPES = ['All', 'Avatar', 'Minion', 'Magic', 'Artifact', 'Aura', 'Site']
const ELEMENTS = [['air', 'Air'], ['earth', 'Earth'], ['fire', 'Fire'], ['water', 'Water']]
const PAGE = 60

// Rarity order, lowest to highest. Cards with no rarity (some Avatars) sort last.
export const RARITY_RANK = { ordinary: 1, exceptional: 2, elite: 3, unique: 4 }
const rarityRank = (card) => RARITY_RANK[String(card?.rarity || '').toLowerCase()] || 0

export const SORTS = [
  ['cost', 'Cost'],
  ['name', 'Name'],
  ['rarity-high', 'Rarity: Unique first'],
  ['rarity-low', 'Rarity: Ordinary first'],
]

const byName = (a, b) => (a.name || '').localeCompare(b.name || '')
const byCost = (a, b) => cardCost(a) - cardCost(b) || byName(a, b)

/** Sort function for a sort key. Rarity ties fall back to cost, then name. */
export function sortCards(cards, sort) {
  const list = [...cards]
  if (sort === 'name') return list.sort(byName)
  if (sort === 'rarity-high' || sort === 'rarity-low') {
    const dir = sort === 'rarity-high' ? -1 : 1
    return list.sort((a, b) => {
      const ra = rarityRank(a); const rb = rarityRank(b)
      if (ra !== rb) {
        if (!ra) return 1 // no rarity always last
        if (!rb) return -1
        return dir * (ra - rb)
      }
      return byCost(a, b)
    })
  }
  return list.sort(byCost)
}

function typeOf(card) {
  if (/avatar/i.test(card.type || '')) return 'Avatar'
  return cardType(card)
}

const GOLD = '#ffd700'
const BLUE = '#58a6ff'

// Where a card is: gold = in the deck, blue = in the Collection, both = both.
export function outlineKind(inDeck, inColl) {
  if (inDeck > 0 && inColl > 0) return 'both'
  if (inColl > 0) return 'collection'
  if (inDeck > 0) return 'deck'
  return 'none'
}

/** Max copies of a card by rarity (Ordinary 4, Exceptional 3, Elite 2, Unique 1). */
export function copyLimit(card) {
  return COPY_LIMITS[String(card?.rarity || '').toLowerCase()] || COPY_LIMITS.ordinary
}

/**
 * Bar under each card, one block per copy allowed for its rarity:
 * gold blocks = copies in the deck, blue = copies in the Collection,
 * dim = copies still free, red = copies over the limit.
 */
export function CopyBar({ card, inDeck, inColl }) {
  const max = copyLimit(card)
  const used = inDeck + inColl
  const blocks = Array.from({ length: Math.max(max, used) }, (_, i) =>
    i >= max ? 'over' : i < inDeck ? 'deck' : i < used ? 'collection' : 'free')
  const color = { deck: GOLD, collection: BLUE, over: '#f85149' }
  return (
    <span className="flex gap-0.5 mt-1" data-testid="copy-bar" role="img"
      aria-label={`${card.name}: ${inDeck} in deck, ${inColl} in Collection, ${max} allowed`}>
      {blocks.map((b, i) => (
        <span key={i} data-block={b} className={`h-1 flex-1 rounded-full ${b === 'free' ? 'bg-border' : ''}`}
          style={b === 'free' ? undefined : { background: color[b] }} />
      ))}
    </span>
  )
}

/**
 * A site card turned 90 degrees to the right so it reads landscape.
 * The box keeps a 7:5 shape and the portrait image is rotated inside it.
 */
export function SiteImage({ src, alt, className = '' }) {
  return (
    <span className={`relative block w-full overflow-hidden ${className}`} style={{ aspectRatio: '7 / 5' }} data-testid="site-landscape">
      <img src={src} alt={alt} loading="lazy" className="absolute left-1/2 top-1/2 max-w-none rounded"
        style={{ width: `${(5 / 7) * 100}%`, transform: 'translate(-50%, -50%) rotate(90deg)' }} />
    </span>
  )
}

export default function CardBrowser({ allCards, loading, countOf, collectionCountOf = () => 0, onAdd, onRemove, avatarName = '', onSetAvatar = null }) {
  // A: where + / − go (Deck or Collection). D: tap a card for a panel with both.
  const [target, setTarget] = useState('main')
  const [sheet, setSheet] = useState(null)
  const [q, setQ] = useState('')
  const [type, setType] = useState('All')
  const [els, setEls] = useState([])
  const [limit, setLimit] = useState(PAGE)
  const [sort, setSort] = useState('cost')

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const list = (allCards || []).filter((c) => {
      if (needle && !(c.name || '').toLowerCase().includes(needle) && !(c.rules_text || '').toLowerCase().includes(needle)) return false
      if (type !== 'All' && typeOf(c) !== type) return false
      if (els.length) {
        const th = c.thresholds || {}
        const text = String(c.elements || '').toLowerCase()
        // Any of the picked elements (Earth + Air = Earth cards, Air cards and both)
        if (!els.some((el) => (th[el] || 0) > 0 || text.includes(el))) return false
      }
      return true
    })
    return sortCards(list, sort)
  }, [allCards, q, type, els, sort])

  // Sites turn landscape when they are the only cards showing.
  const sitesOnly = shown.length > 0 && shown.every((c) => typeOf(c) === 'Site')

  const chip = (on) => `px-3 py-1.5 rounded-full border text-xs font-medium transition-colors ${
    on ? 'bg-secondary text-black border-secondary' : 'border-border text-text-muted hover:text-text-primary'}`

  return (
    <div data-testid="card-browser">
      <div className="flex flex-col gap-3 mb-4">
        <input
          type="search"
          value={q}
          onChange={(e) => { setQ(e.target.value); setLimit(PAGE) }}
          placeholder="Search cards by name or rules text"
          className="w-full rounded-lg border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-secondary"
        />
        <div className="flex flex-wrap gap-2">
          {TYPES.map((t) => (
            <button key={t} type="button" className={chip(type === t)} onClick={() => { setType(t); setLimit(PAGE) }}>{t}</button>
          ))}
          <span className="w-px bg-border mx-1" />
          {ELEMENTS.map(([el, label]) => (
            <button key={el} type="button" className={chip(els.includes(el))}
              onClick={() => { setEls((v) => (v.includes(el) ? v.filter((x) => x !== el) : [...v, el])); setLimit(PAGE) }}>
              <span className="inline-flex items-center gap-1"><ThresholdIcons thresholds={{ [el]: 1 }} />{label}</span>
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-3">
            <p className="text-xs text-text-muted">{loading ? 'Loading cards…' : `${shown.length} cards`}</p>
            <label className="inline-flex items-center gap-1.5 text-xs text-text-muted">
              Sort
              <select value={sort} onChange={(e) => { setSort(e.target.value); setLimit(PAGE) }} data-testid="card-sort"
                className="rounded-full border border-border bg-bg-surface px-2 py-1 text-xs text-text-primary focus:outline-none focus:border-secondary">
                {SORTS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
          </div>
          <div role="radiogroup" aria-label="Add cards to" className="inline-flex items-center rounded-full border border-border p-0.5 text-xs" data-testid="add-target">
            <span className="px-2 text-text-muted">Add to</span>
            {[['main', 'Deck'], ['collection', 'Collection']].map(([key, label]) => (
              <button key={key} type="button" role="radio" aria-checked={target === key} onClick={() => setTarget(key)}
                className={`px-3 py-1 rounded-full font-semibold transition-colors ${target === key ? (key === 'main' ? 'bg-secondary text-black' : 'bg-primary text-black') : 'text-text-muted hover:text-text-primary'}`}>
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className={`grid gap-3 ${sitesOnly ? 'grid-cols-2 sm:grid-cols-3 xl:grid-cols-4' : 'grid-cols-3 sm:grid-cols-4 xl:grid-cols-5'}`}>
        {shown.slice(0, limit).map((card) => {
          const avatar = onSetAvatar && typeOf(card) === 'Avatar'
          const isCurrent = avatar && card.name === avatarName
          const inDeck = countOf(card)
          const inColl = collectionCountOf(card)
          const n = avatar ? (isCurrent ? 1 : 0) : target === 'collection' ? inColl : inDeck
          const kind = outlineKind(avatar ? (isCurrent ? 1 : 0) : inDeck, avatar ? 0 : inColl)
          return (
            <div key={card.name} className="min-w-0">
              <div className="relative">
                {card.image ? (
                  <button type="button" onClick={() => !avatar && setSheet(card)} aria-label={`Details for ${card.name}`} className="block w-full">
                    <span className="relative block" data-testid="card-outline" data-outline={kind}>
                      {sitesOnly
                        ? <SiteImage src={`/card-images/${card.image}`} alt={card.name} />
                        : <img src={`/card-images/${card.image}`} alt={card.name} loading="lazy" className="block w-full rounded" />}
                    </span>
                  </button>
                ) : (
                  <div className="w-full rounded border border-dashed border-border bg-bg-raised flex items-center justify-center p-2 text-[11px] text-text-muted text-center" style={{ aspectRatio: '5 / 7' }}>
                    {card.name}
                  </div>
                )}
              </div>
              {avatar ? <span className="block h-1 mt-1" aria-hidden="true" /> : <CopyBar card={card} inDeck={inDeck} inColl={inColl} />}
              <p className="text-xs text-text-muted text-center mt-1 truncate">{card.name}</p>
              {avatar ? (
                <div className="flex justify-center mt-1">
                  <button
                    type="button"
                    onClick={() => onSetAvatar(isCurrent ? null : card)}
                    aria-pressed={isCurrent}
                    aria-label={isCurrent ? `${card.name} is your Avatar` : `Set ${card.name} as your Avatar`}
                    className={`h-7 px-3 rounded-full border bg-transparent text-xs font-medium transition ${
                      isCurrent ? 'border-secondary text-secondary' : 'border-text-muted/40 text-text-primary hover:border-secondary hover:text-secondary'}`}
                  >
                    {isCurrent ? '✓ Avatar' : 'Set'}
                  </button>
                </div>
              ) : (
                <QtyStepper name={card.name} count={n} onAdd={() => onAdd(card, target)} onRemove={() => onRemove(card, target)}
                  className="w-full justify-center mt-1" />
              )}
            </div>
          )
        })}
      </div>
      {sheet && (
        <CardSheet
          card={sheet}
          deck={countOf(sheet)}
          coll={collectionCountOf(sheet)}
          onAdd={onAdd}
          onRemove={onRemove}
          onClose={() => setSheet(null)}
        />
      )}
      {shown.length > limit && (
        <div className="text-center mt-4">
          <button type="button" onClick={() => setLimit((l) => l + PAGE)}
            className="text-sm px-4 py-2 rounded-lg border border-border text-text-muted hover:text-secondary hover:border-secondary">
            Show more cards
          </button>
        </div>
      )}
    </div>
  )
}

/** D: tap a card for a panel with a big image, rules and Deck + Collection steppers. */
function CardSheet({ card, deck, coll, onAdd, onRemove, onClose }) {
  return (
    <div className="fixed inset-0 z-[1100] flex items-end sm:items-center justify-center bg-black/70 p-0 sm:p-6" onClick={onClose} role="dialog" aria-modal="true" aria-label={card.name}>
      <div className="w-full sm:max-w-2xl bg-bg-surface border border-border rounded-t-2xl sm:rounded-2xl p-4 sm:p-6 flex flex-col sm:flex-row gap-5" onClick={(e) => e.stopPropagation()} data-testid="card-sheet">
        {card.image && (typeOf(card) === 'Site'
          ? <SiteImage src={`/card-images/${card.image}`} alt={card.name} className="max-w-xs sm:w-80 mx-auto sm:mx-0 shrink-0 self-center rounded-lg shadow-lg" />
          : <img src={`/card-images/${card.image}`} alt={card.name} className="w-48 sm:w-64 mx-auto sm:mx-0 rounded-lg shadow-lg shrink-0" />)}
        <div className="flex-1 min-w-0 flex flex-col gap-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 className="font-display text-2xl text-text-primary">{card.name}</h3>
              <p className="text-xs text-text-muted">{[card.rarity, card.type, card.sub_types].filter(Boolean).join(' · ')}</p>
            </div>
            <button type="button" onClick={onClose} aria-label="Close" className="text-text-muted hover:text-text-primary text-xl leading-none">×</button>
          </div>
          {card.rules_text && <p className="text-sm text-text-primary whitespace-pre-line">{card.rules_text}</p>}
          <div className="mt-auto grid grid-cols-2 gap-3">
            <div className="rounded-xl border border-secondary/50 p-3 text-center">
              <div className="text-[11px] uppercase tracking-[0.2em] text-secondary mb-2">Deck</div>
              <QtyStepper name={card.name} count={deck} onAdd={() => onAdd(card, 'main')} onRemove={() => onRemove(card, 'main')} className="justify-center" />
            </div>
            <div className="rounded-xl border border-primary/50 p-3 text-center">
              <div className="text-[11px] uppercase tracking-[0.2em] text-primary mb-2">Collection</div>
              <QtyStepper name={card.name} count={coll} onAdd={() => onAdd(card, 'collection')} onRemove={() => onRemove(card, 'collection')} className="justify-center" />
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
