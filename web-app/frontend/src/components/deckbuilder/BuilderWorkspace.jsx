// Deck Builder workspace (deck_builder pilot): every card on the left with
// filters on top and quick +/− buttons for the deck and the Collection under
// each card; the deck list on the right with counts and groups.
//
// Built to feel instant: the card list is fetched once per page load (and
// kept by the browser for an hour), cards are filtered in memory, the grid
// renders in pages as you scroll, and the grid uses small 200px image copies.
import { memo, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { fetchAllCards, fetchSuggestions } from '@/api/deckBuilder'
import { sizedImage } from '@/utils/sizedImage'
import { countCards, isAvatar, isSite, RARITY_COPY_LIMITS } from '@/utils/deckRules'
import Spinner from '@/components/ui/Spinner'

const TYPES = ['Avatar', 'Minion', 'Magic', 'Artifact', 'Aura', 'Site']
const ELEMENTS = ['Air', 'Earth', 'Fire', 'Water']
const ELEMENT_DOT = { Air: 'bg-sky-300', Earth: 'bg-amber-700', Fire: 'bg-red-600', Water: 'bg-blue-600' }
const RARITIES = ['Ordinary', 'Exceptional', 'Elite', 'Unique']
const COSTS = ['0', '1', '2', '3', '4', '5', '6', '7+']
const SPELL_GROUPS = ['Minion', 'Magic', 'Artifact', 'Aura']
const PAGE = 48

const thumb = (card) => (card.image ? sizedImage(`/card-images/${card.image}`, 200) : null)
const cardElements = (card) => (card.elements && card.elements !== 'None'
  ? card.elements.split(',').map((e) => e.trim()) : [])
const costBucket = (card) => {
  const c = Number(card.cost ?? 0)
  return c >= 7 ? '7+' : String(c)
}

function Chip({ active, onClick, children, title }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className={`px-2 py-1 rounded text-xs font-medium border transition-colors ${
        active ? 'bg-secondary text-black border-secondary' : 'bg-bg-elevated border-border text-text-muted hover:text-text'
      }`}
    >
      {children}
    </button>
  )
}

const toggle = (set, value) => {
  const next = new Set(set)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  return next
}

function Stepper({ label, count, onMinus, onPlus, plusDisabled, title }) {
  return (
    <div className="flex items-center justify-between gap-1" title={title}>
      <span className="text-[10px] uppercase tracking-wide text-text-muted w-9 shrink-0">{label}</span>
      <button
        type="button"
        onClick={onMinus}
        disabled={!count}
        aria-label={`Remove one from ${label}`}
        className="w-7 h-7 rounded bg-bg-raised border border-border text-sm font-bold leading-none hover:border-secondary disabled:opacity-30"
      >
        −
      </button>
      <span className={`w-5 text-center text-sm tabular-nums ${count ? 'text-secondary font-semibold' : 'text-text-muted'}`}>{count}</span>
      <button
        type="button"
        onClick={onPlus}
        disabled={plusDisabled}
        aria-label={`Add one to ${label}`}
        className="w-7 h-7 rounded bg-secondary text-black text-sm font-bold leading-none hover:bg-secondary/80 disabled:opacity-30"
      >
        +
      </button>
    </div>
  )
}

