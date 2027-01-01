import { useState, useEffect, useRef, useCallback } from 'react'
import { Link, useNavigate, useLocation } from 'react-router-dom'
import { useAuth } from '@/context/AuthContext'
import { get } from '@/api/client'
import { getDragonlordLeaderboard, getEventLeaderboard, getLifetimeAvatarLeaderboards, getLimitedLeaderboard, getPreconStandings } from '@/api/leaderboard'
import { LimitedStats, TrophyRuns, LimitedLeaderboardTable } from '@/components/leaderboard/LimitedLeaderboardContent'
import { PreconLadder, preconSeasonText } from '@/components/leaderboard/PreconLadderContent'
import UnderdogLeaderboard from '@/components/leaderboard/UnderdogLeaderboard'
import LifetimeAvatarLeaderboard from '@/components/leaderboard/LifetimeAvatarLeaderboard'
import useLifetimeAvatarPilot from '@/hooks/useLifetimeAvatarPilot'
import { rowLink } from '@/utils/rowClick'
import { getUnderdogLeaderboard } from '@/api/brackets'
import NameBadges from '@/components/player/NameBadges'
import { guildBackdrop, useGuildTags } from '@/components/guilds/GuildBits'
import RingedPicture from '@/components/player/RingedPicture'
import AvatarBadges, { AvatarCell } from '@/components/leaderboard/AvatarBadges'
import { getAvatarImageFiles, getSeasonAvatarBadges } from '@/api/cards'
import { badgesByPlayer, getAvatarImagePath } from '@/utils/avatarBadges'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'
import { STORE_LIVE } from '@/utils/store'
import { getProducts, getStorefronts } from '@/api/store'
import { DEFAULT_STOREFRONT } from '@/hooks/useStoreCart'
import { applyPromoLayout, loadPromoSlides } from '@/utils/promoSlides'
// Kept importable from here for older tests
export { articleSlide } from '@/utils/promoSlides'
import { ProvisionalTag } from '@/components/common/Provisional'
import { isProvisional, provisionalOf } from '@/utils/provisional'
import { sizedImage } from '../utils/sizedImage'
import SiteSearch from '@/components/search/SiteSearch'
import StreamBanner from '@/components/home/StreamBanner'
import SeasonPodium, { RecordBar, Record, winPct } from '@/components/leaderboard/SeasonPodium'

// A player article published this recently gets a slide in the carousel

/** Carousel slide for the newest published player article (or null). */
const DISCORD_URL = 'https://discord.gg/ZDqHSK9VGx'
const HERO_LOGO = '/static/images/summit-logo-hero.png'
// Anchor for shareable links straight to the leaderboard (e.g. /#leaderboard)
const LEADERBOARD_ANCHOR = 'leaderboard'

// ── Promo Carousel ────────────────────────────────────────────

const BADGE_STYLES = {
  blue:   'bg-white/10 text-white/90 border border-white/20',
  gold:   'bg-white/10 text-white/90 border border-white/20',
  green:  'bg-white/10 text-white/90 border border-white/20',
  purple: 'bg-white/10 text-white/90 border border-white/20',
  red:    'bg-white/10 text-white/90 border border-white/20',
}

