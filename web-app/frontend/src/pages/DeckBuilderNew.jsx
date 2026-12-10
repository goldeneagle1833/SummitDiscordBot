import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { fetchAllCards, saveNewDeck } from '@/api/deckBuilder'
import { useAuth } from '@/context/AuthContext'
import useDeckBuilderPilot from '@/hooks/useDeckBuilderPilot'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { BUILDER_DECK_KEY } from '@/components/deck/CopyToBuilderButton'
import { PublicToggle } from './DeckBuilderBuild'

/*
 * Create deck: name, Avatar and Private / Public, then on to the builder.
 * Linked from the profile Decks tab and the username menu.
 */
export default function DeckBuilderNew() {
  usePageTitle('Create deck')
  const { user, loading } = useAuth()
  const allowed = useDeckBuilderPilot()
  const navigate = useNavigate()
  const [cards, setCards] = useState([])
  const [name, setName] = useState('')
  const [avatar, setAvatar] = useState('')
  const [isPublic, setIsPublic] = useState(false)
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => { fetchAllCards().then((c) => setCards(c || [])).catch(() => {}) }, [])
  const avatars = useMemo(
    () => cards.filter((c) => /avatar/i.test(c.type || '')).sort((a, b) => a.name.localeCompare(b.name)),
    [cards],
  )
  const shown = avatars.filter((a) => a.name.toLowerCase().includes(q.trim().toLowerCase()))

  if (loading) return <Spinner className="py-20" />
  if (!user) return <p className="text-center text-text-muted py-16">Log in to create a deck.</p>
  if (!allowed) return <Navigate to="/deck-builder" replace />

  const create = async (e) => {
    e.preventDefault()
    if (!name.trim()) return setError('Give your deck a name')
    if (!avatar) return setError('Pick an Avatar')
    setBusy(true)
    setError(null)
    try {
      const res = await saveNewDeck({
        name: name.trim(),
        avatar: { name: avatar, quantity: 1, type: 'Avatar' },
        mainboard: [],
        sideboard: [],
        card_tags: {},
        is_public: isPublic,
        origin: 'create_form',
      })
      try { sessionStorage.removeItem(BUILDER_DECK_KEY) } catch { /* blocked */ }
      navigate(`/deck-builder/build?deck=${res.id}`)
    } catch (err) {
      setError(err.message || 'Could not create the deck')
      setBusy(false)
    }
  }

  return (
    <form onSubmit={create} className="max-w-4xl mx-auto py-6 space-y-6" data-testid="create-deck">
      <div>
        <span className="text-[11px] uppercase tracking-[0.25em] text-secondary">Deck Builder</span>
        <h1 className="text-3xl font-display text-text-primary mt-1">Create deck</h1>
      </div>

      <label className="block">
        <span className="block text-sm text-text-muted mb-1">Deck name</span>
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={100}
          placeholder="My new deck"
          className="w-full rounded-lg border border-border bg-bg-surface px-3 py-2 text-text-primary focus:outline-none focus:border-secondary"
        />
      </label>

      <div>
        <span className="block text-sm text-text-muted mb-1">Who can see it</span>
        <PublicToggle value={isPublic} onChange={setIsPublic} />
        <p className="text-xs text-text-muted mt-1">
          {isPublic ? 'Public: shows on your profile Decks tab for everyone.' : 'Private: only you can see it.'} You can change this later.
        </p>
      </div>

      <div>
        <div className="flex flex-wrap items-end justify-between gap-2 mb-2">
          <span className="text-sm text-text-muted">Avatar{avatar && <>: <span className="text-text-primary font-semibold">{avatar}</span></>}</span>
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search Avatars"
            className="rounded-lg border border-border bg-bg-surface px-3 py-1.5 text-sm text-text-primary focus:outline-none focus:border-secondary"
          />
        </div>
        {!avatars.length ? <Spinner className="py-10" /> : (
          <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 gap-3" role="radiogroup" aria-label="Avatar">
            {shown.map((a) => (
              <button
                key={a.name}
                type="button"
                role="radio"
                aria-checked={avatar === a.name}
                onClick={() => setAvatar(a.name)}
                className={`rounded-lg p-1 text-left transition ${avatar === a.name ? 'ring-2 ring-secondary bg-secondary/10' : 'hover:bg-bg-raised'}`}
              >
                {a.image
                  ? <img src={`/card-images/${a.image}`} alt="" loading="lazy" className="w-full rounded" />
                  : <div className="w-full rounded border border-dashed border-border" style={{ aspectRatio: '5 / 7' }} />}
                <span className="block text-xs text-center mt-1 truncate text-text-primary">{a.name}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      {error && <p className="text-sm text-accent-red">{error}</p>}
      <div className="flex flex-wrap items-center gap-3 sticky bottom-0 bg-bg-base/95 py-3 border-t border-border">
        <button type="submit" disabled={busy} className="rounded-lg bg-secondary text-black font-semibold px-6 py-2.5 hover:bg-secondary/80 disabled:opacity-60">
          {busy ? 'Creating…' : 'Create deck'}
        </button>
        <Link to={`/player/${encodeURIComponent(user.user_id)}?tab=decks`} className="text-sm text-text-muted hover:text-secondary">Cancel</Link>
      </div>
    </form>
  )
}
