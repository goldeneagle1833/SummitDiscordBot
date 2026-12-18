import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { findCards, findDecks, findPlayers, logSearch, searchSite } from '@/api/search'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'
import {
  CARD_EXAMPLES, CARD_QUESTION, DECK_EXAMPLES, ElementIcons, GROUPS, PLAYER_EXAMPLES, PLAYER_QUESTION, playerPicture, resultKey, resultLink, resultSubtitle, resultTitle,
} from '@/components/search/searchBits'

const TABS = [
  { key: 'all', label: 'Everything', short: 'Everything' },
  { key: 'decks', label: 'Find a deck', short: 'Decks' },
  { key: 'players', label: 'Find a player', short: 'Players' },
  { key: 'cards', label: 'Find a card', short: 'Cards' },
]

function TabBar({ tab, onChange }) {
  return (
    <div className="flex gap-1 border-b border-border overflow-x-auto" role="tablist">
      {TABS.map((t) => (
        <button
          key={t.key}
          role="tab"
          aria-selected={tab === t.key}
          onClick={() => onChange(t.key)}
          className={`px-3 sm:px-4 py-2 whitespace-nowrap text-sm font-semibold -mb-px border-b-2 transition-colors ${tab === t.key ? 'border-secondary text-text' : 'border-transparent text-text-muted hover:text-text'}`}
        >
          <span className="sm:hidden">{t.short}</span>
          <span className="hidden sm:inline">{t.label}</span>
        </button>
      ))}
    </div>
  )
}

function FinderSection({ title, link, loading, children, count }) {
  if (!loading && !count) return null
  return (
    <section className="min-w-0 bg-bg-surface border border-border rounded-soft p-3 md:col-span-2">
      <div className="flex items-center justify-between gap-2 mb-2">
        <h2 className="text-xs uppercase tracking-wide text-text-muted">{title}</h2>
        {!loading && <Link to={link} className="text-xs text-secondary hover:underline shrink-0">See more &rarr;</Link>}
      </div>
      {loading ? <div className="py-6 flex justify-center"><Spinner /></div> : children}
    </section>
  )
}

