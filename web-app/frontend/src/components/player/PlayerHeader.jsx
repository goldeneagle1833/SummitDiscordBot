import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { DecayTag } from '@/components/common/DecayTag'
import PostseasonName, { useBracketMarks } from '@/components/player/BracketMarks'
import { HonourAvatar, useAvatarHonours } from '@/components/player/AvatarHonours'
import { Trophy, usePaperFinishes } from '@/components/player/PaperFinishes'
import { FoilAvatar, badgeEventPath, useAvatarImage, useEventAvatarBadges } from '@/components/player/EventAvatarBadges'
import { cardImageUrl } from '@/api/articles'
import { cutOf, eventBadgeKey, finishPlace, heroBadgeKeys, paperBadgeKey, profileBadges } from '@/components/player/profileBadges'
import { topPlayersLink } from '@/components/leaderboard/AvatarBadges'
import { ProvisionalTag } from '@/components/common/Provisional'
import { PROVISIONAL_GAMES } from '@/utils/provisional'
import { provisionalOf } from '@/utils/provisional'
import { ELEMENT_FOIL_CLASS, ELEMENT_IMG, ELEMENT_THEMES, pictureRingStyle, themeElements } from '@/components/player/elementTheme'
import { guildBackdrop, useGuildTag } from '@/components/guilds/GuildBits'

function initials(name) {
  const parts = String(name || '?').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/)
  const text = parts.length > 1 ? parts[0][0] + parts[1][0] : (parts[0] || '?').slice(0, 2)
  return text.toUpperCase()
}

export function ProfilePicture({ name, src, card, onEdit, onReset, elements }) {
  const [failed, setFailed] = useState(false)
  useEffect(() => setFailed(false), [src])
  const ring = pictureRingStyle(elements)
  // With a theme the ring is the elements' colors (drawn around it), else the gold border
  const frame = ring
    ? 'w-[72px] h-[72px] sm:w-[88px] sm:h-[88px] shrink-0 rounded-full border-2 border-bg-surface bg-bg-raised'
    : 'w-20 h-20 sm:w-24 sm:h-24 shrink-0 rounded-full border-[3px] border-secondary bg-bg-raised'
  // Card art is someone's artwork: name the card on hover so the credit is one click away
  const title = card ? `Card art: ${card}` : undefined
  const bare = src && !failed ? (
    <img src={src} alt={title || ''} title={title} className={`${frame} object-cover`} onError={() => setFailed(true)} />
  ) : (
    <div aria-hidden="true" className={`${frame} flex items-center justify-center font-display text-3xl text-secondary`}>
      {initials(name)}
    </div>
  )
  const picture = ring ? (
    <div data-testid="element-ring" className={`shrink-0 rounded-full p-[4px] ${ELEMENT_FOIL_CLASS}`} style={ring}>{bare}</div>
  ) : bare
  if (!onEdit && !onReset) return picture
  return (
    <div className="relative shrink-0 flex flex-col items-center gap-1">
      {picture}
      {onEdit && (
        <button
          type="button"
          onClick={onEdit}
          aria-label="Change profile picture"
          title="Change profile picture"
          className="absolute right-0 top-[3.6rem] sm:top-[4.4rem] h-8 w-8 flex items-center justify-center rounded-full border border-border bg-bg-surface text-text-primary shadow hover:border-secondary"
        >
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
            <circle cx="12" cy="13" r="4" />
          </svg>
        </button>
      )}
      {onReset && (
        <button type="button" onClick={onReset} className="text-[11px] text-accent-red hover:underline">
          Reset picture
        </button>
      )}
    </div>
  )
}

/** The player's picked elements under their name: icon and word for each (colors stay on the picture ring). */
export function ElementChips({ elements }) {
  const picked = themeElements(elements)
  if (!picked.length) return null
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Favorite elements">
      {picked.map((e) => {
        const t = ELEMENT_THEMES[e]
        return (
          <li
            key={e}
            className="inline-flex items-center gap-1.5 pl-1.5 pr-2.5 py-0.5 rounded-full border border-border bg-bg-raised text-xs font-semibold text-text-primary"
          >
            <img src={`${ELEMENT_IMG}${t.file}`} alt="" className="w-4 h-4" />
            {t.word}
          </li>
        )
      })}
    </ul>
  )
}

