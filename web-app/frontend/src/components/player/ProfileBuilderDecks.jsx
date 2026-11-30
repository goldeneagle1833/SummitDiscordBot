// Decks tab on player profiles (deck_builder pilot): decks the player made in
// the Deck Builder. The owner sees all of theirs and picks which ones show on
// the profile; visitors see only those. Never ranked match decks.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { setDeckOnProfile } from '@/api/deckBuilder'
import { sizedImage } from '@/utils/sizedImage'
import { SPELLBOOK_MIN, ATLAS_MIN, COLLECTION_MAX } from '@/utils/deckRules'

const ELEMENT_DOT = { Air: 'bg-sky-300', Earth: 'bg-amber-700', Fire: 'bg-red-600', Water: 'bg-blue-600' }

function DeckCard({ deck, isOwner, onToggle, busy }) {
  const href = isOwner ? `/deck-builder?deck=${deck.id}` : `/deck-builder?shared=${deck.share_token}`
  const sizesOk = deck.avatar && deck.spellbook >= SPELLBOOK_MIN && deck.atlas >= ATLAS_MIN && deck.collection <= COLLECTION_MAX
  return (
    <div className="bg-bg-surface border border-border rounded-lg p-3 flex gap-3">
      <Link to={href} className="shrink-0">
        {deck.avatar?.image ? (
          <img src={sizedImage(`/card-images/${deck.avatar.image}`, 200)} alt={deck.avatar.name} className="w-16 h-[90px] object-cover rounded" loading="lazy" />
        ) : (
          <div className="w-16 h-[90px] rounded bg-bg-elevated border border-dashed border-border" />
        )}
      </Link>
      <div className="flex-1 min-w-0 space-y-1">
        <Link to={href} className="block font-semibold truncate hover:text-secondary">{deck.name}</Link>
        <p className="text-xs text-text-muted flex items-center gap-1.5 flex-wrap">
          <span>{deck.avatar?.name || 'No Avatar'}</span>
          {deck.elements.map((e) => <span key={e} className={`inline-block w-2 h-2 rounded-full ${ELEMENT_DOT[e] || 'bg-gray-500'}`} title={e} />)}
        </p>
        <p className="text-xs text-text-muted tabular-nums">
          Spellbook {deck.spellbook} · Atlas {deck.atlas}{deck.collection ? ` · Collection ${deck.collection}` : ''}
          {!sizesOk && <span className="text-amber-400"> · not finished</span>}
        </p>
        <div className="flex items-center gap-2 pt-1">
          <Link to={href} className="px-2.5 py-1 bg-secondary text-black rounded text-xs font-medium hover:bg-secondary/80">
            {isOwner ? 'Edit' : 'Open'}
          </Link>
          {isOwner && (
            <label className="inline-flex items-center gap-1.5 text-xs text-text-muted cursor-pointer select-none">
              <input
                type="checkbox"
                checked={deck.show_on_profile}
                disabled={busy}
                onChange={(e) => onToggle(deck, e.target.checked)}
                className="accent-yellow-400"
              />
              Show on my profile
            </label>
          )}
        </div>
      </div>
    </div>
  )
}

export default function ProfileBuilderDecks({ decks, isOwner, onChange }) {
  const [busyId, setBusyId] = useState(null)
  const [error, setError] = useState(null)

  const toggle = async (deck, enabled) => {
    setBusyId(deck.id)
    setError(null)
    try {
      const res = await setDeckOnProfile(deck.id, enabled)
      onChange(decks.map((d) => (d.id === deck.id ? { ...d, show_on_profile: res.show_on_profile, share_token: res.share_token } : d)))
    } catch (err) {
      setError(err.message || 'Could not change that deck')
    } finally {
      setBusyId(null)
    }
  }

  const shownCount = decks.filter((d) => d.show_on_profile).length
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <p className="text-sm text-text-muted">
          {isOwner
            ? `Decks you built on Summit. Visitors see only the ones you show on your profile (${shownCount} of ${decks.length}).`
            : 'Decks this player built on Summit.'}
        </p>
        {isOwner && (
          <Link to="/deck-builder" className="px-3 py-1.5 bg-secondary text-black rounded text-sm font-medium hover:bg-secondary/80">
            + New Deck
          </Link>
        )}
      </div>
      {error && <p className="text-sm text-accent-red">{error}</p>}
      {decks.length === 0 ? (
        <p className="text-sm text-text-muted text-center py-8">
          {isOwner ? 'No decks yet. Build one in the Deck Builder and save it.' : 'No decks to show.'}
        </p>
      ) : (
        <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-3">
          {decks.map((d) => <DeckCard key={d.id} deck={d} isOwner={isOwner} onToggle={toggle} busy={busyId === d.id} />)}
        </div>
      )}
    </div>
  )
}