export function PromoCarousel() {
  const [items, setItems] = useState([])
  const [active, setActive] = useState(0)
  const [direction, setDirection] = useState(1) // 1 = next/right, -1 = prev/left
  const timerRef = useRef(null)

  useEffect(() => {
    let alive = true
    loadPromoSlides().then(({ slides, layout }) => {
      if (alive) setItems(applyPromoLayout(slides, layout))
    })
    return () => { alive = false }
  }, [])

  // Auto-advance every 25 seconds
  useEffect(() => {
    if (items.length <= 1) return
    timerRef.current = setInterval(() => {
      setDirection(1)
      setActive(i => (i + 1) % items.length)
    }, 25000)
    return () => clearInterval(timerRef.current)
  }, [items.length])

  const goTo = (idx, dir) => {
    setDirection(dir ?? (idx > active ? 1 : -1))
    setActive(idx)
    clearInterval(timerRef.current)
    if (items.length > 1) {
      timerRef.current = setInterval(() => {
        setDirection(1)
        setActive(i => (i + 1) % items.length)
      }, 25000)
    }
  }

  const navigate = (dir) => {
    goTo((active + dir + items.length) % items.length, dir)
  }

  // Touch swipe: once a gesture locks to the horizontal axis it drags the
  // slide, and the click that follows is swallowed so a swipe never opens
  // the article underneath.
  const touchRef = useRef(null)
  const swipedRef = useRef(false)
  const [dragX, setDragX] = useState(0)

  const handleTouchStart = (e) => {
    if (items.length <= 1) return
    const t = e.touches[0]
    touchRef.current = { x: t.clientX, y: t.clientY, axis: null, dx: 0 }
    swipedRef.current = false
  }

  const handleTouchMove = (e) => {
    const start = touchRef.current
    if (!start) return
    const t = e.touches[0]
    const dx = t.clientX - start.x
    const dy = t.clientY - start.y
    if (!start.axis && (Math.abs(dx) > 8 || Math.abs(dy) > 8)) {
      start.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y'
    }
    if (start.axis === 'x') {
      start.dx = dx
      setDragX(dx)
    }
  }

  const handleTouchEnd = () => {
    const start = touchRef.current
    touchRef.current = null
    setDragX(0)
    if (start?.axis !== 'x') return
    swipedRef.current = true
    if (Math.abs(start.dx) > 40) navigate(start.dx < 0 ? 1 : -1)
  }

  const handleClickCapture = (e) => {
    if (!swipedRef.current) return
    swipedRef.current = false
    e.preventDefault()
    e.stopPropagation()
  }

  if (!items.length) return null

  return (
    <div
      className="relative h-56 sm:h-64 overflow-hidden rounded-[10px] border border-border"
      style={{ touchAction: 'pan-y' }}
      onTouchStart={handleTouchStart}
      onTouchMove={handleTouchMove}
      onTouchEnd={handleTouchEnd}
      onTouchCancel={handleTouchEnd}
      onClickCapture={handleClickCapture}
    >
      {/* All slides rendered, positioned absolutely, with slide transition */}
      {items.map((item, i) => {
        const badgeStyle = BADGE_STYLES[item.color] || BADGE_STYLES.blue
        const isExternal = item.link && !item.link.startsWith('/')
        const Wrapper = isExternal ? 'a' : Link
        const wrapperProps = isExternal
          ? { href: item.link, target: '_blank', rel: 'noopener noreferrer' }
          : { to: item.link }
        const isActive = i === active

        const handleClick = () => {
          navigator.sendBeacon?.('/api/analytics/banner-click',
            new Blob([JSON.stringify({ banner_type: item.analyticsType || 'promo' })], { type: 'application/json' }))
        }

        return (
          <Wrapper
            key={item.key}
            {...wrapperProps}
            onClick={handleClick}
            className="absolute inset-0 overflow-hidden group transition-all duration-700 ease-in-out"
            style={{
              opacity: isActive ? 1 : 0,
              transform: isActive ? `translateX(${dragX}px)` : `translateX(${direction * 60}px)`,
              transition: dragX ? 'none' : undefined,
              pointerEvents: isActive ? 'auto' : 'none',
            }}
          >
            {/* Background — image or gradient */}
            <div className="absolute inset-0 bg-bg-elevated">
              {item.thumbnail && (
                <img
                  src={sizedImage(item.thumbnail, 1200)}
                  alt=""
                  className="absolute inset-0 w-full h-full object-cover opacity-30 group-hover:opacity-40 transition-opacity duration-500"
                  onError={(e) => { e.target.style.display = 'none' }}
                />
              )}
              <div className="absolute inset-0 bg-gradient-to-t from-bg-dark/95 via-bg-dark/70 to-bg-dark/50" />
            </div>

            {/* Content overlay */}
            <div className="relative h-full px-12 sm:px-14 pb-6 text-center flex flex-col items-center justify-center">
              <h3 className="text-2xl sm:text-4xl font-display text-text-primary leading-tight mb-1 sm:mb-2 line-clamp-2">
                {item.title}
              </h3>
              {item.subtitle && item.subtitle.trim() !== item.title?.trim() && (
                <p className="text-sm sm:text-base text-text-muted leading-snug sm:leading-relaxed max-w-lg mx-auto line-clamp-2">
                  {item.subtitle}
                </p>
              )}
              {item.extra && (
                <p className="text-xs sm:text-sm text-secondary mt-1.5 sm:mt-2">{item.extra}</p>
              )}
              <div className="flex items-center gap-3 mt-3 sm:mt-4 shrink-0">
                <span className={`inline-block text-[10px] font-semibold px-2.5 py-0.5 ${badgeStyle} rounded-full uppercase tracking-wider`}>
                  {item.badge}
                </span>
                <span className="inline-flex items-center gap-1 text-xs font-medium text-secondary group-hover:text-secondary-light transition-colors">
                  {item.cta || 'Learn more'} <span className="group-hover:translate-x-1 transition-transform">&rarr;</span>
                </span>
              </div>
            </div>
          </Wrapper>
        )
      })}

      {/* Navigation arrows — full-height hit area */}
      {items.length > 1 && (
        <>
          <button
            onClick={() => navigate(-1)}
            className="absolute left-0 top-0 bottom-0 z-10 w-12 flex items-center justify-center text-white/0 hover:text-white/70 hover:bg-gradient-to-r hover:from-black/30 hover:to-transparent transition-all text-lg"
            aria-label="Previous"
          >
            &lsaquo;
          </button>
          <button
            onClick={() => navigate(1)}
            className="absolute right-0 top-0 bottom-0 z-10 w-12 flex items-center justify-center text-white/0 hover:text-white/70 hover:bg-gradient-to-l hover:from-black/30 hover:to-transparent transition-all text-lg"
            aria-label="Next"
          >
            &rsaquo;
          </button>
        </>
      )}

      {/* Dot indicators */}
      {items.length > 1 && (
        <div className="absolute bottom-3 left-0 right-0 z-10 flex justify-center gap-1.5">
          {items.map((s, i) => (
            <button
              key={s.key}
              onClick={() => goTo(i)}
              className={`w-1.5 h-1.5 rounded-full transition-all duration-300 ${
                i === active ? 'bg-secondary w-4' : 'bg-text-muted/30 hover:bg-text-muted/50'
              }`}
              aria-label={`Go to slide ${i + 1}`}
            />
          ))}
        </div>
      )}
    </div>
  )
}

// ── Stat Bar ──────────────────────────────────────────────────

function StatBar({ leaderboard, totalGames, eloKey = 'event_elo', gamesLabel = 'Ranked Games', entriesLabel = 'Avatar Entries' }) {
  if (!leaderboard.length) return null
  const total = leaderboard.length
  // Avatar-mode seasons list one row per player and avatar; count people once
  const players = new Set(leaderboard.map((p) => String(p.id))).size
  // Provisional (Glicko-2, < 8 games) entries have no rating yet: leave them out
  const rated = leaderboard.filter((p) => !isProvisional(p) && p[eloKey] != null)
  const top = rated.length ? rated[0][eloKey] : '\u2014'
  const avg = rated.length ? Math.round(rated.reduce((s, p) => s + (p[eloKey] || 0), 0) / rated.length) : '\u2014'
  const stats = [['Players', players]]
  if (typeof totalGames === 'number') stats.push([gamesLabel, totalGames])
  if (total !== players) stats.push([entriesLabel, total])
  stats.push(['Top Rating', top], ['Avg Rating', avg])
  return (
    <div className="grid grid-cols-3 gap-x-6 gap-y-3 sm:flex sm:flex-wrap sm:gap-x-9">
      {stats.map(([label, val]) => (
        <div key={label}>
          <div className="text-lg font-bold text-secondary">{val}</div>
          <div className="text-xs text-text-muted">{label}</div>
        </div>
      ))}
    </div>
  )
}