export function BigStat({ value, label, gold = false }) {
  return (
    <div>
      <div className={`text-4xl font-extrabold leading-none tabular-nums ${gold ? 'text-secondary' : 'text-text-primary'}`}>
        {value}
      </div>
      <div className="text-sm text-text-muted mt-1.5">{label}</div>
    </div>
  )
}

function SettingsMenu({ items }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const close = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false)
    }
    const onKey = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        aria-label="Profile settings"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="h-11 w-11 flex items-center justify-center rounded-lg border border-border bg-bg-raised text-text-primary hover:border-secondary transition-colors"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
      </button>
      {open && (
        <div role="menu" className="absolute right-0 mt-2 w-48 z-30 rounded-lg border border-border bg-bg-surface shadow-xl py-1">
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false)
                item.onClick()
              }}
              className="w-full text-left px-4 py-2.5 text-sm text-text-primary hover:bg-bg-raised"
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** How many visitors opened this profile; everyone can see it. */
export function ProfileViews({ views, own = true }) {
  const total = views.total ?? 0
  const week = views.last_7_days ?? 0
  const note = own
    ? "Each visitor counts once a day, and your own visits don't count."
    : 'Each visitor counts once a day.'
  return (
    <p
      className="inline-flex items-center gap-1.5 text-sm text-text-muted"
      title={note}
    >
      <svg aria-hidden="true" viewBox="0 0 24 24" className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
        <circle cx="12" cy="12" r="3" />
      </svg>
      <span>
        <strong className="text-text-primary tabular-nums">{total.toLocaleString()}</strong>
        {' '}profile {total === 1 ? 'view' : 'views'}
        {total > 0 && <> · <span className="tabular-nums">{week.toLocaleString()}</span> this week</>}
      </span>
    </p>
  )
}

// Say which bracket a postseason badge is from, so two "Top 4" tiles never look alike
const POSTSEASON_KIND = {
  postseason: 'Postseason',
  postseason_limited: 'Limited Postseason',
  postseason_underdog: 'Underdog Bracket',
}

function SectionLabel({ children }) {
  return <h2 className="text-[11px] font-bold uppercase tracking-wider text-text-muted mb-2.5">{children}</h2>
}

function StarIcon({ size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" className="text-secondary shrink-0" aria-hidden="true">
      <path d="M12 2l2.9 6.6 7.1.6-5.4 4.7 1.6 7L12 17.3 5.8 20.9l1.6-7L2 9.2l7.1-.6z" />
    </svg>
  )
}

function PeakIcon({ size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" className="text-secondary shrink-0" aria-hidden="true">
      <path d="M2 19 L12 5 L22 19 Z" /><path d="M10 19 v-5 h4 v5" />
    </svg>
  )
}

/**
 * One tile on the trophy shelf: an icon and a big number or finish, what it
 * is, and where it was earned. Opens its event page, or calls onClick.
 */
