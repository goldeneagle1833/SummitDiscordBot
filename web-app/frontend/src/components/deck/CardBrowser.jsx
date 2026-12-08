import { useMemo, useState } from 'react'
import { ThresholdIcons, cardType, cardCost } from './DeckList'
import { QtyStepper } from './deckEdit'

/*
 * Deck builder "Add cards" tab: every card, searchable, with − / + under each.
 * Counts show how many copies are already in the deck.
 */

const TYPES = ['All', 'Avatar', 'Minion', 'Magic', 'Artifact', 'Aura', 'Site']
const ELEMENTS = [['air', 'Air'], ['earth', 'Earth'], ['fire', 'Fire'], ['water', 'Water']]
const PAGE = 60

function typeOf(card) {
  if (/avatar/i.test(card.type || '')) return 'Avatar'
  return cardType(card)
}

export default function CardBrowser({ allCards, loading, countOf, onAdd, onRemove, avatarName = '', onSetAvatar = null }) {
  const [q, setQ] = useState('')
  const [type, setType] = useState('All')
  const [els, setEls] = useState([])
  const [limit, setLimit] = useState(PAGE)

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return (allCards || []).filter((c) => {
      if (needle && !(c.name || '').toLowerCase().includes(needle) && !(c.rules_text || '').toLowerCase().includes(needle)) return false
      if (type !== 'All' && typeOf(c) !== type) return false
      if (els.length) {
        const th = c.thresholds || {}
        const text = String(c.elements || '').toLowerCase()
        // Any of the picked elements (Earth + Air = Earth cards, Air cards and both)
        if (!els.some((el) => (th[el] || 0) > 0 || text.includes(el))) return false
      }
      return true
    }).sort((a, b) => cardCost(a) - cardCost(b) || (a.name || '').localeCompare(b.name || ''))
  }, [allCards, q, type, els])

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
        <p className="text-xs text-text-muted">{loading ? 'Loading cards…' : `${shown.length} cards`}</p>
      </div>
      <div className="grid grid-cols-3 sm:grid-cols-4 xl:grid-cols-5 gap-3">
        {shown.slice(0, limit).map((card) => {
          const avatar = onSetAvatar && typeOf(card) === 'Avatar'
          const isCurrent = avatar && card.name === avatarName
          const n = avatar ? (isCurrent ? 1 : 0) : countOf(card)
          return (
            <div key={card.name} className="min-w-0">
              <div className="relative">
                {card.image ? (
                  <img src={`/card-images/${card.image}`} alt={card.name} loading="lazy"
                    className={`w-full rounded ${n ? 'ring-2 ring-secondary' : ''}`} />
                ) : (
                  <div className="w-full rounded border border-dashed border-border bg-bg-raised flex items-center justify-center p-2 text-[11px] text-text-muted text-center" style={{ aspectRatio: '5 / 7' }}>
                    {card.name}
                  </div>
                )}
              </div>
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
                <QtyStepper name={card.name} count={n} onAdd={() => onAdd(card, 'main')} onRemove={() => onRemove(card, 'main')}
                  className="w-full justify-center mt-1" />
              )}
            </div>
          )
        })}
      </div>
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
