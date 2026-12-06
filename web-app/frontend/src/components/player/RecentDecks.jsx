import { useEffect, useState } from 'react'
import CollapsibleSection from './CollapsibleSection'
import { getDeckLinkPreviews } from '@/api/community'
import { getDeckSourceLabel } from '@/utils/deckLinks'
import { HiddenChange } from '@/components/common/Provisional'
import { isHidden, signed } from '@/utils/provisional'
import { getWinRateColor } from '@/utils/winRateColor'
import AvatarArtCard from './AvatarArtCard'
import { useAvatarImageFiles } from './ProfileDecks'

function EloDelta({ value, hidden = false }) {
  if (hidden) return <HiddenChange />
  const tone = value > 0 ? 'text-accent-green' : value < 0 ? 'text-accent-red' : 'text-text-muted'
  return <span className={`font-medium ${tone}`}>{signed(value)}</span>
}

/** Discord-style embed for the deck page: site, title, description, image. */
function DeckPreview({ url, preview }) {
  const [imageFailed, setImageFailed] = useState(false)
  const [iconFailed, setIconFailed] = useState(false)
  if (!preview) return null
  const { title, description, image, icon, site_name: siteName } = preview
  if (!title && !description && !image) return null
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="mt-3 flex gap-3 rounded-lg border border-border border-l-4 border-l-secondary bg-bg-surface p-3 hover:border-secondary/60 transition-colors"
    >
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-xs text-text-muted">
          {icon && !iconFailed && (
            <img src={icon} alt="" className="w-4 h-4 rounded-sm" loading="lazy" onError={() => setIconFailed(true)} />
          )}
          <span className="truncate">{siteName || getDeckSourceLabel(url)}</span>
        </div>
        {title && <p className="text-sm font-semibold text-secondary mt-1 break-words">{title}</p>}
        {description && <p className="text-xs text-text-muted mt-1 line-clamp-2 break-words">{description}</p>}
      </div>
      {image && !imageFailed && (
        <img
          src={image}
          alt=""
          loading="lazy"
          onError={() => setImageFailed(true)}
          className="w-28 h-20 sm:w-40 sm:h-24 rounded object-cover bg-black shrink-0"
        />
      )}
    </a>
  )
}

/** Recent decks as tiles in the Featured Deck style (Decks tab). Tapping one opens its stats. */
function RecentDeckTiles({ decks, playerId, showLinks }) {
  const imageFiles = useAvatarImageFiles()
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
      {decks.map((deck) => {
        const statsHref = `/deck-stats/${playerId}?url=${encodeURIComponent(deck.url)}`
        const seasonHidden = isHidden(deck, 'elo_season')
        const hasSeason = seasonHidden || (deck.elo_season !== null && deck.elo_season !== undefined)
        return (
          <section key={deck.url} aria-label={deck.deck_name} className="relative">
            <a href={statsHref} className="block h-full" aria-label={`Stats for ${deck.deck_name}`}>
              <AvatarArtCard name={deck.avatar || ''} imageFiles={imageFiles} className="h-full min-h-[170px] hover:border-secondary/60 transition-colors">
                <div className="text-xs font-bold uppercase tracking-wider text-gray-300">Recent Deck</div>
                <h3 className="text-xl font-bold text-white leading-tight mt-1 break-words">{deck.deck_name}</h3>
                <div className="text-sm text-gray-300 mt-0.5">
                  {deck.avatar}
                  {hasSeason && (
                    <> · Season <EloDelta value={deck.elo_season} hidden={seasonHidden} /></>
                  )}
                </div>
                <div className="mt-auto pt-4 flex items-end justify-between gap-3">
                  <div>
                    <div className="text-3xl font-extrabold tabular-nums leading-none" style={{ color: getWinRateColor(deck.win_rate) }}>
                      {Math.round(deck.win_rate)}%
                    </div>
                    <div className="text-sm text-gray-200 mt-1 tabular-nums">{deck.wins}W · {deck.losses}L</div>
                  </div>
                  <span className="text-sm font-semibold text-secondary">Stats &rarr;</span>
                </div>
              </AvatarArtCard>
            </a>
            {showLinks && (
              <a
                href={deck.url}
                target="_blank"
                rel="noopener noreferrer"
                className="absolute top-3 right-3 z-10 h-8 px-3 inline-flex items-center rounded-lg border border-white/20 bg-black/60 text-xs text-gray-200 hover:border-secondary hover:text-secondary"
              >
                {getDeckSourceLabel(deck.url)} &#8599;
              </a>
            )}
          </section>
        )
      })}
    </div>
  )
}

export default function RecentDecks({ decks, playerId, showLinks = false, open, onToggle, tiles = false }) {
  const [previews, setPreviews] = useState({})
  const urlKey = showLinks && !tiles ? (decks || []).map((d) => d.url).join('\n') : ''

  useEffect(() => {
    if (!urlKey) return undefined
    let active = true
    getDeckLinkPreviews(urlKey.split('\n'))
      .then((res) => active && setPreviews(res?.previews || {}))
      .catch(() => {})
    return () => {
      active = false
    }
  }, [urlKey])

  if (!decks?.length) return null

  if (tiles) {
    return (
      <div className="space-y-3">
        <h2 className="text-lg font-display text-text-primary">Recent Decks</h2>
        <RecentDeckTiles decks={decks} playerId={playerId} showLinks={showLinks} />
      </div>
    )
  }

  return (
    <CollapsibleSection title="Recent Decks" open={open} onToggle={onToggle}>
      <div className="space-y-2">
        {decks.map((deck) => {
          const encodedUrl = encodeURIComponent(deck.url)
          const statsHref = `/deck-stats/${playerId}?url=${encodedUrl}`
          const seasonHidden = isHidden(deck, 'elo_season')
          const lifetimeHidden = isHidden(deck, 'elo_lifetime')
          const hasSeason = seasonHidden || (deck.elo_season !== null && deck.elo_season !== undefined)
          const hasLifetime = lifetimeHidden || (deck.elo_lifetime !== null && deck.elo_lifetime !== undefined)
          return (
            <div key={deck.url} className="bg-bg-raised border border-border rounded-lg p-3">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-text-primary truncate">{deck.deck_name}</p>
                  <p className="text-xs text-text-muted">
                    {deck.avatar} &middot;{' '}
                    <span className="text-accent-green">{deck.wins}W</span>
                    {' / '}
                    <span className="text-accent-red">{deck.losses}L</span>
                    {' '}({deck.win_rate}%)
                  </p>
                  {(hasSeason || hasLifetime) && (
                    <p
                      className="text-xs text-text-muted mt-0.5"
                      title="Lifetime Rating gained or lost while piloting this deck"
                    >
                      Rating:{' '}
                      {hasSeason && (
                        <>
                          Season <EloDelta value={deck.elo_season} hidden={seasonHidden} />
                          {' '}({deck.season_wins}-{deck.season_losses})
                        </>
                      )}
                      {hasSeason && hasLifetime && ' · '}
                      {hasLifetime && (
                        <>
                          Lifetime <EloDelta value={deck.elo_lifetime} hidden={lifetimeHidden} />
                        </>
                      )}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <a
                    href={statsHref}
                    className="text-xs text-secondary hover:underline whitespace-nowrap"
                  >
                    Stats &rarr;
                  </a>
                </div>
              </div>
              {showLinks && <DeckPreview url={deck.url} preview={previews[deck.url]} />}
            </div>
          )
        })}
      </div>
    </CollapsibleSection>
  )
}
