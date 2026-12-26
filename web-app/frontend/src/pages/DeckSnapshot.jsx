import { useState, useEffect } from 'react'
import { useParams, useSearchParams, Link } from 'react-router-dom'
import Spinner from '@/components/ui/Spinner'
import DeckDisplay, { deckSections, deckTotals } from '@/components/deck/DeckDisplay'
import { ThresholdIcons, deckThreshold } from '@/components/deck/DeckList'
import TryDeckButton from '@/components/deck/TryDeckButton'
import PsoDeckBuilderLink from '@/components/deck/PsoDeckBuilderLink'
import TryBuilderDeckButton from '@/components/deck/TryBuilderDeckButton'
import { getAvatarImagePath, buildTcgPlayerUrl } from '@/components/deck/deckPageHelpers'
import { getAvatarImageFiles } from '@/api/cards'
import { get } from '@/api/client'
import usePageTitle from '@/hooks/usePageTitle'
import { psoDeckUrl } from '@/utils/deckLinks'
import { sizedImage } from '@/utils/sizedImage'

// Snapshots store the deck id they were scraped from. A Curiosa id can be
// handed to Play Sorcery Online to preload a table, so those decks get the launch
// button. A deck that came from Play Sorcery Online itself is tagged with its
// source: its id is a PSO id, not a Curiosa one, so it gets a plain link back
// to the deck instead. DraftSorcery decks have no id and get neither.
function getCuriosaDeckId(deck) {
  if (deck?.source === 'sorcery_online') return null
  const id = (deck?.id || '').trim()
  return /^[a-z0-9]{8,}$/i.test(id) ? id : null
}

function getPsoDeckLink(deck) {
  if (deck?.source !== 'sorcery_online') return null
  const id = (deck?.id || '').trim()
  return id ? psoDeckUrl(id) : null
}

/**
 * The deck a player used in one match (from profile Match History > Snapshot).
 * Same layout as the Deck Rec / profile deck page: art banner, Visual / List /
 * Card stats tabs, avatar and deck stats on the left.
 */
