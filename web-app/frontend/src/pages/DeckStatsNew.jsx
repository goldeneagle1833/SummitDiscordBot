import { useState, useEffect, useCallback, useMemo } from 'react'
import { useParams, useSearchParams, Link } from 'react-router-dom'
import Spinner from '@/components/ui/Spinner'
import CardImagePopup from '@/components/deck/CardImagePopup'
import DeckVisualizer from '@/components/deck/DeckVisualizer'
import DeckCardStats from '@/components/deck/DeckCardStats'
import PsoDeckBuilderLink from '@/components/deck/PsoDeckBuilderLink'
import AvatarMatchups from '@/components/player/AvatarMatchups'
import { useAvatarArt } from '@/components/player/AvatarArtCard'
import { HiddenChange } from '@/components/common/Provisional'
import { isHidden } from '@/utils/provisional'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { getWinRateColor } from '@/utils/winRateColor'
import { getDeckSource, getDeckSourceLabel } from '@/utils/deckLinks'
import { get } from '@/api/client'
import usePageTitle from '@/hooks/usePageTitle'
import {
  CARD_TYPE_ORDER,
  CardSection,
  buildTcgPlayerUrl,
  collectAllCards,
  groupByType,
} from './DeckStatsClassic'

const FORM_LENGTH = 10

function matchTime(m) {
  const t = m.date ? new Date(String(m.date).replace(' ', 'T')).getTime() : NaN
  return Number.isNaN(t) ? 0 : t
}

/** Last games with this deck, newest first, as W/L squares. */
function Form({ results }) {
  if (!results.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1" aria-label={`Last ${results.length} games, newest first: ${results.join(' ')}`}>
      {results.map((r, i) => (
        <span
          key={i}
          aria-hidden="true"
          className={`w-5 h-5 rounded text-[10px] font-bold flex items-center justify-center ${
            r === 'W' ? 'bg-secondary text-black' : 'bg-white/15 text-text-muted'
          }`}
        >
          {r}
        </span>
      ))}
    </div>
  )
}