// ── YouTube Videos ────────────────────────────────────────────

function YouTubeVideos() {
  const [videos, setVideos] = useState([])

  useEffect(() => {
    get('/api/youtube-videos')
      .then((data) => setVideos(Object.values(data).filter(Boolean)))
      .catch(() => {})
  }, [])

  if (!videos.length) return null

  return (
    <>
      <p className="text-text-muted text-sm mb-4">Or catch up on some Sorcery content:</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {videos.map((v, i) => (
          <div key={i} className="bg-bg-surface border border-border rounded-soft overflow-hidden">
            <a href={v.url} target="_blank" rel="noopener noreferrer">
              <img src={v.thumbnail} alt={v.title} className="w-full aspect-video object-cover" loading="lazy" />
            </a>
            <div className="p-3">
              <p className="text-xs text-text-muted mb-1">
                <a href={v.channel_url} target="_blank" rel="noopener noreferrer" className="hover:text-primary transition-colors">
                  {v.channel_display_name}
                </a>
              </p>
              <a href={v.url} target="_blank" rel="noopener noreferrer" className="text-sm font-medium hover:text-primary transition-colors line-clamp-2">
                {v.title}
              </a>
            </div>
          </div>
        ))}
      </div>
    </>
  )
}

// ── ELO Source Toggle ─────────────────────────────────────────

const STORAGE_KEY = 'home_elo_source_preference'

// Paper is hidden: nobody plays on the paper ladder.
// The LM / FM precon ladder tab is turned off too (2026-12-28). To show it again,
// add `precon: 'LM / FM'` back after `limited` below; its loading code is still here.
const SOURCE_LABELS = { online: 'Online', lifetime: 'Lifetime', limited: 'Limited', dragonlord: 'Dragonlord', underdog: 'Underdog' }
const SOURCE_TITLES = {
  lifetime: 'Lifetime Avatar ratings: each player on each avatar across seasons',
  dragonlord: 'Dragonlord ladder: one rating per player per champion dragon',
  precon: 'Lavamancer vs Frostmage precon ladder',
  underdog: "The season's weakest avatars and who each sends to the underdog bracket",
}
const SOURCES = Object.keys(SOURCE_LABELS)

function EloToggle({ source, onChange, hidden = [] }) {
  return (
    <div className="inline-flex max-w-full overflow-x-auto bg-bg-surface border border-border rounded-soft">
      {SOURCES.filter((s) => s === source || !hidden.includes(s)).map((s) => (
        <button
          key={s}
          onClick={() => onChange(s)}
          title={SOURCE_TITLES[s]}
          className={`shrink-0 whitespace-nowrap px-3 sm:px-4 py-1.5 text-sm font-medium transition-colors ${
            source === s
              ? 'bg-brand-blue text-white'
              : 'text-text-muted hover:bg-bg-elevated hover:text-primary'
          }`}
        >
          {SOURCE_LABELS[s]}
        </button>
      ))}
    </div>
  )
}

const FILTER_STORAGE_KEY = 'home_leaderboard_best_only'

/** Avatar mode only: show each player once, on their best avatar. */
function FilterToggle({ active, onChange }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!active)}
      aria-pressed={active}
      title="Show each player once, on their best avatar"
      className={`px-4 py-1.5 text-sm font-medium rounded-soft border transition-colors ${
        active
          ? 'bg-brand-blue border-brand-blue text-white'
          : 'bg-bg-surface border-border text-text-muted hover:bg-bg-elevated hover:text-primary'
      }`}
    >
      Filtered
    </button>
  )
}

const WHO_STORAGE_KEY = 'home_leaderboard_filter_who'
const WHO_OPTIONS = [
  { key: 'tickets', label: 'Ticket holders', title: 'Only players with this season\'s ticket role (Patreon counts): the players who can make top cut' },
  { key: 'everyone', label: 'Everyone', title: 'Every player, ticket or not' },
]