function AllResults({ q }) {
  const [state, setState] = useState({ loading: false, groups: {} })
  const [decks, setDecks] = useState({ loading: false, items: [] })
  const [players, setPlayers] = useState({ loading: false, items: [] })
  const [cards, setCards] = useState({ loading: false, items: [] })

  // Name matches plus the deck, player and card finders; one saved
  // entry counts everything shown.
  useEffect(() => {
    if (q.length < 2) {
      setState({ loading: false, groups: {} })
      setDecks({ loading: false, items: [] })
      setPlayers({ loading: false, items: [] })
      setCards({ loading: false, items: [] })
      return
    }
    let alive = true
    const finders = q.length >= 3
    setState((s) => ({ ...s, loading: true }))
    setDecks({ loading: finders, items: [] })
    setPlayers({ loading: finders, items: [] })
    setCards({ loading: finders, items: [] })
    const site = searchSite(q, { limit: 10 })
      .then((d) => { const groups = d.groups || {}; if (alive) setState({ loading: false, groups }); return groups })
      .catch(() => { if (alive) setState({ loading: false, groups: {} }); return {} })
    const deckReq = finders
      ? findDecks(q, 6, { save: false }).then((d) => d.decks || []).catch(() => [])
      : Promise.resolve([])
    const playerReq = finders
      ? findPlayers(q, 6, { save: false }).then((d) => d.players || []).catch(() => [])
      : Promise.resolve([])
    const cardReq = finders
      ? findCards(q, 8, { save: false }).then((d) => d.cards || []).catch(() => [])
      : Promise.resolve([])
    deckReq.then((items) => { if (alive) setDecks({ loading: false, items }) })
    playerReq.then((items) => { if (alive) setPlayers({ loading: false, items }) })
    cardReq.then((items) => { if (alive) setCards({ loading: false, items }) })
    Promise.all([site, deckReq, playerReq, cardReq]).then(([groups, d, p, c]) => {
      if (!alive) return
      const named = Object.values(groups).reduce((n, g) => n + (g?.length || 0), 0)
      logSearch(q, named + d.length + p.length + c.length)
    })
    return () => { alive = false }
  }, [q])

  if (q.length < 2) return <p className="text-text-muted text-sm">Type at least 2 letters.</p>
  if (state.loading) return <div className="py-10 flex justify-center"><Spinner /></div>
  const shown = GROUPS.filter((g) => (state.groups[g.key] || []).length)
  const finding = decks.loading || players.loading || cards.loading
  if (!shown.length && !finding && !decks.items.length && !players.items.length && !cards.items.length) {
    return (
      <p className="text-text-muted text-sm">
        Nothing matched “{q}”. Try describing how a deck or player plays, like “aggressive fire flyers”.
      </p>
    )
  }
  const enc = encodeURIComponent(q)
  const deckSection = (
    <FinderSection key="deck-finder" title="Decks that play like this" link={`/search?tab=decks&q=${enc}`}
      loading={decks.loading} count={decks.items.length}>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {decks.items.map((d) => <DeckCard key={d.deck_id} deck={d} />)}
      </div>
    </FinderSection>
  )
  const playerSection = (
    <FinderSection key="player-finder" title="Players who play like this" link={`/search?tab=players&q=${enc}`}
      loading={players.loading} count={players.items.length}>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {players.items.map((p) => <PlayerCard key={p.user_id} player={p} />)}
      </div>
    </FinderSection>
  )
  const cardSection = (
    <FinderSection key="card-finder" title="Cards that fit" link={`/search?tab=cards&q=${enc}`}
      loading={cards.loading} count={cards.items.length}>
      <CardGrid cards={cards.items} />
    </FinderSection>
  )
  // "a player who plays ..." shows the player finder first, "aggro cards" the card finder
  const asksPlayer = PLAYER_QUESTION.test(q)
  const asksCard = !asksPlayer && CARD_QUESTION.test(q)
  const finders = asksPlayer ? [playerSection, deckSection, cardSection]
    : asksCard ? [cardSection, deckSection, playerSection]
      : [deckSection, playerSection, cardSection]
  const lead = asksPlayer || asksCard
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {lead && finders}
      {shown.map((g) => (
        <section key={g.key} className="min-w-0 bg-bg-surface border border-border rounded-soft p-3">
          <h2 className="text-xs uppercase tracking-wide text-text-muted mb-2">{g.label}</h2>
          <ul className="divide-y divide-border/60">
            {state.groups[g.key].map((item) => {
              const pic = g.key === 'players' ? playerPicture(item) : null
              const sub = resultSubtitle(g.key, item)
              return (
                <li key={resultKey(g.key, item)}>
                  <Link to={resultLink(g.key, item)} className="flex items-center gap-2 py-2 hover:text-secondary">
                    {g.key === 'players' && (pic
                      ? <img src={pic} alt="" className="w-7 h-7 rounded-full object-cover shrink-0" />
                      : <span className="w-7 h-7 rounded-full bg-border/40 inline-block shrink-0" />)}
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm">{resultTitle(g.key, item)}</span>
                      {sub && <span className="block truncate text-xs text-text-muted">{sub}</span>}
                    </span>
                    {g.key === 'decks' && item.staff_pick && <StaffPick />}
                    {g.key === 'decks' && <ElementIcons elements={item.elements} />}
                  </Link>
                </li>
              )
            })}
          </ul>
        </section>
      ))}
      {!lead && finders}
    </div>
  )
}

function StaffPick() {
  return <span className="text-[10px] uppercase tracking-wide px-1.5 py-0.5 rounded bg-secondary/15 text-secondary border border-secondary/30 shrink-0">Staff pick</span>
}