/** A square stat tile: big number, label, and an optional win-rate bar. */
function Tile({ label, value, sub, color, colorClass = '', rate }) {
  return (
    <div className="bg-bg-surface border border-border rounded-xl p-4 flex flex-col justify-between min-h-[104px]">
      <div className="text-[11px] font-bold uppercase tracking-wider text-text-muted">{label}</div>
      <div>
        <div className={`text-3xl font-extrabold leading-none tabular-nums mt-2 ${colorClass}`} style={color ? { color } : undefined}>
          {value}
        </div>
        {sub && <div className="text-sm text-text-muted mt-1 tabular-nums">{sub}</div>}
        {rate != null && (
          <div className="mt-2 h-1.5 rounded-full bg-white/10 overflow-hidden" aria-hidden="true">
            <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, rate))}%`, background: getWinRateColor(rate) }} />
          </div>
        )}
      </div>
    </div>
  )
}

function ViewSwitch({ value, onChange }) {
  const opts = [['list', 'List'], ['visual', 'Visual'], ['stats', 'Card stats']]
  return (
    <div className="inline-flex bg-bg-raised border border-border rounded-lg overflow-hidden">
      {opts.map(([id, label]) => (
        <button
          key={id}
          type="button"
          onClick={() => onChange(id)}
          className={`min-h-9 px-3 text-xs font-medium transition-colors ${
            value === id ? 'bg-secondary text-black' : 'text-text-muted hover:text-text-primary'
          }`}
        >
          {label}
        </button>
      ))}
    </div>
  )
}

/** One past game: result square, opponent avatar art square, opponent, date, rating change. */
function MatchRow({ m, imageFiles }) {
  const win = m.result === 'Win'
  const art = getAvatarImagePath(m.opponent_avatar, imageFiles)
  const change = isHidden(m, 'elo_change') ? <HiddenChange /> : m.elo_change > 0
    ? <span className="text-accent-green">+{m.elo_change}</span>
    : m.elo_change < 0
      ? <span className="text-accent-red">{m.elo_change}</span>
      : <span className="text-text-muted">-</span>
  return (
    <li className="flex items-center gap-3 px-4 py-3 border-t border-border/60 first:border-t-0">
      <span
        className={`w-8 h-8 shrink-0 rounded-md text-xs font-bold flex items-center justify-center ${
          win ? 'bg-secondary text-black' : 'bg-white/15 text-text-muted'
        }`}
        aria-label={m.result}
      >
        {win ? 'W' : 'L'}
      </span>
      <span
        aria-hidden="true"
        className="w-10 h-10 shrink-0 rounded-md border border-border bg-bg-raised bg-cover"
        style={art ? { backgroundImage: `url('${sizedImage(`/avatar-images/${art}`, 200)}')`, backgroundPosition: '50% 25%' } : undefined}
      />
      <div className="min-w-0 flex-1">
        <Link to={`/player/${m.opponent_id}`} className="block font-semibold text-secondary hover:underline truncate">
          {m.opponent}
        </Link>
        <div className="text-xs text-text-muted truncate">
          vs {m.opponent_avatar}
          {m.date && ` · ${new Date(String(m.date).replace(' ', 'T')).toLocaleDateString()}`}
        </div>
      </div>
      <div className="text-sm font-semibold tabular-nums shrink-0">{change}</div>
    </li>
  )
}

/**
 * A player's own deck, laid out like their avatar page: a hero card with the
 * avatar's art, square stat tiles, then Matchups (art tiles) / Deck / Matches
 * tabs. Everything the classic page shows is still here.
 */
export default function DeckStatsNew() {
  const { playerId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const deckUrl = searchParams.get('url')
  const tab = searchParams.get('tab') || 'matchups'
  const setTab = (id) => {
    const next = new URLSearchParams(searchParams)
    if (id === 'matchups') next.delete('tab')
    else next.set('tab', id)
    setSearchParams(next, { replace: true })
  }

  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [viewMode, setViewMode] = useState('list')
  const [hoverCard, setHoverCard] = useState({ image: null, rect: null })
  const { imageFiles } = useAvatarArt()

  usePageTitle(data ? `${data.deck_name || 'Deck'} - Stats` : 'Deck Stats')

  useEffect(() => {
    if (!deckUrl) {
      setError('No deck URL provided')
      setLoading(false)
      return
    }
    setLoading(true)
    get(`/api/players/${playerId}/deck-stats?url=${encodeURIComponent(deckUrl)}`)
      .then(setData)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [playerId, deckUrl])

  const handleHover = useCallback((image, rect) => setHoverCard({ image, rect }), [])
  const handleLeave = useCallback(() => setHoverCard({ image: null, rect: null }), [])

  const matches = useMemo(
    () => [...(data?.matches || [])].sort((a, b) => matchTime(b) - matchTime(a)),
    [data],
  )

  if (loading) return <Spinner className="py-20" />
  if (error) return <p className="text-center text-accent-red py-8">{error}</p>
  if (!data) return null

  const deck = data.deck || {}
  const spellbook = deck.spellbook || []
  const spellbookGroups = groupByType(spellbook)
  const avatarName = data.avatar !== 'Unknown' ? data.avatar : (deck.avatar?.[0]?.name || '')
  const onPlay = data.on_play || {}
  const onDraw = data.on_draw || {}
  const tcgUrl = buildTcgPlayerUrl(collectAllCards(deck))
  const artFile = avatarName ? getAvatarImagePath(avatarName, imageFiles) : null
  const form = matches.slice(0, FORM_LENGTH).map((m) => (m.result === 'Win' ? 'W' : 'L'))
  const knownMatchups = (data.matchups || [])
    .filter((m) => m.opponent_avatar !== 'Unknown')
    .map((m) => ({ ...m, total_games: m.total }))
  const hasDeck = spellbook.length > 0 || deck.atlas?.length > 0

  const tabs = [
    knownMatchups.length > 0 && { id: 'matchups', label: 'Matchups' },
    hasDeck && { id: 'deck', label: 'Deck' },
    matches.length > 0 && { id: 'matches', label: `Matches (${matches.length})` },
  ].filter(Boolean)
  const activeTab = tabs.some((t) => t.id === tab) ? tab : tabs[0]?.id

  return (
    <div className="space-y-6">
      <Link to={`/player/${playerId}`} className="text-sm text-secondary hover:underline">
        &larr; Back to Profile
      </Link>

      {/* Hero card: deck name and links over the avatar's art */}
      <section aria-label="Deck" className="relative overflow-hidden rounded-2xl border border-border bg-bg-surface">
        {artFile && (
          <>
            <div
              aria-hidden="true"
              data-testid="deck-hero-art"
              className="absolute inset-x-0 top-0 h-60 md:inset-x-auto md:right-0 md:inset-y-0 md:h-auto md:w-3/5 bg-cover opacity-60 md:opacity-70"
              style={{ backgroundImage: `url('${sizedImage(`/avatar-images/${artFile}`, 800)}')`, backgroundPosition: '50% 30%' }}
            />
            <div aria-hidden="true" className="absolute inset-x-0 top-0 h-60 md:hidden bg-gradient-to-t from-bg-surface via-bg-surface/70 to-bg-surface/40" />
            <div aria-hidden="true" className="absolute inset-0 hidden md:block bg-gradient-to-r from-bg-surface via-bg-surface/85 to-bg-surface/25" />
          </>
        )}
        <div
          className={`relative p-5 sm:p-7 flex flex-wrap gap-6 sm:gap-8 items-end ${artFile ? 'pt-24 md:pt-7' : ''}`}
          style={artFile ? { textShadow: '0 1px 4px rgba(0,0,0,0.85)' } : undefined}
        >
          <div className="min-w-0 flex-[1_1_320px] flex flex-col gap-2">
            {avatarName && (
              <Link
                to={`/player/${playerId}/avatar/${encodeURIComponent(avatarName)}`}
                className="text-sm font-semibold text-secondary hover:underline self-start"
              >
                {avatarName}
              </Link>
            )}
            <h1 className="text-3xl sm:text-4xl font-display text-text-primary leading-tight break-words">{data.deck_name}</h1>
            <p className="text-sm text-text-muted">
              {data.total} {data.total === 1 ? 'game' : 'games'} with this deck
            </p>
            <Form results={form} />
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm mt-1">
              <a href={data.url} target="_blank" rel="noopener noreferrer" className="text-secondary hover:underline">
                View on {getDeckSourceLabel(data.url)} &rarr;
              </a>
              {getDeckSource(data.url) !== 'sorcery_online' && (
                <PsoDeckBuilderLink
                  deckName={data.deck_name}
                  avatarName={avatarName}
                  spellbook={deck.spellbook}
                  atlas={deck.atlas}
                  collection={deck.sideboard}
                  className="text-secondary hover:underline"
                />
              )}
            </div>
          </div>

          <div className="flex flex-col gap-4 items-start">
            {data.total > 0 && (
              <div>
                <div className="text-5xl font-extrabold leading-none tabular-nums" style={{ color: getWinRateColor(data.win_rate) }}>
                  {data.win_rate}%
                </div>
                <div className="text-sm text-text-muted mt-1.5">{data.wins} W · {data.losses} L</div>
              </div>
            )}
            {tcgUrl && (
              <a
                href={tcgUrl}
                target="_blank"
                rel="noopener noreferrer"
                style={{ textShadow: 'none' }}
                className="inline-flex items-center gap-1 min-h-11 bg-green-600 hover:bg-green-700 text-white text-sm font-semibold px-4 rounded-lg transition-colors whitespace-nowrap"
                onClick={() => navigator.sendBeacon?.('/api/analytics/banner-click',
                  new Blob([JSON.stringify({ banner_type: 'tcgplayer_buy' })], { type: 'application/json' }))}
              >
                Buy on TCGPlayer &#8599;
              </a>
            )}
          </div>
        </div>
      </section>

      {/* Square stat tiles */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <Tile label="Wins" value={data.wins} colorClass="text-accent-green" />
        <Tile label="Losses" value={data.losses} colorClass="text-accent-red" />
        <Tile label="Win Rate" value={`${data.win_rate}%`} color={data.total > 0 ? getWinRateColor(data.win_rate) : undefined} rate={data.total > 0 ? data.win_rate : null} />
        <Tile label="Total Games" value={data.total} />
        {onPlay.total > 0 && (
          <Tile label="On the Play" value={`${onPlay.win_rate}%`} sub={`${onPlay.wins}/${onPlay.total} won`} color={getWinRateColor(onPlay.win_rate)} rate={onPlay.win_rate} />
        )}
        {onDraw.total > 0 && (
          <Tile label="On the Draw" value={`${onDraw.win_rate}%`} sub={`${onDraw.wins}/${onDraw.total} won`} color={getWinRateColor(onDraw.win_rate)} rate={onDraw.win_rate} />
        )}
      </div>

      {tabs.length > 0 && (
        <div className="border-b border-border">
          <nav aria-label="Deck sections" className="flex flex-wrap gap-x-6" role="tablist">
            {tabs.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={activeTab === t.id}
                onClick={() => setTab(t.id)}
                className={`min-h-11 px-1 text-[15px] font-semibold border-b-[3px] -mb-px transition-colors ${
                  activeTab === t.id
                    ? 'text-text-primary border-secondary'
                    : 'text-text-muted border-transparent hover:text-text-primary'
                }`}
              >
                {t.label}
              </button>
            ))}
          </nav>
        </div>
      )}

      {activeTab === 'matchups' && <AvatarMatchups matchups={knownMatchups} />}

      {activeTab === 'deck' && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-text-muted">Deck contents</h2>
            <ViewSwitch value={viewMode} onChange={setViewMode} />
          </div>

          {viewMode === 'list' && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {CARD_TYPE_ORDER.filter((t) => t !== 'Site').map((type) => (
                <CardSection key={type} title={type + 's'} cards={spellbookGroups[type]} onHover={handleHover} onLeave={handleLeave} />
              ))}
              <CardSection
                title="Atlas"
                cards={[...(spellbookGroups.Site || []), ...(deck.atlas || [])]}
                onHover={handleHover}
                onLeave={handleLeave}
              />
              <CardSection title="Collection" cards={deck.sideboard} onHover={handleHover} onLeave={handleLeave} />
            </div>
          )}

          {viewMode === 'visual' && (
            <DeckVisualizer spellbook={deck.spellbook} atlas={deck.atlas} sideboard={deck.sideboard} />
          )}

          {viewMode === 'stats' && (
            <DeckCardStats cards={[...(deck.spellbook || []), ...(deck.atlas || [])]} avatarName={avatarName} />
          )}
        </section>
      )}

      {activeTab === 'matches' && (
        <section className="bg-bg-surface border border-border rounded-xl overflow-hidden">
          <h2 className="px-4 pt-4 pb-2 text-xs font-bold uppercase tracking-wider text-text-muted">Match history</h2>
          <ul>
            {matches.map((m) => <MatchRow key={m.match_id} m={m} imageFiles={imageFiles} />)}
          </ul>
        </section>
      )}

      <CardImagePopup imageFile={hoverCard.image} anchorRect={hoverCard.rect} />
    </div>
  )
}
