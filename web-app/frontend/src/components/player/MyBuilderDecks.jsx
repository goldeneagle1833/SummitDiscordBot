import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { listMyDecks, deleteSavedDeck, getPlayerPublicDecks, setDeckVisibility } from '@/api/deckBuilder'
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

/** A player's public deck builder decks for visitors, or null while loading. */
export function usePublicBuilderDecks(playerId, skip) {
  const [decks, setDecks] = useState(null)
  useEffect(() => {
    if (skip) {
      setDecks(null)
      return undefined
    }
    let alive = true
    getPlayerPublicDecks(playerId)
      .then((d) => alive && setDecks(d?.decks || []))
      .catch(() => alive && setDecks([]))
    return () => { alive = false }
  }, [playerId, skip])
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
function SavedTile({ d, imageFiles, to, label, corner }) {
  return (
    <section aria-label={d.name} className="relative">
      {corner}
      <Link to={to} aria-label={label} className="block w-full h-full text-left">
        <AvatarArtCard name={d.avatar || ''} imageFiles={imageFiles} className="h-full min-h-[170px] hover:border-secondary/60 transition-colors">
          <div className="text-xs font-bold uppercase tracking-wider text-gray-300 pr-52 min-h-7">{d.is_public ? 'Public deck' : 'Private deck'}</div>
          <h3 className="text-xl font-bold text-white leading-tight mt-1 break-words">{d.name}</h3>
          <div className="text-sm text-gray-300 mt-0.5">
            {d.avatar}{d.avatar ? ' · ' : ''}{d.spellbook_count ?? 0} spells, {d.atlas_count ?? 0} sites
            {d.collection_count ? `, ${d.collection_count} collection` : ''}
          </div>
          <div className="mt-auto pt-4 flex items-end justify-between gap-3">
            <span className="text-xs text-gray-400">{when(d.updated_at) && `Updated ${when(d.updated_at)}`}</span>
            <span className="text-sm font-semibold text-secondary">{label.startsWith('Open') ? 'Open in builder' : 'View deck'} &rarr;</span>
          </div>
        </AvatarArtCard>
      </Link>
    </section>
  )
}

/** Visitors: the player's Public deck builder decks. */
export function PublicBuilderDecks({ decks }) {
  const imageFiles = useAvatarImageFiles()
  if (!decks?.length) return null
  return (
    <div className="space-y-3" data-testid="public-builder-decks">
      <h2 className="text-lg font-display text-text-primary">Built decks</h2>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {decks.map((d) => <SavedTile key={d.id} d={d} imageFiles={imageFiles} to={`/decks/${d.id}`} label={`View ${d.name}`} />)}
      </div>
    </div>
  )
}

/** Small Private | Public switch on a My decks tile. */
function VisibilitySwitch({ deck, busy, onPick }) {
  return (
    <div role="radiogroup" aria-label={`Who can see ${deck.name}`} className="inline-flex h-8 items-center rounded-lg border border-white/20 bg-black/60 p-0.5 text-xs">
      {[[false, 'Private'], [true, 'Public']].map(([val, label]) => {
        const on = Boolean(deck.is_public) === val
        return (
          <button key={label} type="button" role="radio" aria-checked={on} disabled={busy}
            onClick={() => !on && onPick(val)}
            className={`h-full px-2.5 rounded-md font-semibold transition-colors ${on ? 'bg-secondary text-black' : 'text-gray-300 hover:text-white'}`}>
            {label}
          </button>
        )
      })}
    </div>
  )
}

export default function MyBuilderDecks({ decks, onChanged }) {
  const imageFiles = useAvatarImageFiles()
  const newBuilder = useDeckBuilderPilot()
  const [confirm, setConfirm] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(null)
  const [publicOverride, setPublicOverride] = useState({})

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

  const setVisibility = async (d, isPublic) => {
    setError(null)
    setBusy(d.id)
    setPublicOverride((o) => ({ ...o, [d.id]: isPublic }))
    try {
      await setDeckVisibility(d.id, isPublic)
      onChanged?.()
    } catch (err) {
      setPublicOverride((o) => ({ ...o, [d.id]: !isPublic }))
      setError(err.message || 'Could not change who can see that deck')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="space-y-3" data-testid="my-builder-decks">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-display text-text-primary">My decks</h2>
        <div className="flex items-center gap-3">
          <span className="text-xs text-text-muted">Public decks show to visitors; private ones only to you.</span>
          {newBuilder && (
            <Link to="/deck-builder/new" className="text-sm px-3 py-1.5 rounded-lg bg-secondary text-black font-semibold hover:bg-secondary/80 whitespace-nowrap">
              + Create deck
            </Link>
          )}
        </div>
      </div>
      {error && <p className="text-sm text-accent-red">{error}</p>}
      {decks.length === 0 ? (
        <p className="text-sm text-text-muted">
          No saved decks yet.{' '}
          <Link to={newBuilder ? '/deck-builder/new' : '/deck-builder'} className="text-secondary hover:underline">
            {newBuilder ? 'Create your first deck' : 'Open the deck builder'}
          </Link>
        </p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {decks.map((raw) => {
            const d = raw.id in publicOverride ? { ...raw, is_public: publicOverride[raw.id] } : raw
            return (
              <SavedTile
                key={d.id}
                d={d}
                imageFiles={imageFiles}
                to={open(d)}
                label={`Open ${d.name} in the deck builder`}
                corner={(
                  <div className="absolute top-3 right-3 z-10 flex items-center gap-2">
                    <VisibilitySwitch deck={d} busy={busy === d.id} onPick={(v) => setVisibility(d, v)} />
                    <button
                      type="button"
                      onClick={() => remove(d)}
                      onBlur={() => setConfirm((c) => (c === d.id ? null : c))}
                      className={`h-8 px-3 rounded-lg border text-xs bg-black/60 ${confirm === d.id ? 'border-accent-red text-accent-red' : 'border-white/20 text-gray-300 hover:text-white'}`}
                    >
                      {confirm === d.id ? 'Tap again to delete' : 'Delete'}
                    </button>
                  </div>
                )}
              />
            )
          })}
        </div>
      )}
    </div>
  )
}
