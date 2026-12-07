import { useState, useEffect, useRef, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { getDeckInfo, getDeckRecommendations, recordDeckRecView } from '@/api/decks'
import { getProfileDeckInfo, getProfileDeckRecommendations } from '@/api/fourCores'
import { getWinRateColor } from '@/utils/winRateColor'
import { getAvatarImageFiles } from '@/api/cards'
import ViewCount from '@/components/ui/ViewCount'
import Spinner from '@/components/ui/Spinner'
import CardImagePopup from '@/components/deck/CardImagePopup'
import DeckVisualizer, { DeckStatsBar } from '@/components/deck/DeckVisualizer'
import TryDeckButton from '@/components/deck/TryDeckButton'
import CardmarketButton from '@/components/deck/CardmarketButton'
import PsoDeckBuilderLink from '@/components/deck/PsoDeckBuilderLink'
import ShareLinkButton from '@/components/ui/ShareLinkButton'
import DeckCardStats from '@/components/deck/DeckCardStats'
import DeckList, { ThresholdIcons, deckThreshold, splitDeck } from '@/components/deck/DeckList'
import usePageTitle from '@/hooks/usePageTitle'
import { sizedImage } from '../utils/sizedImage'

const TCGPLAYER_IMPACT_LINK = 'https://partner.tcgplayer.com/c/5746741/1780961/21018'

function normalize(str) {
  return str.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]/g, '')
}

function getAvatarImagePath(name, files) {
  if (!name || !files?.length) return null
  const norm = normalize(name)
  for (const img of files) {
    if (normalize(img.replace(/\.(png|jpg|jpeg|webp)$/i, '')) === norm) return img
  }
  for (const img of files) {
    if (normalize(img.replace(/\.(png|jpg|jpeg|webp)$/i, '')).includes(norm)) return img
  }
  return null
}

function buildTcgPlayerUrl(seedCards) {
  if (!seedCards?.length) return null
  const cardList = seedCards.map((c) => `${c.qty} ${c.name}`).join('||')
  const massEntryUrl =
    'https://www.tcgplayer.com/massentry?productline=Sorcery+Contested+Realm&c=' +
    encodeURIComponent(cardList)
  return TCGPLAYER_IMPACT_LINK + '?u=' + encodeURIComponent(massEntryUrl)
}

/* ---- Card Row ---- */
function CardRow({ card, onHover, onLeave }) {
  const ref = useRef(null)
  return (
    <li
      ref={ref}
      className="flex items-center justify-between py-1.5 px-2 rounded hover:bg-bg-raised transition-colors"
      style={{ cursor: card.image ? 'pointer' : 'default' }}
      onMouseEnter={() => {
        if (card.image && ref.current) onHover(card.image, ref.current.getBoundingClientRect())
      }}
      onMouseLeave={onLeave}
    >
      <span className="text-sm text-text-primary">{card.card_name}</span>
      <span className="flex items-center gap-2 text-sm">
        {card.avg_copies != null && (
          <span className="text-text-muted" title="avg copies per deck">x{card.avg_copies.toFixed(2)}</span>
        )}
        <span className="text-secondary font-medium">{card.inclusion_pct}</span>
      </span>
    </li>
  )
}

/* ---- Tier Section ---- */
function TierSection({ title, badge, badgeColor, cards, onHover, onLeave }) {
  if (!cards?.length) return null
  return (
    <div className="mb-6">
      <div className="flex items-center gap-2 mb-2">
        <h3 className="font-display text-text-primary">{title}</h3>
        <span className={`text-xs px-2 py-0.5 rounded ${badgeColor}`}>{badge}</span>
      </div>
      <ul className="divide-y divide-border">
        {cards.map((card) => (
          <CardRow key={card.card_name} card={card} onHover={onHover} onLeave={onLeave} />
        ))}
      </ul>
    </div>
  )
}