function DeckCard({ deck }) {
  return (
    <Link
      to={resultLink('decks', deck)}
      className="block min-w-0 overflow-hidden bg-bg-surface border border-border rounded-soft p-3 hover:border-secondary/60 transition-colors"
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="font-semibold truncate">{deck.deck_name}</div>
          <div className="text-xs text-text-muted truncate">
            {deck.avatar} · {deck.player}
          </div>
          <div className="text-xs text-text-muted truncate">{deck.featured ? `${deck.player}'s featured deck` : deck.event}</div>
        </div>
        <div className="flex flex-col items-end gap-1 shrink-0">
          <ElementIcons elements={deck.elements} size="w-5 h-5" />
          {deck.staff_pick && <StaffPick />}
        </div>
      </div>
      {deck.highlights?.length > 0 && (
        <div className="flex flex-wrap gap-1 mt-2">
          {deck.highlights.map((h) => (
            <span key={h} className="text-[11px] px-2 py-0.5 rounded-full bg-bg-elevated border border-border text-text/80">{h}</span>
          ))}
        </div>
      )}
      {(deck.matched_cards?.length > 0 || deck.key_cards?.length > 0) && (
        <div className="text-xs text-text-muted mt-2 truncate">
          {deck.matched_cards?.length > 0
            ? <>Plays <span className="text-text">{deck.matched_cards.join(', ')}</span></>
            : <>Key cards: {deck.key_cards.join(', ')}</>}
        </div>
      )}
    </Link>
  )
}

const STYLE_LABELS = {
  aggro: 'Aggro', midrange: 'Midrange', control: 'Control', big: 'Big late game', swarm: 'Lots of minions',
  spells: 'Spell heavy', burn: 'Burn', removal: 'Removal', draw: 'Card draw', artifacts: 'Artifacts',
  auras: 'Auras', undead: 'Undead', sites: 'Sites',
}

/** What the finder took from the question, so people can see why decks matched. */
function Understood({ spec }) {
  if (!spec) return null
  const bits = [
    ...(spec.avatars || []),
    ...(spec.elements || []),
    ...(spec.avoid_elements || []).map((e) => `No ${e}`),
    ...(spec.styles || []).map((s) => STYLE_LABELS[s] || s),
    ...(spec.keywords || []),
    ...(spec.cards || []),
  ]
  if (!bits.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      <span className="text-text-muted">Looking for:</span>
      {bits.map((b) => (
        <span key={b} className="px-2 py-0.5 rounded-full bg-secondary/15 border border-secondary/30 text-secondary">{b}</span>
      ))}
    </div>
  )
}

function DeckFinder({ q, onSearch }) {
  const [text, setText] = useState(q)
  const [state, setState] = useState({ loading: false, decks: [], error: '', understood: null })

  useEffect(() => { setText(q) }, [q])

  useEffect(() => {
    if (q.length < 3) { setState({ loading: false, decks: [], error: '' }); return }
    let alive = true
    setState((s) => ({ ...s, loading: true, error: '' }))
    findDecks(q, 12)
      .then((d) => { if (alive) setState({ loading: false, more: !!d.more, decks: d.decks || [], error: '', hint: d.hint, understood: d.mode === 'claude' ? d.understood : null }) })
      .catch((err) => {
        if (!alive) return
        const msg = err?.status === 429 ? 'Too many searches, try again in a minute.' : 'Search failed, try again.'
        setState({ loading: false, decks: [], error: msg })
      })
    return () => { alive = false }
  }, [q])

  const loadMore = () => {
    setState((s) => ({ ...s, moreLoading: true }))
    findDecks(q, 12, { offset: state.decks.length })
      .then((d) => setState((s) => {
        const seen = new Set(s.decks.map((x) => x.deck_id))
        const extra = (d.decks || []).filter((x) => !seen.has(x.deck_id))
        return { ...s, moreLoading: false, more: !!d.more && extra.length > 0, decks: [...s.decks, ...extra] }
      }))
      .catch(() => setState((s) => ({ ...s, moreLoading: false })))
  }

  const submit = (e) => {
    e.preventDefault()
    onSearch(text.trim())
  }

  return (
    <div className="space-y-4">
      <form onSubmit={submit} className="space-y-2">
        <label htmlFor="deck-finder-input" className="block text-sm text-text/80">
          Describe how you want the deck to play. Mention an Avatar, elements, cards or a style.
        </label>
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            id="deck-finder-input"
            type="text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={300}
            placeholder="e.g. aggressive fire deck with lots of flyers"
            className="flex-1 bg-bg-surface border border-border rounded-soft px-4 py-2 text-sm focus:outline-none focus:border-primary/60 placeholder:text-text-muted"
          />
          <button
            type="submit"
            disabled={text.trim().length < 3}
            className="h-10 px-5 rounded-soft bg-secondary hover:bg-secondary-light text-bg-dark font-bold disabled:opacity-50"
          >
            Find decks
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          {DECK_EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => onSearch(ex)}
              className="text-xs px-3 py-1 rounded-full border border-border text-text-muted hover:text-text hover:border-secondary/60"
            >
              {ex}
            </button>
          ))}
        </div>
      </form>
      <p className="text-xs text-text-muted">
        Suggestions come only from public tournament decks, staff picks and the featured decks players show on their profiles.
      </p>
      {state.loading && <div className="py-10 flex justify-center"><Spinner /></div>}
      {!state.loading && <Understood spec={state.understood} />}
      {state.error && <p className="text-sm text-accent-red">{state.error}</p>}
      {!state.loading && !state.error && q.length >= 3 && state.decks.length === 0 && (
        <p className="text-sm text-text-muted">{state.hint || 'No decks matched. Try different words.'}</p>
      )}
      {!state.loading && state.decks.length > 0 && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {state.decks.map((d) => <DeckCard key={d.deck_id} deck={d} />)}
        </div>
      )}
      {!state.loading && <ShowMore more={state.more} loading={state.moreLoading} onClick={loadMore} />}
    </div>
  )
}