/** Shown while Filtered is on: ticket holders only (default) or everyone. */
function WhoToggle({ value, onChange }) {
  return (
    <div className="inline-flex bg-bg-surface border border-border rounded-soft" role="group" aria-label="Who to show">
      {WHO_OPTIONS.map((o) => (
        <button
          key={o.key}
          type="button"
          onClick={() => onChange(o.key)}
          aria-pressed={value === o.key}
          title={o.title}
          className={`shrink-0 whitespace-nowrap px-3 py-1.5 text-sm font-medium transition-colors ${
            value === o.key
              ? 'bg-brand-blue text-white'
              : 'text-text-muted hover:bg-bg-elevated hover:text-primary'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

// ── Leaderboard Table ─────────────────────────────────────────

/** Each player's first (highest) row only; the ladder is already sorted best first. */
export function bestEntryPerPlayer(rows) {
  const seen = new Set()
  return rows.filter(({ player }) => {
    const id = String(player.id)
    if (seen.has(id)) return false
    seen.add(id)
    return true
  })
}

/** Each row's position among the rows on the same avatar ({ place, of }), in ladder order. */
function rankWithinAvatar(leaderboard) {
  // Provisional entries take no place and do not count towards "of m"
  const totals = {}
  for (const row of leaderboard) if (!isProvisional(row)) totals[row.avatar] = (totals[row.avatar] || 0) + 1
  const seen = {}
  return leaderboard.map((row) => {
    if (isProvisional(row)) return null
    seen[row.avatar] = (seen[row.avatar] || 0) + 1
    return { place: seen[row.avatar], of: totals[row.avatar] }
  })
}

function avatarImageSrc(avatar, files, width = 400) {
  const file = avatar ? getAvatarImagePath(avatar, files) : null
  return file ? sizedImage(`/avatar-images/${file}`, width) : null
}

/**
 * Dragonlord ladder: the entry's champion dragon, its place among that
 * dragon's players, and the dragon's card to the right (like the Avatar
 * column's portrait). Links to the card's page.
 */
function ChampionCell({ champion, rank, image = null }) {
  const place = rank ? `#${rank.place} of ${rank.of} ${champion} player${rank.of === 1 ? '' : 's'}` : null
  return (
    <Link
      to={`/card/${encodeURIComponent(champion)}`}
      title={champion}
      className="group inline-flex items-center gap-3"
      data-testid="champion-cell"
    >
      <span className="text-left min-w-[12rem]">
        <span className="block text-text-muted group-hover:text-secondary transition-colors">{champion}</span>
        {place && (
          <span className={`block text-xs ${rank.place === 1 ? 'text-secondary' : 'text-text-muted'}`}>{place}</span>
        )}
      </span>
      {image ? (
        <img
          src={`/card-images/${encodeURIComponent(image)}`}
          alt={`${champion} card`}
          width={40}
          height={56}
          loading="lazy"
          data-testid="champion-card-image"
          className="w-10 h-14 shrink-0 rounded object-cover ring-1 ring-secondary/60"
        />
      ) : (
        <span className="w-10 h-14 shrink-0 rounded bg-bg-elevated text-[10px] font-bold text-secondary inline-flex items-center justify-center ring-1 ring-secondary/60">
          {champion.slice(0, 2)}
        </span>
      )}
    </Link>
  )
}

const RANK_LABELS = { 1: 'I', 2: 'II', 3: 'III' }

function RankCell({ rank, pinned }) {
  if (pinned) return <span className="font-display text-lg text-secondary">{rank}</span>
  if (rank <= 3) {
    return (
      <span className={`inline-flex items-center justify-center w-7 h-7 rounded text-xs font-bold ${
        rank === 1 ? 'bg-yellow-500/20 text-yellow-400' :
        rank === 2 ? 'bg-gray-400/20 text-gray-300' :
        'bg-amber-700/20 text-amber-600'
      }`}>
        {RANK_LABELS[rank]}
      </span>
    )
  }
  return <span className="text-text-muted">{rank}</span>
}

// championMode: the Dragonlord ladder. Same rows as an Avatar-mode season, but
// the Avatar column holds each entry's champion dragon (no Avatar page link or art).
const SHOW_OPTIONS = [
  { value: 16, label: 'Top 16' },
  { value: 32, label: 'Top 32' },
  { value: 50, label: 'Top 50' },
  { value: Infinity, label: 'All' },
]

// podium: the Online ladder's look. Top three as podium cards (profile
// picture, Avatar art behind), a record bar and win % per row, and a
// Top 16/32/50/All switch. Other ladders keep the plain table.
function EventLeaderboardTable({ leaderboard, eloKey = 'event_elo', avatarBadges = {}, avatarMode = false, avatarImageFiles = [], userId = null, bestOnly = false, ticketOnly = false, topCutMinGames = 0, championMode = false, podium = false }) {
  // Guild members: their main guild's banner behind the row
  const guildOf = useGuildTags()
  const navigate = useNavigate()
  const [showCount, setShowCount] = useState(50)
  if (!leaderboard.length) {
    return <p className="text-center text-text-muted py-8">No matches played yet</p>
  }
  // Player mode: the season "top player with this avatar" badges get their own
  // column. Avatar mode: every row instead shows where that entry ranks among
  // everyone playing the same avatar this season.
  const showBadges = !avatarMode && Object.keys(avatarBadges || {}).length > 0
  const avatarRanks = avatarMode ? rankWithinAvatar(leaderboard) : null
  const badgesForRow = (player) => (avatarBadges || {})[String(player.id)] || []
  const isMine = (player) => userId != null && String(player.id) === String(userId)
  // Filtered keeps each player's best avatar entry and renumbers ranks; the
  // "#n of m" avatar place still counts every entry on that avatar.
  const allRows = leaderboard.map((player, index) => ({ player, avatarRank: avatarRanks?.[index] }))
  // Ticket holders only (Filtered view): drop everyone without a ticket after
  // the avatar places are counted, so "#n of m" still counts every entry.
  const holderRows = ticketOnly ? allRows.filter(({ player }) => player.is_ticket_holder) : allRows
  const rows = bestOnly ? bestEntryPerPlayer(holderRows) : holderRows
  // The viewer's own entries (one per avatar in avatar mode) repeat above #1
  // so they never have to scroll to find themselves.
  const pinned = rows
    .map((row, index) => ({ ...row, index }))
    .filter(({ player }) => isMine(player))

  // Rank among settled rows only: provisional rows show no rank
  let settled = 0
  const ranks = rows.map(({ player }) => (isProvisional(player) ? null : ++settled))
  // Podium: ranks 1-3 move into the cards; the table starts at #4
  const podiumRows = podium ? rows.filter((_, i) => ranks[i] != null && ranks[i] <= 3) : []
  const tableRows = rows
    .map((row, index) => ({ row, index }))
    .filter(({ index }) => !(podium && ranks[index] != null && ranks[index] <= 3))
  const shownRows = podium && showCount !== Infinity ? tableRows.slice(0, showCount) : tableRows

  const renderRow = ({ player, avatarRank }, index, isPinned) => {
    const rank = ranks[index]
    const prov = provisionalOf(player)
    const mine = isMine(player)
    const rowClass = isPinned
      ? 'bg-brand-panel border-b border-brand-line'
      : `border-b border-border/50 transition-colors ${mine ? 'bg-brand-panel/50' : 'hover:bg-bg-elevated/40'}`
    return (
      <tr
        key={`${isPinned ? 'pinned' : 'row'}-${player.entry_id || player.id}`}
        className={`${rowClass} ${(rank != null && rank <= 3) || isPinned ? 'font-semibold' : ''} cursor-pointer`}
        onClick={rowLink(navigate, `/player/${player.id}`)}
        data-track-label="Leaderboard row"
        style={guildBackdrop(guildOf(player.id), 'row') || undefined}
      >
        <td className="py-2.5 px-4">
          {rank != null && <RankCell rank={isPinned ? `#${rank}` : rank} pinned={isPinned} />}
        </td>
        <td className="py-2.5 px-4">
          <span className="inline-flex items-center gap-2">
            <Link to={`/player/${player.id}`} tabIndex={-1} aria-hidden="true" className="shrink-0 mr-0.5">
              <RingedPicture playerId={player.id} name={player.name} avatar={avatarMode && !championMode ? player.avatar : null} />
            </Link>
            <Link to={`/player/${player.id}`} className="hover:text-secondary transition-colors">
              {player.name}
            </Link>
            <NameBadges playerId={player.id} />
            {isPinned && (
              <span className="text-[10px] font-bold tracking-wider px-2 py-0.5 rounded-full bg-secondary text-bg-dark">YOU</span>
            )}
          </span>
        </td>
        {showBadges && (
          <td className="py-2.5 px-4">
            <AvatarBadges badges={badgesForRow(player)} withLabel />
          </td>
        )}
        {championMode && (
          <td className="py-2.5 px-4">
            <ChampionCell champion={player.avatar} rank={avatarRank} image={player.champion_image} />
          </td>
        )}
        {avatarMode && !championMode && (
          <td className="py-2.5 px-4">
            <AvatarCell
              avatar={player.avatar}
              rank={avatarRank}
              imgSrc={avatarImageSrc(player.avatar, avatarImageFiles)}
            />
          </td>
        )}
        {podium && (
          <td className="py-2.5 px-4 hidden md:table-cell w-[20%]">
            <RecordBar wins={player.wins} losses={player.losses} />
          </td>
        )}
        {podium && (
          <td className="py-2.5 px-4 text-right hidden sm:table-cell whitespace-nowrap">
            {winPct(player.wins, player.losses).toFixed(1)}%
            <span className="md:hidden block text-xs"><Record wins={player.wins} losses={player.losses} /></span>
          </td>
        )}
        <td className="py-2.5 px-4 text-right whitespace-nowrap">
          {topCutMinGames > 0 && player.top_cut_eligible === false && !prov && (
            <span
              className="mr-2 text-xs text-text-muted"
              title={`Needs ${topCutMinGames} ranked games to count for top cut`}
            >
              not yet eligible
            </span>
          )}
          {prov ? <ProvisionalTag games={prov.games} /> : player[eloKey]}
        </td>
      </tr>
    )
  }

  return (
    <div>
      {podium && (
        <SeasonPodium
          entries={podiumRows.map(({ player }) => player)}
          eloKey={eloKey}
          avatarMode={avatarMode}
          artFor={(p) => (avatarMode ? avatarImageSrc(p.avatar, avatarImageFiles, 800) : null)}
        />
      )}
      {podium && (
        <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
          <h3 className="text-xl font-display text-white">Rankings</h3>
          <div role="group" aria-label="How many entries to show" className="flex gap-1.5">
            {SHOW_OPTIONS.map(({ value, label }) => (
              <button
                key={label}
                type="button"
                aria-pressed={showCount === value}
                onClick={() => setShowCount(value)}
                className={`px-3 py-1 text-xs font-semibold rounded-full border transition-colors ${
                  showCount === value
                    ? 'bg-secondary text-bg-dark border-secondary'
                    : 'border-border text-text-muted hover:text-white hover:border-secondary/60'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="overflow-x-auto bg-bg-surface border border-border rounded-[10px]">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs uppercase tracking-wider">
              <th className="py-3 px-4 w-16 text-text-muted font-semibold">Rank</th>
              <th className="py-3 px-4 text-text-muted font-semibold">Player</th>
              {showBadges && <th className="py-3 px-4 text-text-muted font-semibold">Badge</th>}
              {avatarMode && <th className="py-3 px-4 text-text-muted font-semibold">{championMode ? 'Dragon' : 'Avatar'}</th>}
              {podium && <th className="py-3 px-4 text-text-muted font-semibold hidden md:table-cell">Record</th>}
              {podium && <th className="py-3 px-4 text-right text-text-muted font-semibold hidden sm:table-cell">Win %</th>}
              <th className="py-3 px-4 text-right text-text-muted font-semibold">Rating</th>
            </tr>
          </thead>
          <tbody>
            {pinned.map((row) => renderRow(row, row.index, true))}
            {shownRows.map(({ row, index }) => renderRow(row, index, false))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── Store Card ────────────────────────────────────────────────

// Once the store is live, the tile's background is a photo from a random
// Summit Store listing (never another storefront's, e.g. the Explorer Series)
export function StoreCard({ live = STORE_LIVE }) {
  const [bgImage, setBgImage] = useState(null)

  useEffect(() => {
    if (!live) return
    let cancelled = false
    Promise.all([getProducts(), getStorefronts()])
      .then(([data, sfData]) => {
        const summit = (sfData?.storefronts || []).find((s) => s.slug === DEFAULT_STOREFRONT)
        if (!summit) return // can't tell which listings are Summit's, so show no photo
        const images = (data?.products || [])
          .filter((p) => p.storefront_id === summit.id || p.storefront_id == null)
          .map((p) => p.images?.[0] || p.image_url)
          .filter(Boolean)
        if (!cancelled && images.length) setBgImage(images[Math.floor(Math.random() * images.length)])
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [live])

  return (
    <div className="relative overflow-hidden flex flex-col justify-between gap-5 p-6 bg-brand-panel border border-brand-line rounded-[10px] md:flex-1">
      {bgImage && (
        <>
          <img src={sizedImage(bgImage, 800)} alt="" aria-hidden="true" data-testid="store-card-bg" className="absolute inset-0 w-full h-full object-cover" />
          {/* Keeps the heading and button readable over any photo */}
          <div className="absolute inset-0 bg-gradient-to-t from-brand-panel via-brand-panel/80 to-brand-panel/40" />
        </>
      )}
      <div className="relative flex flex-col gap-2.5 items-start">
        {!live && (
          <span className="text-xs font-bold tracking-[0.12em] uppercase px-2.5 py-1 rounded-full border border-secondary text-secondary">
            Coming soon
          </span>
        )}
        <h2 className="font-display text-3xl text-secondary">Summit Store</h2>
        <p className="text-text/80 leading-relaxed">
          Support the Summit and other Sorcery groups by picking up tokens or merch.
        </p>
      </div>
      {live ? (
        <Link
          to="/store"
          className="relative inline-flex items-center justify-center h-12 px-6 rounded-soft bg-brand-blue hover:bg-brand-blue-light text-white font-semibold transition-colors"
        >
          Shop Summit Store
        </Link>
      ) : (
        <button
          type="button"
          disabled
          className="inline-flex items-center justify-center h-12 px-6 rounded-soft border border-border bg-bg-elevated text-text-muted font-semibold cursor-not-allowed"
        >
          Shop Summit Store
        </button>
      )}
    </div>
  )
}

/** "Event ends Oct 31." from the bot's scheduled end (unix seconds), or null when unscheduled. */
function eventEndsText(scheduledEndAt) {
  if (!scheduledEndAt) return null
  const date = new Date(scheduledEndAt * 1000)
  if (Number.isNaN(date.getTime())) return null
  return `Event ends ${date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}.`
}

// ── Home Page ─────────────────────────────────────────────────

export default function Home() {
  usePageTitle('Sorcerers Summit')
  const { user } = useAuth()
  const [source, setSource] = useState(() => {
    // Discord links to the precon ladder with ?ladder=precon
    try {
      const fromLink = new URLSearchParams(window.location.search).get('ladder')
      if (SOURCES.includes(fromLink)) return fromLink
    } catch {
      // fall through to the saved choice
    }
    try {
      const saved = localStorage.getItem(STORAGE_KEY)
      return SOURCES.includes(saved) ? saved : 'online'
    } catch {
      return 'online'
    }
  })
  const [bestOnly, setBestOnly] = useState(() => {
    try {
      return localStorage.getItem(FILTER_STORAGE_KEY) === '1'
    } catch {
      return false
    }
  })
  const [filterWho, setFilterWho] = useState(() => {
    try {
      return localStorage.getItem(WHO_STORAGE_KEY) === 'everyone' ? 'everyone' : 'tickets'
    } catch {
      return 'tickets'
    }
  })
  const [eventData, setEventData] = useState(null)
  const [loading, setLoading] = useState(true)
  const titleClickCount = useRef(0)
  const titleTimer = useRef(null)
  const navigate = useNavigate()

  // Fetch event leaderboard
  const fetchLeaderboard = useCallback(async (src) => {
    setLoading(true)
    try {
      if (src === 'lifetime') {
        const data = await getLifetimeAvatarLeaderboards()
        setEventData({ lifetime: true, ...data })
      } else if (src === 'underdog') {
        const data = await getUnderdogLeaderboard()
        setEventData({ underdog: true, ...data })
      } else if (src === 'dragonlord') {
        const data = await getDragonlordLeaderboard()
        setEventData({ dragonlord: true, ...data })
      } else if (src === 'precon') {
        const data = await getPreconStandings()
        setEventData({ precon: true, ...data })
      } else if (src === 'limited') {
        const data = await getLimitedLeaderboard()
        const lb = data.leaderboard || data
        const stats = data.stats || {}
        const trophyRuns = data.trophy_runs || []
        setEventData({ limited: true, leaderboard: Array.isArray(lb) ? lb : [], stats, trophyRuns })
      } else {
        const data = await getEventLeaderboard()
        setEventData(data)
      }
    } catch {
      setEventData(null)
    } finally {
      setLoading(false)
    }
  }, [])

  // The Lifetime tab is behind the lifetime_avatar_ratings pilot (admins always);
  // a saved Lifetime choice shows Online while the pilot is off
  const lifetimePilot = useLifetimeAvatarPilot()
  const shownSource = source === 'lifetime' && !lifetimePilot ? 'online' : source

  useEffect(() => {
    fetchLeaderboard(shownSource)
  }, [shownSource, fetchLeaderboard])

  // The leaderboard renders after an async fetch, so the browser's native
  // hash jump fires before the target exists. Scroll once it has loaded.
  const { hash } = useLocation()
  const scrolledToAnchor = useRef(false)
  useEffect(() => {
    if (loading || scrolledToAnchor.current || hash !== `#${LEADERBOARD_ANCHOR}`) return
    scrolledToAnchor.current = true
    document.getElementById(LEADERBOARD_ANCHOR)?.scrollIntoView?.({ block: 'start' })
  }, [loading, hash])

  // Current-season "top player with this avatar" badges (online leaderboard)
  const [avatarBadges, setAvatarBadges] = useState({})
  const [avatarImageFiles, setAvatarImageFiles] = useState([])
  useEffect(() => {
    let cancelled = false
    Promise.all([getSeasonAvatarBadges(), getAvatarImageFiles()])
      .then(([data, files]) => {
        if (cancelled) return
        setAvatarBadges(badgesByPlayer(data?.badges, files))
        setAvatarImageFiles(files || [])
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])

  // The Dragonlord tab shows once its queue is open or it has games
  const [dragonlordShown, setDragonlordShown] = useState(source === 'dragonlord')
  useEffect(() => {
    let cancelled = false
    getDragonlordLeaderboard()
      .then((data) => {
        if (!cancelled && (data?.queue_open || data?.stats?.games > 0)) setDragonlordShown(true)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])

  const hiddenTabs = [...(dragonlordShown ? [] : ['dragonlord']), ...(lifetimePilot ? [] : ['lifetime'])]

  const handleSourceChange = (src) => {
    setSource(src)
    localStorage.setItem(STORAGE_KEY, src)
  }

  const handleBestOnlyChange = (on) => {
    setBestOnly(on)
    try {
      localStorage.setItem(FILTER_STORAGE_KEY, on ? '1' : '0')
    } catch {
      // Preference just won't persist
    }
  }

  const handleFilterWhoChange = (who) => {
    setFilterWho(who)
    try {
      localStorage.setItem(WHO_STORAGE_KEY, who)
    } catch {
      // Preference just won't persist
    }
  }

  const handleTitleClick = () => {
    titleClickCount.current += 1
    if (titleClickCount.current === 3) {
      titleClickCount.current = 0
      clearTimeout(titleTimer.current)
      navigate('/secret-fart-leaderboard')
      return
    }
    clearTimeout(titleTimer.current)
    titleTimer.current = setTimeout(() => { titleClickCount.current = 0 }, 600)
  }

  const isLimited = eventData?.limited === true
  const isPrecon = eventData?.precon === true
  const isUnderdog = eventData?.underdog === true
  const isDragonlord = eventData?.dragonlord === true
  const isLifetime = eventData?.lifetime === true
  const hasEvent = isLimited || isPrecon || isDragonlord || isLifetime || eventData?.event != null
  const leaderboard = (eventData?.dragonlord ? eventData?.standings : eventData?.leaderboard) || []
  const avatarMode = eventData?.event?.elo_mode === 'avatar'
  const endsText = eventEndsText(eventData?.event?.scheduled_end_at)
  // Limited already lists each player once, so Filtered only applies to avatar seasons
  const canFilter = !isLimited && !isPrecon && !isUnderdog && !isDragonlord && !isLifetime && avatarMode
  const filtered = canFilter && bestOnly
  // Ticket holders only needs the roster; without it Filtered shows everyone
  const canFilterTickets = filtered && shownSource === 'online' && eventData?.ticket_roster === true
  const ticketOnly = canFilterTickets && filterWho === 'tickets'

  return (
    <div className="space-y-10">
      {/* Live stream banner (hides itself when there's no stream coming up) */}
      <StreamBanner />

      {/* Hero */}
      <section className="grid lg:grid-cols-2 gap-8 items-center pt-2">
        <div className="flex flex-col gap-6 order-2 lg:order-1">
          <p className="text-[13px] font-semibold tracking-[0.16em] uppercase text-brand-sky">Sorcery: Community</p>
          <h1
            onClick={handleTitleClick}
            className="text-5xl sm:text-7xl font-display font-bold text-white leading-none cursor-default select-none"
          >
            Climb the Summit.
          </h1>
          <p className="max-w-lg text-lg leading-relaxed text-text/80">
            Ranked ladders, event standings, decklists and stats for every Sorcery player in the community.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link
              to="/elo"
              className="inline-flex items-center h-12 px-6 rounded-soft border border-white text-white font-semibold hover:bg-white/10 transition-colors"
            >
              View past leaderboards
            </Link>
            <a
              href={DISCORD_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center h-12 px-6 rounded-soft bg-secondary hover:bg-secondary-light text-bg-dark font-bold transition-colors"
            >
              Join the Discord
            </a>
          </div>
          <SiteSearch />
        </div>
        <img
          src={HERO_LOGO}
          alt="Sorcerers Summit mountain logo"
          width={1063}
          height={776}
          className="order-1 lg:order-2 w-full max-w-[280px] sm:max-w-[420px] lg:max-w-[580px] h-auto mx-auto lg:mr-0"
        />
      </section>

      {/* Promos + store */}
      <section className="flex flex-col md:flex-row gap-5">
        <div className="md:flex-[2] min-w-0 empty:hidden">
          <PromoCarousel />
        </div>
        <StoreCard />
      </section>

      {/* Event Leaderboard or No-Event */}
      {loading ? (
        <Spinner className="py-16" />
      ) : hasEvent ? (
        <section id={LEADERBOARD_ANCHOR} className="scroll-mt-20">
          <div className="flex flex-wrap justify-between items-end gap-4 mb-5">
            {isLifetime ? (
              <div>
                <h2 className="text-3xl font-display text-white">Lifetime Avatar Ratings</h2>
                <p className="text-sm text-text-muted mt-1 max-w-xl">
                  The best pilots of every avatar across seasons.
                </p>
              </div>
            ) : isUnderdog ? (
              <div>
                <h2 className="text-3xl font-display text-white">Underdog Leaderboard</h2>
                <p className="text-sm text-text-muted mt-1 max-w-xl">
                  {eventData.event.event_name}: the 8 lowest Avatar Scores each send their best player
                  ({eventData.min_games}+ games on it, one avatar per player) to the underdog bracket.
                </p>
              </div>
            ) : isDragonlord ? (
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <h2 className="text-3xl font-display text-white">Dragonlord Ladder</h2>
                  <span className="text-[11px] font-bold tracking-[0.12em] uppercase px-2.5 py-1 rounded-full bg-red-500/15 border border-red-400/30 text-red-300">
                    Champions
                  </span>
                </div>
                <p className="text-sm text-text-muted mt-1 max-w-xl">
                  Dragonlord Only queue games, on their own rating. Season and lifetime ratings never change.
                </p>
              </div>
            ) : isPrecon ? (
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <h2 className="text-3xl font-display text-white">
                    {eventData.season?.name || 'Lavamancer vs Frostmage Ladder'}
                  </h2>
                  <span className="text-[11px] font-bold tracking-[0.12em] uppercase px-2.5 py-1 rounded-full bg-brand-panel border border-brand-line">
                    <span className="text-orange-300">LM</span> <span className="text-text-muted">vs</span> <span className="text-sky-300">FM</span>
                  </span>
                </div>
                <p className="text-sm text-text-muted mt-1">
                  Lavamancer vs Frostmage precon ladder{eventData.season ? ` · ${preconSeasonText(eventData.season)}` : ''}
                </p>
              </div>
            ) : isLimited ? (
              <div>
                <h2 className="text-3xl font-display text-white">Limited Format Leaderboard</h2>
                <p className="text-sm text-text-muted mt-1">Rankings for limited format matches</p>
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-3">
                <h2 className="text-3xl font-display text-white">{eventData.event.event_name}</h2>
                {avatarMode && (
                  <span className="text-[11px] font-bold tracking-[0.12em] uppercase px-2.5 py-1 rounded-full bg-brand-panel border border-brand-line text-brand-sky">
                    Avatar mode
                  </span>
                )}
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2 max-w-full min-w-0">
              <EloToggle source={shownSource} onChange={handleSourceChange} hidden={hiddenTabs} />
              {canFilter && <FilterToggle active={bestOnly} onChange={handleBestOnlyChange} />}
              {canFilterTickets && <WhoToggle value={filterWho} onChange={handleFilterWhoChange} />}
            </div>
          </div>
          {isLifetime ? (
            <LifetimeAvatarLeaderboard
              data={eventData}
              avatarImageFiles={avatarImageFiles}
              userId={user ? user.user_id : null}
            />
          ) : isUnderdog ? (
            <UnderdogLeaderboard
              data={eventData}
              avatarImageFiles={avatarImageFiles}
              userId={user ? user.user_id : null}
            />
          ) : isDragonlord ? (
            leaderboard.length ? (
              <>
                <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-4 mb-4">
                  <StatBar
                    leaderboard={leaderboard}
                    totalGames={eventData.stats?.games}
                    gamesLabel="Dragonlord Games"
                    entriesLabel="Champion Entries"
                  />
                  <p className="max-w-lg text-[13px] leading-relaxed text-text-muted md:text-right">
                    Each champion dragon is rated separately, so a player can appear once per dragon.
                    An entry shows its rating after {eventData.min_ranked_games} games.
                  </p>
                </div>
                <EventLeaderboardTable
                  leaderboard={leaderboard}
                  avatarMode
                  championMode
                  userId={user ? user.user_id : null}
                />
              </>
            ) : (
              <p className="text-center text-text-muted py-8">
                No Dragonlord games yet. Join the Dragonlord Only queue with a Dragonlord deck and one
                Unique Dragon in its collection to put your champion on the board.
              </p>
            )
          ) : isPrecon ? (
            <PreconLadder data={eventData} />
          ) : isLimited ? (
            <>
              <LimitedStats stats={eventData.stats} className="mb-6" />
              <LimitedLeaderboardTable data={leaderboard} />
              <TrophyRuns runs={eventData.trophyRuns} />
            </>
          ) : (
            <>
              <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-4 mb-4">
                <StatBar leaderboard={leaderboard} totalGames={eventData.total_games} />
                {(avatarMode || endsText || eventData.top_cut_min_games > 0) && (
                  <p className="max-w-lg text-[13px] leading-relaxed text-text-muted md:text-right">
                    {avatarMode && (filtered
                      ? (ticketOnly
                        ? 'Filtered: ticket holders only (Patreon counts), each once on their best avatar. This is the race for top cut. '
                        : 'Filtered: each player appears once, on their best avatar. Top cut still gives each player one invite. ')
                      : 'Each avatar is rated separately, so a player can appear once per avatar. Top cut still gives each player one invite. ')}
                    {eventData.top_cut_min_games > 0 && shownSource === 'online' &&
                      `An entry needs ${eventData.top_cut_min_games} ranked games to count for top cut. `}
                    {endsText && <span className="text-text font-semibold">{endsText}</span>}
                  </p>
                )}
              </div>
              <EventLeaderboardTable
                leaderboard={leaderboard}
                avatarBadges={shownSource === 'online' ? avatarBadges : undefined}
                avatarImageFiles={avatarImageFiles}
                avatarMode={avatarMode}
                userId={user ? user.user_id : null}
                bestOnly={filtered}
                ticketOnly={ticketOnly}
                topCutMinGames={shownSource === 'online' ? eventData.top_cut_min_games || 0 : 0}
                podium={shownSource === 'online'}
              />
            </>
          )}
        </section>
      ) : (
        <section id={LEADERBOARD_ANCHOR} className="text-center py-4 scroll-mt-20">
          <div className="flex justify-center mb-6">
            <EloToggle source={shownSource} onChange={handleSourceChange} hidden={hiddenTabs} />
          </div>
          <div className="max-w-2xl mx-auto px-6 py-10 mb-8 bg-bg-surface border border-border rounded-[10px]">
            <h2 className="text-3xl font-display text-white mb-2">No Active Event</h2>
            <p className="text-text-muted mb-6">Check back soon for the next event leaderboard!</p>
            <div className="flex flex-wrap justify-center gap-3">
              <Link
                to="/elo"
                className="inline-flex items-center h-11 px-5 rounded-soft border border-white text-white font-semibold hover:bg-white/10 transition-colors"
              >
                View past leaderboards
              </Link>
              <Link
                to="/avatars"
                className="inline-flex items-center h-11 px-5 rounded-soft bg-brand-blue hover:bg-brand-blue-light text-white font-semibold transition-colors"
              >
                Avatar Win Rates
              </Link>
            </div>
          </div>
          <YouTubeVideos />
        </section>
      )}
    </div>
  )
}