/* ---- Similar Seeds ---- */
function SimilarSeeds({ seeds, imageFiles }) {
  if (!seeds) return null
  return (
    <div className="mt-8">
      <h3 className="font-display text-text-primary mb-3">Similar Tournament Decks</h3>
      {seeds.length === 0 ? (
        <p className="text-text-muted text-sm">No similar tournament decks found.</p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {seeds.map((seed) => {
            const pct = Math.round(seed.similarity * 100)
            const imgFile = getAvatarImagePath(seed.avatar_name, imageFiles)
            return (
              <Link
                key={seed.deck_id}
                to={`/deck-rec/${encodeURIComponent(seed.deck_id)}`}
                className="flex items-center gap-3 bg-bg-surface rounded-lg p-3 border border-border hover:bg-bg-raised transition-colors"
              >
                <div className="w-8 h-8 rounded-full bg-bg-raised flex items-center justify-center overflow-hidden flex-shrink-0">
                  {imgFile ? (
                    <img src={sizedImage(`/avatar-images/${imgFile}`, 400)} alt={seed.avatar_name} className="w-full h-full object-cover" loading="lazy" />
                  ) : (
                    <span className="text-xs text-text-muted">{(seed.avatar_name || '?')[0]}</span>
                  )}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="text-sm text-secondary font-display truncate">{seed.deck_name}</div>
                  <div className="text-xs text-text-muted">{seed.avatar_name} &bull; {seed.event_name}</div>
                </div>
                <div className="text-xs text-text-muted whitespace-nowrap">{pct}% match</div>
              </Link>
            )
          })}
        </div>
      )}
    </div>
  )
}

