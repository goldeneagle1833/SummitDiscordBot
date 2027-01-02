import { useEffect, useRef, useState } from 'react'
import { searchSite, findDecks } from '@/api/search'
import { DECK_EXAMPLES, ElementIcons, resultSubtitle } from '@/components/search/searchBits'

const MIN_CHARS = 2

/** A pasted deck link (Curiosa, sorcerytcg.com, Play Sorcery Online) rather than words to search. */
export function looksLikeDeckUrl(text) {
  const t = (text || '').trim().toLowerCase()
  return t.startsWith('http') || /curiosa\.io|sorcerytcg\.com|playsorceryonline\.com|playsorcery\.online/.test(t)
}

/**
 * Deck Visualizer input: paste a deck link to load it, or type to search the
 * same decks the home page search finds — by name, player or event, or by how
 * they play ("fast fire flyers"). Only public event decks, staff picks and
 * featured decks, never ranked decks.
 */
export default function DeckSearchInput({ value, onChange, onLoadUrl, onPickDeck, loading }) {
  const [open, setOpen] = useState(false)
  const [nameHits, setNameHits] = useState([])
  const [playsLike, setPlaysLike] = useState(null) // null = not run yet
  const [searching, setSearching] = useState(false)
  const [finding, setFinding] = useState(false)
  const [activeIdx, setActiveIdx] = useState(-1)
  const timerRef = useRef(null)
  const seqRef = useRef(0)
  const findSeqRef = useRef(0)
  const boxRef = useRef(null)

  const q = (value || '').trim()
  const isUrl = looksLikeDeckUrl(q)
  const canSearch = !isUrl && q.length >= MIN_CHARS

  const rows = [
    ...nameHits.map((item) => ({ kind: 'deck', item })),
    ...(canSearch && playsLike === null ? [{ kind: 'find' }] : []),
    ...(playsLike || []).map((item) => ({ kind: 'deck', item, playsLike: true })),
  ]

  useEffect(() => {
    const handler = (e) => { if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', handler)
    return () => { document.removeEventListener('mousedown', handler); clearTimeout(timerRef.current) }
  }, [])

  const runNameSearch = async (text) => {
    const seq = ++seqRef.current
    setSearching(true)
    try {
      const data = await searchSite(text, { types: ['decks'], limit: 6 })
      if (seq === seqRef.current) setNameHits(data.groups?.decks || [])
    } catch {
      if (seq === seqRef.current) setNameHits([])
    } finally {
      if (seq === seqRef.current) setSearching(false)
    }
  }

  const runPlaysLike = async () => {
    if (!canSearch) return
    const seq = ++findSeqRef.current
    setOpen(true)
    setFinding(true)
    try {
      const data = await findDecks(q, 8)
      if (seq === findSeqRef.current) setPlaysLike(data.decks || [])
    } catch {
      if (seq === findSeqRef.current) setPlaysLike([])
    } finally {
      if (seq === findSeqRef.current) setFinding(false)
    }
  }

  const handleChange = (e) => {
    const val = e.target.value
    onChange(val)
    setPlaysLike(null)
    setActiveIdx(-1)
    findSeqRef.current++
    setFinding(false)
    clearTimeout(timerRef.current)
    const t = val.trim()
    if (looksLikeDeckUrl(t) || t.length < MIN_CHARS) {
      seqRef.current++
      setNameHits([])
      setSearching(false)
      return
    }
    setOpen(true)
    timerRef.current = setTimeout(() => runNameSearch(t), 250)
  }

  const pick = (row) => {
    if (!row) return
    if (row.kind === 'find') { runPlaysLike(); return }
    setOpen(false)
    onPickDeck(row.item)
  }

  const submit = () => {
    if (isUrl) { setOpen(false); onLoadUrl(q); return }
    runPlaysLike()
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      if (open && activeIdx >= 0 && rows[activeIdx]) pick(rows[activeIdx])
      else submit()
      return
    }
    if (!open || !rows.length) return
    if (e.key === 'ArrowDown') { e.preventDefault(); setActiveIdx((i) => Math.min(i + 1, rows.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActiveIdx((i) => Math.max(i - 1, 0)) }
    else if (e.key === 'Escape') setOpen(false)
  }

  const optionClass = (i) =>
    `w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-elevated transition-colors ${i === activeIdx ? 'bg-bg-elevated' : ''}`

  const showBox = open && !isUrl
  let idx = -1
  const deckButton = (row) => {
    idx += 1
    const i = idx
    const sub = resultSubtitle('decks', row.item)
    return (
      <button key={`${row.playsLike ? 'p' : 'n'}:${row.item.deck_id}`} type="button" role="option"
        aria-selected={i === activeIdx} onClick={() => pick(row)} className={optionClass(i)}>
        <span className="min-w-0 flex-1">
          <span className="block truncate">{row.item.deck_name}</span>
          {sub && <span className="block truncate text-xs text-text-muted">{sub}</span>}
        </span>
        <ElementIcons elements={row.item.elements} />
      </button>
    )
  }

  return (
    <div className="flex gap-2 flex-1 min-w-0">
      <div ref={boxRef} className="relative flex-1 min-w-0">
        <input
          type="search"
          role="combobox"
          aria-expanded={showBox}
          aria-autocomplete="list"
          aria-label="Paste a deck link or search decks"
          value={value}
          onChange={handleChange}
          onKeyDown={handleKeyDown}
          onFocus={() => setOpen(true)}
          placeholder="Deck link, or search decks"
          autoComplete="off"
          spellCheck={false}
          className="w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm focus:outline-none focus:border-secondary"
        />
        {showBox && (
          <div role="listbox" className="absolute z-50 w-full mt-1 bg-bg-surface border border-border rounded shadow-lg overflow-y-auto max-h-[60vh]">
            {q.length < MIN_CHARS ? (
              <div className="px-3 py-2 text-xs text-text-muted space-y-1">
                <div>Paste a Curiosa or sorcerytcg.com deck link, or type a deck name, player, event, or how a deck plays.</div>
                <div>Try: {DECK_EXAMPLES.slice(0, 2).map((ex, n) => (
                  <button key={ex} type="button" className="underline hover:text-text mr-2"
                    onClick={() => handleChange({ target: { value: ex } })}>{ex}{n === 0 ? ',' : ''}</button>
                ))}</div>
              </div>
            ) : (
              <>
                {nameHits.length > 0 && (
                  <div role="group" aria-label="Decks">
                    <div className="px-3 pt-2 pb-1 text-[11px] uppercase tracking-wide text-text-muted">Decks</div>
                    {rows.filter((r) => r.kind === 'deck' && !r.playsLike).map(deckButton)}
                  </div>
                )}
                {nameHits.length === 0 && !searching && playsLike === null && (
                  <div className="px-3 pt-2 text-xs text-text-muted">No deck names match.</div>
                )}
                {searching && nameHits.length === 0 && <div className="px-3 pt-2 text-xs text-text-muted">Searching...</div>}
                {playsLike === null ? (() => {
                  idx += 1
                  const i = idx
                  return (
                    <div className="border-t border-border mt-1">
                      <button type="button" role="option" aria-selected={i === activeIdx}
                        onClick={() => pick({ kind: 'find' })}
                        className={`${optionClass(i)} text-secondary font-semibold`}>
                        {finding ? 'Finding decks...' : `Find decks that play like "${q}"`}
                      </button>
                    </div>
                  )
                })() : (
                  <div role="group" aria-label="Plays like" className="border-t border-border mt-1">
                    <div className="px-3 pt-2 pb-1 text-[11px] uppercase tracking-wide text-text-muted">Plays like &ldquo;{q}&rdquo;</div>
                    {playsLike.length === 0 && <div className="px-3 pb-2 text-xs text-text-muted">No decks found.</div>}
                    {rows.filter((r) => r.playsLike).map(deckButton)}
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
      <button
        type="button"
        onClick={submit}
        disabled={loading || finding || !q}
        className="px-4 py-2 bg-secondary text-black rounded font-medium text-sm hover:bg-secondary/80 transition-colors disabled:opacity-40 shrink-0"
      >
        {loading ? 'Loading...' : isUrl || !q ? 'Load Deck' : 'Search'}
      </button>
    </div>
  )
}