const CardTile = memo(function CardTile({ card, deckCount, collCount, isCurrentAvatar, onAdd, onRemove, onSetAvatar, onCardClick, hint }) {
  const src = thumb(card)
  const site = isSite(card)
  const limit = RARITY_COPY_LIMITS[card.rarity]
  const atLimit = limit ? deckCount + collCount >= limit : false
  return (
    <div className={`rounded-lg border p-1.5 flex flex-col gap-1.5 ${deckCount || collCount || isCurrentAvatar ? 'border-secondary/60 bg-secondary/5' : 'border-border bg-bg-surface'}`}>
      <button
        type="button"
        onClick={() => onCardClick(card)}
        className="relative aspect-[63/88] w-full rounded overflow-hidden bg-bg-elevated flex items-center justify-center"
        title={card.name}
      >
        {src ? (
          <img
            src={src}
            alt={card.name}
            loading="lazy"
            decoding="async"
            width={200}
            height={site ? 143 : 279}
            className={site ? 'w-full h-auto' : 'w-full h-full object-cover'}
          />
        ) : (
          <span className="text-xs text-text-muted p-2 text-center">{card.name}</span>
        )}
      </button>
      <p className="text-[11px] leading-tight truncate" title={card.name}>{card.name}</p>
      {hint && (
        <p className="text-[10px] leading-tight text-secondary -mt-1" title="Share of similar public Top 8 decks that play it, and its ranked win rate">
          {hint}
        </p>
      )}
      {isAvatar(card) ? (
        <button
          type="button"
          onClick={() => onSetAvatar(card)}
          className={`w-full py-1.5 rounded text-xs font-medium ${isCurrentAvatar ? 'bg-green-600 text-white' : 'bg-secondary text-black hover:bg-secondary/80'}`}
        >
          {isCurrentAvatar ? 'Your Avatar' : 'Set Avatar'}
        </button>
      ) : (
        <>
          <Stepper
            label={site ? 'Atlas' : 'Deck'}
            count={deckCount}
            onMinus={() => onRemove(card.name, 'mainboard')}
            onPlus={() => onAdd(card, 'mainboard')}
            plusDisabled={atLimit}
            title={atLimit ? `${card.rarity}: ${limit} copies max` : undefined}
          />
          <Stepper
            label="Coll."
            count={collCount}
            onMinus={() => onRemove(card.name, 'sideboard')}
            onPlus={() => onAdd(card, 'sideboard')}
            plusDisabled={atLimit}
            title={atLimit ? `${card.rarity}: ${limit} copies max` : 'Collection'}
          />
        </>
      )}
    </div>
  )
})

