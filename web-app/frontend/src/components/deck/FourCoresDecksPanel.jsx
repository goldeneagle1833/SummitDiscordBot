import { useEffect, useState } from 'react'
import Spinner from '@/components/ui/Spinner'
import { getFourCoresAccount, listFourCoresDecks, loadFourCoresDeck, fourCoresLinkHref } from '@/api/fourCores'

/** The signed-in player's Four Cores link status, or null while loading / signed out. */
export function useFourCoresAccount(signedIn) {
  const [account, setAccount] = useState(null)
  useEffect(() => {
    if (!signedIn) { setAccount(null); return undefined }
    let active = true
    getFourCoresAccount().then((a) => active && setAccount(a)).catch(() => {})
    return () => { active = false }
  }, [signedIn])
  return account
}

/**
 * Deck Visualizer panel listing the player's Four Cores decks (Summit's saved
 * copy). Tapping one loads it. Not linked yet: a Link Four Cores button that
 * comes back to this page.
 */
export default function FourCoresDecksPanel({ account, onLoaded, onClose }) {
  const [decks, setDecks] = useState(null)
  const [error, setError] = useState(null)
  const [loadingId, setLoadingId] = useState(null)
  const [filter, setFilter] = useState('')

  useEffect(() => {
    if (!account?.linked) return undefined
    let active = true
    listFourCoresDecks()
      .then((d) => active && setDecks(d.decks || []))
      .catch((err) => active && setError(err.message || 'Could not load your Four Cores decks'))
    return () => { active = false }
  }, [account?.linked])

  const load = async (deck) => {
    setLoadingId(deck.id)
    setError(null)
    try {
      onLoaded(await loadFourCoresDeck(deck.id))
    } catch (err) {
      setError(err.message || 'Could not load that deck')
    } finally {
      setLoadingId(null)
    }
  }

  const q = filter.trim().toLowerCase()
  const shown = (decks || []).filter((d) => !q || `${d.name} ${d.avatar || ''}`.toLowerCase().includes(q))

  return (
    <div className="bg-bg-surface border border-border rounded-lg p-4 space-y-3">
      <div className="flex items-center gap-2">
        <span className="font-medium text-sm flex-1">
          Your Four Cores decks{account?.username ? ` (${account.username})` : ''}
        </span>
        <button onClick={onClose} className="px-2 py-1.5 text-text-muted hover:text-text text-sm">Close</button>
      </div>

      {!account?.linked ? (
        <div className="space-y-2">
          <p className="text-sm text-text-muted">Link your Four Cores account to load your decks here.</p>
          <a
            href={fourCoresLinkHref('/deck-builder')}
            className="inline-block px-4 py-2 rounded bg-secondary text-black font-medium text-sm hover:bg-secondary/80"
          >
            Link Four Cores
          </a>
        </div>
      ) : (
        <>
          {error && <p className="text-sm text-accent-red">{error}</p>}
          {decks === null && !error && <Spinner className="py-4" />}
          {decks && decks.length === 0 && (
            <p className="text-sm text-text-muted text-center py-2">No decks on your Four Cores account yet.</p>
          )}
          {decks && decks.length > 5 && (
            <input
              type="text"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Search your Four Cores decks..."
              className="w-full bg-bg-elevated border border-border rounded px-3 py-1.5 text-sm focus:outline-none focus:border-secondary"
            />
          )}
          {shown.length > 0 && (
            <div className="space-y-1 max-h-64 overflow-y-auto">
              {shown.map((d) => (
                <button
                  key={d.id}
                  onClick={() => load(d)}
                  disabled={Boolean(loadingId)}
                  className="w-full flex items-center gap-3 px-3 py-2 bg-bg-elevated rounded hover:bg-bg-raised transition-colors text-left"
                >
                  <span className="flex-1 min-w-0">
                    <span className="text-sm font-medium truncate block">{d.name}</span>
                    <span className="text-xs text-text-muted">
                      {[d.avatar, d.format === 'limited' ? 'Limited' : null, d.is_private ? 'Private' : null].filter(Boolean).join(' · ')}
                    </span>
                  </span>
                  {loadingId === d.id && <Spinner className="w-4 h-4" />}
                </button>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  )
}