/* ---- Main Page ---- */
export default function DeckDetailNew() {
  const { deckId: recDeckId, playerId, fcDeckId } = useParams()
  // A player's own Four Cores deck shown on their profile: same page, its own data
  const fourCores = Boolean(playerId && fcDeckId)
  const deckId = fourCores ? fcDeckId : recDeckId
  const [info, setInfo] = useState(null)
  const [recs, setRecs] = useState(null)
  const [imageFiles, setImageFiles] = useState([])
  const [loading, setLoading] = useState(true)
  const [recsLoading, setRecsLoading] = useState(true)
  const [error, setError] = useState(null)
  const [showFringe, setShowFringe] = useState(false)
  const [viewMode, setViewMode] = useState('visual')
  const [popup, setPopup] = useState({ image: null, rect: null })
  const [views, setViews] = useState(null)

  // Combine info + recs into a single data object for rendering
  // The recommendations reply carries its own shorter copy of the deck
  // (no event links); keep the deck info's fields so they don't vanish.
  const data = info ? { ...info, ...(recs || {}), seed: { ...(recs?.seed || {}), ...info.seed } } : null

  usePageTitle(info?.seed?.deck_name || 'Deck Archetype')

  useEffect(() => {
    setLoading(true)
    setRecsLoading(true)
    setInfo(null)
    setRecs(null)
    setError(null)
    setShowFringe(false)
    setViews(null)

    // Fast: load deck info + avatar images
    Promise.all([fourCores ? getProfileDeckInfo(playerId, deckId) : getDeckInfo(deckId), getAvatarImageFiles()])
      .then(([infoData, imgs]) => {
        setInfo(infoData)
        setImageFiles(imgs || [])
        if (fourCores) return
        recordDeckRecView(deckId, infoData?.seed?.deck_name)
          .then((r) => setViews(typeof r?.views === 'number' ? r.views : null))
          .catch(() => {})
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))

    // Slow: load recommendations in background
    ;(fourCores ? getProfileDeckRecommendations(playerId, deckId) : getDeckRecommendations(deckId))
      .then(setRecs)
      .catch(() => {}) // info already loaded, non-critical
      .finally(() => setRecsLoading(false))
  }, [deckId, playerId, fourCores])

  const handleHover = useCallback((image, rect) => setPopup({ image, rect }), [])
  const handleLeave = useCallback(() => setPopup({ image: null, rect: null }), [])

  if (loading) return <Spinner className="py-20" />
  if (error) {
    return (
      <div className="text-center py-8">
        <p className="text-accent-red mb-4">{error}</p>
        {fourCores ? (
          <Link to={`/player/${encodeURIComponent(playerId)}?tab=decks`} className="text-secondary hover:underline">&larr; Back to profile</Link>
        ) : (
          <Link to="/deck-rec" className="text-secondary hover:underline">&larr; Back to Deck Rec</Link>
        )}
      </div>
    )
  }
  if (!data) return null

  const { seed } = data
  const avatarImg = getAvatarImagePath(seed.avatar_name, imageFiles)
  const tcgUrl = buildTcgPlayerUrl(data.seed_cards)

  const { spellbook: spellCards, atlas: atlasCards } = splitDeck(data.seed_spellbook)
  const spellTotal = spellCards.reduce((n, c) => n + (Number(c.qty) || 0), 0)
  const atlasTotal = atlasCards.reduce((n, c) => n + (Number(c.qty) || 0), 0)
  const collectionTotal = (data.seed_sideboard || []).reduce((n, c) => n + (Number(c.qty) || 0), 0)
  const threshold = deckThreshold(data.seed_spellbook)
  const heroArt = avatarImg ? sizedImage(`/avatar-images/${avatarImg}`, 800) : null
  const hasList = data.seed_spellbook?.length > 0
  const tabs = [
    { key: 'visual', label: 'Visual' },
    { key: 'deck', label: 'List', count: spellTotal + atlasTotal },
    { key: 'stats', label: 'Card stats' },
  ]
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
          {fourCores ? (
            <Link to={`/player/${encodeURIComponent(playerId)}?tab=decks`} className="text-sm text-text-muted hover:text-secondary inline-block mb-6 sm:mb-10">
              &larr; Back to profile
            </Link>
          ) : (
            <Link to="/deck-rec" className="text-sm text-text-muted hover:text-secondary inline-block mb-6 sm:mb-10">
              &larr; Back to Sorcery Deck Recs
            </Link>
          )}
          <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
            <div className="min-w-0">
              <h1 className="text-2xl sm:text-4xl font-display text-text-primary leading-tight break-words drop-shadow">
                <span>{seed.deck_name || 'Unnamed Deck'}</span>
                {/* One icon per element the deck uses, right after the name */}
                <span className="inline-flex align-middle ml-3 -mt-1" data-testid="deck-elements">
                  <ThresholdIcons
                    thresholds={Object.fromEntries(Object.entries(threshold).map(([el, n]) => [el, n > 0 ? 1 : 0]))}
                    size="w-5 h-5 sm:w-6 sm:h-6"
                  />
                </span>
              </h1>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-text-muted">
                <span className="inline-flex items-center gap-1.5 text-text-primary font-semibold">
                  {avatarImg && (
                    <img src={sizedImage(`/avatar-images/${avatarImg}`, 96)} alt="" className="w-5 h-5 rounded-full object-cover" loading="lazy" />
                  )}
                  {seed.avatar_name}
                </span>
                {!fourCores && seed.player_name && <span>by <span className="text-text-primary">{seed.player_name}</span></span>}
                {!fourCores && seed.event_name && <span className="min-w-0">{seed.event_name}</span>}
                <span className="tabular-nums">{spellTotal} / {atlasTotal}{collectionTotal > 0 ? ` / ${collectionTotal}` : ''}</span>
                {views != null && <ViewCount count={views} title="Each visitor counts once a day." />}
              </div>
              {fourCores && seed.record?.games > 0 && (
                <div className="mt-1 text-sm text-text-muted" data-testid="deck-record">
                  Record with this deck:{' '}
                  <strong className="tabular-nums" style={{ color: getWinRateColor(seed.record.win_rate) }}>{Math.round(seed.record.win_rate)}%</strong>
                  <span className="tabular-nums"> ({seed.record.wins}W · {seed.record.losses}L)</span>
                </div>
              )}
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
                {/* Decks with no Curiosa deck page of their own (event decks kept
                    from the locked-in list) offer only the PSO deck builder link. */}
                {!fourCores && (seed.curiosa_url || seed.event_deck_url) && (
                  <a
                    href={seed.curiosa_url || seed.event_deck_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-sm text-secondary hover:underline"
                  >
                    View on Curiosa ↗
                  </a>
                )}
                <PsoDeckBuilderLink
                  deckName={seed.deck_name}
                  avatarName={seed.avatar_name}
                  cards={data.seed_spellbook}
                  collection={data.seed_sideboard}
                  source={fourCores || typeof window === 'undefined' ? undefined : window.location.origin + window.location.pathname}
                  fourCoresUrl={fourCores ? seed.fourcores_url : undefined}
                />
              </div>
            </div>
            <div className="flex flex-wrap items-start lg:justify-end gap-2 shrink-0">
              {/* Decks kept from an event's frozen lists have no deck page to load */}
              {seed.curiosa_url && <TryDeckButton deckId={seed.deck_id} />}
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
              <CardmarketButton cards={data.seed_cards} />
              <ShareLinkButton
                path={fourCores
                  ? `/player/${encodeURIComponent(playerId)}/decks/${encodeURIComponent(deckId)}`
                  : `/deck-rec/${encodeURIComponent(seed.deck_id || deckId)}`}
                hint="Share a link to this deck"
                nativeShare
                shareTitle={seed.deck_name || 'Sorcery deck'}
                shareText={[seed.avatar_name, !fourCores && seed.player_name && `by ${seed.player_name}`].filter(Boolean).join(' ')}
                className={`bg-bg-raised/80 text-text-primary border border-border hover:text-secondary ${actionBtn}`}
              />
            </div>
          </div>
          {seed.primer && (
            <div className="mt-4 text-sm text-text-muted italic border-t border-border/70 pt-3">{seed.primer}</div>
          )}
        </div>
      </div>

      {/* Deck: tabs, then avatar on the left and the list beside it */}
      {hasList && (
        <>
          <div className="flex items-end gap-5 border-b border-border mb-5 overflow-x-auto" role="tablist">
            {tabs.map((t) => (
              <button
                key={t.key}
                role="tab"
                aria-selected={viewMode === t.key}
                onClick={() => setViewMode(t.key)}
                className={`pb-2 -mb-px border-b-2 text-sm font-medium whitespace-nowrap transition-colors ${
                  viewMode === t.key ? 'border-secondary text-secondary' : 'border-transparent text-text-muted hover:text-text-primary'
                }`}
              >
                {t.label}
                {t.count != null && <span className="ml-1.5 text-xs tabular-nums opacity-70">{t.count}</span>}
              </button>
            ))}
          </div>
          {viewMode === 'stats' ? (
            <DeckCardStats cards={data.seed_spellbook} avatarName={seed.avatar_name} />
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)] gap-5 lg:gap-8 mb-8">
              <aside className="flex flex-col gap-4 self-start">
                <div className="flex lg:flex-col items-center lg:items-stretch gap-4 lg:gap-3">
                  {avatarImg ? (
                    <img
                      src={sizedImage(`/avatar-images/${avatarImg}`, 400)}
                      alt={seed.avatar_name}
                      className="w-28 sm:w-36 lg:w-full rounded-xl border border-border shadow-lg shrink-0"
                      loading="lazy"
                    />
                  ) : null}
                  <div className="min-w-0 flex-1 lg:flex-none">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="font-display text-text-primary text-lg lg:text-base">{seed.avatar_name}</span>
                      <span className="text-[11px] uppercase tracking-[0.2em] text-secondary">Avatar</span>
                    </div>
                    <div className="mt-2 inline-flex flex-wrap items-center gap-x-3 gap-y-1 rounded-full border border-border bg-bg-surface px-3 py-1.5 text-xs text-text-muted">
                      <span><strong className="text-text-primary tabular-nums">{spellTotal}</strong> spellbook</span>
                      <span><strong className="text-text-primary tabular-nums">{atlasTotal}</strong> atlas</span>
                      {collectionTotal > 0 && <span><strong className="text-text-primary tabular-nums">{collectionTotal}</strong> collection</span>}
                    </div>
                  </div>
                </div>
                {/* Deck stats live under the avatar for both the Visual and List views */}
                <DeckStatsBar cards={data.seed_spellbook} spellbookCards={data.seed_spellbook} compact />
                {viewMode === 'deck' && (
                <p className="rounded-lg border border-secondary/50 bg-secondary/10 px-3 py-2 text-xs text-text-muted" data-testid="layout-credit">
                  This deck page layout was inspired by{' '}
                  <a
                    href="https://compendium.sadkinglabs.com/explore"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-secondary hover:underline"
                  >
                    Compendium ↗
                  </a>
                  .
                </p>
                )}
              </aside>
              {viewMode === 'deck' ? (
                <DeckList cards={data.seed_spellbook} sideboard={data.seed_sideboard} onHover={handleHover} onLeave={handleLeave} />
              ) : (
                <DeckVisualizer cards={data.seed_spellbook} sideboard={data.seed_sideboard} showStats={false} />
              )}
            </div>
          )}
        </>
      )}

      {/* Community Recommendations — lazy loaded */}
      {recsLoading ? (
        <div className="py-8">
          <Spinner className="py-4" />
          <p className="text-center text-sm text-text-muted mt-2">Loading community recommendations...</p>
        </div>
      ) : recs && (
        <>
          {/* Cluster Stats */}
          <div className="flex flex-wrap gap-6 mb-6 text-sm">
            <div className="text-text-muted">
              Community builds matched: <strong className="text-text-primary">{recs.cluster_size}</strong>
            </div>
            {recs.win_rate != null && (
              <div className="text-text-muted">
                Summit win rate: <strong className="text-text-primary">{Math.round(recs.win_rate * 100)}%</strong>
                <span className="text-text-muted/50 ml-1">({recs.wins}W / {recs.losses}L)</span>
              </div>
            )}
          </div>

          {/* Empty cluster message */}
          {recs.cluster_size === 0 && (
            <div className="bg-bg-surface rounded-lg p-4 border border-border mb-6 text-sm text-text-muted">
              No community builds found matching this archetype at the current threshold.<br />
              This seed deck may be highly unique or the archive may not yet have similar builds.
            </div>
          )}

          {/* Card Tiers */}
          {recs.cluster_size > 0 && (
            <>
              <TierSection
                title="Core Cards"
                badge="≥ 80%"
                badgeColor="bg-green-500/20 text-green-400"
                cards={recs.core_cards}
                onHover={handleHover}
                onLeave={handleLeave}
              />
              <TierSection
                title="Common Cards"
                badge="50-79%"
                badgeColor="bg-blue-500/20 text-blue-400"
                cards={recs.common_cards}
                onHover={handleHover}
                onLeave={handleLeave}
              />
              <TierSection
                title="Tech Choices"
                badge="20-49%"
                badgeColor="bg-yellow-500/20 text-yellow-400"
                cards={recs.tech_cards}
                onHover={handleHover}
                onLeave={handleLeave}
              />

              {/* Fringe toggle */}
              {recs.fringe_cards?.length > 0 && (
                <>
                  <div className="text-center mb-4">
                    <button
                      className="text-sm text-text-muted hover:text-secondary border border-border rounded px-4 py-1.5 transition-colors"
                      onClick={() => setShowFringe((v) => !v)}
                    >
                      {showFringe ? 'Hide Fringe Cards' : 'Show Fringe Cards'}
                    </button>
                  </div>
                  {showFringe && (
                    <TierSection
                      title="Fringe Cards"
                      badge="< 20%"
                      badgeColor="bg-red-500/20 text-red-400"
                      cards={recs.fringe_cards}
                      onHover={handleHover}
                      onLeave={handleLeave}
                    />
                  )}
                </>
              )}
            </>
          )}

          {/* Similar Seeds */}
          <SimilarSeeds seeds={recs.similar_seeds} imageFiles={imageFiles} />
        </>
      )}

      {/* Card Image Popup */}
      <CardImagePopup imageFile={popup.image} anchorRect={popup.rect} />
    </div>
  )
}