export function CardBrowser({ mainboard, sideboard, avatar, onAdd, onRemove, onSetAvatar, onCardClick, initialType }) {
  const [cards, setCards] = useState(null)
  const [error, setError] = useState(null)
  const [search, setSearch] = useState('')
  const [types, setTypes] = useState(() => new Set(initialType ? [initialType] : []))
  const [elements, setElements] = useState(() => new Set())
  const [rarities, setRarities] = useState(() => new Set())
  const [costs, setCosts] = useState(() => new Set())
  const [setName, setSetName] = useState('')
  const [inDeckOnly, setInDeckOnly] = useState(false)
  const [suggestedOnly, setSuggestedOnly] = useState(false)
  const [suggestions, setSuggestions] = useState(null)
  const [suggestMeta, setSuggestMeta] = useState(null)
  const [shown, setShown] = useState(PAGE)
  const sentinel = useRef(null)
  const query = useDeferredValue(search)

  useEffect(() => {
    let live = true
    fetchAllCards()
      .then((list) => { if (live) setCards(list) })
      .catch((err) => { if (live) setError(err.message || 'Could not load the cards') })
    return () => { live = false }
  }, [])

  useEffect(() => { if (initialType) setTypes(new Set([initialType])) }, [initialType])

  const counts = useMemo(() => {
    const deck = new Map()
    const coll = new Map()
    for (const c of mainboard) deck.set(c.name, (deck.get(c.name) || 0) + (c.quantity || 1))
    for (const c of sideboard) coll.set(c.name, (coll.get(c.name) || 0) + (c.quantity || 1))
    return { deck, coll }
  }, [mainboard, sideboard])

  // Suggestions follow the deck: asked again (after a short pause) whenever
  // the Avatar or the cards change, only while the Suggested view is open
  const deckKey = useMemo(
    () => [avatar?.name || '', ...[...new Set(mainboard.map((c) => c.name))].sort()].join('|'),
    [avatar, mainboard],
  )
  useEffect(() => {
    if (!suggestedOnly) return undefined
    let live = true
    const timer = setTimeout(() => {
      const [av, ...names] = deckKey.split('|')
      fetchSuggestions({ avatar: av || null, cards: names.filter(Boolean), limit: 48 })
        .then((res) => {
          if (!live) return
          setSuggestions(res.suggestions || [])
          setSuggestMeta({ decks: res.decks_considered, sameAvatar: res.same_avatar_decks })
        })
        .catch(() => { if (live) setSuggestions([]) })
    }, suggestions ? 500 : 0)
    return () => { live = false; clearTimeout(timer) }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [suggestedOnly, deckKey])

  const suggestionHints = useMemo(() => {
    const hints = new Map()
    for (const sug of suggestions || []) {
      hints.set(sug.name, `In ${Math.round(sug.share)}% of similar decks${sug.win_rate != null ? ` · ${Math.round(sug.win_rate)}% win` : ''}`)
    }
    return hints
  }, [suggestions])

  const setNames = useMemo(() => {
    const names = new Set()
    for (const c of cards || []) for (const s of c.all_sets || []) names.add(s)
    return [...names].sort()
  }, [cards])

  const filtered = useMemo(() => {
    if (!cards) return []
    const q = query.trim().toLowerCase()
    let pool = cards
    if (suggestedOnly) {
      const byName = new Map(cards.map((c) => [c.name, c]))
      pool = (suggestions || []).map((sug) => byName.get(sug.name)).filter(Boolean)
    }
    return pool.filter((c) => {
      if (q && !(c.name.toLowerCase().includes(q)
        || (c.sub_types || '').toLowerCase().includes(q)
        || (c.rules_text || '').toLowerCase().includes(q))) return false
      if (types.size && !types.has(c.type)) return false
      if (elements.size) {
        const els = cardElements(c)
        if (!els.some((e) => elements.has(e))) return false
      }
      if (rarities.size && !rarities.has(c.rarity)) return false
      if (costs.size && (c.type === 'Site' || c.type === 'Avatar' || !costs.has(costBucket(c)))) return false
      if (setName && !(c.all_sets || []).includes(setName)) return false
      if (inDeckOnly && !counts.deck.has(c.name) && !counts.coll.has(c.name)) return false
      return true
    })
  }, [cards, query, types, elements, rarities, costs, setName, inDeckOnly, counts, suggestedOnly, suggestions])

  // New filters start from the top of the list again
  useEffect(() => { setShown(PAGE) }, [query, types, elements, rarities, costs, setName, inDeckOnly, suggestedOnly])

  // Render more cards as the end of the grid scrolls into view
  useEffect(() => {
    const el = sentinel.current
    if (!el || typeof IntersectionObserver === 'undefined') return undefined
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) setShown((n) => n + PAGE)
    }, { rootMargin: '600px' })
    io.observe(el)
    return () => io.disconnect()
  }, [filtered.length, shown])

  const anyFilter = search || types.size || elements.size || rarities.size || costs.size || setName || inDeckOnly || suggestedOnly
  const clear = () => {
    setSearch(''); setTypes(new Set()); setElements(new Set()); setRarities(new Set())
    setCosts(new Set()); setSetName(''); setInDeckOnly(false); setSuggestedOnly(false)
  }

  return (
    <div className="space-y-3">
      <div className="bg-bg-surface border border-border rounded-lg p-3 space-y-2">
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search name, type line or rules text…"
          className="w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm focus:outline-none focus:border-secondary"
        />
        <div className="flex flex-wrap gap-1">
          {TYPES.map((t) => <Chip key={t} active={types.has(t)} onClick={() => setTypes((s) => toggle(s, t))}>{t}</Chip>)}
        </div>
        <div className="flex flex-wrap gap-1 items-center">
          {ELEMENTS.map((e) => (
            <Chip key={e} active={elements.has(e)} onClick={() => setElements((s) => toggle(s, e))}>
              <span className={`inline-block w-2 h-2 rounded-full mr-1 ${ELEMENT_DOT[e]}`} />{e}
            </Chip>
          ))}
          <span className="w-2" />
          {COSTS.map((c) => <Chip key={c} active={costs.has(c)} onClick={() => setCosts((s) => toggle(s, c))} title="Mana cost">{c}</Chip>)}
        </div>
        <div className="flex flex-wrap gap-1 items-center">
          {RARITIES.map((r) => <Chip key={r} active={rarities.has(r)} onClick={() => setRarities((s) => toggle(s, r))}>{r}</Chip>)}
          <select
            value={setName}
            onChange={(e) => setSetName(e.target.value)}
            className="bg-bg-elevated border border-border rounded px-2 py-1 text-xs"
            aria-label="Set"
          >
            <option value="">All sets</option>
            {setNames.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <Chip active={inDeckOnly} onClick={() => setInDeckOnly((v) => !v)}>In my deck</Chip>
          <Chip
            active={suggestedOnly}
            onClick={() => setSuggestedOnly((v) => !v)}
            title="Cards that similar public Top 8 decks play, best match first"
          >
            ★ Suggested
          </Chip>
          {anyFilter ? (
            <button type="button" onClick={clear} className="text-xs text-secondary hover:underline ml-1">Clear</button>
          ) : null}
        </div>
        <p className="text-xs text-text-muted">
          {cards ? `${filtered.length} cards` : ''}
          {suggestedOnly && suggestMeta && (
            <span>
              {' · '}suggested from {suggestMeta.decks} public Top 8 deck lists
              {suggestMeta.sameAvatar != null ? ` (${suggestMeta.sameAvatar} with your Avatar)` : ''}, best match first
            </span>
          )}
        </p>
      </div>

      {error && <p className="text-sm text-accent-red">{error}</p>}
      {!cards && !error && <Spinner className="py-10" />}

      {cards && (
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-6 gap-2">
          {filtered.slice(0, shown).map((card) => (
            <CardTile
              key={card.name}
              card={card}
              deckCount={counts.deck.get(card.name) || 0}
              collCount={counts.coll.get(card.name) || 0}
              isCurrentAvatar={avatar?.name === card.name}
              onAdd={onAdd}
              onRemove={onRemove}
              onSetAvatar={onSetAvatar}
              onCardClick={onCardClick}
              hint={suggestedOnly ? suggestionHints.get(card.name) : null}
            />
          ))}
        </div>
      )}
      {cards && suggestedOnly && suggestions === null && <Spinner className="py-6" />}
      {cards && shown < filtered.length && (
        <div ref={sentinel} className="flex justify-center py-3">
          <button type="button" onClick={() => setShown((n) => n + PAGE)} className="text-xs text-text-muted hover:text-text">
            Show more ({filtered.length - shown} left)
          </button>
        </div>
      )}
      {cards && filtered.length === 0 && !(suggestedOnly && suggestions === null) && (
        <p className="text-sm text-text-muted text-center py-8">No cards match these filters.</p>
      )}
    </div>
  )
}