function CardResult({ card }) {
  const [imgOk, setImgOk] = useState(true)
  const stats = [
    card.type,
    card.cost != null ? `${card.cost} cost` : null,
    card.type === 'Minion' && card.attack != null ? `${card.attack} attack` : null,
  ].filter(Boolean).join(' · ')
  return (
    <Link
      to={resultLink('cards', card)}
      className="min-w-0 flex gap-3 bg-bg-surface border border-border rounded-soft p-3 hover:border-secondary/60 transition-colors"
    >
      {card.image_url && imgOk
        ? <img src={card.image_url} alt="" loading="lazy" onError={() => setImgOk(false)}
            className="w-16 h-[5.6rem] object-cover rounded-sm bg-bg-elevated shrink-0" />
        : <span className="w-16 h-[5.6rem] rounded-sm bg-border/40 shrink-0" />}
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-semibold truncate">{card.name}</span>
          <ElementIcons elements={card.elements} />
        </div>
        <div className="text-xs text-text-muted truncate">{stats}</div>
        {card.rules && <div className="text-xs text-text/80 mt-1 line-clamp-2">{card.rules}</div>}
        <div className="flex flex-wrap gap-1 mt-1.5">
          {card.reasons?.map((r) => (
            <span key={r} className="text-[11px] px-2 py-0.5 rounded-full bg-secondary/15 text-secondary">{r}</span>
          ))}
          {card.decks > 0 && (
            <span className="text-[11px] px-2 py-0.5 rounded-full bg-bg-elevated border border-border text-text-muted">
              In {card.decks} public deck{card.decks === 1 ? '' : 's'}
            </span>
          )}
        </div>
      </div>
    </Link>
  )
}

function CardGrid({ cards }) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {cards.map((c) => <CardResult key={c.name} card={c} />)}
    </div>
  )
}

