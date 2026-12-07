import { useRef } from 'react'

// Card list helpers for the player deck stats page (pages/DeckStats.jsx).
export const TCGPLAYER_IMPACT_LINK = 'https://partner.tcgplayer.com/c/5746741/1780961/21018'
export const CARD_TYPE_ORDER = ['Minion', 'Magic', 'Artifact', 'Aura', 'Site', 'Other']

export function buildTcgPlayerUrl(cards) {
  if (!cards?.length) return null
  const cardList = cards.map((c) => `${c.quantity || 1} ${c.name}`).join('||')
  const massEntryUrl =
    'https://www.tcgplayer.com/massentry?productline=Sorcery+Contested+Realm&c=' +
    encodeURIComponent(cardList)
  return TCGPLAYER_IMPACT_LINK + '?u=' + encodeURIComponent(massEntryUrl)
}

export function collectAllCards(deck) {
  const all = []
  for (const section of ['spellbook', 'atlas', 'sideboard']) {
    if (deck[section]) all.push(...deck[section])
  }
  return all
}

function getManaCost(card) {
  return card.threshold || card.cost || card.mana || card.mana_cost || 0
}

function getCardType(card) {
  const type = (card.type || '').toLowerCase()
  if (type.includes('minion')) return 'Minion'
  if (type.includes('magic')) return 'Magic'
  if (type.includes('artifact')) return 'Artifact'
  if (type.includes('aura')) return 'Aura'
  if (type.includes('site')) return 'Site'
  return 'Other'
}

export function groupByType(cards) {
  const groups = {}
  CARD_TYPE_ORDER.forEach((t) => { groups[t] = [] })
  cards.forEach((card) => {
    const type = getCardType(card)
    if (!groups[type]) groups[type] = []
    groups[type].push(card)
  })
  for (const type of Object.keys(groups)) {
    groups[type].sort((a, b) => getManaCost(a) - getManaCost(b))
  }
  return groups
}

function CardItem({ card, onHover, onLeave }) {
  const ref = useRef(null)
  const qty = card.quantity || 1
  const cost = getManaCost(card)
  return (
    <li
      ref={ref}
      className="flex items-center gap-2 text-sm hover:bg-bg-raised rounded px-2 py-1.5 transition-colors"
      style={{ cursor: card.image ? 'pointer' : 'default' }}
      onMouseEnter={() => {
        if (card.image && ref.current) onHover(card.image, ref.current.getBoundingClientRect())
      }}
      onMouseLeave={onLeave}
    >
      <span className="text-text-muted w-5 text-right">{qty}x</span>
      <span className="text-text-primary flex-1">{card.name}</span>
      {cost > 0 && <span className="text-xs text-text-muted bg-bg-raised px-1.5 py-0.5 rounded">{cost}</span>}
    </li>
  )
}

export function CardSection({ title, cards, onHover, onLeave }) {
  if (!cards?.length) return null
  const totalQty = cards.reduce((sum, c) => sum + (c.quantity || 1), 0)
  return (
    <div className="bg-bg-surface border border-border rounded-lg p-4">
      <h3 className="text-sm font-semibold text-text-muted mb-2 uppercase tracking-wider">
        {title} ({totalQty})
      </h3>
      <ul className="space-y-0.5">
        {cards.map((card, i) => (
          <CardItem key={`${card.name}-${i}`} card={card} onHover={onHover} onLeave={onLeave} />
        ))}
      </ul>
    </div>
  )
}
