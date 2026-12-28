import { useState, useMemo, useCallback, useRef, useEffect } from 'react'
import PsoDeckBuilderLink from '@/components/deck/PsoDeckBuilderLink'
import { fetchDeckFromUrl, fetchDeckFromSearch, fetchAllCards, saveNewDeck, updateSavedDeck, listMyDecks, loadSavedDeck, deleteSavedDeck } from '@/api/deckBuilder'
import { useAuth } from '@/context/AuthContext'
import Spinner from '@/components/ui/Spinner'
import DeckDisplay from '@/components/deck/DeckDisplay'
import DeckSearchInput from '@/components/deck/DeckSearchInput'
import FourCoresDecksPanel, { useFourCoresAccount } from '@/components/deck/FourCoresDecksPanel'

// ─── Constants ───────────────────────────────────────────────────────────────

const CARD_TYPE_ORDER = ['Avatar', 'Minion', 'Magic', 'Artifact', 'Aura', 'Site']
const ELEMENTS = ['Air', 'Earth', 'Fire', 'Water']
const RARITIES = ['Ordinary', 'Exceptional', 'Elite', 'Unique']

const GROUP_OPTIONS = [
  { value: 'type', label: 'Type' },
  { value: 'cost', label: 'Mana Cost' },
  { value: 'element', label: 'Element' },
  { value: 'rarity', label: 'Rarity' },
  { value: 'subtype', label: 'Sub-Type' },
  { value: 'set', label: 'Set' },
  { value: 'tag', label: 'Custom Tag' },
  { value: 'flat', label: 'All Cards' },
]

const SORT_OPTIONS = [
  { value: 'name', label: 'Name' },
  { value: 'cost', label: 'Mana Cost' },
  { value: 'type', label: 'Type' },
  { value: 'element', label: 'Element' },
  { value: 'rarity', label: 'Rarity' },
  { value: 'attack', label: 'Attack' },
  { value: 'defence', label: 'Defense' },
  { value: 'quantity', label: 'Quantity' },
]

const LAYOUT_MODES = [
  { value: 'grid', label: 'Grid' },
  { value: 'list', label: 'List' },
  { value: 'pile', label: 'Pile' },
  { value: 'sandbox', label: 'Sandbox' },
]

const TYPE_COLORS = {
  Avatar: '#f59e0b',
  Minion: '#ef4444',
  Magic: '#3b82f6',
  Artifact: '#a855f7',
  Aura: '#eab308',
  Site: '#22c55e',
}

const ELEMENT_COLORS = {
  Earth: '#a16207',
  Fire: '#dc2626',
  Water: '#2563eb',
  Air: '#7dd3fc',
}

const RARITY_COLORS = {
  Ordinary: '#9ca3af',
  Exceptional: '#22c55e',
  Elite: '#3b82f6',
  Unique: '#eab308',
}

const TCGPLAYER_IMPACT_LINK = 'https://partner.tcgplayer.com/c/5746741/1780961/21018'

function buildTcgPlayerUrl(cards) {
  if (!cards?.length) return null
  const cardList = cards.map((c) => `${c.quantity || 1} ${c.name}`).join('||')
  const massEntryUrl =
    'https://www.tcgplayer.com/massentry?productline=Sorcery+Contested+Realm&c=' +
    encodeURIComponent(cardList)
  return TCGPLAYER_IMPACT_LINK + '?u=' + encodeURIComponent(massEntryUrl)
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

function getCardType(card) {
  const type = (card.type || '').toLowerCase()
  if (type.includes('avatar')) return 'Avatar'
  if (type.includes('minion')) return 'Minion'
  if (type.includes('magic')) return 'Magic'
  if (type.includes('artifact')) return 'Artifact'
  if (type.includes('aura')) return 'Aura'
  if (type.includes('site')) return 'Site'
  return 'Other'
}

function getManaCost(card) {
  return card.cost ?? card.threshold ?? card.mana_cost ?? 0
}

function getCardElements(card) {
  const el = card.elements || 'None'
  if (el === 'None' || !el) return []
  return el.split(',').map((e) => e.trim()).filter(Boolean)
}

function cardMatchesFilter(card, filters) {
  // Text search
  if (filters.textSearch) {
    const q = filters.textSearch.toLowerCase()
    const searchable = [
      card.name, card.rules_text, card.flavor_text, card.artist,
      card.sub_types, card.type_text,
    ].filter(Boolean).join(' ').toLowerCase()
    if (!searchable.includes(q)) return false
  }

  // Type filter
  if (filters.type && filters.type !== 'Any') {
    if (getCardType(card) !== filters.type) return false
  }

  // Rarity filter
  if (filters.rarities?.length) {
    if (!filters.rarities.includes(card.rarity)) return false
  }

  // Mana cost
  if (filters.costOp && filters.costValue !== '') {
    const cost = getManaCost(card)
    const val = Number(filters.costValue)
    if (filters.costOp === 'eq' && cost !== val) return false
    if (filters.costOp === 'lte' && cost > val) return false
    if (filters.costOp === 'gte' && cost < val) return false
  }

  // Include elements
  if (filters.includeElements?.length) {
    const cardEls = getCardElements(card)
    if (!filters.includeElements.some((el) => cardEls.includes(el))) return false
  }

  // Exclude elements
  if (filters.excludeElements?.length) {
    const cardEls = getCardElements(card)
    if (filters.excludeElements.some((el) => cardEls.includes(el))) return false
  }

  // Threshold filters
  for (const el of ['air', 'earth', 'fire', 'water']) {
    const key = `${el}ThresholdOp`
    const valKey = `${el}ThresholdValue`
    if (filters[key] && filters[valKey] !== '') {
      const threshold = card[`${el}_threshold`] ?? 0
      const val = Number(filters[valKey])
      if (filters[key] === 'eq' && threshold !== val) return false
      if (filters[key] === 'lte' && threshold > val) return false
      if (filters[key] === 'gte' && threshold < val) return false
    }
  }

  // Attack
  if (filters.attackOp && filters.attackValue !== '') {
    const atk = card.attack ?? -1
    const val = Number(filters.attackValue)
    if (filters.attackOp === 'eq' && atk !== val) return false
    if (filters.attackOp === 'lte' && atk > val) return false
    if (filters.attackOp === 'gte' && atk < val) return false
  }

  // Defense
  if (filters.defenceOp && filters.defenceValue !== '') {
    const def = card.defence ?? -1
    const val = Number(filters.defenceValue)
    if (filters.defenceOp === 'eq' && def !== val) return false
    if (filters.defenceOp === 'lte' && def > val) return false
    if (filters.defenceOp === 'gte' && def < val) return false
  }

  // Avatar Life
  if (filters.lifeOp && filters.lifeValue !== '') {
    const life = card.life ?? -1
    const val = Number(filters.lifeValue)
    if (filters.lifeOp === 'eq' && life !== val) return false
    if (filters.lifeOp === 'lte' && life > val) return false
    if (filters.lifeOp === 'gte' && life < val) return false
  }

  // Sub-type
  if (filters.subType) {
    const st = (card.sub_types || '').toLowerCase()
    if (!st.includes(filters.subType.toLowerCase())) return false
  }

  // Set
  if (filters.set) {
    const sets = (card.all_sets || []).map((s) => s.toLowerCase())
    if (!sets.some((s) => s.includes(filters.set.toLowerCase()))) return false
  }

  // Artist
  if (filters.artist) {
    if (!(card.artist || '').toLowerCase().includes(filters.artist.toLowerCase())) return false
  }

  // Keywords (in rules text)
  if (filters.keywords) {
    const rt = (card.rules_text || '').toLowerCase()
    if (!rt.includes(filters.keywords.toLowerCase())) return false
  }

  return true
}

function sortCards(cards, sortBy, sortDir) {
  const dir = sortDir === 'desc' ? -1 : 1
  return [...cards].sort((a, b) => {
    let va, vb
    switch (sortBy) {
      case 'name':
        return dir * (a.name || '').localeCompare(b.name || '')
      case 'cost':
        return dir * (getManaCost(a) - getManaCost(b)) || (a.name || '').localeCompare(b.name || '')
      case 'type':
        va = CARD_TYPE_ORDER.indexOf(getCardType(a))
        vb = CARD_TYPE_ORDER.indexOf(getCardType(b))
        return dir * (va - vb) || (a.name || '').localeCompare(b.name || '')
      case 'element':
        va = getCardElements(a).join(',')
        vb = getCardElements(b).join(',')
        return dir * va.localeCompare(vb) || (a.name || '').localeCompare(b.name || '')
      case 'rarity':
        va = RARITIES.indexOf(a.rarity || '')
        vb = RARITIES.indexOf(b.rarity || '')
        return dir * (va - vb) || (a.name || '').localeCompare(b.name || '')
      case 'attack':
        return dir * ((a.attack ?? -1) - (b.attack ?? -1)) || (a.name || '').localeCompare(b.name || '')
      case 'defence':
        return dir * ((a.defence ?? -1) - (b.defence ?? -1)) || (a.name || '').localeCompare(b.name || '')
      case 'quantity':
        return dir * ((a.quantity || 1) - (b.quantity || 1)) || (a.name || '').localeCompare(b.name || '')
      default:
        return 0
    }
  })
}

function groupCards(cards, groupBy, cardTags) {
  if (groupBy === 'flat') {
    return [{ key: 'all', label: `All Cards`, cards }]
  }

  const groups = {}

  if (groupBy === 'tag') {
    // Group by custom tags
    cards.forEach((card) => {
      const tags = cardTags[card.name] || ['Untagged']
      tags.forEach((tag) => {
        if (!groups[tag]) groups[tag] = []
        groups[tag].push(card)
      })
    })
    return Object.keys(groups).sort().map((tag) => ({
      key: `tag-${tag}`,
      label: tag,
      cards: groups[tag],
    }))
  }

  cards.forEach((card) => {
    let key
    switch (groupBy) {
      case 'type':
        key = getCardType(card)
        break
      case 'cost':
        key = String(getManaCost(card))
        break
      case 'element': {
        const els = getCardElements(card)
        key = els.length ? els.join('/') : 'Colorless'
        break
      }
      case 'rarity':
        key = card.rarity || 'Unknown'
        break
      case 'subtype':
        key = card.sub_types || 'None'
        break
      case 'set':
        key = card.set || 'Unknown'
        break
      default:
        key = 'Other'
    }
    if (!groups[key]) groups[key] = []
    groups[key].push(card)
  })

  // Sort group keys
  let sortedKeys = Object.keys(groups)
  if (groupBy === 'type') {
    sortedKeys = [...CARD_TYPE_ORDER, 'Other'].filter((t) => groups[t])
  } else if (groupBy === 'cost') {
    sortedKeys.sort((a, b) => Number(a) - Number(b))
  } else if (groupBy === 'rarity') {
    sortedKeys = [...RARITIES, 'Unknown'].filter((r) => groups[r])
  } else {
    sortedKeys.sort()
  }

  return sortedKeys.map((key) => {
    let label = key
    if (groupBy === 'type' && key === 'Site') label = 'Atlas'
    if (groupBy === 'cost') label = `Cost ${key}`
    return { key: `${groupBy}-${key}`, label, cards: groups[key] }
  })
}

// ─── Mana Curve Bar Graph ────────────────────────────────────────────────────

// ─── Filter Panel ────────────────────────────────────────────────────────────

const DEFAULT_FILTERS = {
  textSearch: '',
  type: 'Any',
  rarities: [],
  costOp: '', costValue: '',
  includeElements: [], excludeElements: [],
  airThresholdOp: '', airThresholdValue: '',
  earthThresholdOp: '', earthThresholdValue: '',
  fireThresholdOp: '', fireThresholdValue: '',
  waterThresholdOp: '', waterThresholdValue: '',
  attackOp: '', attackValue: '',
  defenceOp: '', defenceValue: '',
  lifeOp: '', lifeValue: '',
  subType: '',
  set: '',
  artist: '',
  keywords: '',
}

const OP_OPTIONS = [
  { value: '', label: 'Any' },
  { value: 'eq', label: '=' },
  { value: 'lte', label: '<=' },
  { value: 'gte', label: '>=' },
]

function NumericFilter({ label, opKey, valKey, filters, setFilter }) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="text-xs text-text-muted w-20 shrink-0">{label}</span>
      <select
        value={filters[opKey]}
        onChange={(e) => setFilter(opKey, e.target.value)}
        className="bg-bg-elevated border border-border rounded px-1.5 py-1 text-xs w-14"
      >
        {OP_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      {filters[opKey] && (
        <input
          type="number"
          min="0"
          value={filters[valKey]}
          onChange={(e) => setFilter(valKey, e.target.value)}
          className="bg-bg-elevated border border-border rounded px-1.5 py-1 text-xs w-14"
        />
      )}
    </div>
  )
}