function Row({ card, section, onAdd, onRemove, onCardClick }) {
  const n = card.quantity || 1
  return (
    <div className="group flex items-center gap-1.5 py-0.5 text-sm">
      <span className="w-5 text-right tabular-nums text-secondary font-semibold">{n}</span>
      <button type="button" onClick={() => onCardClick(card)} className="flex-1 min-w-0 truncate text-left hover:text-secondary" title={card.name}>
        {card.name}
      </button>
      {!isSite(card) && card.cost != null && <span className="text-xs text-text-muted tabular-nums w-4 text-right">{card.cost}</span>}
      <button type="button" onClick={() => onRemove(card.name, section)} aria-label={`Remove one ${card.name}`} className="w-6 h-6 rounded bg-bg-raised border border-border text-xs font-bold hover:border-secondary">−</button>
      <button type="button" onClick={() => onAdd(card, section)} aria-label={`Add one ${card.name}`} className="w-6 h-6 rounded bg-bg-raised border border-border text-xs font-bold hover:border-secondary">+</button>
    </div>
  )
}

const byCostThenName = (a, b) => (Number(a.cost ?? 0) - Number(b.cost ?? 0)) || a.name.localeCompare(b.name)
const byName = (a, b) => a.name.localeCompare(b.name)

function Group({ title, cards, section, onAdd, onRemove, onCardClick, sort = byCostThenName, big = false, empty, headerOnly = false }) {
  if (!cards.length && !empty) return null
  return (
    <div className={big ? 'pt-2' : 'pt-1'}>
      <h4 className={big
        ? 'text-sm font-semibold uppercase tracking-wider text-text flex justify-between border-b border-border pb-1 mb-1'
        : 'text-[11px] font-semibold uppercase tracking-wider text-text-muted flex justify-between mt-1'}
      >
        <span>{title}</span><span className="tabular-nums">{countCards(cards)}</span>
      </h4>
      {cards.length === 0 && empty && <p className="text-xs text-text-muted py-1">{empty}</p>}
      {!headerOnly && [...cards].sort(sort).map((c) => (
        <Row key={c.name} card={c} section={section} onAdd={onAdd} onRemove={onRemove} onCardClick={onCardClick} />
      ))}
    </div>
  )
}