export default function DeckSnapshot() {
  const { matchId, playerId } = useParams()
  // Limited games have their own match ids, so their snapshot links say so
  const [searchParams] = useSearchParams()
  const mode = searchParams.get('mode') === 'limited' ? 'limited' : null
  const [data, setData] = useState(null)
  const [imageFiles, setImageFiles] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  usePageTitle(data ? `${data.deck?.name || 'Deck'} - Snapshot` : 'Deck Snapshot')

  useEffect(() => {
    setLoading(true)
    setError(null)
    get(`/api/deck-snapshot/${matchId}/${playerId}${mode ? `?mode=${mode}` : ''}`)
      .then(setData)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
    getAvatarImageFiles().then((imgs) => setImageFiles(imgs || [])).catch(() => {})
  }, [matchId, playerId, mode])

  const backLink = (
    <Link to={`/player/${encodeURIComponent(playerId)}`} className="text-sm text-text-muted hover:text-secondary inline-block">
      &larr; Back to profile
    </Link>
  )

  if (loading) return <Spinner className="py-20" />
  if (error) {
    return (
      <div className="text-center py-8">
        <p className="text-accent-red mb-4">{error}</p>
        {backLink}
      </div>
    )
  }
  if (!data) return null

  const deck = data.deck || {}
  const deckName = deck.name || 'Unnamed Deck'
  const avatarName = deck.avatar?.[0]?.name || ''
  const date = data.date ? new Date(data.date).toLocaleDateString() : ''
  const { cards, sideboard } = deckSections(deck)
  const curiosaDeckId = getCuriosaDeckId(deck)
  const psoDeckLink = getPsoDeckLink(deck)
  const psoDeckId = psoDeckLink ? deck.id.trim() : null
  const tcgUrl = buildTcgPlayerUrl([...cards, ...sideboard])
  const avatarImg = getAvatarImagePath(avatarName, imageFiles)
  const heroArt = avatarImg ? sizedImage(`/avatar-images/${avatarImg}`, 800) : null

  const { spellbook: spellTotal, atlas: atlasTotal, collection: collectionTotal } = deckTotals(cards, sideboard)
  const threshold = deckThreshold(cards)
  const actionBtn = 'text-sm px-3 py-1.5'

  return (
    <div>
      {/* Hero: blurred avatar art behind the deck name */}
      <div className="relative -mx-4 sm:mx-0 sm:rounded-xl overflow-hidden border-y sm:border border-border mb-4" data-testid="deck-hero">
        {heroArt && (
          <img
            src={heroArt}
            alt=""
            aria-hidden="true"
            className="absolute inset-0 w-full h-full object-cover object-[center_30%] scale-105 blur-sm opacity-70"
          />
        )}
        <div className="absolute inset-0 bg-gradient-to-b from-bg-base/10 via-bg-base/55 to-bg-base" />
        <div className="relative px-4 sm:px-6 pt-4 pb-5 sm:pt-5 sm:pb-6">
          <div className="mb-6 sm:mb-10">{backLink}</div>
          <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
            <div className="min-w-0">
              <h1 className="text-2xl sm:text-4xl font-display text-text-primary leading-tight break-words drop-shadow">
                <span>{deckName}</span>
                <span className="inline-flex align-middle ml-3 -mt-1" data-testid="deck-elements">
                  <ThresholdIcons
                    thresholds={Object.fromEntries(Object.entries(threshold).map(([el, n]) => [el, n > 0 ? 1 : 0]))}
                    size="w-5 h-5 sm:w-6 sm:h-6"
                  />
                </span>
              </h1>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-text-muted">
                {avatarName && (
                  <span className="inline-flex items-center gap-1.5 text-text-primary font-semibold">
                    {avatarImg && (
                      <img src={sizedImage(`/avatar-images/${avatarImg}`, 96)} alt="" className="w-5 h-5 rounded-full object-cover" loading="lazy" />
                    )}
                    {avatarName}
                  </span>
                )}
                <span className="tabular-nums">{spellTotal} / {atlasTotal}{collectionTotal > 0 ? ` / ${collectionTotal}` : ''}</span>
              </div>
              <p className="mt-1 text-sm" data-testid="snapshot-result">
                <span className={`font-semibold ${data.result === 'Win' ? 'text-accent-green' : 'text-accent-red'}`}>{data.result}</span>
                {' vs '}
                <span className="text-text-primary">{data.opponent_name}</span>
                {date && <span className="text-text-muted"> on {date}</span>}
              </p>
              {!psoDeckLink && (
                <div className="mt-2">
                  <PsoDeckBuilderLink
                    deckName={deckName}
                    avatarName={avatarName}
                    spellbook={deck.spellbook}
                    atlas={deck.atlas}
                    collection={deck.sideboard}
                  />
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-start lg:justify-end gap-2 shrink-0">
              {curiosaDeckId && <TryDeckButton deckId={curiosaDeckId} avatarName={avatarName} />}
              {psoDeckId && (
                <TryDeckButton
                  psoDeckId={psoDeckId}
                  avatarName={avatarName}
                  practice={(
                    <TryBuilderDeckButton
                      practice
                      deckName={deckName}
                      avatarName={avatarName}
                      spellbook={deck.spellbook}
                      atlas={deck.atlas}
                      sideboard={deck.sideboard}
                    />
                  )}
                />
              )}
              {psoDeckLink && (
                <a
                  href={psoDeckLink}
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Opens this deck in the Play Sorcery Online deckbuilder"
                  className={`inline-flex items-center gap-1 bg-secondary hover:bg-secondary/80 text-black font-medium rounded transition-colors whitespace-nowrap ${actionBtn}`}
                >
                  Open in Play Sorcery Online ↗
                </a>
              )}
              {tcgUrl && (
                <a
                  href={tcgUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={`inline-flex items-center gap-1 bg-green-600 hover:bg-green-700 text-white rounded transition-colors whitespace-nowrap ${actionBtn}`}
                  onClick={() => navigator.sendBeacon?.('/api/analytics/banner-click',
                    new Blob([JSON.stringify({ banner_type: 'tcgplayer_buy' })], { type: 'application/json' }))}
                >
                  Buy on TCGPlayer ↗
                </a>
              )}
            </div>
          </div>
        </div>
      </div>

      <DeckDisplay cards={cards} sideboard={sideboard} avatarName={avatarName} deckName={deckName} imageFiles={imageFiles} />
    </div>
  )
}
