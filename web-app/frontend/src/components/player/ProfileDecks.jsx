import { useEffect, useState } from 'react'
import DeckVisualizer from '@/components/deck/DeckVisualizer'
import PsoDeckBuilderLink from '@/components/deck/PsoDeckBuilderLink'
import { getProfileFourCoresDecks, setFourCoresDeckShown, fourCoresLinkHref } from '@/api/fourCores'

const ELEMENT_COLORS = {
  AIR: 'text-sky-300 border-sky-300/40',
  EARTH: 'text-amber-300 border-amber-300/40',
  FIRE: 'text-red-400 border-red-400/40',
  WATER: 'text-blue-400 border-blue-400/40',
}

/** The profile's Four Cores decks for the Decks tab, or null while loading. */
export function useProfileDecks(playerId, key = 0) {
  const [data, setData] = useState(null)
  useEffect(() => {
    let active = true
    setData(null)
    getProfileFourCoresDecks(playerId)
      .then((d) => active && setData(d))
      .catch(() => active && setData({ decks: [], linked: false, is_owner: false }))
    return () => { active = false }
  }, [playerId, key])
  return data
}

/** Show the tab to the owner once linking is on, and to visitors when something is shared. */
export const hasProfileDecksTab = (data) =>
  Boolean(data && ((data.is_owner && (data.enabled || data.linked)) || data.decks?.length > 0))

/**
 * Decks tab. The owner sees every Four Cores deck with a "Show on profile"
 * switch (private Four Cores decks can't be shown); visitors see only the
 * decks the owner shared. Tapping a deck opens its list.
 */
export default function ProfileDecks({ playerId, data, onChanged }) {
  const [open, setOpen] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [shown, setShown] = useState({})

  if (!data) return <p className="text-sm text-text-muted">Loading decks...</p>
  const owner = data.is_owner

  if (owner && !data.linked) {
    return (
      <div className="bg-bg-surface border border-border rounded-lg p-6 text-center space-y-3">
        <p className="text-sm text-text-muted">
          Link your Four Cores account to see your decks here. You pick which ones visitors can see.
        </p>
        <a
          href={fourCoresLinkHref(`/player/${encodeURIComponent(playerId)}?tab=decks`)}
          className="inline-block px-4 py-2 rounded-lg bg-secondary text-black font-medium text-sm hover:bg-secondary/80"
        >
          Link Four Cores
        </a>
      </div>
    )
  }

  const decks = data.decks || []
  const isShown = (d) => (d.id in shown ? shown[d.id] : d.shown)

  const toggle = async (d) => {
    const next = !isShown(d)
    setBusy(d.id)
    setError(null)
    try {
      await setFourCoresDeckShown(d.id, next)
      setShown((s) => ({ ...s, [d.id]: next }))
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not change that deck')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-display text-text-primary">Decks</h2>
        {owner && (
          <span className="text-xs text-text-muted">
            From Four Cores{data.username ? ` (${data.username})` : ''}. Only decks you turn on show to visitors.
          </span>
        )}
      </div>
      {error && <p className="text-sm text-accent-red">{error}</p>}
      {decks.length === 0 && (
        <p className="text-sm text-text-muted">
          {owner ? 'No decks on your Four Cores account yet.' : 'No decks shared yet.'}
        </p>
      )}
      <div className="space-y-2">
        {decks.map((d) => {
          const expanded = open === d.id
          const count = (rows) => rows.reduce((n, c) => n + (Number(c.quantity ?? c.qty) || 0), 0)
          return (
            <div key={d.id} className="bg-bg-surface border border-border rounded-lg">
              <div className="flex flex-wrap items-center gap-3 p-3">
                <button type="button" onClick={() => setOpen(expanded ? null : d.id)} className="flex-1 min-w-0 text-left">
                  <span className="block text-sm font-semibold text-text-primary truncate">{d.name}</span>
                  <span className="flex flex-wrap items-center gap-1.5 mt-1 text-xs text-text-muted">
                    {d.avatar && <span>{d.avatar}</span>}
                    {d.elements?.map((el) => (
                      <span key={el} className={`px-1.5 rounded border ${ELEMENT_COLORS[el] || 'border-border'}`}>
                        {el.charAt(0) + el.slice(1).toLowerCase()}
                      </span>
                    ))}
                    {d.format === 'limited' && <span>· Limited</span>}
                    <span>· {count(d.spellbook)} spells, {count(d.atlas)} sites</span>
                  </span>
                  {d.record?.games > 0 && (
                    <span className="block mt-1 text-xs text-text-muted" data-testid="deck-record">
                      <span className="text-accent-green">{d.record.wins}W</span>
                      {' / '}
                      <span className="text-accent-red">{d.record.losses}L</span>
                      {' '}({d.record.win_rate}%) · {d.record.games} {d.record.games === 1 ? 'game' : 'games'}
                    </span>
                  )}
                </button>
                {owner && (
                  <label
                    className={`flex items-center gap-2 text-xs whitespace-nowrap ${d.is_private ? 'text-text-muted' : 'text-text-primary'}`}
                    title={d.is_private ? 'Private on Four Cores. Make it public there to show it here.' : undefined}
                  >
                    <input
                      type="checkbox"
                      checked={isShown(d) && !d.is_private}
                      disabled={d.is_private || busy === d.id}
                      onChange={() => toggle(d)}
                      className="accent-secondary"
                    />
                    {d.is_private ? 'Private on Four Cores' : 'Show on profile'}
                  </label>
                )}
              </div>
              {expanded && (
                <div className="border-t border-border p-3 space-y-3">
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    {d.url && (
                      <a href={d.url} target="_blank" rel="noopener noreferrer" className="text-sm text-secondary hover:underline">
                        View on Four Cores ↗
                      </a>
                    )}
                    <PsoDeckBuilderLink
                      deckName={d.name}
                      avatarName={d.avatar}
                      spellbook={d.spellbook}
                      atlas={d.atlas}
                      collection={d.collection}
                      fourCores={false}
                    />
                  </div>
                  <DeckVisualizer spellbook={d.spellbook} atlas={d.atlas} sideboard={d.collection} />
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