export function ShelfTile({ icon, big, word, sub, title, onClick, to, href, testId, artAvatar, artImage }) {
  // Background: the Avatar played for it (or a Limited Spellslinger run's costliest spell)
  const avatarSrc = useAvatarImage(artImage ? null : artAvatar, 400)
  const art = artImage ? cardImageUrl(artImage) : avatarSrc
  const className = 'relative overflow-hidden h-full w-full flex flex-col gap-1.5 min-w-0 text-left rounded-xl border border-secondary/25 bg-secondary/[0.06] p-3 sm:p-4 hover:border-secondary transition-colors'
  const inner = (
    <>
      {art && (
        <>
          <img src={art} alt="" loading="lazy" data-testid="tile-art" className="absolute inset-0 w-full h-full object-cover object-[50%_25%] opacity-50" />
          <span aria-hidden="true" className="absolute inset-0 bg-gradient-to-r from-bg-surface via-bg-surface/85 to-bg-surface/30" />
        </>
      )}
      <span className="relative flex items-center gap-2 min-w-0">
        {icon}
        <span className="text-xl sm:text-2xl font-extrabold leading-none text-secondary tabular-nums truncate">{big}</span>
      </span>
      <span className="relative text-sm font-bold text-text-primary leading-snug">{word}</span>
      {sub && <span className="relative text-xs text-text-muted leading-snug line-clamp-2">{sub}</span>}
    </>
  )
  const common = { className, title, 'data-testid': testId }
  if (to) return <Link to={to} {...common}>{inner}</Link>
  if (href) return <a href={href} target="_blank" rel="noopener noreferrer" {...common}>{inner}</a>
  if (onClick) return <button type="button" onClick={onClick} {...common}>{inner}</button>
  return <span {...common}>{inner}</span>
}

/** The Top Players page on an avatar's lifetime ladder. */
function lifetimeTopPlayersLink(avatar) {
  return `/avatars/top-players?avatar=${encodeURIComponent(avatar)}&ladder=lifetime&sort=elo`
}

/**
 * Season | Lifetime switch over the Avatars chips. Season stays the default;
 * the switch only shows when the player has lifetime avatar entries.
 */
function AvatarRatings({ seasonEntries, lifetimeEntries }) {
  const hasSeason = seasonEntries.length > 0
  const hasLifetime = lifetimeEntries.length > 0
  const [view, setView] = useState(hasSeason ? 'season' : 'lifetime')
  const shown = view === 'lifetime' || !hasSeason ? 'lifetime' : 'season'
  const btn = (id, text) => (
    <button
      type="button"
      onClick={() => setView(id)}
      aria-pressed={shown === id}
      className={`h-8 px-3 text-xs font-semibold transition-colors ${shown === id ? 'bg-secondary text-bg-base' : 'text-text-muted hover:text-text-primary'}`}
    >
      {text}
    </button>
  )
  return (
    <>
      <div className="flex items-center justify-between gap-3 mb-2.5">
        <h2 className="text-[11px] font-bold uppercase tracking-wider text-text-muted">Avatars</h2>
        {hasSeason && hasLifetime && (
          <div className="inline-flex rounded-full border border-border overflow-hidden" role="group" aria-label="Avatar ratings period">
            {btn('season', 'Season')}
            {btn('lifetime', 'Lifetime')}
          </div>
        )}
      </div>
      {shown === 'lifetime'
        ? <AvatarProgress entries={lifetimeEntries} lifetime />
        : <AvatarProgress entries={seasonEntries} />}
    </>
  )
}

/**
 * Event Rating per avatar as one compact, wrapping row of chips: rated
 * avatars first (best rating first) with rating and rank, then provisional
 * ones with a small bar toward 8 games.
 */
