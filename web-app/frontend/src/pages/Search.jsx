import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { findDecks, findPlayers, logSearch, searchSite } from '@/api/search'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'
import {
  DECK_EXAMPLES, ElementIcons, GROUPS, PLAYER_EXAMPLES, PLAYER_QUESTION, playerPicture, resultKey, resultLink, resultSubtitle, resultTitle,
} from '@/components/search/searchBits'

const TABS = [
  { key: 'all', label: 'Everything' },
  { key: 'decks', label: 'Find a deck' },
  { key: 'players', label: 'Find a player' },
]

function TabBar({ tab, onChange }) {
  return (
    <div className="flex gap-1 border-b border-border" role="tablist">
      {TABS.map((t) => (
        <button
          key={t.key}
          role="tab"
          aria-selected={tab === t.key}
          onClick={() => onChange(t.key)}
          className={`px-4 py-2 text-sm font-semibold -mb-px border-b-2 transition-colors ${tab === t.key ? 'border-secondary text-text' : 'border-transparent text-text-muted hover:text-text'}`}
        >
          {t.label}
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

  // Name matches plus the deck finder and the player finder; one saved
  // entry counts everything shown.
  useEffect(() => {
    if (q.length < 2) {
      setState({ loading: false, groups: {} })
      setDecks({ loading: false, items: [] })
      setPlayers({ loading: false, items: [] })
      return
    }
    let alive = true
    const finders = q.length >= 3
    setState((s) => ({ ...s, loading: true }))
    setDecks({ loading: finders, items: [] })
    setPlayers({ loading: finders, items: [] })
    const site = searchSite(q, { limit: 10 })
      .then((d) => { const groups = d.groups || {}; if (alive) setState({ loading: false, groups }); return groups })
      .catch(() => { if (alive) setState({ loading: false, groups: {} }); return {} })
    const deckReq = finders
      ? findDecks(q, 6, { save: false }).then((d) => d.decks || []).catch(() => [])
      : Promise.resolve([])
    const playerReq = finders
      ? findPlayers(q, 6, { save: false }).then((d) => d.players || []).catch(() => [])
      : Promise.resolve([])
    deckReq.then((items) => { if (alive) setDecks({ loading: false, items }) })
    playerReq.then((items) => { if (alive) setPlayers({ loading: false, items }) })
    Promise.all([site, deckReq, playerReq]).then(([groups, d, p]) => {
      if (!alive) return
      const named = Object.values(groups).reduce((n, g) => n + (g?.length || 0), 0)
      logSearch(q, named + d.length + p.length)
    })
    return () => { alive = false }
  }, [q])

  if (q.length < 2) return <p className="text-text-muted text-sm">Type at least 2 letters.</p>
  if (state.loading) return <div className="py-10 flex justify-center"><Spinner /></div>
  const shown = GROUPS.filter((g) => (state.groups[g.key] || []).length)
  const finding = decks.loading || players.loading
  if (!shown.length && !finding && !decks.items.length && !players.items.length) {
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
  // "a player who plays ..." shows the player finder first
  const finders = PLAYER_QUESTION.test(q) ? [playerSection, deckSection] : [deckSection, playerSection]
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {PLAYER_QUESTION.test(q) && finders}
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
      {!PLAYER_QUESTION.test(q) && finders}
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
  aggro: 'Fast', midrange: 'Midrange', control: 'Control', big: 'Big late game', swarm: 'Lots of minions',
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
      .then((d) => { if (alive) setState({ loading: false, decks: d.decks || [], error: '', understood: d.mode === 'claude' ? d.understood : null }) })
      .catch((err) => {
        if (!alive) return
        const msg = err?.status === 429 ? 'Too many searches, try again in a minute.' : 'Search failed, try again.'
        setState({ loading: false, decks: [], error: msg })
      })
    return () => { alive = false }
  }, [q])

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
        <p className="text-sm text-text-muted">No decks matched. Try different words.</p>
      )}
      {!state.loading && state.decks.length > 0 && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {state.decks.map((d) => <DeckCard key={d.deck_id} deck={d} />)}
        </div>
      )}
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
      .then((d) => { if (alive) setState({ loading: false, players: d.players || [], error: '', hint: d.hint, understood: d.mode === 'claude' ? d.understood : null }) })
      .catch((err) => {
        if (!alive) return
        const msg = err?.status === 429 ? 'Too many searches, try again in a minute.' : 'Search failed, try again.'
        setState({ loading: false, players: [], error: msg })
      })
    return () => { alive = false }
  }, [q])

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
    </div>
  )
}

export default function Search() {
  usePageTitle('Search')
  const [params, setParams] = useSearchParams()
  const tab = ['decks', 'players'].includes(params.get('tab')) ? params.get('tab') : 'all'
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
      ) : (
        <PlayerFinder q={q} onSearch={(text) => update({ q: text })} />
      )}
    </div>
  )
}
