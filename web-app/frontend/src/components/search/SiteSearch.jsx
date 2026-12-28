import { useState, useEffect, useRef, useCallback, useId } from 'react'
import { useNavigate } from 'react-router-dom'
import { searchSite } from '@/api/search'
import { CARD_QUESTION, PLAYER_QUESTION } from '@/components/search/searchBits'
import {
  GROUPS, ElementIcons, playerPicture, resultKey, resultLink, resultSubtitle, resultTitle,
} from './searchBits'

const MIN_CHARS = 2
const DECKS_FIRST = ['decks', 'avatars']
const deckRank = (key) => (DECKS_FIRST.includes(key) ? DECKS_FIRST.indexOf(key) : DECKS_FIRST.length)

/**
 * One search box for the whole site (Home hero). Replaces the old
 * players-only box: players still come first and Enter still opens the top
 * player, plus cards, Avatars, decks, Top 8 events and articles, and a link
 * to the "plays like" deck finder.
 */
export default function SiteSearch({
  className = 'relative w-full max-w-md', decksFirst = false, autoFocus = false, onNavigate,
}) {
  const [query, setQuery] = useState('')
  const [groups, setGroups] = useState({})
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [activeIdx, setActiveIdx] = useState(-1)
  const timerRef = useRef(null)
  const requestSeqRef = useRef(0)
  const containerRef = useRef(null)
  const navigate = useNavigate()
  // Home and the top bar can both show a box, so ids are per box
  const id = useId()

  const q = query.trim()
  // The top bar search leads with decks then Avatars; the home box with players
  const ordered = decksFirst
    ? [...GROUPS].sort((a, b) => deckRank(a.key) - deckRank(b.key))
    : GROUPS
  // Flat list for keyboard navigation: results in group order, then actions
  const flat = []
  for (const g of ordered) {
    for (const item of groups[g.key] || []) flat.push({ type: g.key, item, to: resultLink(g.key, item) })
  }
  const resultCount = flat.length
  const avatar = decksFirst && q.length >= MIN_CHARS && groups.avatars?.[0]
  if (avatar) {
    flat.push({ type: 'action', label: `All ${avatar.name} decks`, to: `/deck-rec?avatar=${encodeURIComponent(avatar.name)}` })
  }
  if (q.length >= MIN_CHARS) {
    const deckAction = { type: 'action', label: `Find decks that play like "${q}"`, to: `/search?tab=decks&q=${encodeURIComponent(q)}` }
    const playerAction = { type: 'action', label: `Find players who play like "${q}"`, to: `/search?tab=players&q=${encodeURIComponent(q)}` }
    const cardAction = { type: 'action', label: `Find cards that fit "${q}"`, to: `/search?tab=cards&q=${encodeURIComponent(q)}` }
    // "a player who plays aggro water" puts the player finder first, "aggro cards" the card finder
    if (PLAYER_QUESTION.test(q)) flat.push(playerAction, deckAction, cardAction)
    else if (CARD_QUESTION.test(q)) flat.push(cardAction, deckAction, playerAction)
    else flat.push(deckAction, playerAction, cardAction)
    flat.push({ type: 'action', label: 'See all results', to: `/search?q=${encodeURIComponent(q)}` })
  } else {
    // Clicked in but nothing typed yet: ways in to the search page
    flat.push(
      { type: 'action', label: 'Open the search page', to: '/search' },
      { type: 'action', label: 'Find a deck by how it plays', to: '/search?tab=decks' },
      { type: 'action', label: 'Find a player by how they play', to: '/search?tab=players' },
      { type: 'action', label: 'Find a card by what it does', to: '/search?tab=cards' },
    )
  }

  const search = useCallback(async (text) => {
    const seq = ++requestSeqRef.current
    setLoading(true)
    try {
      const data = await searchSite(text, { limit: 4 })
      if (seq !== requestSeqRef.current) return // a newer request is in flight
      setGroups(data.groups || {})
      setActiveIdx(-1)
      setOpen(true)
    } catch {
      if (seq === requestSeqRef.current) setGroups({})
    } finally {
      if (seq === requestSeqRef.current) setLoading(false)
    }
  }, [])

  const handleInput = (e) => {
    const val = e.target.value
    setQuery(val)
    clearTimeout(timerRef.current)
    if (val.trim().length < MIN_CHARS) {
      requestSeqRef.current++ // invalidate in-flight requests
      setGroups({})
      setActiveIdx(-1)
      setLoading(false)
      return
    }
    setOpen(true)
    timerRef.current = setTimeout(() => search(val.trim()), 200)
  }

  const go = (entry) => {
    if (!entry) return
    setOpen(false)
    setQuery('')
    setGroups({})
    navigate(entry.to)
    onNavigate?.()
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter') {
      if (open && activeIdx >= 0 && flat[activeIdx]) go(flat[activeIdx])
      else if (resultCount > 0) go(flat[0])
      else if (q.length >= MIN_CHARS) go({ to: `/search?q=${encodeURIComponent(q)}` })
      return
    }
    if (!open) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActiveIdx((i) => Math.min(i + 1, flat.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActiveIdx((i) => Math.max(i - 1, 0))
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  useEffect(() => {
    const handler = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => {
      document.removeEventListener('mousedown', handler)
      clearTimeout(timerRef.current)
      requestSeqRef.current++
    }
  }, [])

  let idx = -1
  const optionClass = (i) =>
    `w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-elevated transition-colors ${i === activeIdx ? 'bg-bg-elevated' : ''}`

  return (
    <div ref={containerRef} className={className}>
      <input
        type="search"
        role="combobox"
        aria-expanded={open}
        aria-controls={`${id}listbox`}
        aria-activedescendant={activeIdx >= 0 ? `${id}option-${activeIdx}` : undefined}
        aria-autocomplete="list"
        aria-label="Search the site"
        autoFocus={autoFocus}
        value={query}
        onChange={handleInput}
        onKeyDown={handleKeyDown}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
        placeholder="Search players, cards, decks, articles..."
        autoComplete="off"
        spellCheck={false}
        className="w-full bg-bg-surface border border-border rounded-soft px-4 py-2 text-sm focus:outline-none focus:border-primary/60 placeholder:text-text-muted"
      />
      {open && (
        <div
          id={`${id}listbox`}
          role="listbox"
          className="absolute z-50 w-full mt-1 bg-bg-surface border border-border rounded-soft shadow-lg overflow-y-auto max-h-[70vh]"
        >
          {q.length < MIN_CHARS ? (
            <div className="px-3 pt-2 pb-1 text-xs text-text-muted">
              Type a player, card, Avatar, deck or event, or describe how a deck or player plays.
            </div>
          ) : resultCount === 0 && (
            <div className="px-4 py-2 text-sm text-text-muted">{loading ? 'Searching...' : 'No matches'}</div>
          )}
          {ordered.map((g) => {
            const items = groups[g.key] || []
            if (!items.length) return null
            return (
              <div key={g.key} role="group" aria-label={g.label}>
                <div className="px-3 pt-2 pb-1 text-[11px] uppercase tracking-wide text-text-muted">{g.label}</div>
                {items.map((item) => {
                  idx += 1
                  const i = idx
                  const pic = g.key === 'players' ? playerPicture(item) : null
                  const sub = resultSubtitle(g.key, item)
                  return (
                    <button
                      key={resultKey(g.key, item)}
                      id={`${id}option-${i}`}
                      role="option"
                      aria-selected={i === activeIdx}
                      onClick={() => go(flat[i])}
                      className={optionClass(i)}
                    >
                      {g.key === 'players' && (pic ? (
                        <img src={pic} alt="" className="w-6 h-6 rounded-full object-cover shrink-0" onError={(e) => { e.target.style.visibility = 'hidden' }} />
                      ) : (
                        <span className="w-6 h-6 rounded-full bg-border/40 inline-block shrink-0" />
                      ))}
                      <span className="min-w-0 flex-1">
                        <span className="block truncate">{resultTitle(g.key, item)}</span>
                        {sub && <span className="block truncate text-xs text-text-muted">{sub}</span>}
                      </span>
                      {g.key === 'decks' && <ElementIcons elements={item.elements} />}
                    </button>
                  )
                })}
              </div>
            )
          })}
          {flat.length > resultCount && (
            <div className={q.length >= MIN_CHARS ? 'border-t border-border mt-1' : ''}>
              {flat.slice(resultCount).map((entry, j) => {
                const i = resultCount + j
                return (
                  <button
                    key={entry.label}
                    id={`${id}option-${i}`}
                    role="option"
                    aria-selected={i === activeIdx}
                    onClick={() => go(entry)}
                    className={`${optionClass(i)} ${j === 0 ? 'text-secondary font-semibold' : 'text-text-muted'}`}
                  >
                    <span className="truncate">{entry.label}</span>
                  </button>
                )
              })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