function AvatarProgress({ entries, lifetime = false }) {
  // Lifetime entries carry their rating as `elo`, season ones as `event_elo`
  const ratingOf = (e) => (lifetime ? e.elo : e.event_elo)
  const linkFor = lifetime ? lifetimeTopPlayersLink : topPlayersLink
  const label = lifetime ? 'Lifetime rating per avatar' : 'Event Rating per avatar'
  const rated = entries.filter((e) => !provisionalOf(e))
    .sort((a, b) => (ratingOf(b) ?? 0) - (ratingOf(a) ?? 0))
  const provisional = entries.filter((e) => provisionalOf(e))
    .sort((a, b) => (provisionalOf(b).games ?? 0) - (provisionalOf(a).games ?? 0))
  const chip = 'inline-flex items-center gap-1.5 h-8 rounded-full border border-border bg-bg-raised/60 px-3 hover:border-secondary transition-colors whitespace-nowrap'
  return (
    <ul className="flex flex-wrap gap-2 text-sm" aria-label={label}>
      {rated.map((entry) => (
        <li key={entry.avatar}>
          <Link to={linkFor(entry.avatar)} title={`See the ${entry.avatar} ${lifetime ? 'lifetime ' : ''}standings`} className={chip}>
            <strong className="text-text-primary">{entry.avatar}</strong>
            <span className="text-secondary font-bold tabular-nums">{ratingOf(entry)}</span>
            {entry.rank != null && <span className="text-xs text-text-muted tabular-nums">#{entry.rank}</span>}
            <DecayTag decay={entry.decay} inDays={entry.decay_in_days} paused={entry.decay_paused} />
          </Link>
        </li>
      ))}
      {provisional.map((entry) => {
        const games = provisionalOf(entry).games ?? 0
        const pct = Math.min(100, Math.round((games / PROVISIONAL_GAMES) * 100))
        return (
          <li key={entry.avatar}>
            <Link
              to={linkFor(entry.avatar)}
              title={`${entry.avatar}: ${games} of ${PROVISIONAL_GAMES} games, rating shows after ${PROVISIONAL_GAMES}`}
              className={`${chip} border-dashed bg-transparent`}
            >
              <span className="text-text-primary">{entry.avatar}</span>
              <span
                className="w-10 h-1.5 rounded-full bg-bg-raised overflow-hidden"
                role="progressbar"
                aria-label={`${entry.avatar} games toward a rating`}
                aria-valuemin={0}
                aria-valuemax={PROVISIONAL_GAMES}
                aria-valuenow={games}
              >
                <span className="block h-full rounded-full bg-text-muted" style={{ width: `${pct}%` }} />
              </span>
              <span className="text-xs text-text-muted tabular-nums">{games}/{PROVISIONAL_GAMES}</span>
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

/**
 * The profile's hero card: name, avatar ratings, postseason badge, the
 * headline ELO / rank / record, the period picker, the owner's actions and
 * the showcase row (featured deck, favorite card, home store) and bio.
 */
export default function PlayerHeader({
  data, playerId, headline = {}, avatarEntries = [], lifetimeAvatarEntries = [], eventFilter, pastEvents, onEventChange,
  canSeeLifetime, onReport, createDeckHref = null, settingsItems = [], onPostseason, featured = null, bio = null, hiddenBadges = [], shownBadges = null,
  onEditPicture, onResetPicture, elements = [], themePrompt = null, views = null, viewsAreOwn = true,
  limitedRuns = null, onLimited,
}) {
  const marks = useBracketMarks(playerId)
  const guild = useGuildTag(playerId)
  const honours = useAvatarHonours(playerId)
  const allPaperFinishes = usePaperFinishes(playerId)
  const allEventBadges = useEventAvatarBadges(playerId)
  // The best 3 by default, or the player's own pick ("Profile badges");
  // the Postseason tab always lists every badge.
  const allBadges = profileBadges({
    marks, honours, paperFinishes: allPaperFinishes, eventBadges: allEventBadges,
  })
  const visible = heroBadgeKeys(allBadges, shownBadges, hiddenBadges)
  const moreCount = allBadges.length - visible.size
  const shelfBadges = allBadges.filter((b) => visible.has(b.key))
  const tileFor = (b) => {
    if (b.kind === 'postseason') {
      const matching = (marks?.entries || []).filter((e) => e.label === b.label)
      const where = matching.map((e) => e.name)
      const best = matching[0]
      // "Top cut" means a bracket bigger than 8: say which cut it was
      const cut = best && cutOf(best.placement)
      const big = cut && / ?Top cut$/.test(b.label) ? b.label.replace(/Top cut$/, `Top ${cut}`) : b.label
      return {
        artAvatar: matching.find((e) => e.avatar)?.avatar,
        icon: <PeakIcon />, big,
        word: (best && finishPlace(best.placement, best.size)) || POSTSEASON_KIND[b.key] || 'Postseason',
        sub: where[0] || b.detail,
        title: where.length ? `${b.label}: ${where.join(', ')}` : undefined, onClick: onPostseason,
      }
    }
    if (b.kind === 'honour') {
      return {
        icon: <HonourAvatar avatar={honours.find((h) => h.place === b.place)?.avatar} place={b.place} size={24} />,
        artAvatar: honours.find((h) => h.place === b.place)?.avatar,
        big: b.label, word: 'Season honour', sub: b.detail, title: b.title, onClick: onPostseason,
      }
    }
    if (b.kind === 'event') {
      const badge = allEventBadges.find((e) => eventBadgeKey(e) === b.key)
      if (!badge) return null
      const to = badgeEventPath(badge)
      return {
        icon: <FoilAvatar avatar={badge.avatar} size={24} id={`tile-${badge.folder}-${badge.avatar}`} />,
        artAvatar: badge.avatar,
        big: b.label, word: 'Rainbow foil', sub: b.detail, title: badge.title, to, onClick: to ? undefined : onPostseason,
      }
    }
    if (b.kind === 'paper') {
      const f = allPaperFinishes.find((x) => paperBadgeKey(x) === b.key)
      if (!f) return null
      const link = f.manual ? {} : f.badge_only ? { href: f.event_url || undefined } : { to: `/top-8/${encodeURIComponent(f.folder)}` }
      return {
        icon: <Trophy label={f.label} size={20} className="text-secondary shrink-0" />,
        artAvatar: f.avatar || undefined,
        big: f.label, word: finishPlace(f.place, f.players) || 'Paper event', sub: f.event, title: f.title, onClick: onPostseason, ...link,
      }
    }
    return null
  }
  const perfect = limitedRuns?.perfect_runs ?? 0
  const trophies = limitedRuns?.trophy_runs ?? 0
  const tiles = [
    perfect > 0 && {
      key: 'perfect', testId: 'perfect-runs', icon: <StarIcon />, big: perfect,
      artAvatar: limitedRuns?.last_perfect?.avatar, artImage: limitedRuns?.last_perfect?.art_image,
      word: `Perfect ${perfect === 1 ? 'run' : 'runs'}`, sub: 'Limited, finished 4-0', onClick: onLimited,
      title: `${perfect} Limited ${perfect === 1 ? 'run' : 'runs'} finished 4-0`,
    },
    ...shelfBadges.map((b) => { const t = tileFor(b); return t && { key: b.key, ...t } }),
    trophies > 0 && {
      key: 'trophies', testId: 'trophy-runs',
      artAvatar: limitedRuns?.last_trophy?.avatar, artImage: limitedRuns?.last_trophy?.art_image, icon: <Trophy label="Winner" size={20} className="text-secondary shrink-0" />, big: trophies,
      word: `Trophy ${trophies === 1 ? 'run' : 'runs'}`, sub: 'Limited, 4 wins', onClick: onLimited,
      title: `${trophies} Limited ${trophies === 1 ? 'run' : 'runs'} with 4 wins (perfect runs included)`,
    },
    moreCount > 0 && {
      key: 'more', big: `+${moreCount}`, word: 'More badges', sub: 'See them all', onClick: onPostseason,
      title: 'See every badge in the Postseason tab',
    },
  ].filter(Boolean)
  const wins = data.wins ?? 0
  const losses = data.losses ?? 0

  return (
    <section
      aria-label="Player"
      className="rounded-2xl border border-border bg-bg-surface p-5 sm:p-7 flex flex-wrap gap-6 sm:gap-8 items-center"
      style={guildBackdrop(guild, 'header') || undefined}
      data-elements={themeElements(elements).join(' ') || undefined}
    >
      <div className="flex items-center gap-5 flex-[1_1_380px] min-w-0">
        <ProfilePicture
          name={data.name}
          src={data.avatar_url}
          card={data.picture_kind === 'card' ? data.picture_card : null}
          onEdit={onEditPicture}
          onReset={onResetPicture}
          elements={elements}
        />
        <div className="min-w-0 flex flex-col gap-2">
          <h1 className="text-3xl sm:text-4xl font-display text-text-primary leading-tight break-words">
            <PostseasonName playerId={playerId} yurtSize={22}>
              <span tabIndex={0}>{data.name}</span>
            </PostseasonName>
          </h1>
          <ElementChips elements={elements} />
          {bio}
          {themePrompt}
        </div>
      </div>

      <div className="basis-full lg:basis-auto lg:flex-1 flex flex-wrap gap-x-8 gap-y-5 border-t border-border pt-5 lg:border-t-0 lg:pt-0 order-1">
        {headline.provisional ? (
          <div>
            <div className="h-10 flex items-end">
              <ProvisionalTag
                games={headline.provisional.games}
                className="px-2.5 py-1 rounded-full bg-bg-raised border border-border text-sm"
              />
            </div>
            <div className="text-sm text-text-muted mt-1.5">{headline.eloLabel}</div>
          </div>
        ) : (
          headline.elo != null && <BigStat value={headline.elo} label={headline.eloLabel} gold />
        )}
        {headline.legacyElo != null && <BigStat value={headline.legacyElo} label="Legacy Rating (Seasons 1-8)" />}
        {headline.rank != null && <BigStat value={`#${headline.rank}`} label={headline.rankLabel} />}
        {wins + losses > 0 && (
          <BigStat value={`${data.win_rate ?? 0}%`} label={`${wins} W · ${losses} L`} />
        )}
        {headline.note && <p className="text-sm text-text-muted self-center">{headline.note}</p>}
      </div>

      <div className="flex flex-col gap-2.5 order-3 lg:order-2">
        <label className="flex flex-col gap-1 text-xs text-text-muted">
          Period
          <select
            value={eventFilter}
            onChange={(e) => onEventChange(e.target.value)}
            className="h-11 min-w-[180px] rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
          >
            {canSeeLifetime && <option value="lifetime">Lifetime</option>}
            <option value="current">Current Event</option>
            {pastEvents.map((ev) => (
              <option key={ev.event_id} value={ev.event_id}>{ev.event_name}</option>
            ))}
          </select>
        </label>
        {onReport && (
          <div className="flex gap-2">
            {createDeckHref && (
              <Link
                to={createDeckHref}
                className="h-11 px-4 inline-flex items-center rounded-lg bg-secondary text-black text-sm font-semibold hover:opacity-90 transition-opacity whitespace-nowrap"
              >
                + Create deck
              </Link>
            )}
            <button
              type="button"
              onClick={onReport}
              className="h-11 px-4 rounded-lg border border-secondary/70 text-secondary text-sm font-semibold hover:bg-secondary/10 transition-colors whitespace-nowrap"
            >
              Report a game
            </button>
            {settingsItems.length > 0 && <SettingsMenu items={settingsItems} />}
          </div>
        )}
        {views && <ProfileViews views={views} own={viewsAreOwn} />}
      </div>

      {tiles.length > 0 && (
        <section className="basis-full order-2 lg:order-3 border-t border-border pt-5" aria-labelledby="trophy-shelf">
          <SectionLabel><span id="trophy-shelf">Trophy shelf</span></SectionLabel>
          <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3" aria-label="Trophy shelf">
            {tiles.map(({ key, ...t }) => (
              <li key={key} className="min-w-0"><ShelfTile {...t} /></li>
            ))}
          </ul>
        </section>
      )}

      {(avatarEntries.length > 0 || lifetimeAvatarEntries.length > 0) && (
        <section className="basis-full order-2 lg:order-3" aria-label="Avatars">
          <AvatarRatings seasonEntries={avatarEntries} lifetimeEntries={lifetimeAvatarEntries} />
        </section>
      )}

      {/* Featured deck, favorite card, home store: only the filled ones for
          visitors, so the row disappears when a player has none */}
      {featured && (
        <div className="basis-full order-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 empty:hidden">
          {featured}
        </div>
      )}
    </section>
  )
}