function ElementToggle({ elements, selected, onChange, label }) {
  return (
    <div>
      <span className="text-xs text-text-muted block mb-1">{label}</span>
      <div className="flex gap-1">
        {ELEMENTS.map((el) => {
          const active = selected.includes(el)
          return (
            <button
              key={el}
              onClick={() => onChange(active ? selected.filter((e) => e !== el) : [...selected, el])}
              className={`px-2 py-0.5 text-xs rounded-full border transition-colors ${
                active
                  ? 'border-secondary bg-secondary/20 text-secondary'
                  : 'border-border text-text-muted hover:border-secondary/50'
              }`}
            >
              {el}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function FilterPanel({ filters, setFilter, resetFilters, allCards }) {
  const [expanded, setExpanded] = useState(false)

  // Collect unique sub-types and sets for autocomplete
  const { subTypes, sets, artists } = useMemo(() => {
    const st = new Set()
    const s = new Set()
    const a = new Set()
    allCards.forEach((c) => {
      if (c.sub_types) c.sub_types.split(',').forEach((t) => st.add(t.trim()))
      if (c.set) s.add(c.set)
      if (c.artist) a.add(c.artist)
    })
    return { subTypes: [...st].sort(), sets: [...s].sort(), artists: [...a].sort() }
  }, [allCards])

  const hasActiveFilters = Object.keys(DEFAULT_FILTERS).some((k) => {
    const v = filters[k]
    const d = DEFAULT_FILTERS[k]
    if (Array.isArray(v)) return v.length > 0
    return v !== d
  })

  return (
    <div className="bg-bg-surface border border-border rounded-lg">
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center justify-between px-4 py-2.5 text-sm font-medium text-text hover:bg-secondary/5 transition-colors"
      >
        <span className="flex items-center gap-2">
          Filters
          {hasActiveFilters && (
            <span className="w-2 h-2 rounded-full bg-secondary" />
          )}
        </span>
        <svg className={`w-4 h-4 transition-transform ${expanded ? 'rotate-180' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {expanded && (
        <div className="px-4 pb-4 space-y-3 border-t border-border pt-3">
          {/* Text search */}
          <input
            type="text"
            value={filters.textSearch}
            onChange={(e) => setFilter('textSearch', e.target.value)}
            placeholder="Search name, rules text, flavor text, artist..."
            className="w-full bg-bg-elevated border border-border rounded px-3 py-1.5 text-sm"
          />

          {/* Type + Rarity row */}
          <div className="flex flex-wrap gap-4">
            <div>
              <span className="text-xs text-text-muted block mb-1">Type</span>
              <select
                value={filters.type}
                onChange={(e) => setFilter('type', e.target.value)}
                className="bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
              >
                <option value="Any">Any</option>
                {CARD_TYPE_ORDER.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </div>
            <div>
              <span className="text-xs text-text-muted block mb-1">Rarity</span>
              <div className="flex gap-1">
                {RARITIES.map((r) => {
                  const active = filters.rarities.includes(r)
                  return (
                    <button
                      key={r}
                      onClick={() => setFilter('rarities', active ? filters.rarities.filter((x) => x !== r) : [...filters.rarities, r])}
                      className={`px-2 py-0.5 text-xs rounded-full border transition-colors ${
                        active
                          ? 'text-black font-medium'
                          : 'border-border text-text-muted hover:border-secondary/50'
                      }`}
                      style={active ? { backgroundColor: RARITY_COLORS[r], borderColor: RARITY_COLORS[r] } : undefined}
                    >
                      {r}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>

          {/* Elements */}
          <div className="flex flex-wrap gap-4">
            <ElementToggle
              elements={ELEMENTS}
              selected={filters.includeElements}
              onChange={(v) => setFilter('includeElements', v)}
              label="Include Elements"
            />
            <ElementToggle
              elements={ELEMENTS}
              selected={filters.excludeElements}
              onChange={(v) => setFilter('excludeElements', v)}
              label="Exclude Elements"
            />
          </div>

          {/* Numeric filters */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
            <NumericFilter label="Mana Cost" opKey="costOp" valKey="costValue" filters={filters} setFilter={setFilter} />
            <NumericFilter label="Attack" opKey="attackOp" valKey="attackValue" filters={filters} setFilter={setFilter} />
            <NumericFilter label="Defense" opKey="defenceOp" valKey="defenceValue" filters={filters} setFilter={setFilter} />
            <NumericFilter label="Avatar Life" opKey="lifeOp" valKey="lifeValue" filters={filters} setFilter={setFilter} />
            <NumericFilter label="Air Threshold" opKey="airThresholdOp" valKey="airThresholdValue" filters={filters} setFilter={setFilter} />
            <NumericFilter label="Earth Threshold" opKey="earthThresholdOp" valKey="earthThresholdValue" filters={filters} setFilter={setFilter} />
            <NumericFilter label="Fire Threshold" opKey="fireThresholdOp" valKey="fireThresholdValue" filters={filters} setFilter={setFilter} />
            <NumericFilter label="Water Threshold" opKey="waterThresholdOp" valKey="waterThresholdValue" filters={filters} setFilter={setFilter} />
          </div>

          {/* Text field filters */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
            <div>
              <span className="text-xs text-text-muted block mb-1">Sub-Type</span>
              <input
                list="subtypes-list"
                value={filters.subType}
                onChange={(e) => setFilter('subType', e.target.value)}
                className="w-full bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
                placeholder="e.g. Dragon"
              />
              <datalist id="subtypes-list">
                {subTypes.map((st) => <option key={st} value={st} />)}
              </datalist>
            </div>
            <div>
              <span className="text-xs text-text-muted block mb-1">Set / Expansion</span>
              <input
                list="sets-list"
                value={filters.set}
                onChange={(e) => setFilter('set', e.target.value)}
                className="w-full bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
                placeholder="e.g. Arthurian Legends"
              />
              <datalist id="sets-list">
                {sets.map((s) => <option key={s} value={s} />)}
              </datalist>
            </div>
            <div>
              <span className="text-xs text-text-muted block mb-1">Artist</span>
              <input
                list="artists-list"
                value={filters.artist}
                onChange={(e) => setFilter('artist', e.target.value)}
                className="w-full bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
                placeholder="e.g. Jeff Menges"
              />
              <datalist id="artists-list">
                {artists.map((a) => <option key={a} value={a} />)}
              </datalist>
            </div>
            <div>
              <span className="text-xs text-text-muted block mb-1">Keywords</span>
              <input
                value={filters.keywords}
                onChange={(e) => setFilter('keywords', e.target.value)}
                className="w-full bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
                placeholder="e.g. Landbound"
              />
            </div>
          </div>

          {hasActiveFilters && (
            <button
              onClick={resetFilters}
              className="text-xs text-accent-red hover:underline"
            >
              Clear all filters
            </button>
          )}

        </div>
      )}
    </div>
  )
}

// ─── Add Cards Panel ─────────────────────────────────────────────────────────

function AddCardsPanel({ onAddCardToDeck }) {
  const [expanded, setExpanded] = useState(false)
  const [allCardsDb, setAllCardsDb] = useState(null) // null = not loaded, [] = loaded
  const [loadingCards, setLoadingCards] = useState(false)
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState('Any')
  const [elementFilter, setElementFilter] = useState('Any')
  const [page, setPage] = useState(0)

  const PAGE_SIZE = 50

  const handleExpand = () => {
    const next = !expanded
    setExpanded(next)
    if (next && allCardsDb === null) {
      setLoadingCards(true)
      fetchAllCards()
        .then((cards) => setAllCardsDb(cards))
        .catch(() => setAllCardsDb([]))
        .finally(() => setLoadingCards(false))
    }
  }

  const filtered = useMemo(() => {
    if (!allCardsDb) return []
    let list = allCardsDb
    if (search) {
      const q = search.toLowerCase()
      list = list.filter((c) =>
        c.name.toLowerCase().includes(q) ||
        (c.sub_types && c.sub_types.toLowerCase().includes(q)) ||
        (c.rules_text && c.rules_text.toLowerCase().includes(q))
      )
    }
    if (typeFilter !== 'Any') {
      list = list.filter((c) => c.type === typeFilter)
    }
    if (elementFilter !== 'Any') {
      list = list.filter((c) => {
        const els = (c.elements || '').split(/[,/]/).map((e) => e.trim())
        return els.includes(elementFilter)
      })
    }
    return list
  }, [allCardsDb, search, typeFilter, elementFilter])

  // Reset page when filters change
  useEffect(() => { setPage(0) }, [search, typeFilter, elementFilter])

  const pageCards = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)
  const totalPages = Math.ceil(filtered.length / PAGE_SIZE)

  return (
    <div className="bg-bg-surface border border-border rounded-lg">
      <button
        onClick={handleExpand}
        className="w-full flex items-center justify-between px-4 py-2.5 text-sm font-medium text-text hover:bg-secondary/5 transition-colors"
      >
        <span>Add Cards</span>
        <svg className={`w-4 h-4 transition-transform ${expanded ? 'rotate-180' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {expanded && (
        <div className="px-4 pb-4 border-t border-border pt-3 space-y-3">
          {loadingCards && <Spinner className="py-4" />}
          {allCardsDb && (
            <>
              {/* Search + filters */}
              <div className="flex flex-wrap gap-2">
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search by name, sub-type, or rules text..."
                  className="flex-1 min-w-[200px] bg-bg-elevated border border-border rounded px-3 py-1.5 text-sm focus:outline-none focus:border-secondary"
                />
                <select
                  value={typeFilter}
                  onChange={(e) => setTypeFilter(e.target.value)}
                  className="bg-bg-elevated border border-border rounded px-2 py-1.5 text-xs"
                >
                  <option value="Any">All Types</option>
                  {CARD_TYPE_ORDER.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
                <select
                  value={elementFilter}
                  onChange={(e) => setElementFilter(e.target.value)}
                  className="bg-bg-elevated border border-border rounded px-2 py-1.5 text-xs"
                >
                  <option value="Any">All Elements</option>
                  {ELEMENTS.map((e) => <option key={e} value={e}>{e}</option>)}
                </select>
              </div>

              <p className="text-xs text-text-muted">{filtered.length} cards found</p>

              {/* Card list */}
              <div className="max-h-80 overflow-y-auto space-y-0.5">
                {pageCards.map((card) => (
                  <div key={card.name} className="flex items-center gap-2 px-2 py-1.5 bg-bg-elevated rounded hover:bg-bg-raised transition-colors">
                    {card.image && (
                      <img src={`/card-images/${card.image}`} alt="" className="h-10 rounded" loading="lazy" />
                    )}
                    <div className="flex-1 min-w-0">
                      <span className="text-sm font-medium truncate block">{card.name}</span>
                      <span className="text-xs text-text-muted">
                        {card.type}{card.cost != null ? ` \u2022 Cost ${card.cost}` : ''}
                        {card.elements && card.elements !== 'None' ? ` \u2022 ${card.elements}` : ''}
                        {card.rarity ? ` \u2022 ${card.rarity}` : ''}
                      </span>
                    </div>
                    <button
                      onClick={() => onAddCardToDeck(card)}
                      className="shrink-0 px-2.5 py-1 bg-secondary text-black rounded text-xs font-medium hover:bg-secondary/80 transition-colors"
                    >
                      Add
                    </button>
                  </div>
                ))}
              </div>

              {/* Pagination */}
              {totalPages > 1 && (
                <div className="flex items-center justify-center gap-2 pt-1">
                  <button
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                    disabled={page === 0}
                    className="px-2 py-1 text-xs border border-border rounded hover:border-secondary disabled:opacity-30 transition-colors"
                  >
                    Prev
                  </button>
                  <span className="text-xs text-text-muted">
                    {page + 1} / {totalPages}
                  </span>
                  <button
                    onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                    disabled={page >= totalPages - 1}
                    className="px-2 py-1 text-xs border border-border rounded hover:border-secondary disabled:opacity-30 transition-colors"
                  >
                    Next
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

// ─── Tag Manager ─────────────────────────────────────────────────────────────

function TagManager({ cardName, tags, onAddTag, onRemoveTag, allTags }) {
  const [adding, setAdding] = useState(false)
  const [input, setInput] = useState('')
  const inputRef = useRef(null)

  useEffect(() => {
    if (adding && inputRef.current) inputRef.current.focus()
  }, [adding])

  const handleAdd = () => {
    const tag = input.trim()
    if (tag) {
      onAddTag(cardName, tag)
      setInput('')
    }
    setAdding(false)
  }

  return (
    <div className="flex flex-wrap gap-1 mt-1">
      {(tags || []).map((tag) => (
        <span key={tag} className="inline-flex items-center gap-0.5 px-1.5 py-0.5 bg-secondary/20 text-secondary text-[10px] rounded-full">
          {tag}
          <button onClick={() => onRemoveTag(cardName, tag)} className="hover:text-accent-red">&times;</button>
        </span>
      ))}
      {adding ? (
        <span className="inline-flex items-center gap-0.5">
          <input
            ref={inputRef}
            list="all-tags-list"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') handleAdd(); if (e.key === 'Escape') setAdding(false) }}
            onBlur={handleAdd}
            className="bg-bg-elevated border border-border rounded px-1 py-0.5 text-[10px] w-16"
          />
          <datalist id="all-tags-list">
            {allTags.map((t) => <option key={t} value={t} />)}
          </datalist>
        </span>
      ) : (
        <button
          onClick={() => setAdding(true)}
          className="text-[10px] text-text-muted hover:text-secondary px-1"
          title="Add tag"
        >
          +tag
        </button>
      )}
    </div>
  )
}

// ─── Card Components (Grid / List / Pile) ────────────────────────────────────

const CARD_RATIO = 1.386
const GAP_PCT = 15
const GAP_WIDTH_PCT = GAP_PCT * CARD_RATIO

function CardGrid({ cards, section, onDragStart, onDrop, cardTags, onAddTag, onRemoveTag, allTags, onAddCard, onRemoveCard, onDeleteCard, onCardClick }) {
  return (
    <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 lg:grid-cols-8 gap-2">
      {cards.map((card, i) => {
        const qty = card.quantity || 1
        const stackCount = Math.min(qty, 4)
        return (
          <div
            key={`${card.name}-${i}`}
            draggable
            onDragStart={(e) => onDragStart(e, card, section)}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => onDrop(e, section)}
            className="group cursor-grab active:cursor-grabbing"
          >
            <div className="relative" style={{ paddingTop: `${((stackCount - 1) * GAP_WIDTH_PCT).toFixed(2)}%` }}>
              <img src={card.image ? `/card-images/${card.image}` : ''} alt="" className="w-full" style={{ visibility: 'hidden' }} />
              {Array.from({ length: stackCount }).map((_, j) => {
                const isFront = j === stackCount - 1
                return (
                  <div
                    key={j}
                    className="absolute top-0 left-0 w-full"
                    style={{ transform: `translateY(${j * GAP_PCT}%)`, zIndex: j + 1 }}
                  >
                    <img
                      src={card.image ? `/card-images/${card.image}` : ''}
                      alt={isFront ? card.name : ''}
                      className="w-full rounded"
                      style={{ filter: 'drop-shadow(0 3px 6px rgba(0,0,0,0.55))' }}
                      loading="lazy"
                      onClick={isFront ? () => onCardClick(card) : undefined}
                    />
                    {isFront && qty > 1 && (
                      <span className="absolute bottom-1 right-1 bg-black/70 text-white text-xs font-bold px-1.5 py-0.5 rounded">
                        x{qty}
                      </span>
                    )}
                  </div>
                )
              })}
              {/* +/- overlay */}
              <div className="absolute top-0 left-0 flex gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity" style={{ zIndex: 10 }}>
                <button onClick={(e) => { e.stopPropagation(); onAddCard(card.name, section) }} className="bg-black/70 hover:bg-green-700 text-white text-xs font-bold w-5 h-5 rounded flex items-center justify-center" title="Add copy">+</button>
                <button onClick={(e) => { e.stopPropagation(); onRemoveCard(card.name, section) }} className="bg-black/70 hover:bg-yellow-700 text-white text-xs font-bold w-5 h-5 rounded flex items-center justify-center" title="Remove copy">-</button>
                <button onClick={(e) => { e.stopPropagation(); onDeleteCard(card.name, section) }} className="bg-black/70 hover:bg-red-700 text-white text-xs font-bold w-5 h-5 rounded flex items-center justify-center" title="Remove all">&times;</button>
              </div>
            </div>
            <p className="text-xs text-text-muted text-center mt-1 truncate">{card.name}</p>
            <TagManager cardName={card.name} tags={cardTags[card.name]} onAddTag={onAddTag} onRemoveTag={onRemoveTag} allTags={allTags} />
          </div>
        )
      })}
    </div>
  )
}

function CardList({ cards, section, onDragStart, onDrop, cardTags, onAddTag, onRemoveTag, allTags, onAddCard, onRemoveCard, onDeleteCard, onCardClick }) {
  return (
    <div className="space-y-1">
      {cards.map((card, i) => (
        <div
          key={`${card.name}-${i}`}
          draggable
          onDragStart={(e) => onDragStart(e, card, section)}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => onDrop(e, section)}
          className="flex items-center gap-3 px-3 py-1.5 bg-bg-surface border border-border rounded hover:border-secondary/50 cursor-grab active:cursor-grabbing"
          onClick={() => onCardClick(card)}
        >
          {card.image && (
            <img src={`/card-images/${card.image}`} alt="" className="h-10 rounded" loading="lazy" />
          )}
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-sm font-medium truncate">{card.name}</span>
              <span className="text-xs text-text-muted">x{card.quantity || 1}</span>
            </div>
            <div className="flex items-center gap-2 text-xs text-text-muted">
              <span>{getCardType(card)}</span>
              {getManaCost(card) > 0 && <span>Cost {getManaCost(card)}</span>}
              {getCardElements(card).length > 0 && <span>{getCardElements(card).join('/')}</span>}
              {card.rarity && <span style={{ color: RARITY_COLORS[card.rarity] }}>{card.rarity}</span>}
              {card.attack != null && <span>{card.attack}/{card.defence}</span>}
            </div>
            <TagManager cardName={card.name} tags={cardTags[card.name]} onAddTag={onAddTag} onRemoveTag={onRemoveTag} allTags={allTags} />
          </div>
          {/* Quantity controls */}
          <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
            <button onClick={() => onAddCard(card.name, section)} className="w-6 h-6 bg-bg-elevated border border-border rounded text-xs font-bold hover:border-green-500 hover:text-green-400 transition-colors" title="Add copy">+</button>
            <button onClick={() => onRemoveCard(card.name, section)} className="w-6 h-6 bg-bg-elevated border border-border rounded text-xs font-bold hover:border-yellow-500 hover:text-yellow-400 transition-colors" title="Remove copy">-</button>
            <button onClick={() => onDeleteCard(card.name, section)} className="w-6 h-6 bg-bg-elevated border border-border rounded text-xs font-bold hover:border-red-500 hover:text-red-400 transition-colors" title="Remove all">&times;</button>
          </div>
          {/* Threshold pips */}
          <div className="flex gap-0.5">
            {Object.entries(card.thresholds || {}).filter(([, v]) => v > 0).map(([el, v]) => (
              <span key={el} className="text-[10px] px-1 py-0.5 rounded" style={{ backgroundColor: ELEMENT_COLORS[el.charAt(0).toUpperCase() + el.slice(1)] + '30', color: ELEMENT_COLORS[el.charAt(0).toUpperCase() + el.slice(1)] }}>
                {el.charAt(0).toUpperCase()}{v}
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}

function CardPile({ cards, section, onDragStart, onDrop, cardTags, onAddTag, onRemoveTag, allTags, onAddCard, onRemoveCard, onDeleteCard, onCardClick }) {
  // Overlapping card images, only showing top portion of each
  return (
    <div className="flex flex-wrap gap-x-1">
      {cards.map((card, i) => (
        <div
          key={`${card.name}-${i}`}
          draggable
          onDragStart={(e) => onDragStart(e, card, section)}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => onDrop(e, section)}
          className="group relative cursor-grab active:cursor-grabbing"
          style={{ width: 80, marginBottom: 4 }}
        >
          {card.image && (
            <img
              src={`/card-images/${card.image}`}
              alt={card.name}
              className="w-full rounded"
              style={{ filter: 'drop-shadow(0 2px 4px rgba(0,0,0,0.5))' }}
              loading="lazy"
              onClick={() => onCardClick(card)}
            />
          )}
          {(card.quantity || 1) > 1 && (
            <span className="absolute bottom-0.5 right-0.5 bg-black/70 text-white text-[10px] font-bold px-1 rounded">
              x{card.quantity}
            </span>
          )}
          {/* +/- overlay */}
          <div className="absolute top-0 left-0 flex gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity" style={{ zIndex: 10 }}>
            <button onClick={(e) => { e.stopPropagation(); onAddCard(card.name, section) }} className="bg-black/70 hover:bg-green-700 text-white text-[10px] font-bold w-4 h-4 rounded flex items-center justify-center" title="Add copy">+</button>
            <button onClick={(e) => { e.stopPropagation(); onRemoveCard(card.name, section) }} className="bg-black/70 hover:bg-yellow-700 text-white text-[10px] font-bold w-4 h-4 rounded flex items-center justify-center" title="Remove copy">-</button>
            <button onClick={(e) => { e.stopPropagation(); onDeleteCard(card.name, section) }} className="bg-black/70 hover:bg-red-700 text-white text-[10px] font-bold w-4 h-4 rounded flex items-center justify-center" title="Remove all">&times;</button>
          </div>
        </div>
      ))}
    </div>
  )
}

// ─── Sandbox Layout ─────────────────────────────────────────────────────────

const SANDBOX_CARD_W = 120
const SANDBOX_CARD_H = Math.round(SANDBOX_CARD_W * CARD_RATIO)

let _sandboxNextId = 1

function CardSandbox({ cards, onCardClick }) {
  // items on the canvas: { id, card, x, y }
  const [items, setItems] = useState([])
  const [selected, setSelected] = useState(new Set())
  const [sidebarSearch, setSidebarSearch] = useState('')
  const canvasRef = useRef(null)
  const dragRef = useRef(null)    // { startX, startY, itemId?, origPositions? }
  const selectBoxRef = useRef(null) // { startX, startY }
  const [selectBox, setSelectBox] = useState(null) // { x, y, w, h } for rubber band

  // Deduplicate sidebar: one entry per unique card name with total quantity
  const sidebarCards = useMemo(() => {
    const map = new Map()
    for (const c of cards) {
      const existing = map.get(c.name)
      if (existing) {
        existing.quantity = (existing.quantity || 1) + (c.quantity || 1)
      } else {
        map.set(c.name, { ...c })
      }
    }
    let list = [...map.values()]
    if (sidebarSearch) {
      const q = sidebarSearch.toLowerCase()
      list = list.filter((c) => c.name.toLowerCase().includes(q))
    }
    return list
  }, [cards, sidebarSearch])

  // Add card to canvas from sidebar
  const addToCanvas = useCallback((card) => {
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    // Place near center with some randomness
    const x = Math.round(rect.width / 2 - SANDBOX_CARD_W / 2 + (Math.random() - 0.5) * 100)
    const y = Math.round(rect.height / 2 - SANDBOX_CARD_H / 2 + (Math.random() - 0.5) * 100)
    setItems((prev) => [...prev, { id: _sandboxNextId++, card, x: Math.max(0, x), y: Math.max(0, y) }])
  }, [])

  // Remove from canvas
  const removeFromCanvas = useCallback((id) => {
    setItems((prev) => prev.filter((it) => it.id !== id))
    setSelected((prev) => { const next = new Set(prev); next.delete(id); return next })
  }, [])

  // Clear all from canvas
  const clearCanvas = useCallback(() => {
    setItems([])
    setSelected(new Set())
  }, [])

  // Canvas mouse down - start drag or selection box
  const onCanvasMouseDown = useCallback((e) => {
    if (e.button !== 0) return
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const cx = e.clientX - rect.left + canvas.scrollLeft
    const cy = e.clientY - rect.top + canvas.scrollTop

    // Check if clicking on a card
    const target = e.target.closest('[data-sandbox-id]')
    if (target) {
      const itemId = parseInt(target.dataset.sandboxId, 10)
      // Selection logic
      if (e.shiftKey || e.ctrlKey || e.metaKey) {
        setSelected((prev) => {
          const next = new Set(prev)
          if (next.has(itemId)) next.delete(itemId); else next.add(itemId)
          return next
        })
        return
      }
      // If not already selected, make it the only selection
      setSelected((prev) => {
        if (!prev.has(itemId)) return new Set([itemId])
        return prev
      })
      // Start dragging selected items
      const currentSelected = selected.has(itemId) ? selected : new Set([itemId])
      if (!selected.has(itemId)) setSelected(new Set([itemId]))
      const origPositions = new Map()
      setItems((prev) => {
        for (const it of prev) {
          if (currentSelected.has(it.id) || it.id === itemId) {
            origPositions.set(it.id, { x: it.x, y: it.y })
          }
        }
        return prev
      })
      dragRef.current = { startX: e.clientX, startY: e.clientY, itemId, origPositions, isCard: true }
      e.preventDefault()
      return
    }

    // Click on empty canvas - start selection box
    if (!e.shiftKey && !e.ctrlKey && !e.metaKey) {
      setSelected(new Set())
    }
    selectBoxRef.current = { startX: cx, startY: cy, clientStartX: e.clientX, clientStartY: e.clientY }
    e.preventDefault()
  }, [selected])

  // Mouse move
  const onMouseMove = useCallback((e) => {
    // Card dragging
    if (dragRef.current?.isCard) {
      const dx = e.clientX - dragRef.current.startX
      const dy = e.clientY - dragRef.current.startY
      const { origPositions, itemId } = dragRef.current
      setItems((prev) => prev.map((it) => {
        const orig = origPositions.get(it.id)
        if (orig) return { ...it, x: Math.max(0, orig.x + dx), y: Math.max(0, orig.y + dy) }
        return it
      }))
      return
    }
    // Selection box
    if (selectBoxRef.current) {
      const canvas = canvasRef.current
      if (!canvas) return
      const rect = canvas.getBoundingClientRect()
      const cx = e.clientX - rect.left + canvas.scrollLeft
      const cy = e.clientY - rect.top + canvas.scrollTop
      const { startX, startY } = selectBoxRef.current
      setSelectBox({
        x: Math.min(startX, cx),
        y: Math.min(startY, cy),
        w: Math.abs(cx - startX),
        h: Math.abs(cy - startY),
      })
    }
  }, [])

  // Mouse up
  const onMouseUp = useCallback(() => {
    // Finish card drag
    if (dragRef.current?.isCard) {
      dragRef.current = null
      return
    }
    // Finish selection box
    if (selectBoxRef.current && selectBox) {
      const box = selectBox
      const newSelected = new Set()
      for (const it of items) {
        const cardCx = it.x + SANDBOX_CARD_W / 2
        const cardCy = it.y + SANDBOX_CARD_H / 2
        if (cardCx >= box.x && cardCx <= box.x + box.w && cardCy >= box.y && cardCy <= box.y + box.h) {
          newSelected.add(it.id)
        }
      }
      setSelected(newSelected)
    }
    selectBoxRef.current = null
    setSelectBox(null)
    dragRef.current = null
  }, [selectBox, items])

  // Attach global mouse listeners when dragging/selecting
  useEffect(() => {
    window.addEventListener('mousemove', onMouseMove)
    window.addEventListener('mouseup', onMouseUp)
    return () => {
      window.removeEventListener('mousemove', onMouseMove)
      window.removeEventListener('mouseup', onMouseUp)
    }
  }, [onMouseMove, onMouseUp])

  // Handle drop from sidebar
  const onCanvasDrop = useCallback((e) => {
    e.preventDefault()
    const cardJson = e.dataTransfer.getData('application/x-sandbox-card')
    if (!cardJson) return
    const card = JSON.parse(cardJson)
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const x = Math.max(0, e.clientX - rect.left + canvas.scrollLeft - SANDBOX_CARD_W / 2)
    const y = Math.max(0, e.clientY - rect.top + canvas.scrollTop - SANDBOX_CARD_H / 2)
    setItems((prev) => [...prev, { id: _sandboxNextId++, card, x, y }])
  }, [])

  // Delete selected with Delete/Backspace key
  useEffect(() => {
    const handler = (e) => {
      if ((e.key === 'Delete' || e.key === 'Backspace') && selected.size > 0 && e.target === document.body) {
        setItems((prev) => prev.filter((it) => !selected.has(it.id)))
        setSelected(new Set())
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [selected])

  return (
    <div className="flex gap-0 border border-border rounded-lg overflow-hidden" style={{ height: 'calc(100vh - 160px)' }}>
      {/* Sidebar - 1/4 */}
      <div className="w-1/4 min-w-[200px] max-w-[300px] bg-bg-surface border-r border-border flex flex-col">
        <div className="p-2 border-b border-border">
          <input
            type="text"
            value={sidebarSearch}
            onChange={(e) => setSidebarSearch(e.target.value)}
            placeholder="Filter cards..."
            className="w-full bg-bg-elevated border border-border rounded px-2 py-1 text-xs focus:outline-none focus:border-secondary"
          />
        </div>
        <div className="flex-1 overflow-y-auto p-1 space-y-0.5">
          {sidebarCards.map((card) => (
            <div
              key={card.name}
              draggable
              onDragStart={(e) => {
                e.dataTransfer.setData('application/x-sandbox-card', JSON.stringify(card))
                e.dataTransfer.effectAllowed = 'copy'
              }}
              onDoubleClick={() => addToCanvas(card)}
              className="flex items-center gap-2 px-2 py-1 rounded hover:bg-bg-elevated cursor-grab active:cursor-grabbing text-xs"
            >
              {card.image && (
                <img src={`/card-images/${card.image}`} alt="" className="h-8 rounded" loading="lazy" />
              )}
              <div className="flex-1 min-w-0">
                <span className="truncate block">{card.name}</span>
                <span className="text-text-muted text-[10px]">{card.type} {card.cost != null ? `(${card.cost})` : ''}</span>
              </div>
              <span className="text-text-muted shrink-0">x{card.quantity || 1}</span>
            </div>
          ))}
        </div>
        <div className="p-2 border-t border-border flex gap-1">
          <button onClick={clearCanvas} className="flex-1 px-2 py-1 bg-bg-elevated border border-border rounded text-xs hover:border-red-500 transition-colors">Clear</button>
          <span className="text-xs text-text-muted self-center px-1">{items.length} on canvas</span>
        </div>
      </div>

      {/* Canvas - 3/4 */}
      <div
        ref={canvasRef}
        className="flex-1 relative overflow-auto bg-bg-raised"
        onMouseDown={onCanvasMouseDown}
        onDragOver={(e) => e.preventDefault()}
        onDrop={onCanvasDrop}
        style={{ cursor: selectBoxRef.current ? 'crosshair' : 'default' }}
      >
        {/* Canvas inner area (large so cards can be placed anywhere) */}
        <div className="relative" style={{ minWidth: 2000, minHeight: 1500 }}>
          {items.map((it) => (
            <div
              key={it.id}
              data-sandbox-id={it.id}
              className={`absolute cursor-grab active:cursor-grabbing transition-shadow ${
                selected.has(it.id) ? 'ring-2 ring-secondary rounded' : ''
              }`}
              style={{
                left: it.x,
                top: it.y,
                width: SANDBOX_CARD_W,
                zIndex: selected.has(it.id) ? 50 : 1,
              }}
            >
              {it.card.image ? (
                <img
                  src={`/card-images/${it.card.image}`}
                  alt={it.card.name}
                  className="w-full rounded"
                  style={{ filter: 'drop-shadow(0 3px 8px rgba(0,0,0,0.6))' }}
                  loading="lazy"
                  onDoubleClick={(e) => { e.stopPropagation(); onCardClick(it.card) }}
                />
              ) : (
                <div className="w-full bg-bg-elevated border border-border rounded p-1 text-[10px] text-center" style={{ height: SANDBOX_CARD_H }}>
                  {it.card.name}
                </div>
              )}
              <button
                onClick={(e) => { e.stopPropagation(); removeFromCanvas(it.id) }}
                className="absolute -top-1.5 -right-1.5 w-4 h-4 bg-red-600 hover:bg-red-500 text-white text-[10px] font-bold rounded-full flex items-center justify-center opacity-0 hover:opacity-100 transition-opacity"
                style={{ zIndex: 60 }}
                onMouseDown={(e) => e.stopPropagation()}
              >
                &times;
              </button>
            </div>
          ))}

          {/* Selection box */}
          {selectBox && (
            <div
              className="absolute border-2 border-secondary/60 bg-secondary/10 pointer-events-none"
              style={{ left: selectBox.x, top: selectBox.y, width: selectBox.w, height: selectBox.h, zIndex: 100 }}
            />
          )}

          {items.length === 0 && (
            <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
              <p className="text-text-muted text-sm">Drag cards from the sidebar or double-click to add them</p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// ─── Card Detail Modal ───────────────────────────────────────────────────────

function CardDetailModal({ card, onClose }) {
  if (!card) return null

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  return (
    <div className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="bg-bg-surface border border-border rounded-lg max-w-lg w-full mx-4 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <div className="p-6">
          <div className="flex gap-4">
            {card.image && (
              <img src={`/card-images/${card.image}`} alt={card.name} className="w-48 rounded" />
            )}
            <div className="flex-1 space-y-2">
              <h3 className="text-lg font-semibold">{card.name}</h3>
              <div className="text-xs space-y-1 text-text-muted">
                <p><span className="font-medium text-text">Type:</span> {card.type}</p>
                {card.sub_types && <p><span className="font-medium text-text">Sub-types:</span> {card.sub_types}</p>}
                <p><span className="font-medium text-text">Rarity:</span> <span style={{ color: RARITY_COLORS[card.rarity] }}>{card.rarity}</span></p>
                <p><span className="font-medium text-text">Elements:</span> {card.elements === 'None' ? 'Colorless' : card.elements}</p>
                {getManaCost(card) > 0 && <p><span className="font-medium text-text">Mana Cost:</span> {getManaCost(card)}</p>}
                {card.attack != null && <p><span className="font-medium text-text">Attack/Defense:</span> {card.attack}/{card.defence}</p>}
                {card.life != null && <p><span className="font-medium text-text">Life:</span> {card.life}</p>}
                {card.thresholds && Object.entries(card.thresholds).some(([, v]) => v > 0) && (
                  <p><span className="font-medium text-text">Thresholds:</span> {Object.entries(card.thresholds).filter(([, v]) => v > 0).map(([el, v]) => `${el}: ${v}`).join(', ')}</p>
                )}
                {card.set && <p><span className="font-medium text-text">Set:</span> {card.set}</p>}
                {card.artist && <p><span className="font-medium text-text">Artist:</span> {card.artist}</p>}
              </div>
            </div>
          </div>
          {card.rules_text && (
            <div className="mt-4 p-3 bg-bg-elevated rounded text-sm">
              <p className="text-xs font-medium text-text-muted uppercase mb-1">Rules Text</p>
              <p className="whitespace-pre-wrap">{card.rules_text}</p>
            </div>
          )}
          {card.flavor_text && (
            <div className="mt-2 p-3 bg-bg-elevated rounded text-sm italic text-text-muted">
              {card.flavor_text}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// ─── Section Component (Mainboard / Sideboard) ──────────────────────────────

function DeckSection({ title, cards, section, groupBy, sortBy, sortDir, layout, cardTags, allTags, onDragStart, onDrop, onAddTag, onRemoveTag, onAddCard, onRemoveCard, onDeleteCard, onCardClick }) {
  const groups = useMemo(() => groupCards(cards, groupBy, cardTags), [cards, groupBy, cardTags])
  const sortedGroups = useMemo(() =>
    groups.map((g) => ({ ...g, cards: sortCards(g.cards, sortBy, sortDir) })),
    [groups, sortBy, sortDir]
  )

  const totalQty = cards.reduce((s, c) => s + (c.quantity || 1), 0)

  const LayoutComponent = layout === 'list' ? CardList : layout === 'pile' ? CardPile : CardGrid
  const layoutProps = { section, onDragStart, onDrop, cardTags, onAddTag, onRemoveTag, allTags, onAddCard, onRemoveCard, onDeleteCard, onCardClick }

  return (
    <div
      className="min-h-[100px] rounded-lg border-2 border-dashed border-border p-3 transition-colors"
      onDragOver={(e) => { e.preventDefault(); e.currentTarget.classList.add('border-secondary') }}
      onDragLeave={(e) => e.currentTarget.classList.remove('border-secondary')}
      onDrop={(e) => { e.currentTarget.classList.remove('border-secondary'); onDrop(e, section) }}
    >
      <h3 className="text-sm font-semibold text-text-muted uppercase tracking-wider mb-3">
        {title} ({totalQty})
      </h3>

      {sortedGroups.map(({ key, label, cards: groupCards }) => {
        const groupQty = groupCards.reduce((s, c) => s + (c.quantity || 1), 0)
        return (
          <div key={key} className="mb-4">
            {groupBy !== 'flat' && (
              <h4 className="text-xs font-semibold text-text-muted uppercase tracking-wider mb-2">
                {label} ({groupQty})
              </h4>
            )}
            <LayoutComponent cards={groupCards} {...layoutProps} />
          </div>
        )
      })}

      {cards.length === 0 && (
        <p className="text-sm text-text-muted text-center py-6">
          {section === 'sideboard' ? 'Drag cards here to add to sideboard' : 'No cards'}
        </p>
      )}
    </div>
  )
}

// ─── Main Page Component ─────────────────────────────────────────────────────

export default function DeckBuilder() {
  const { user } = useAuth()
  const [deckUrl, setDeckUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [deckName, setDeckName] = useState('')
  const [mainboard, setMainboard] = useState([])
  const [sideboard, setSideboard] = useState([])
  const [avatar, setAvatar] = useState(null)

  // Saved deck state
  const [savedDeckId, setSavedDeckId] = useState(null)
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState(null)
  const [showMyDecks, setShowMyDecks] = useState(false)
  const [showFourCores, setShowFourCores] = useState(false)
  const fourCoresAccount = useFourCoresAccount(Boolean(user))
  const [myDecks, setMyDecks] = useState([])
  const [decksLoading, setDecksLoading] = useState(false)
  const [deckSearch, setDeckSearch] = useState('')

  // View controls
  const [groupBy, setGroupBy] = useState('type')
  const [sortBy, setSortBy] = useState('cost')
  const [sortDir, setSortDir] = useState('asc')
  const [layout, setLayout] = useState('grid')
  const [filters, setFilters] = useState({ ...DEFAULT_FILTERS })

  // Custom tags: { cardName: ['tag1', 'tag2'] }
  const [cardTags, setCardTags] = useState({})
  const allTags = useMemo(() => {
    const tags = new Set()
    Object.values(cardTags).forEach((arr) => arr.forEach((t) => tags.add(t)))
    return [...tags].sort()
  }, [cardTags])

  // Card detail modal
  const [selectedCard, setSelectedCard] = useState(null)

  // Export state
  const [exportCopied, setExportCopied] = useState(false)

  // Drag and drop state
  const dragData = useRef(null)

  const applyFetchedDeck = (data) => {
    setDeckName(data.name || 'Untitled Deck')
    setAvatar(data.avatar?.[0] || null)
    // Combine spellbook + atlas as mainboard
    const mb = [...(data.spellbook || []), ...(data.atlas || [])]
    setMainboard(mb)
    setSideboard(data.sideboard || [])
    setCardTags({})
    setSavedDeckId(null)
  }

  const handleFetch = async (urlArg) => {
    const url = (typeof urlArg === 'string' ? urlArg : deckUrl).trim()
    if (!url) return
    setLoading(true)
    setError(null)
    try {
      applyFetchedDeck(await fetchDeckFromUrl(url))
    } catch (err) {
      setError(err.message || 'Failed to fetch deck')
    } finally {
      setLoading(false)
    }
  }

  // A deck picked from the search dropdown (same decks as the home page search)
  const handlePickSearchDeck = async (item) => {
    setLoading(true)
    setError(null)
    try {
      const data = await fetchDeckFromSearch(item.deck_id)
      applyFetchedDeck({ ...data, name: data.name || item.deck_name })
      setDeckUrl(data.source_url || '')
    } catch (err) {
      setError(err.message || 'Failed to load deck')
    } finally {
      setLoading(false)
    }
  }

  const handleSave = async () => {
    if (!deckName.trim() || mainboard.length === 0) return
    setSaving(true)
    setSaveMsg(null)
    try {
      const payload = {
        name: deckName,
        mainboard,
        sideboard,
        card_tags: cardTags,
        avatar,
        source_url: deckUrl || null,
        origin: 'visualizer',
      }
      if (savedDeckId) {
        await updateSavedDeck(savedDeckId, payload)
        setSaveMsg('Deck updated')
      } else {
        const res = await saveNewDeck(payload)
        setSavedDeckId(res.id)
        setSaveMsg('Deck saved')
      }
      setTimeout(() => setSaveMsg(null), 2000)
    } catch (err) {
      setSaveMsg(err.message || 'Failed to save')
    } finally {
      setSaving(false)
    }
  }

  const fetchMyDecks = async (search) => {
    setDecksLoading(true)
    try {
      const list = await listMyDecks(search || '')
      setMyDecks(list)
    } catch {
      setMyDecks([])
    } finally {
      setDecksLoading(false)
    }
  }

  const handleLoadSaved = async (id) => {
    setLoading(true)
    setError(null)
    try {
      const deck = await loadSavedDeck(id)
      setDeckName(deck.name || 'Untitled Deck')
      setAvatar(deck.avatar || null)
      setMainboard(deck.mainboard || [])
      setSideboard(deck.sideboard || [])
      setCardTags(deck.card_tags || {})
      setDeckUrl(deck.source_url || '')
      setSavedDeckId(deck.id)
      setShowMyDecks(false)
    } catch (err) {
      setError(err.message || 'Failed to load deck')
    } finally {
      setLoading(false)
    }
  }

  const handleDeleteSaved = async (id) => {
    try {
      await deleteSavedDeck(id)
      setMyDecks((prev) => prev.filter((d) => d.id !== id))
      if (savedDeckId === id) setSavedDeckId(null)
    } catch { /* ignore */ }
  }

  const setFilter = useCallback((key, value) => {
    setFilters((prev) => ({ ...prev, [key]: value }))
  }, [])

  const resetFilters = useCallback(() => {
    setFilters({ ...DEFAULT_FILTERS })
  }, [])

  const onAddTag = useCallback((cardName, tag) => {
    setCardTags((prev) => {
      const existing = prev[cardName] || []
      if (existing.includes(tag)) return prev
      return { ...prev, [cardName]: [...existing, tag] }
    })
  }, [])

  const onRemoveTag = useCallback((cardName, tag) => {
    setCardTags((prev) => {
      const existing = prev[cardName] || []
      return { ...prev, [cardName]: existing.filter((t) => t !== tag) }
    })
  }, [])

  // Add a copy of a card to a section
  const onAddCard = useCallback((cardName, section) => {
    const setter = section === 'mainboard' ? setMainboard : setSideboard
    setter((prev) => {
      const existing = prev.find((c) => c.name === cardName)
      if (existing) {
        return prev.map((c) => c.name === cardName ? { ...c, quantity: (c.quantity || 1) + 1 } : c)
      }
      return prev
    })
  }, [])

  // Remove one copy of a card (removes entirely if quantity reaches 0)
  const onRemoveCard = useCallback((cardName, section) => {
    const setter = section === 'mainboard' ? setMainboard : setSideboard
    setter((prev) => {
      const card = prev.find((c) => c.name === cardName)
      if (!card) return prev
      const qty = card.quantity || 1
      if (qty <= 1) {
        return prev.filter((c) => c.name !== cardName)
      }
      return prev.map((c) => c.name === cardName ? { ...c, quantity: qty - 1 } : c)
    })
  }, [])

  // Remove all copies of a card
  const onDeleteCard = useCallback((cardName, section) => {
    const setter = section === 'mainboard' ? setMainboard : setSideboard
    setter((prev) => prev.filter((c) => c.name !== cardName))
  }, [])

  // Add a new card from the card database to mainboard
  const onAddCardToDeck = useCallback((card) => {
    setMainboard((prev) => {
      const existing = prev.find((c) => c.name === card.name)
      if (existing) {
        return prev.map((c) => c.name === card.name ? { ...c, quantity: (c.quantity || 1) + 1 } : c)
      }
      return [...prev, { ...card, quantity: 1 }]
    })
  }, [])

  // Export deck in Curiosa bulk format
  const handleExport = useCallback(() => {
    const lines = mainboard.map((card) => `${card.quantity || 1} ${card.name}`)
    navigator.clipboard.writeText(lines.join('\n')).then(() => {
      setExportCopied(true)
      setTimeout(() => setExportCopied(false), 2000)
    })
  }, [mainboard])

  const tcgUrl = useMemo(() => buildTcgPlayerUrl(mainboard), [mainboard])

  // Apply filters
  const allCards = useMemo(() => [...mainboard, ...sideboard], [mainboard, sideboard])
  const filteredMainboard = useMemo(() => mainboard.filter((c) => cardMatchesFilter(c, filters)), [mainboard, filters])
  const filteredSideboard = useMemo(() => sideboard.filter((c) => cardMatchesFilter(c, filters)), [sideboard, filters])

  // Drag and drop
  const onDragStart = useCallback((e, card, fromSection) => {
    dragData.current = { card, fromSection }
    e.dataTransfer.effectAllowed = 'move'
  }, [])

  const onDrop = useCallback((e, toSection) => {
    e.preventDefault()
    if (!dragData.current) return
    const { card, fromSection } = dragData.current
    dragData.current = null

    if (fromSection === toSection) return

    // Move card between sections
    if (fromSection === 'mainboard') {
      setMainboard((prev) => {
        const idx = prev.findIndex((c) => c.name === card.name)
        if (idx === -1) return prev
        return [...prev.slice(0, idx), ...prev.slice(idx + 1)]
      })
      setSideboard((prev) => [...prev, card])
    } else {
      setSideboard((prev) => {
        const idx = prev.findIndex((c) => c.name === card.name)
        if (idx === -1) return prev
        return [...prev.slice(0, idx), ...prev.slice(idx + 1)]
      })
      setMainboard((prev) => [...prev, card])
    }
  }, [])

  const hasDeck = mainboard.length > 0 || sideboard.length > 0
  const [showTools, setShowTools] = useState(false)

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-display font-bold">Deck Visualizer</h1>
      <p className="text-sm text-text-muted">
        Paste a Curiosa deck URL, or search decks by name, player or how they play, to visualize, sort, filter, and organize your deck.
        Drag cards between mainboard and sideboard. Add custom tags for your own groupings.
      </p>

      {/* URL Input */}
      {/* Phones: search on its own row, deck buttons below it */}
      <div className="flex flex-wrap sm:flex-nowrap gap-2">
        <div className="flex basis-full sm:basis-0 flex-1 min-w-0">
          <DeckSearchInput
            value={deckUrl}
            onChange={setDeckUrl}
            onLoadUrl={handleFetch}
            onPickDeck={handlePickSearchDeck}
            loading={loading}
          />
        </div>
        {user && (
          <button
            onClick={() => { setShowMyDecks((v) => !v); if (!showMyDecks) fetchMyDecks(deckSearch) }}
            className="px-4 py-2 bg-bg-elevated border border-border rounded font-medium text-sm hover:border-secondary transition-colors"
          >
            My Decks
          </button>
        )}
        {user && (fourCoresAccount?.enabled || fourCoresAccount?.linked) && (
          <button
            onClick={() => setShowFourCores((v) => !v)}
            className="px-4 py-2 bg-bg-elevated border border-border rounded font-medium text-sm hover:border-secondary transition-colors whitespace-nowrap"
          >
            Four Cores
          </button>
        )}
      </div>

      {showFourCores && user && (
        <FourCoresDecksPanel
          account={fourCoresAccount}
          onClose={() => setShowFourCores(false)}
          onLoaded={(data) => {
            applyFetchedDeck(data)
            setDeckUrl('')
            setShowFourCores(false)
          }}
        />
      )}

      {/* My Decks panel */}
      {showMyDecks && user && (
        <div className="bg-bg-surface border border-border rounded-lg p-4 space-y-3">
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={deckSearch}
              onChange={(e) => setDeckSearch(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') fetchMyDecks(deckSearch) }}
              placeholder="Search your decks..."
              className="flex-1 bg-bg-elevated border border-border rounded px-3 py-1.5 text-sm focus:outline-none focus:border-secondary"
            />
            <button
              onClick={() => fetchMyDecks(deckSearch)}
              className="px-3 py-1.5 bg-secondary text-black rounded text-sm font-medium hover:bg-secondary/80 transition-colors"
            >
              Search
            </button>
            <button
              onClick={() => setShowMyDecks(false)}
              className="px-2 py-1.5 text-text-muted hover:text-text text-sm"
            >
              Close
            </button>
          </div>
          {decksLoading && <Spinner className="py-4" />}
          {!decksLoading && myDecks.length === 0 && (
            <p className="text-sm text-text-muted text-center py-2">No saved decks found.</p>
          )}
          {!decksLoading && myDecks.length > 0 && (
            <div className="space-y-1 max-h-64 overflow-y-auto">
              {myDecks.map((d) => (
                <div key={d.id} className="flex items-center gap-3 px-3 py-2 bg-bg-elevated rounded hover:bg-bg-raised transition-colors">
                  <button onClick={() => handleLoadSaved(d.id)} className="flex-1 text-left min-w-0">
                    <span className="text-sm font-medium truncate block">{d.name}</span>
                    <span className="text-xs text-text-muted">{new Date(d.updated_at + 'Z').toLocaleDateString()}</span>
                  </button>
                  <button
                    onClick={() => handleDeleteSaved(d.id)}
                    className="text-xs text-text-muted hover:text-accent-red transition-colors px-2 py-1"
                    title="Delete deck"
                  >
                    Delete
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {error && (
        <div className="bg-accent-red/10 border border-accent-red/30 rounded px-4 py-2 text-sm text-accent-red">
          {error}
        </div>
      )}

      {loading && <Spinner className="py-12" />}

      {hasDeck && !loading && (
        <>
          {/* Deck header */}
          <div className="flex items-center gap-4">
            {avatar?.image && (
              <img src={`/card-images/${avatar.image}`} alt={avatar.name} className="h-20 rounded" />
            )}
            <div className="flex-1">
              <input
                type="text"
                value={deckName}
                onChange={(e) => setDeckName(e.target.value)}
                className="text-xl font-semibold bg-transparent border-b border-transparent hover:border-border focus:border-secondary focus:outline-none w-full"
              />
              {avatar && <p className="text-sm text-text-muted">{avatar.name}</p>}
            </div>
            {user && (
              <div className="flex items-center gap-2 shrink-0">
                <button
                  onClick={handleSave}
                  disabled={saving || !deckName.trim() || mainboard.length === 0}
                  className="px-4 py-2 bg-secondary text-black rounded font-medium text-sm hover:bg-secondary/80 transition-colors disabled:opacity-40"
                >
                  {saving ? 'Saving...' : savedDeckId ? 'Update Deck' : 'Save Deck'}
                </button>
                {savedDeckId && (
                  <button
                    onClick={() => { setSavedDeckId(null); setSaveMsg(null) }}
                    className="px-3 py-2 bg-bg-elevated border border-border rounded text-sm hover:border-secondary transition-colors"
                    title="Save as a new copy"
                  >
                    Save As New
                  </button>
                )}
                {saveMsg && (
                  <span className="text-xs text-green-400">{saveMsg}</span>
                )}
              </div>
            )}
          </div>

          {/* The deck in the shared deck view (Visual / List / Card stats,
              Full stats pop-out, Export), like every other deck page */}
          <DeckDisplay
            cards={mainboard}
            sideboard={sideboard}
            avatarName={avatar?.name || ''}
            deckName={deckName}
            actions={(
              <>
                {tcgUrl && (
                  <a
                    href={tcgUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 bg-green-600 hover:bg-green-700 text-white text-xs font-medium px-3 py-1.5 rounded transition-colors whitespace-nowrap"
                    onClick={() => navigator.sendBeacon?.('/api/analytics/banner-click',
                      new Blob([JSON.stringify({ banner_type: 'tcgplayer_buy' })], { type: 'application/json' }))}
                  >
                    Buy on TCGPlayer ↗
                  </a>
                )}
                <PsoDeckBuilderLink
                  deckName={deckName}
                  avatarName={avatar?.name}
                  cards={mainboard}
                  collection={sideboard}
                  label="Open in PSO ↗"
                  className="inline-flex items-center gap-1 bg-secondary hover:bg-secondary/80 text-black text-xs font-medium px-3 py-1.5 rounded transition-colors whitespace-nowrap"
                />
              </>
            )}
          />

          {/* The Visualizer's own tools, out of the way until wanted */}
          <div className="rounded-lg border border-border bg-bg-surface/40" data-testid="visualizer-tools">
            <button
              type="button"
              onClick={() => setShowTools((v) => !v)}
              aria-expanded={showTools}
              className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left"
            >
              <span>
                <span className="block text-sm font-semibold text-text-primary">Tools</span>
                <span className="block text-xs text-text-muted">Filters, add cards, group and sort, Grid / List / Pile / Sandbox, tags, drag to sideboard</span>
              </span>
              <span aria-hidden="true" className={`text-text-muted transition-transform ${showTools ? 'rotate-180' : ''}`}>▾</span>
            </button>
          </div>

          {showTools && (
          <>
          {/* Filter panel */}
          <FilterPanel filters={filters} setFilter={setFilter} resetFilters={resetFilters} allCards={allCards} />

          {/* Add Cards panel */}
          <AddCardsPanel onAddCardToDeck={onAddCardToDeck} />

          {/* Controls bar */}
          <div className="flex flex-wrap items-center gap-3">
            {/* Group by */}
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-muted">Group:</span>
              <select
                value={groupBy}
                onChange={(e) => setGroupBy(e.target.value)}
                className="bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
              >
                {GROUP_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </div>

            {/* Sort by */}
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-muted">Sort:</span>
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value)}
                className="bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
              >
                {SORT_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
              <button
                onClick={() => setSortDir((d) => d === 'asc' ? 'desc' : 'asc')}
                className="text-xs px-1.5 py-1 border border-border rounded hover:border-secondary transition-colors"
                title={sortDir === 'asc' ? 'Ascending' : 'Descending'}
              >
                {sortDir === 'asc' ? '↑' : '↓'}
              </button>
            </div>

            {/* Layout */}
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-muted">Layout:</span>
              <div className="inline-flex bg-bg-raised border border-border rounded overflow-hidden">
                {LAYOUT_MODES.map((m) => (
                  <button
                    key={m.value}
                    onClick={() => setLayout(m.value)}
                    className={`px-2.5 py-1 text-xs font-medium transition-colors ${
                      layout === m.value ? 'bg-secondary text-black' : 'text-text-muted hover:text-text'
                    }`}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Export & Buy */}
            <div className="ml-auto flex items-center gap-2">
              <button
                onClick={handleExport}
                className="px-3 py-1.5 bg-bg-elevated border border-border rounded text-xs font-medium hover:border-secondary transition-colors"
                title="Copy deck list to clipboard (Curiosa bulk format)"
              >
                {exportCopied ? 'Copied!' : 'Export List'}
              </button>
            </div>
          </div>

          {layout === 'sandbox' ? (
            <CardSandbox cards={allCards} onCardClick={setSelectedCard} />
          ) : (
            <>
              {/* Mainboard */}
              <DeckSection
                title="Mainboard"
                cards={filteredMainboard}
                section="mainboard"
                groupBy={groupBy}
                sortBy={sortBy}
                sortDir={sortDir}
                layout={layout}
                cardTags={cardTags}
                allTags={allTags}
                onDragStart={onDragStart}
                onDrop={onDrop}
                onAddTag={onAddTag}
                onRemoveTag={onRemoveTag}
                onAddCard={onAddCard}
                onRemoveCard={onRemoveCard}
                onDeleteCard={onDeleteCard}
                onCardClick={setSelectedCard}
              />

              {/* Sideboard */}
              <DeckSection
                title="Sideboard / Collection"
                cards={filteredSideboard}
                section="sideboard"
                groupBy={groupBy}
                sortBy={sortBy}
                sortDir={sortDir}
                layout={layout}
                cardTags={cardTags}
                allTags={allTags}
                onDragStart={onDragStart}
                onDrop={onDrop}
                onAddTag={onAddTag}
                onRemoveTag={onRemoveTag}
                onAddCard={onAddCard}
                onRemoveCard={onRemoveCard}
                onDeleteCard={onDeleteCard}
                onCardClick={setSelectedCard}
              />
            </>
          )}
          </>
          )}
        </>
      )}

      {/* Card detail modal */}
      <CardDetailModal card={selectedCard} onClose={() => setSelectedCard(null)} />
    </div>
  )
}