export function DeckListPanel({ avatar, mainboard, sideboard, onAdd, onRemove, onCardClick, onPickAvatar }) {
  const spellbook = mainboard.filter((c) => !isSite(c))
  const atlas = mainboard.filter(isSite)
  const groups = SPELL_GROUPS.map((t) => [t, spellbook.filter((c) => (c.type || '').includes(t))])
  const other = spellbook.filter((c) => !SPELL_GROUPS.some((t) => (c.type || '').includes(t)))
  return (
    <div className="bg-bg-surface border border-border rounded-lg p-3 space-y-1">
      <div className="flex items-center gap-2 pb-1">
        {avatar?.image ? (
          <img src={sizedImage(`/card-images/${avatar.image}`, 200)} alt="" className="w-10 h-14 object-cover rounded" />
        ) : (
          <div className="w-10 h-14 rounded bg-bg-elevated border border-dashed border-border" />
        )}
        <div className="flex-1 min-w-0">
          <p className="text-[11px] uppercase tracking-wider text-text-muted">Avatar</p>
          <p className="text-sm font-semibold truncate">{avatar ? avatar.name : 'None yet'}</p>
        </div>
        <button type="button" onClick={onPickAvatar} className="text-xs text-secondary hover:underline">{avatar ? 'Change' : 'Pick'}</button>
      </div>

      <Group title="Spellbook" cards={spellbook} section="mainboard" onAdd={onAdd} onRemove={onRemove} onCardClick={onCardClick} big headerOnly empty="Add cards with the + Deck buttons." />
      {groups.map(([t, list]) => (
        <Group key={t} title={t} cards={list} section="mainboard" onAdd={onAdd} onRemove={onRemove} onCardClick={onCardClick} />
      ))}
      <Group title="Other" cards={other} section="mainboard" onAdd={onAdd} onRemove={onRemove} onCardClick={onCardClick} />

      <Group title="Atlas" cards={atlas} section="mainboard" onAdd={onAdd} onRemove={onRemove} onCardClick={onCardClick} sort={byName} big empty="Add Sites with the + Atlas buttons." />
      <Group title="Collection" cards={sideboard} section="sideboard" onAdd={onAdd} onRemove={onRemove} onCardClick={onCardClick} big empty="Optional, up to 10 cards." />
    </div>
  )
}

/** Two panes on wide screens; Cards / Deck tabs on phones. */
export default function BuilderWorkspace({ avatar, mainboard, sideboard, onAdd, onRemove, onSetAvatar, onCardClick, avatarPickSignal, deckCheck }) {
  const [tab, setTabState] = useState('cards')
  const tabsRef = useRef(null)
  // Phones: switching tabs from far down the page starts at the top of the tab
  const setTab = useCallback((next) => {
    setTabState(next)
    const el = tabsRef.current
    if (el?.parentElement && el.parentElement.getBoundingClientRect().top < 0) {
      setTimeout(() => el.parentElement?.scrollIntoView({ block: 'start' }), 0)
    }
  }, [])
  const [pickType, setPickType] = useState(null)
  const browserTop = useRef(null)
  const deckTotal = countCards(mainboard) + (avatar ? 1 : 0)

  const pickAvatar = useCallback(() => {
    setPickType('Avatar')
    setTab('cards')
    // let the filter update first, then bring the grid into view
    setTimeout(() => browserTop.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 0)
  }, [setTab])

  useEffect(() => { if (avatarPickSignal) pickAvatar() }, [avatarPickSignal, pickAvatar])

  const setAvatarAndContinue = useCallback((card) => {
    onSetAvatar(card)
    setPickType(null)
  }, [onSetAvatar])

  return (
    <div className="scroll-mt-16">
      <div ref={tabsRef} className="lg:hidden sticky top-16 z-20 flex bg-bg-base/95 backdrop-blur border border-border rounded-lg overflow-hidden mb-3">
        {[['cards', 'Cards'], ['deck', `Deck (${deckTotal})`]].map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`flex-1 py-2 text-sm font-medium ${tab === key ? 'bg-secondary text-black' : 'text-text-muted'}`}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_380px] lg:gap-4 lg:items-start">
        <div ref={browserTop} className={`scroll-mt-20 ${tab === 'cards' ? '' : 'hidden'} lg:block`}>
          <CardBrowser
            key={pickType || 'all'}
            mainboard={mainboard}
            sideboard={sideboard}
            avatar={avatar}
            onAdd={onAdd}
            onRemove={onRemove}
            onSetAvatar={setAvatarAndContinue}
            onCardClick={onCardClick}
            initialType={pickType}
          />
        </div>
        <div className={`${tab === 'deck' ? '' : 'hidden'} lg:block lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:overflow-y-auto space-y-3`}>
          {deckCheck}
          <DeckListPanel
            avatar={avatar}
            mainboard={mainboard}
            sideboard={sideboard}
            onAdd={onAdd}
            onRemove={onRemove}
            onCardClick={onCardClick}
            onPickAvatar={pickAvatar}
          />
        </div>
      </div>
    </div>
  )
}