function CardFinder({ q, onSearch }) {
  const [text, setText] = useState(q)
  const [state, setState] = useState({ loading: false, cards: [], error: '', understood: null })

  useEffect(() => { setText(q) }, [q])

  useEffect(() => {
    if (q.length < 3) { setState({ loading: false, cards: [], error: '' }); return }
    let alive = true
    setState((s) => ({ ...s, loading: true, error: '' }))
    findCards(q, 24)
      .then((d) => { if (alive) setState({ loading: false, more: !!d.more, cards: d.cards || [], error: '', hint: d.hint, understood: d.mode === 'claude' ? d.understood : null }) })
      .catch((err) => {
        if (!alive) return
        const msg = err?.status === 429 ? 'Too many searches, try again in a minute.' : 'Search failed, try again.'
        setState({ loading: false, cards: [], error: msg })
      })
    return () => { alive = false }
  }, [q])

  const loadMore = () => {
    setState((s) => ({ ...s, moreLoading: true }))
    findCards(q, 24, { offset: state.cards.length })
      .then((d) => setState((s) => {
        const seen = new Set(s.cards.map((x) => x.name))
        const extra = (d.cards || []).filter((x) => !seen.has(x.name))
        return { ...s, moreLoading: false, more: !!d.more && extra.length > 0, cards: [...s.cards, ...extra] }
      }))
      .catch(() => setState((s) => ({ ...s, moreLoading: false })))
  }

  return (
    <div className="space-y-4">
      <form onSubmit={(e) => { e.preventDefault(); onSearch(text.trim()) }} className="space-y-2">
        <label htmlFor="card-finder-input" className="block text-sm text-text/80">
          Describe the cards you want. Mention a style, element, ability or cost.
        </label>
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            id="card-finder-input"
            type="text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={300}
            placeholder="e.g. cheap aggro Fire minions"
            className="flex-1 bg-bg-surface border border-border rounded-soft px-4 py-2 text-sm focus:outline-none focus:border-primary/60 placeholder:text-text-muted"
          />
          <button
            type="submit"
            disabled={text.trim().length < 3}
            className="h-10 px-5 rounded-soft bg-secondary hover:bg-secondary-light text-bg-dark font-bold disabled:opacity-50"
          >
            Find cards
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          {CARD_EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => onSearch(ex)}
              className="text-xs px-3 py-1 rounded-full border border-border text-text-muted hover:text-text hover:border-secondary/60"
            >
              {ex}
            </button>
          ))}
        </div>
      </form>
      <p className="text-xs text-text-muted">
        Cards are matched on what they do (cost, attack, abilities and rules text), and the ones played in the most public tournament decks come first.
      </p>
      {state.loading && <div className="py-10 flex justify-center"><Spinner /></div>}
      {!state.loading && <Understood spec={state.understood} />}
      {state.error && <p className="text-sm text-accent-red">{state.error}</p>}
      {!state.loading && !state.error && q.length >= 3 && state.cards.length === 0 && (
        <p className="text-sm text-text-muted">{state.hint || 'No cards matched. Try different words.'}</p>
      )}
      {!state.loading && state.cards.length > 0 && <CardGrid cards={state.cards} />}
      {!state.loading && <ShowMore more={state.more} loading={state.moreLoading} onClick={loadMore} />}
    </div>
  )
}

function ShowMore({ more, loading, onClick }) {
  if (!more) return null
  return (
    <div className="flex justify-center pt-1">
      <button
        type="button"
        onClick={onClick}
        disabled={loading}
        className="h-10 px-6 rounded-soft border border-border text-sm font-semibold hover:border-secondary/60 hover:text-secondary disabled:opacity-50"
      >
        {loading ? 'Loading…' : 'Show more'}
      </button>
    </div>
  )
}

function PlayerCard({ player }) {
  return (
    <Link
      to={player.page}
      className="min-w-0 block bg-bg-surface border border-border rounded-soft p-3 hover:border-secondary/60 transition-colors"
    >
      <div className="flex items-center gap-2 min-w-0">
        <span className="font-semibold text-text truncate">{player.display_name}</span>
        <ElementIcons elements={player.elements} />
      </div>
      {player.avatars?.length > 0 && (
        <div className="text-xs text-text-muted truncate mt-0.5">Plays {player.avatars.join(', ')}</div>
      )}
      <div className="flex flex-wrap gap-1 mt-2">
        {player.reasons.map((r) => (
          <span key={r} className="text-[11px] px-2 py-0.5 rounded-full bg-secondary/15 text-secondary">{r}</span>
        ))}
      </div>
      {player.styles?.length > 0 && (
        <div className="text-[11px] text-text-muted mt-1.5 truncate">Usually: {player.styles.join(' · ')}</div>
      )}
    </Link>
  )
}

