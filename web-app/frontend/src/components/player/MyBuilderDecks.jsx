import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { listMyDecks, deleteSavedDeck } from '@/api/deckBuilder'
import useDeckBuilderPilot from '@/hooks/useDeckBuilderPilot'
import AvatarArtCard from './AvatarArtCard'
import { useAvatarImageFiles } from './ProfileDecks'

/** The signed-in player's saved deck builder decks, or null while loading. */
export function useMyBuilderDecks(isSelf, key = 0) {
  const [decks, setDecks] = useState(null)
  useEffect(() => {
    if (!isSelf) {
      setDecks(null)
      return undefined
    }
    let alive = true
    listMyDecks()
      .then((d) => alive && setDecks(Array.isArray(d) ? d : []))
      .catch(() => alive && setDecks([]))
    return () => { alive = false }
  }, [isSelf, key])
  return decks
}

const when = (s) => {
  if (!s) return ''
  const d = new Date(`${s.replace(' ', 'T')}Z`)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

/**
 * "My decks" on the owner's own profile Decks tab: every deck saved in the
 * deck builder. Private: only the owner sees this list.
 */
export default function MyBuilderDecks({ decks, onChanged }) {
  const imageFiles = useAvatarImageFiles()
  const newBuilder = useDeckBuilderPilot()
  const [confirm, setConfirm] = useState(null)
  const [error, setError] = useState(null)

  if (!decks) return <p className="text-sm text-text-muted">Loading your decks...</p>

  const open = (d) => (newBuilder ? `/deck-builder/build?deck=${d.id}` : '/deck-builder')

  const remove = async (d) => {
    if (confirm !== d.id) {
      setConfirm(d.id)
      return
    }
    setError(null)
    try {
      await deleteSavedDeck(d.id)
      setConfirm(null)
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not delete that deck')
    }
  }

  return (
    <div className="space-y-3" data-testid="my-builder-decks">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-display text-text-primary">My decks</h2>
        <span className="text-xs text-text-muted">Saved in the deck builder. Only you can see these.</span>
      </div>
      {error && <p className="text-sm text-accent-red">{error}</p>}
      {decks.length === 0 ? (
        <p className="text-sm text-text-muted">
          No saved decks yet. <Link to={newBuilder ? '/deck-builder/build' : '/deck-builder'} className="text-secondary hover:underline">Open the deck builder</Link>
        </p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {decks.map((d) => (
            <section key={d.id} aria-label={d.name} className="relative">
              <button
                type="button"
                onClick={() => remove(d)}
                onBlur={() => setConfirm((c) => (c === d.id ? null : c))}
                className={`absolute top-3 right-3 z-10 h-8 px-3 rounded-lg border text-xs bg-black/60 ${confirm === d.id ? 'border-accent-red text-accent-red' : 'border-white/20 text-gray-300 hover:text-white'}`}
              >
                {confirm === d.id ? 'Tap again to delete' : 'Delete'}
              </button>
              <Link to={open(d)} aria-label={`Open ${d.name} in the deck builder`} className="block w-full h-full text-left">
                <AvatarArtCard name={d.avatar || ''} imageFiles={imageFiles} className="h-full min-h-[170px] hover:border-secondary/60 transition-colors">
                  <div className="text-xs font-bold uppercase tracking-wider text-gray-300 pr-36">Saved deck</div>
                  <h3 className="text-xl font-bold text-white leading-tight mt-1 break-words">{d.name}</h3>
                  <div className="text-sm text-gray-300 mt-0.5">
                    {d.avatar}{d.avatar ? ' · ' : ''}{d.spellbook_count ?? 0} spells, {d.atlas_count ?? 0} sites
                    {d.collection_count ? `, ${d.collection_count} collection` : ''}
                  </div>
                  <div className="mt-auto pt-4 flex items-end justify-between gap-3">
                    <span className="text-xs text-gray-400">{when(d.updated_at) && `Updated ${when(d.updated_at)}`}</span>
                    <span className="text-sm font-semibold text-secondary">Open in builder &rarr;</span>
                  </div>
                </AvatarArtCard>
              </Link>
            </section>
          ))}
        </div>
      )}
    </div>
  )
}
