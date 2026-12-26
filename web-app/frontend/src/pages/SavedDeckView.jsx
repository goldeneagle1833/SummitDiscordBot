import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import DeckDisplay from '@/components/deck/DeckDisplay'
import { getAvatarImagePath } from '@/components/deck/deckPageHelpers'
import { getAvatarImageFiles } from '@/api/cards'
import { getPublicDeck } from '@/api/deckBuilder'
import usePageTitle from '@/hooks/usePageTitle'
import useDeckBuilderPilot from '@/hooks/useDeckBuilderPilot'
import Spinner from '@/components/ui/Spinner'
import ShareLinkButton from '@/components/ui/ShareLinkButton'
import TryDeckButton from '@/components/deck/TryDeckButton'
import TryBuilderDeckButton from '@/components/deck/TryBuilderDeckButton'
import { sizedImage } from '@/utils/sizedImage'

/** A saved deck builder deck: public ones for anyone, private ones for the owner. */
export default function SavedDeckView() {
  const { deckId } = useParams()
  const navigate = useNavigate()
  const [deck, setDeck] = useState(null)
  const [error, setError] = useState(null)
  const [files, setFiles] = useState([])
  const builderOn = useDeckBuilderPilot()
  usePageTitle(deck?.name || 'Deck')

  useEffect(() => {
    let alive = true
    getPublicDeck(deckId).then((d) => {
      if (!alive) return
      setDeck(d)
      // Old number links (/decks/36, owner only) switch to the random link id
      if (d?.id != null && String(d.id) !== String(deckId)) navigate(`/decks/${d.id}`, { replace: true })
    }).catch(() => alive && setError('This deck is private or no longer exists.'))
    getAvatarImageFiles().then((f) => alive && setFiles(f || [])).catch(() => {})
    return () => { alive = false }
  }, [deckId])

  if (error) return <p className="text-center text-text-muted py-16">{error}</p>
  if (!deck) return <Spinner className="py-20" />

  const avatarName = deck.avatar?.name || ''
  const img = getAvatarImagePath(avatarName, files)
  return (
    <div>
      <div className="relative -mx-4 sm:mx-0 sm:rounded-xl overflow-hidden border-y sm:border border-border mb-4" data-testid="deck-hero">
        {img && <img src={sizedImage(`/avatar-images/${img}`, 800)} alt="" aria-hidden="true" className="absolute inset-0 w-full h-full object-cover object-[center_30%] scale-105 blur-sm opacity-70" />}
        <div className="absolute inset-0 bg-gradient-to-b from-bg-base/10 via-bg-base/55 to-bg-base" />
        <div className="relative px-4 sm:px-6 pt-4 pb-5 sm:pt-5 sm:pb-6">
          <span className="text-[11px] uppercase tracking-[0.25em] text-secondary">{deck.is_public ? 'Public deck' : 'Private deck'}</span>
          <div className="mt-3 flex flex-col sm:flex-row sm:items-end justify-between gap-3">
            <div className="min-w-0">
              <h1 className="text-2xl sm:text-4xl font-display text-text-primary break-words">{deck.name}</h1>
              <p className="mt-2 text-sm text-text-muted">
                {avatarName && <>Avatar: <span className="text-text-primary font-semibold">{avatarName}</span> · </>}
                <Link to={`/player/${encodeURIComponent(deck.owner_id)}?tab=decks`} className="text-secondary hover:underline">Owner's profile</Link>
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
              {deck.is_public ? (
                <ShareLinkButton
                  path={`/decks/${deck.id}`}
                  nativeShare
                  shareTitle={deck.name}
                  shareText={`${deck.name}${avatarName ? ` (${avatarName})` : ''} on Sorcerers Summit`}
                  hint="Copy a link to this deck"
                  className="text-sm px-3 py-1.5 border border-border bg-bg-raised/80 text-text-primary hover:text-secondary"
                />
              ) : deck.is_owner && (
                <span className="text-xs text-text-muted" data-testid="private-share-note">Private: make it Public to share</span>
              )}
              {avatarName && (deck.mainboard || []).length > 0 && (
                <TryDeckButton
                  summitDeckId={deck.id}
                  avatarName={avatarName}
                  size="sm"
                  className="!text-sm !px-3 !py-1.5"
                  practice={(
                    <TryBuilderDeckButton
                      practice
                      deckName={deck.name}
                      avatarName={avatarName}
                      cards={deck.mainboard}
                      sideboard={deck.sideboard}
                      champion={deck.avatar?.champion || null}
                    />
                  )}
                />
              )}
              {deck.is_owner && builderOn && (
                <Link to={`/deck-builder/build?deck=${deck.id}`} className="text-sm px-3 py-1.5 rounded bg-secondary text-black font-medium hover:bg-secondary/80">
                  Edit in builder
                </Link>
              )}
            </div>
          </div>
        </div>
      </div>
      <DeckDisplay cards={deck.mainboard || []} sideboard={deck.sideboard || []} avatarName={avatarName} imageFiles={files} deckName={deck.name} />
    </div>
  )
}