function PlayerFinder({ q, onSearch }) {
  const [text, setText] = useState(q)
  const [state, setState] = useState({ loading: false, players: [], error: '', understood: null })

  useEffect(() => { setText(q) }, [q])

  useEffect(() => {
    if (q.length < 3) { setState({ loading: false, players: [], error: '' }); return }
    let alive = true
    setState((s) => ({ ...s, loading: true, error: '' }))
    findPlayers(q, 12)
      .then((d) => { if (alive) setState({ loading: false, more: !!d.more, players: d.players || [], error: '', hint: d.hint, understood: d.mode === 'claude' ? d.understood : null }) })
      .catch((err) => {
        if (!alive) return
        const msg = err?.status === 429 ? 'Too many searches, try again in a minute.' : 'Search failed, try again.'
        setState({ loading: false, players: [], error: msg })
      })
    return () => { alive = false }
  }, [q])

  const loadMore = () => {
    setState((s) => ({ ...s, moreLoading: true }))
    findPlayers(q, 12, { offset: state.players.length })
      .then((d) => setState((s) => {
        const seen = new Set(s.players.map((x) => x.user_id))
        const extra = (d.players || []).filter((x) => !seen.has(x.user_id))
        return { ...s, moreLoading: false, more: !!d.more && extra.length > 0, players: [...s.players, ...extra] }
      }))
      .catch(() => setState((s) => ({ ...s, moreLoading: false })))
  }

  return (
    <div className="space-y-4">
      <form onSubmit={(e) => { e.preventDefault(); onSearch(text.trim()) }} className="space-y-2">
        <label htmlFor="player-finder-input" className="block text-sm text-text/80">
          Describe the kind of player you&apos;re looking for. Mention an Avatar, elements, cards or a style.
        </label>
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            id="player-finder-input"
            type="text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={300}
            placeholder="e.g. a player who plays aggressive Water flyers"
            className="flex-1 bg-bg-surface border border-border rounded-soft px-4 py-2 text-sm focus:outline-none focus:border-primary/60 placeholder:text-text-muted"
          />
          <button
            type="submit"
            disabled={text.trim().length < 3}
            className="h-10 px-5 rounded-soft bg-secondary hover:bg-secondary-light text-bg-dark font-bold disabled:opacity-50"
          >
            Find players
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          {PLAYER_EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => onSearch(ex)}
              className="text-xs px-3 py-1 rounded-full border border-border text-text-muted hover:text-text hover:border-secondary/60"
            >
              {ex}
            </button>
          ))}
        </div>
      </form>
      <p className="text-xs text-text-muted">
        Uses only what players show publicly: their Avatars section and Card Stats when they made them public, and their featured deck.
      </p>
      {state.loading && <div className="py-10 flex justify-center"><Spinner /></div>}
      {!state.loading && <Understood spec={state.understood} />}
      {state.error && <p className="text-sm text-accent-red">{state.error}</p>}
      {!state.loading && !state.error && q.length >= 3 && state.players.length === 0 && (
        <p className="text-sm text-text-muted">{state.hint || 'No players matched. Try different words.'}</p>
      )}
      {!state.loading && state.players.length > 0 && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {state.players.map((p) => <PlayerCard key={p.user_id} player={p} />)}
        </div>
      )}
      {!state.loading && <ShowMore more={state.more} loading={state.moreLoading} onClick={loadMore} />}
    </div>
  )
}

export default function Search() {
  usePageTitle('Search')
  const [params, setParams] = useSearchParams()
  const tab = ['decks', 'players', 'cards'].includes(params.get('tab')) ? params.get('tab') : 'all'
  const q = (params.get('q') || '').trim()
  const [text, setText] = useState(q)

  useEffect(() => { setText(q) }, [q])

  const update = (next) => {
    const p = {}
    const nextTab = next.tab ?? tab
    const nextQ = next.q ?? q
    if (nextTab !== 'all') p.tab = nextTab
    if (nextQ) p.q = nextQ
    setParams(p)
  }

  return (
    <div className="max-w-5xl mx-auto px-4 py-6 space-y-4">
      <h1 className="text-2xl font-bold">Search</h1>
      <TabBar tab={tab} onChange={(t) => update({ tab: t })} />
      {tab === 'all' ? (
        <div className="space-y-4">
          <form onSubmit={(e) => { e.preventDefault(); update({ q: text.trim() }) }}>
            <input
              type="search"
              value={text}
              onChange={(e) => setText(e.target.value)}
              aria-label="Search the site"
              placeholder="Search players, cards, Avatars, decks, events, articles..."
              className="w-full bg-bg-surface border border-border rounded-soft px-4 py-2 text-sm focus:outline-none focus:border-primary/60 placeholder:text-text-muted"
            />
          </form>
          <AllResults q={q} />
        </div>
      ) : tab === 'decks' ? (
        <DeckFinder q={q} onSearch={(text) => update({ q: text })} />
      ) : tab === 'cards' ? (
        <CardFinder q={q} onSearch={(text) => update({ q: text })} />
      ) : (
        <PlayerFinder q={q} onSearch={(text) => update({ q: text })} />
      )}
    </div>
  )
}
