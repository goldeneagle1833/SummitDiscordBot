import { useState, useEffect, useMemo, useCallback, Fragment } from 'react'
import useViewCount from '@/hooks/useViewCount'
import ViewCount from '@/components/ui/ViewCount'
import { useParams, Link, useNavigate } from 'react-router-dom'
import { getEvent, updateEventMetadata, updateEventDecks, refreshEvent, deleteEvent, pollEventJob, getEventMatchHistory, importMatchHistory } from '@/api/events'
import { getAvatarImageFiles } from '@/api/cards'
import { getEventProfiles } from '@/api/paperFinishes'
import LinkEventBanner from '@/components/events/LinkEventBanner'
import EventArticlesNotice from '@/components/events/EventArticlesNotice'
import Top8Profile from '@/components/deck/Top8Profile'
import PhoneFold from '@/components/events/PhoneFold'
import Top8Grid from '@/components/events/Top8Grid'
import PhoneElementChart from '@/components/events/PhoneElementChart'
import EventPills from '@/components/events/EventPills'
import ParticipantFilters, { EMPTY_PARTICIPANT_FILTERS, filterParticipants, hasParticipantFilters } from '@/components/events/ParticipantFilters'
import AwardAvatarBadgesModal from '@/components/admin/AwardAvatarBadgesModal'
import Spinner from '@/components/ui/Spinner'
import ShareLinkButton from '@/components/ui/ShareLinkButton'
import usePageTitle from '@/hooks/usePageTitle'
import useMediaQuery from '@/hooks/useMediaQuery'
import { sizedImage } from '../utils/sizedImage'

const ELEMENT_COLORS = {
  Fire: { label: 'text-red-400', bar: 'from-red-500 to-red-700' },
  Water: { label: 'text-blue-400', bar: 'from-blue-400 to-blue-600' },
  Earth: { label: 'text-amber-700', bar: 'from-amber-700 to-amber-900' },
  Air: { label: 'text-sky-300', bar: 'from-sky-300 to-sky-500' },
}

const RARITY_CLASSES = {
  unique: 'bg-yellow-500/20 text-yellow-400',
  elite: 'bg-purple-500/20 text-purple-400',
  exceptional: 'bg-blue-500/20 text-blue-400',
  ordinary: 'bg-gray-500/20 text-gray-400',
}

const PLACE_CLASSES = [
  'bg-gradient-to-r from-yellow-400 to-yellow-300 text-black',
  'bg-gradient-to-r from-gray-300 to-gray-200 text-black',
  'bg-gradient-to-r from-amber-600 to-amber-500 text-white',
]

/* ---- Element Bar Chart ---- */
function ElementChart({ title, subtitle, data, totalDecks }) {
  if (!data?.length) return null
  const sorted = [...data].sort((a, b) => b.percent - a.percent)
  return (
    <div className="bg-bg-surface border border-border rounded-lg p-4 flex-1">
      <h3 className="text-center font-semibold text-text-primary mb-0.5">{title}</h3>
      <p className="text-center text-xs text-text-muted mb-4">{subtitle}</p>
      <div className="space-y-3">
        {sorted.map((el) => {
          const colors = ELEMENT_COLORS[el.name] || {}
          return (
            <div key={el.name} className="flex items-center gap-3">
              <span className={`w-14 font-bold text-sm ${colors.label || ''}`}>{el.name}</span>
              <div className="flex-1 h-7 bg-white/10 rounded overflow-hidden relative">
                <div
                  className={`h-full rounded bg-gradient-to-r ${colors.bar || 'from-gray-500 to-gray-600'} flex items-center justify-end pr-2 transition-all duration-700`}
                  style={{ width: `${Math.max(el.percent, 5)}%` }}
                >
                  <span className="text-xs font-bold text-white drop-shadow">{el.percent}%</span>
                </div>
              </div>
              <span className="w-24 text-right text-xs text-text-muted">{el.count} / {totalDecks} decks</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

/* ---- Comparison Bar Chart (Top 8 vs All Participants) ---- */
function ComparisonChart({ title, subtitle, top8Data, allData, top8Total, allTotal }) {
  if (!top8Data?.length || !allData?.length) return null
  const elements = ["Fire", "Water", "Earth", "Air"]
  const top8Map = Object.fromEntries(top8Data.map((d) => [d.name, d]))
  const allMap = Object.fromEntries(allData.map((d) => [d.name, d]))

  // Sort by top8 percent descending
  const sorted = [...elements].sort((a, b) => (top8Map[b]?.percent || 0) - (top8Map[a]?.percent || 0))

  return (
    <div className="bg-bg-surface border border-border rounded-lg p-4 flex-1">
      <h3 className="text-center font-semibold text-text-primary mb-0.5">{title}</h3>
      <p className="text-center text-xs text-text-muted mb-4">{subtitle}</p>
      <div className="space-y-4">
        {sorted.map((el) => {
          const colors = ELEMENT_COLORS[el] || {}
          const t8 = top8Map[el] || { percent: 0, count: 0 }
          const all = allMap[el] || { percent: 0, count: 0 }
          return (
            <div key={el} className="space-y-1">
              <span className={`font-bold text-sm ${colors.label || ''}`}>{el}</span>
              <div className="flex items-center gap-2">
                <span className="w-20 text-xs text-yellow-400 font-semibold">Top 8</span>
                <div className="flex-1 h-5 bg-white/10 rounded overflow-hidden">
                  <div
                    className={`h-full rounded bg-gradient-to-r ${colors.bar || 'from-gray-500 to-gray-600'} flex items-center justify-end pr-2 transition-all duration-700`}
                    style={{ width: `${Math.max(t8.percent, 3)}%` }}
                  >
                    <span className="text-[10px] font-bold text-white drop-shadow">{t8.percent}%</span>
                  </div>
                </div>
                <span className="w-20 text-right text-[10px] text-text-muted">{t8.count}/{top8Total}</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-20 text-xs text-text-muted">All</span>
                <div className="flex-1 h-5 bg-white/10 rounded overflow-hidden">
                  <div
                    className={`h-full rounded bg-gradient-to-r ${colors.bar || 'from-gray-500 to-gray-600'} opacity-50 flex items-center justify-end pr-2 transition-all duration-700`}
                    style={{ width: `${Math.max(all.percent, 3)}%` }}
                  >
                    <span className="text-[10px] font-bold text-white drop-shadow">{all.percent}%</span>
                  </div>
                </div>
                <span className="w-20 text-right text-[10px] text-text-muted">{all.count}/{allTotal}</span>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// Each avatar sort carries its own tiebreakers, so equal leaders stay stable.
const AVATAR_SORTS = {
  win_rate: {
    label: 'Match Win %',
    compare: (a, b) => b.win_rate - a.win_rate || b.matches - a.matches || a.name.localeCompare(b.name),
  },
  wins: {
    label: 'Total Wins',
    compare: (a, b) => b.wins - a.wins || b.win_rate - a.win_rate || a.name.localeCompare(b.name),
  },
  matches: {
    label: 'Matches Played',
    compare: (a, b) => b.matches - a.matches || b.win_rate - a.win_rate || a.name.localeCompare(b.name),
  },
  players: {
    label: 'Pilots',
    compare: (a, b) => b.players - a.players || b.matches - a.matches || a.name.localeCompare(b.name),
  },
  name: {
    label: 'Name (A-Z)',
    compare: (a, b) => a.name.localeCompare(b.name),
  },
}

function getWinRateColor(winRate) {
  const pct = Math.max(0, Math.min(100, winRate))
  if (pct <= 50) {
    const ratio = pct / 50
    return `rgb(${Math.round(231 + 24 * ratio)}, ${Math.round(76 + 179 * ratio)}, ${Math.round(60 + 195 * ratio)})`
  }
  const ratio = (pct - 50) / 50
  return `rgb(${Math.round(255 - 209 * ratio)}, ${Math.round(255 - 51 * ratio)}, ${Math.round(255 - 142 * ratio)})`
}

const ELEMENT_IMG = '/static/images/elements/'
const ELEMENT_FILE = {
  Earth: 'earth.png',
  Fire: 'fire.png',
  Water: 'water.png',
  Air: 'wind.png',
}

function ElementIcons({ elements }) {
  if (!elements?.length) return '-'
  return (
    <span className="flex gap-0.5">
      {elements.map((el) => {
        const file = ELEMENT_FILE[el]
        if (!file) return <span key={el} className="text-xs">{el}</span>
        return <img key={el} src={`${ELEMENT_IMG}${file}`} alt={el} title={el} className="w-5 h-5" />
      })}
    </span>
  )
}

const RESULT_CLASSES = {
  Win: 'bg-green-500/20 text-green-400 border-green-500/30',
  Loss: 'bg-accent-red/20 text-accent-red border-accent-red/30',
  Draw: 'bg-gray-500/20 text-gray-300 border-gray-500/30',
}

function getAvatarImagePath(name, files) {
  if (!name || !files?.length) return null
  const norm = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, '')
  const n = norm(name)
  for (const f of files) {
    if (norm(f.replace(/\.\w+$/, '')) === n) return f
  }
  for (const f of files) {
    if (norm(f.replace(/\.\w+$/, '')).includes(n)) return f
  }
  for (const f of files) {
    if (n.includes(norm(f.replace(/\.\w+$/, '')))) return f
  }
  return null
}

/* ---- Match History Accordion ---- */
function MatchHistory({ entry, imageFiles }) {
  if (!entry?.matches?.length) {
    return <p className="text-xs text-text-muted py-3">No rounds recorded for this player.</p>
  }

  return (
    <ol className="divide-y divide-border/30">
      {entry.matches.map((match, i) => {
        const opp = match.opponent
        const imgFile = getAvatarImagePath(opp?.avatar, imageFiles)
        const imgSrc = imgFile ? sizedImage(`/avatar-images/${imgFile}`, 200) : opp?.profile_image || null
        const isTopCut = match.phase === 'SingleElimination'
        return (
          <li key={match.round ?? i} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
            <div className="w-16 sm:w-24 flex-shrink-0">
              <span className="text-xs font-semibold text-text-primary">Round {match.round}</span>
              {isTopCut && <span className="block text-[10px] text-yellow-400">Top Cut</span>}
            </div>

            <div className="h-9 w-9 flex-shrink-0 rounded-full overflow-hidden">
              {imgSrc && !match.is_bye && (
                <img
                  src={imgSrc}
                  alt={opp?.avatar || ''}
                  className="h-full w-full object-cover bg-bg-elevated"
                  onError={(e) => { e.target.style.display = 'none' }}
                />
              )}
            </div>

            <div className="flex-1 min-w-[140px]">
              <p className="text-sm text-text-primary">
                {match.is_bye ? 'Bye' : `Opponent: ${opp?.display_name || 'Unknown'}`}
              </p>
              {(opp?.avatar || opp?.elements?.length > 0) && (
                <span className="flex items-center gap-1.5">
                  {opp.avatar && <span className="text-xs text-text-muted">{opp.avatar}</span>}
                  {opp.elements?.length > 0 && <ElementIcons elements={opp.elements} />}
                </span>
              )}
            </div>

            <div className="ml-auto flex items-center gap-x-3">
              {opp?.deck_id && (
                <Link
                  to={`/deck-rec/${opp.deck_id}`}
                  className="whitespace-nowrap text-secondary border border-secondary rounded px-2 py-0.5 text-[11px] hover:bg-secondary hover:text-black transition-colors"
                >
                  Deck List
                </Link>
              )}

              <span
                className={`w-14 text-center text-[11px] font-semibold rounded border px-2 py-0.5 ${
                  RESULT_CLASSES[match.result] || 'bg-white/10 text-text-muted border-border'
                }`}
              >
                {match.result || '—'}
              </span>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

/* ---- Avatar Match Win % ---- */
function AvatarWinRates({ stats, imageFiles, hideTitle = false }) {
  const [showAll, setShowAll] = useState(false)
  const [sortBy, setSortBy] = useState('win_rate')

  // One pilot going 5-1 is not evidence an avatar is strong, and that is the
  // exact question this section gets asked. Keep single-pilot and tiny-sample
  // avatars out of the ranking — one click away rather than dropped. The
  // cut-off does not follow the sort, so the grid holds the same avatars
  // however they are ordered.
  const MIN_MATCHES = 5
  const MIN_PLAYERS = 2

  const shown = useMemo(() => {
    if (!stats?.length) return []
    const qualified = stats.filter(
      (a) => a.matches >= MIN_MATCHES && a.players >= MIN_PLAYERS
    )
    const visible = showAll || !qualified.length ? stats : qualified
    const { compare } = AVATAR_SORTS[sortBy] || AVATAR_SORTS.win_rate
    return [...visible].sort(compare)
  }, [stats, showAll, sortBy])

  if (!stats?.length) return null

  const hidden = stats.length - shown.length

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
        {!hideTitle && (
        <h2 className="text-lg font-semibold text-text-primary border-b-2 border-border pb-1">
          Avatar Match Win %
        </h2>
        )}
        <div className="flex items-center gap-2">
          <label htmlFor="avatar-sort" className="text-sm text-text-muted">Sort by:</label>
          <select
            id="avatar-sort"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="bg-bg-surface border border-border rounded px-2 py-1 text-sm"
          >
            {Object.entries(AVATAR_SORTS).map(([value, { label }]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </div>
      </div>
      <p className="text-xs text-text-muted mb-3">
        Every round played at this event — byes excluded
      </p>

      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-3">
        {shown.map((avatar, i) => {
          const imgFile = getAvatarImagePath(avatar.name, imageFiles)
          const imgSrc = imgFile ? sizedImage(`/avatar-images/${imgFile}`, 400) : null
          return (
            <Link
              key={avatar.name}
              to={`/avatar/${encodeURIComponent(avatar.name)}`}
              className="relative bg-bg-surface border border-border rounded-soft overflow-hidden hover:border-primary/50 transition-colors"
              style={{ minHeight: '140px' }}
            >
              {imgSrc && (
                <>
                  <div
                    className="absolute inset-0 bg-cover"
                    style={{ backgroundImage: `url('${imgSrc}')`, backgroundPosition: '50% 25%', opacity: 0.5 }}
                  />
                  <div className="absolute inset-0 bg-black/20" />
                </>
              )}
              <div
                className="relative p-3 flex flex-col h-full justify-between"
                style={{ textShadow: '0 1px 4px rgba(0,0,0,0.8)' }}
              >
                <div>
                  <div className="text-xs text-text-muted font-medium">#{i + 1}:</div>
                  <h3 className="font-bold leading-tight" style={{ fontSize: '1.25rem' }}>{avatar.name}</h3>
                </div>
                <div className="mt-2">
                  <div className="text-xs font-medium">
                    MW%:{' '}
                    <span className="text-base font-bold" style={{ color: getWinRateColor(avatar.win_rate) }}>
                      {avatar.win_rate}%
                    </span>
                  </div>
                  <div className="text-xs text-text-muted mt-0.5">
                    {avatar.wins}-{avatar.losses}
                    {avatar.draws ? `-${avatar.draws}` : ''} in {avatar.matches} match{avatar.matches !== 1 ? 'es' : ''}
                  </div>
                  <div className="text-xs text-text-muted">
                    {avatar.players} player{avatar.players !== 1 ? 's' : ''}
                  </div>
                </div>
              </div>
            </Link>
          )
        })}
      </div>

      {hidden > 0 && (
        <button
          className="mt-3 text-xs text-secondary hover:underline"
          onClick={() => setShowAll(true)}
        >
          Show {hidden} more with under {MIN_PLAYERS} pilots or {MIN_MATCHES} matches
        </button>
      )}
    </section>
  )
}

/* ---- Deck Table ---- */
// The saved sorcerytcg.com (Curiosa) event page, only when it is one.
function curiosaEventUrl(url) {
  try {
    const u = new URL(url)
    const okHost = /^((play|www)\.)?(sorcerytcg\.com|curiosa\.io)$/i.test(u.hostname)
    return okHost && /^https?:$/.test(u.protocol) && /^\/events\/[A-Za-z0-9_-]+\/?$/.test(u.pathname) ? u.href : ''
  } catch {
    return ''
  }
}

function DeckTable({ decks, isAdmin, tableType, eventFolder, onReorder, matchHistory, imageFiles, profiles, onProfilesChange }) {
  const [dragIdx, setDragIdx] = useState(null)
  const [expanded, setExpanded] = useState(null)
  const isWide = useMediaQuery('(min-width: 768px)')

  if (!decks?.length) return null

  const historyFor = (deck) => matchHistory?.by_deck_id?.[deck.deck_id] || null
  // Summit profiles are matched for the top cut only
  const profileFor = (deck, idx) =>
    tableType === 'top8' && profiles
      ? profiles.find((p) => deck.deck_id && p.deck_id === deck.deck_id) || profiles.find((p) => !p.deck_id && p.place === idx + 1) || null
      : null
  const hasHistory = decks.some(historyFor)

  const handleDragStart = (idx) => setDragIdx(idx)
  const handleDragOver = (e) => e.preventDefault()
  const handleDrop = (targetIdx) => {
    if (dragIdx === null || dragIdx === targetIdx) return
    const reordered = [...decks]
    const [moved] = reordered.splice(dragIdx, 1)
    reordered.splice(targetIdx, 0, moved)
    onReorder(tableType, reordered)
    setDragIdx(null)
  }

  const toggle = (idx) => setExpanded(expanded === idx ? null : idx)
  const dragProps = (idx) => (isAdmin ? {
    draggable: true,
    onDragStart: () => handleDragStart(idx),
    onDragOver: handleDragOver,
    onDrop: () => handleDrop(idx),
  } : {})

  // Phones get one stacked card per deck. Five table columns cannot fit at
  // that width: the deck name wrapped to four lines and the Player column
  // scrolled off-screen.
  if (!isWide) return (
    <ul className="divide-y divide-border/30">
      {decks.map((deck, idx) => {
        const entry = historyFor(deck)
        const isOpen = expanded === idx
        return (
          <li key={idx} {...dragProps(idx)}>
            <div className="flex items-start gap-3 p-3">
              {isAdmin && (
                <span className="cursor-grab text-text-muted select-none pt-0.5">⠁⠁</span>
              )}
              <div className="flex-1 min-w-0">
                <p className="font-semibold text-text-primary leading-snug break-words">{deck.deck_name || '-'}</p>
                <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-text-secondary">
                  <span>{deck.avatar}</span>
                  <ElementIcons elements={deck.elements} />
                </p>
                {entry ? (
                  <button
                    className="mt-1 flex items-center gap-1.5 text-left text-xs text-text-muted hover:text-secondary"
                    onClick={() => toggle(idx)}
                    aria-expanded={isOpen}
                  >
                    <span className={`text-[10px] transition-transform ${isOpen ? 'rotate-90' : ''}`}>▶</span>
                    <span>
                      <span className="text-text-primary">{deck.player}</span>
                      {' · '}
                      {entry.wins}-{entry.losses}
                      {entry.draws ? `-${entry.draws}` : ''}
                      {' · '}
                      {entry.matches.length} round{entry.matches.length !== 1 ? 's' : ''}
                    </span>
                  </button>
                ) : (
                  <p className="mt-1 text-xs text-text-primary">{deck.player}</p>
                )}
                {tableType === 'top8' && profiles && (
                  <Top8Profile
                    entry={profileFor(deck, idx)}
                    deckId={deck.deck_id}
                    folder={eventFolder}
                    isAdmin={isAdmin}
                    onChange={onProfilesChange}
                  />
                )}
              </div>
              {deck.deck_id && (
                <Link
                  to={`/deck-rec/${deck.deck_id}`}
                  className="flex-shrink-0 whitespace-nowrap text-secondary border border-secondary rounded px-3 py-1.5 text-xs hover:bg-secondary hover:text-black transition-colors"
                >
                  Deck List
                </Link>
              )}
            </div>
            {isOpen && entry && (
              <div className="bg-bg-raised/40 px-3 pb-2">
                <MatchHistory entry={entry} imageFiles={imageFiles} />
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-white/10">
            {isAdmin && <th className="py-3 px-4 text-left w-10"></th>}
            <th className="py-3 px-4 text-left font-semibold">Player</th>
            <th className="py-3 px-4 text-left font-semibold">Avatar</th>
            <th className="py-3 px-4 text-left font-semibold w-24">Elements</th>
            <th className="py-3 px-4 text-left font-semibold">Deck</th>
            <th className="py-3 px-4 text-left font-semibold w-36">Deck List</th>
          </tr>
        </thead>
        <tbody>
          {decks.map((deck, idx) => {
            const placeClass = tableType === 'top8' && idx < 3 ? PLACE_CLASSES[idx] : ''
            const entry = historyFor(deck)
            const isOpen = expanded === idx
            const colSpan = 5 + (isAdmin ? 1 : 0)
            return (
              <Fragment key={idx}>
                <tr className="border-t border-border/30 hover:bg-white/5" {...dragProps(idx)}>
                  {isAdmin && (
                    <td className="py-3 px-4 cursor-grab text-text-muted text-center select-none">⠁⠁</td>
                  )}
                  <td className="py-3 px-4">
                    {entry ? (
                      <button
                        className="text-left hover:text-secondary"
                        onClick={() => toggle(idx)}
                        aria-expanded={isOpen}
                      >
                        <span className="flex items-center gap-1.5">
                          <span className={`text-[10px] text-text-muted transition-transform ${isOpen ? 'rotate-90' : ''}`}>▶</span>
                          {deck.player}
                        </span>
                        <span className="block pl-4 text-[11px] text-text-muted">
                          {entry.wins}-{entry.losses}
                          {entry.draws ? `-${entry.draws}` : ''}
                          {' · '}
                          {entry.matches.length} round{entry.matches.length !== 1 ? 's' : ''}
                        </span>
                      </button>
                    ) : (
                      deck.player
                    )}
                    {tableType === 'top8' && profiles && (
                      <Top8Profile
                        entry={profileFor(deck, idx)}
                        deckId={deck.deck_id}
                        folder={eventFolder}
                        isAdmin={isAdmin}
                        onChange={onProfilesChange}
                      />
                    )}
                  </td>
                  <td className="py-3 px-4">{deck.avatar}</td>
                  <td className="py-3 px-4"><ElementIcons elements={deck.elements} /></td>
                  <td className="py-3 px-4">{deck.deck_name}</td>
                  <td className="py-3 px-4">
                    {deck.deck_id ? (
                      <Link
                        to={`/deck-rec/${deck.deck_id}`}
                        className="inline-block whitespace-nowrap text-secondary border border-secondary rounded px-3 py-1 text-xs hover:bg-secondary hover:text-black transition-colors"
                      >
                        Deck List
                      </Link>
                    ) : null}
                  </td>
                </tr>
                {isOpen && entry && (
                  <tr className="border-t border-border/30 bg-bg-raised/40">
                    <td colSpan={colSpan} className="p-0">
                      <div className="px-4 pb-3">
                        <MatchHistory entry={entry} imageFiles={imageFiles} />
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/* ---- Card Stats Table ---- */
// Only these columns are words. Every other column (Total, Avg, All %,
// Top 8 %, Diff, Conv. Rate) holds a number, even when the API sends it as
// text like "9", so it must sort by value: 9% below 80%, not above it.
const CARD_TEXT_COLUMNS = new Set(['name', 'type', 'element', 'rarity'])

function cardSortValue(card, col) {
  if (col === 'diff') {
    return (parseFloat(card.top8_deck_percent) || 0) - (parseFloat(card.deck_percent) || 0)
  }
  return card[col]
}

export function compareCardStats(a, b, col, dir = 'asc') {
  let av = cardSortValue(a, col), bv = cardSortValue(b, col)
  if (CARD_TEXT_COLUMNS.has(col)) {
    av = String(av ?? '').toLowerCase(); bv = String(bv ?? '').toLowerCase()
  } else {
    av = parseFloat(av) || 0; bv = parseFloat(bv) || 0
  }
  if (av < bv) return dir === 'asc' ? -1 : 1
  if (av > bv) return dir === 'asc' ? 1 : -1
  return String(a.name ?? '').localeCompare(String(b.name ?? ''))
}

function CardStatsTable({ cardData, top8CardData }) {
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [elementFilter, setElementFilter] = useState('')
  const [sortCol, setSortCol] = useState(null)
  const [sortDir, setSortDir] = useState('asc')

  const hasComparison = top8CardData?.length > 0 && cardData?.length > 0

  // Build lookup of top8 card stats by name
  const top8Map = useMemo(() => {
    if (!hasComparison) return {}
    return Object.fromEntries(top8CardData.map((c) => [c.name, c]))
  }, [top8CardData, hasComparison])

  // Merge top8 data into card data for display
  const mergedData = useMemo(() => {
    if (!hasComparison) return cardData
    return cardData.map((c) => ({
      ...c,
      top8_deck_percent: top8Map[c.name]?.deck_percent || '0',
    }))
  }, [cardData, top8Map, hasComparison])

  const types = useMemo(() => [...new Set(mergedData.map((c) => c.type))].sort(), [mergedData])
  const elements = useMemo(() => [...new Set(mergedData.map((c) => c.element))].sort(), [mergedData])

  const filtered = useMemo(() => {
    let result = mergedData
    if (search) {
      const q = search.toLowerCase()
      result = result.filter((c) => c.name.toLowerCase().includes(q))
    }
    if (typeFilter) result = result.filter((c) => c.type === typeFilter)
    if (elementFilter) result = result.filter((c) => c.element === elementFilter)

    if (sortCol) {
      result = [...result].sort((a, b) => compareCardStats(a, b, sortCol, sortDir))
    }
    return result
  }, [mergedData, search, typeFilter, elementFilter, sortCol, sortDir])

  const handleSort = (col) => {
    if (sortCol === col) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortCol(col)
      setSortDir('asc')
    }
  }

  const sortIcon = (col) => {
    if (sortCol !== col) return <span className="text-text-muted/40 ml-1">⇅</span>
    return <span className="text-secondary ml-1">{sortDir === 'asc' ? '▲' : '▼'}</span>
  }

  const colSpan = hasComparison ? 10 : 7

  return (
    <div>
      {/* Filters */}
      <div className="flex flex-wrap gap-3 mb-3">
        <input
          type="text"
          placeholder="Search cards..."
          className="w-full sm:w-auto sm:flex-1 sm:min-w-[200px] bg-bg-raised border border-border rounded-lg px-3 py-2 text-sm"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          className="bg-bg-raised border border-border rounded-lg px-3 py-2 text-sm"
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
        >
          <option value="">All Types</option>
          {types.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <select
          className="bg-bg-raised border border-border rounded-lg px-3 py-2 text-sm"
          value={elementFilter}
          onChange={(e) => setElementFilter(e.target.value)}
        >
          <option value="">All Elements</option>
          {elements.map((e) => <option key={e} value={e}>{e}</option>)}
        </select>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-white/10">
              <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none" onClick={() => handleSort('name')}>
                Card Name{sortIcon('name')}
              </th>
              <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none hidden sm:table-cell" onClick={() => handleSort('type')}>
                Type{sortIcon('type')}
              </th>
              <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none hidden sm:table-cell" onClick={() => handleSort('element')}>
                Element{sortIcon('element')}
              </th>
              <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none hidden sm:table-cell" onClick={() => handleSort('rarity')}>
                Rarity{sortIcon('rarity')}
              </th>
              <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none w-24" onClick={() => handleSort('count')}>
                Total{sortIcon('count')}
              </th>
              <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none w-24 hidden sm:table-cell" onClick={() => handleSort('avg_played')}>
                Avg{sortIcon('avg_played')}
              </th>
              <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none w-24" onClick={() => handleSort('deck_percent')}>
                {hasComparison ? 'All %' : '% Decks'}{sortIcon('deck_percent')}
              </th>
              {hasComparison && (
                <>
                  <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none w-28 hidden sm:table-cell" onClick={() => handleSort('top8_deck_percent')}>
                    <span className="text-yellow-400">Top 8 %</span>{sortIcon('top8_deck_percent')}
                  </th>
                  <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none w-16 hidden sm:table-cell" onClick={() => handleSort('diff')}>
                    <span className="text-text-muted">Diff</span>{sortIcon('diff')}
                  </th>
                  <th className="py-3 px-3 text-left font-semibold cursor-pointer select-none w-28 hidden sm:table-cell" onClick={() => handleSort('conversion_rate')}>
                    Conv. Rate{sortIcon('conversion_rate')}
                  </th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {filtered.map((card) => {
              const rarityClass = RARITY_CLASSES[card.rarity?.toLowerCase()] || 'bg-gray-500/20 text-gray-400'
              const allPct = parseFloat(card.deck_percent) || 0
              const top8Pct = parseFloat(card.top8_deck_percent) || 0
              const diff = hasComparison ? top8Pct - allPct : 0
              return (
                <tr key={card.name} className="border-t border-border/30 hover:bg-white/5">
                  <td className="py-2.5 px-3">
                    {card.name}
                    {/* Phones drop the Type, Element and Rarity columns to
                        make room for % Decks, so show them under the name. */}
                    <span className="sm:hidden mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11px] text-text-muted">
                      {[card.type, card.element].filter(Boolean).join(' · ')}
                      {card.rarity && <span className={`px-1.5 rounded ${rarityClass}`}>{card.rarity}</span>}
                    </span>
                  </td>
                  <td className="py-2.5 px-3 hidden sm:table-cell">{card.type}</td>
                  <td className="py-2.5 px-3 hidden sm:table-cell">{card.element}</td>
                  <td className="py-2.5 px-3 hidden sm:table-cell">
                    <span className={`text-xs px-2 py-0.5 rounded ${rarityClass}`}>{card.rarity}</span>
                  </td>
                  <td className="py-2.5 px-3">
                    <span className="bg-yellow-500/20 text-yellow-400 px-2 py-0.5 rounded font-semibold text-xs">{card.count}</span>
                  </td>
                  <td className="py-2.5 px-3 font-semibold text-secondary hidden sm:table-cell">{card.avg_played}</td>
                  <td className="py-2.5 px-3 font-semibold text-secondary">{card.deck_percent}%</td>
                  {hasComparison && (
                    <>
                      <td className="py-2.5 px-3 font-semibold text-yellow-400 hidden sm:table-cell">{top8Pct}%</td>
                      <td className="py-2.5 px-3 font-semibold hidden sm:table-cell">
                        {diff !== 0 && (
                          <span className={diff > 0 ? 'text-green-400' : 'text-red-400'}>
                            {diff > 0 ? '+' : ''}{diff}
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 px-3 font-semibold hidden sm:table-cell">
                        {card.conversion_rate != null && (
                          <span className={parseFloat(card.conversion_rate) > 0 ? 'text-cyan-400' : 'text-text-muted'}>
                            {card.conversion_rate}%
                          </span>
                        )}
                      </td>
                    </>
                  )}
                </tr>
              )
            })}
            {filtered.length === 0 && (
              <tr><td colSpan={colSpan} className="py-6 text-center text-text-muted">No cards match your filters.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/* ---- Main Page ---- */
/** One-line summaries shown on the folded sections on phones. */
export function eventSummaries({ all_decks, card_data, element_stats, avatarStats }) {
  const out = { decks: 'Search by player, deck, Avatar, Swiss record or element' }
  const qualified = (avatarStats || []).filter((a) => a.matches >= 5 && a.players >= 2)
  const best = [...(qualified.length ? qualified : avatarStats || [])].sort(AVATAR_SORTS.win_rate.compare)[0]
  if (best) out.avatars = `${avatarStats.length} Avatars · best: ${best.name} ${Math.round(best.win_rate)}%`
  const dominant = [...(element_stats?.dominant_element || [])].sort((a, b) => b.percent - a.percent)[0]
  if (dominant) out.elements = `${dominant.name} leads · main element of ${dominant.percent}% of decks`
  if (card_data?.length) {
    const top = [...card_data].sort((a, b) => parseFloat(b.deck_percent) - parseFloat(a.deck_percent))[0]
    out.cards = `${card_data.length} cards · ${top.name} in ${Math.round(parseFloat(top.deck_percent))}% of decks`
  }
  return out
}

function readFolds(key) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || '[]')
    if (Array.isArray(saved)) return saved
  } catch { /* ignore */ }
  return typeof window !== 'undefined' && window.location.hash === '#all-participants' ? ['decks'] : []
}

export default function EventDetail() {
  const { folder } = useParams()
  const views = useViewCount('top8_event', folder)
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [reorderDirty, setReorderDirty] = useState({})
  const [originalOrder, setOriginalOrder] = useState({}) // { top8: [...originalDecks], all: [...originalDecks] }
  const [saving, setSaving] = useState(null)
  const [editingDesc, setEditingDesc] = useState(false)
  const [descDraft, setDescDraft] = useState('')
  const [savingDesc, setSavingDesc] = useState(false)
  const [deckModal, setDeckModal] = useState(null) // { table: 'top8'|'all', mode: 'replace'|'append' }
  const [deckUrls, setDeckUrls] = useState('')
  const [deckSaving, setDeckSaving] = useState(false)
  const [deckError, setDeckError] = useState(null)
  const [deckResult, setDeckResult] = useState(null) // { decks_added, warnings }
  const [refreshing, setRefreshing] = useState(false)
  const [refreshResult, setRefreshResult] = useState(null)
  const [deleteConfirm, setDeleteConfirm] = useState(false)
  const [avatarBadgesOpen, setAvatarBadgesOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [matchHistory, setMatchHistory] = useState(null)
  const [imageFiles, setImageFiles] = useState([])
  const [historyModal, setHistoryModal] = useState(false)
  const [historyUrl, setHistoryUrl] = useState('')
  const [historySaving, setHistorySaving] = useState(false)
  const [historyProgress, setHistoryProgress] = useState(null)
  const [historyError, setHistoryError] = useState(null)
  // Phones fold every section except the Top 8 under a one-line summary.
  // Which ones are open is kept for the visit, so coming back from a deck
  // lands on the same view instead of everything folded again.
  const isWide = useMediaQuery('(min-width: 768px)')
  const foldKey = `event-folds:${folder}`
  const [openFolds, setOpenFolds] = useState(() => readFolds(foldKey))
  useEffect(() => { setOpenFolds(readFolds(foldKey)) }, [foldKey])
  const toggleFold = (key) => setOpenFolds((prev) => {
    const next = prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    try { sessionStorage.setItem(foldKey, JSON.stringify(next)) } catch { /* private mode */ }
    return next
  })
  const openFold = (key) => { if (!openFolds.includes(key)) toggleFold(key) }

  usePageTitle(data?.event_name || 'Event Detail')

  useEffect(() => {
    setLoading(true)
    getEvent(folder)
      .then(setData)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [folder])

  // Pairings are a separate, larger payload — load them alongside the page
  // so the accordions appear without blocking the deck tables.
  useEffect(() => {
    setMatchHistory(null)
    getEventMatchHistory(folder)
      .then((res) => setMatchHistory(res?.available ? res : null))
      .catch(() => setMatchHistory(null))
  }, [folder])

  // Which Summit profile each Top 8 entry matched (paper tournament badges)
  const [profiles, setProfiles] = useState(null)
  const [participantFilters, setParticipantFilters] = useState(EMPTY_PARTICIPANT_FILTERS)
  const loadProfiles = useCallback(() => {
    getEventProfiles(folder)
      .then((res) => setProfiles(res?.entries || []))
      .catch(() => setProfiles([]))
  }, [folder])
  useEffect(loadProfiles, [loadProfiles])

  useEffect(() => {
    getAvatarImageFiles()
      .then((files) => setImageFiles(files || []))
      .catch(() => {})
  }, [])

  const handleReorder = useCallback((tableType, newOrder) => {
    const key = tableType === 'top8' ? 'top8_decks' : 'all_decks'
    setOriginalOrder((prev) => {
      // Snapshot the original order before the first drag
      if (!prev[tableType]) return { ...prev, [tableType]: data[key] }
      return prev
    })
    setData((prev) => ({
      ...prev,
      [key]: newOrder,
    }))
    setReorderDirty((prev) => ({ ...prev, [tableType]: true }))
  }, [data])

  const saveOrder = useCallback(async (tableType) => {
    const key = tableType === 'top8' ? 'top8_decks' : 'all_decks'
    const currentDecks = data[key]
    const original = originalOrder[tableType] || currentDecks
    // Build order: for each position in the new list, find where that deck was in the original
    const order = currentDecks.map((deck) => original.indexOf(deck))
    setSaving(tableType)
    try {
      const res = await fetch(`/api/events/${encodeURIComponent(folder)}/reorder`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ table: tableType, order }),
      })
      const result = await res.json()
      if (result.success) {
        setReorderDirty((prev) => ({ ...prev, [tableType]: false }))
        setOriginalOrder((prev) => ({ ...prev, [tableType]: null }))
      }
    } catch { /* ignore */ }
    finally { setSaving(null) }
  }, [data, folder, originalOrder])

  const openDeckModal = (table, mode) => {
    setDeckModal({ table, mode })
    setDeckUrls('')
    setDeckError(null)
    setDeckResult(null)
  }

  const handleDeckSubmit = useCallback(async () => {
    if (!deckModal) return
    const urls = deckUrls.split('\n').map((u) => u.trim()).filter(Boolean)
    if (!urls.length) return
    setDeckSaving(true)
    setDeckError(null)
    setDeckResult(null)
    try {
      const submitResult = await updateEventDecks(folder, {
        table: deckModal.table,
        mode: deckModal.mode,
        urls,
      })
      if (!submitResult.success || !submitResult.job_id) {
        setDeckError(submitResult.error || 'Failed to start deck update')
        return
      }
      const result = await pollEventJob(submitResult.job_id)
      if (result.success) {
        const fresh = await getEvent(folder)
        setData(fresh)
        if (result.warnings?.length) {
          setDeckResult(result)
          setDeckUrls('')
        } else {
          setDeckModal(null)
        }
      } else {
        setDeckError(result.error || 'Failed to update decks')
      }
    } catch (err) {
      setDeckError(err.message || 'Failed to update decks')
    } finally {
      setDeckSaving(false)
    }
  }, [deckModal, deckUrls, folder])

  const handleRefresh = useCallback(async () => {
    setRefreshing(true)
    setRefreshResult(null)
    try {
      const submitResult = await refreshEvent(folder)
      if (!submitResult.success || !submitResult.job_id) return
      const result = await pollEventJob(submitResult.job_id)
      if (result.success) {
        const fresh = await getEvent(folder)
        setData(fresh)
        setRefreshResult(result)
      }
    } catch { /* ignore */ }
    finally { setRefreshing(false) }
  }, [folder])

  const handleImportHistory = useCallback(async () => {
    setHistorySaving(true)
    setHistoryError(null)
    setHistoryProgress(null)
    try {
      const submitResult = await importMatchHistory(folder, historyUrl.trim())
      if (!submitResult.success || !submitResult.job_id) {
        setHistoryError(submitResult.error || 'Failed to start import')
        return
      }
      const result = await pollEventJob(submitResult.job_id, {
        onProgress: setHistoryProgress,
      })
      if (result.success) {
        const fresh = await getEventMatchHistory(folder)
        setMatchHistory(fresh?.available ? fresh : null)
        setHistoryModal(false)
      } else {
        setHistoryError(result.error || 'Failed to import match history')
      }
    } catch (err) {
      setHistoryError(err.message || 'Failed to import match history')
    } finally {
      setHistorySaving(false)
      setHistoryProgress(null)
    }
  }, [folder, historyUrl])

  const handleDelete = useCallback(async () => {
    setDeleting(true)
    try {
      const result = await deleteEvent(folder)
      if (result.success) {
        navigate('/top-8')
      }
    } catch { /* ignore */ }
    finally { setDeleting(false) }
  }, [folder, navigate])

  if (loading) return <Spinner className="py-20" />
  if (error) return <p className="text-center text-accent-red py-8">{error}</p>
  if (!data) return null

  const { event_name, event_date_display, format: eventFormat, top8_decks, all_decks, card_data, top8_card_data, element_stats, element_stats_by_group, is_admin, description } = data
  const participantsFiltered = hasParticipantFilters(participantFilters)
  const shownParticipants = participantsFiltered
    ? filterParticipants(all_decks || [], participantFilters, (deck) => matchHistory?.by_deck_id?.[deck.deck_id] || null)
    : all_decks || []
  const hasComparison = element_stats_by_group?.top8 && element_stats_by_group?.all

  const saveDescription = async () => {
    setSavingDesc(true)
    try {
      const result = await updateEventMetadata(folder, { description: descDraft })
      if (result.success) {
        setData((prev) => ({ ...prev, description: descDraft }))
        setEditingDesc(false)
      }
    } catch { /* ignore */ }
    finally { setSavingDesc(false) }
  }

  // Convert URLs in description text to clickable links
  const renderDescription = (text) => {
    if (!text) return null
    const urlRegex = /(https?:\/\/[^\s]+)/g
    const parts = text.split(urlRegex)
    return parts.map((part, i) =>
      urlRegex.test(part) ? (
        <a key={i} href={part} target="_blank" rel="noopener noreferrer" className="text-secondary hover:underline break-all">{part}</a>
      ) : (
        <span key={i}>{part}</span>
      )
    )
  }


  const notices = (
    <>
      <EventArticlesNotice folder={folder} articles={data?.articles} />
      <LinkEventBanner folder={folder} />
    </>
  )
  const top8Table = (
    <div className="bg-bg-surface border border-border rounded-lg overflow-hidden">
              <DeckTable
                decks={top8_decks}
                isAdmin={is_admin}
                tableType="top8"
                eventFolder={folder}
                onReorder={handleReorder}
                matchHistory={matchHistory}
                imageFiles={imageFiles}
                profiles={profiles}
                onProfilesChange={loadProfiles}
              />
            </div>
  )
  const top8Section = (
    <>
    {(top8_decks?.length > 0 || is_admin) && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h2 className="text-lg font-semibold text-text-primary border-b-2 border-border pb-1">Top 8</h2>
            <div className="flex gap-2">
              {is_admin && (
                <>
                  <button
                    className="text-xs bg-primary text-black px-2 py-1 rounded font-semibold"
                    onClick={() => openDeckModal('top8', top8_decks?.length ? 'append' : 'replace')}
                  >
                    + Add Decks
                  </button>
                  {top8_decks?.length > 0 && (
                    <button
                      className="text-xs bg-bg-raised text-text-muted px-2 py-1 rounded border border-border hover:text-text"
                      onClick={() => openDeckModal('top8', 'replace')}
                    >
                      Replace List
                    </button>
                  )}
                </>
              )}
              {is_admin && reorderDirty.top8 && (
                <button
                  className="text-xs bg-secondary text-black px-3 py-1 rounded font-semibold disabled:opacity-50"
                  onClick={() => saveOrder('top8')}
                  disabled={saving === 'top8'}
                >
                  {saving === 'top8' ? 'Saving...' : 'Save Order'}
                </button>
              )}
            </div>
          </div>
          {top8_decks?.length > 0 && !isWide && (
            <div className="space-y-2">
              <Top8Grid decks={top8_decks} historyFor={(deck) => matchHistory?.by_deck_id?.[deck.deck_id] || null} avatarImage={(name) => getAvatarImagePath(name, imageFiles)} />
              <PhoneFold
                id="top8-details"
                title="Top 8 decks, rounds and players"
                summary="Deck names, round by round results, Summit profiles"
                open={openFolds.includes('top8')}
                onToggle={() => toggleFold('top8')}
              >
                {top8Table}
              </PhoneFold>
            </div>
          )}
          {top8_decks?.length > 0 && isWide && top8Table}
        
        </section>
      )}
    </>
  )
  const elementCharts = (
    <>
    {element_stats && (
        <div className="flex flex-col md:flex-row gap-4">
          <ElementChart
            title="Dominant Element"
            subtitle="Element with the most cards in each deck's spellbook"
            data={element_stats.dominant_element}
            totalDecks={element_stats.total_decks}
          />
          <ElementChart
            title="Element Presence"
            subtitle="% of decks containing at least one card of each element"
            data={element_stats.element_presence}
            totalDecks={element_stats.total_decks}
          />
        </div>
      )}
    </>
  )
  const comparisonCharts = (
    <>
    {hasComparison && (
        <section>
          {isWide && <h2 className="text-lg font-semibold text-text-primary border-b-2 border-border pb-1 mb-3">Top 8 vs All Participants</h2>}
          <div className="flex flex-col md:flex-row gap-4">
            <ComparisonChart
              title="Dominant Element Comparison"
              subtitle="Top 8 vs All Participants — element with most cards per deck"
              top8Data={element_stats_by_group.top8.dominant_element}
              allData={element_stats_by_group.all.dominant_element}
              top8Total={element_stats_by_group.top8.total_decks}
              allTotal={element_stats_by_group.all.total_decks}
            />
            <ComparisonChart
              title="Element Presence Comparison"
              subtitle="Top 8 vs All Participants — % of decks with at least one card"
              top8Data={element_stats_by_group.top8.element_presence}
              allData={element_stats_by_group.all.element_presence}
              top8Total={element_stats_by_group.top8.total_decks}
              allTotal={element_stats_by_group.all.total_decks}
            />
          </div>
        </section>
      )}
    </>
  )
  const participantsSection = (
    <>
    {(all_decks?.length > 0 || is_admin) && (
        <section id={isWide ? 'all-participants' : undefined} className="scroll-mt-20">
          <div className="flex items-center justify-between mb-2">
            {isWide ? <h2 className="text-lg font-semibold text-text-primary border-b-2 border-border pb-1">All Participants</h2> : <span />}
            <div className="flex gap-2">
              {is_admin && (
                <>
                  <button
                    className="text-xs bg-primary text-black px-2 py-1 rounded font-semibold"
                    onClick={() => openDeckModal('all', all_decks?.length ? 'append' : 'replace')}
                  >
                    + Add Decks
                  </button>
                  {all_decks?.length > 0 && (
                    <button
                      className="text-xs bg-bg-raised text-text-muted px-2 py-1 rounded border border-border hover:text-text"
                      onClick={() => openDeckModal('all', 'replace')}
                    >
                      Replace List
                    </button>
                  )}
                </>
              )}
              {is_admin && reorderDirty.all && (
                <button
                  className="text-xs bg-secondary text-black px-3 py-1 rounded font-semibold disabled:opacity-50"
                  onClick={() => saveOrder('all')}
                  disabled={saving === 'all'}
                >
                  {saving === 'all' ? 'Saving...' : 'Save Order'}
                </button>
              )}
            </div>
          </div>
          {all_decks?.length > 0 && (
            <ParticipantFilters
              decks={all_decks}
              filters={participantFilters}
              onChange={setParticipantFilters}
              shown={shownParticipants.length}
              hasHistory={Boolean(matchHistory?.by_deck_id)}
            />
          )}
          {all_decks?.length > 0 && shownParticipants.length === 0 && (
            <p className="text-sm text-text-muted py-4">No decks match these filters.</p>
          )}
          {shownParticipants.length > 0 && (
            <div className="bg-bg-surface border border-border rounded-lg overflow-hidden">
              <DeckTable
                decks={shownParticipants}
                // Drag-to-reorder works on the full list only
                isAdmin={is_admin && !participantsFiltered}
                tableType="all"
                eventFolder={folder}
                onReorder={handleReorder}
                matchHistory={matchHistory}
                imageFiles={imageFiles}
              />
            </div>
          )}
        </section>
      )}
    </>
  )
  const cardUsageSection = (
    <>
    {card_data?.length > 0 && (
        <section>
          {isWide && <h2 className="text-lg font-semibold text-text-primary border-b-2 border-border pb-1 mb-3">Card Usage Statistics</h2>}
          <div className={isWide ? 'bg-bg-surface border border-border rounded-lg p-4' : ''}>
            <CardStatsTable cardData={card_data} top8CardData={top8_card_data} />
          </div>
        </section>
      )}
    </>
  )
  const summaries = eventSummaries({ all_decks, card_data, element_stats, avatarStats: matchHistory?.avatar_stats })

  return (
    <div className="space-y-6">
      <Link to="/top-8" className="text-sm text-secondary hover:underline">&larr; Back to Events</Link>

      {is_admin && avatarBadgesOpen && (
        <AwardAvatarBadgesModal folder={folder} onClose={() => setAvatarBadgesOpen(false)} />
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-display text-text-primary">{event_name}</h1>
          {views != null && <ViewCount count={views} title="Each visitor counts once a day." />}
          <ShareLinkButton
            path={`/top-8/${encodeURIComponent(folder)}`}
            className="text-xs bg-bg-raised text-text-muted px-3 py-1.5 border border-border hover:text-primary"
          />
          {all_decks?.length > 0 && (
            <a
              href="#all-participants"
              onClick={() => openFold('decks')}
              className="text-xs bg-bg-raised text-text-muted px-3 py-1.5 rounded border border-border hover:text-primary"
            >
              All {all_decks.length} decks ↓
            </a>
          )}
          {curiosaEventUrl(matchHistory?.event_url) && (
            <a
              href={curiosaEventUrl(matchHistory.event_url)}
              target="_blank"
              rel="noopener noreferrer"
              className="text-xs bg-bg-raised text-text-muted px-3 py-1.5 rounded border border-border hover:text-primary"
            >
              Event on Curiosa ↗
            </a>
          )}
        </div>
        {is_admin && (
          <div className="flex flex-wrap gap-2">
            <button
              className="text-xs bg-bg-raised text-text-muted px-3 py-1.5 rounded border border-border hover:text-text disabled:opacity-50"
              onClick={handleRefresh}
              disabled={refreshing}
            >
              {refreshing ? 'Refreshing...' : 'Refresh from Curiosa'}
            </button>
            <button
              className="text-xs bg-bg-raised text-text-muted px-3 py-1.5 rounded border border-border hover:text-text"
              onClick={() => {
                setHistoryUrl(matchHistory?.event_url || '')
                setHistoryError(null)
                setHistoryModal(true)
              }}
            >
              {matchHistory ? 'Re-sync Match History' : 'Import Match History'}
            </button>
            <button
              className="text-xs bg-secondary/15 text-secondary px-3 py-1.5 rounded border border-secondary/40 hover:bg-secondary/25"
              onClick={() => setAvatarBadgesOpen(true)}
            >
              Award top avatar badges
            </button>
            <button
              className="text-xs bg-accent-red/20 text-accent-red px-3 py-1.5 rounded border border-accent-red/30 hover:bg-accent-red/30 disabled:opacity-50"
              onClick={() => setDeleteConfirm(true)}
            >
              Delete Event
            </button>
          </div>
        )}
      </div>
      <p className="text-sm text-text-muted">
        {event_date_display && <span>{event_date_display} · </span>}
        {eventFormat || "Constructed"}
      </p>

      {isWide && notices}

      {refreshResult && (
        <div className="p-3 bg-bg-surface rounded-lg border border-border">
          <p className="text-xs text-green-400">
            {refreshResult.refreshed} deck{refreshResult.refreshed !== 1 ? 's' : ''} refreshed from Curiosa.
          </p>
          {refreshResult.warnings?.length > 0 && (
            <div className="mt-1">
              <p className="text-xs text-yellow-400">{refreshResult.warnings.length} warning{refreshResult.warnings.length !== 1 ? 's' : ''}:</p>
              <ul className="text-xs text-text-muted space-y-0.5 mt-0.5">
                {refreshResult.warnings.map((w, i) => <li key={i}>{w}</li>)}
              </ul>
            </div>
          )}
        </div>
      )}

      {/* Description */}
      {(description || is_admin) && (
        <div className="bg-bg-surface border border-border rounded-lg p-4">
          {description && !editingDesc && (
            <p className="text-text-secondary text-sm whitespace-pre-wrap">{renderDescription(description)}</p>
          )}
          {is_admin && !editingDesc && (
            <button
              className="text-xs text-secondary hover:underline mt-2"
              onClick={() => { setDescDraft(description || ''); setEditingDesc(true) }}
            >
              {description ? 'Edit Description' : 'Add Description'}
            </button>
          )}
          {editingDesc && (
            <div className="space-y-2">
              <textarea
                className="w-full bg-bg-raised border border-border rounded-lg px-3 py-2 text-sm text-text-primary min-h-[80px]"
                value={descDraft}
                onChange={(e) => setDescDraft(e.target.value)}
                placeholder="Event description (URLs will become clickable links)..."
              />
              <div className="flex gap-2">
                <button
                  className="text-xs bg-secondary text-black px-3 py-1 rounded font-semibold disabled:opacity-50"
                  onClick={saveDescription}
                  disabled={savingDesc}
                >
                  {savingDesc ? 'Saving...' : 'Save'}
                </button>
                <button
                  className="text-xs bg-bg-raised text-text-muted px-3 py-1 rounded border border-border"
                  onClick={() => setEditingDesc(false)}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {isWide ? (
        <>
          {elementCharts}
          {comparisonCharts}
          {top8Section}
          <AvatarWinRates stats={matchHistory?.avatar_stats} imageFiles={imageFiles} />
          {participantsSection}
          {cardUsageSection}
        </>
      ) : (
        <>
          <EventPills
            items={[
              top8_decks?.length > 0 && { id: 'event-top8', label: 'Top 8' },
              (all_decks?.length > 0 || is_admin) && { id: 'all-participants', label: 'Decks', fold: 'decks' },
              matchHistory?.avatar_stats?.length > 0 && { id: 'avatar-win-rates', label: 'Avatars', fold: 'avatars' },
              element_stats && { id: 'event-elements', label: 'Elements', fold: 'elements' },
              card_data?.length > 0 && { id: 'card-usage', label: 'Cards', fold: 'cards' },
            ].filter(Boolean)}
            onPick={(item) => item.fold && openFold(item.fold)}
          />
          <div id="event-top8" className="scroll-mt-32">{top8Section}</div>
          <div className="space-y-2">
          {(all_decks?.length > 0 || is_admin) && (
            <PhoneFold id="all-participants" title={all_decks?.length ? `All ${all_decks.length} decks` : 'All Participants'} summary={summaries.decks} open={openFolds.includes('decks')} onToggle={() => toggleFold('decks')}>
              {participantsSection}
            </PhoneFold>
          )}
          {matchHistory?.avatar_stats?.length > 0 && (
            <PhoneFold id="avatar-win-rates" title="Avatar win rates" summary={summaries.avatars} open={openFolds.includes('avatars')} onToggle={() => toggleFold('avatars')}>
              <AvatarWinRates stats={matchHistory?.avatar_stats} imageFiles={imageFiles} hideTitle={!isWide} />
            </PhoneFold>
          )}
          {element_stats && (
            <PhoneFold id="event-elements" title="Elements" summary={summaries.elements} open={openFolds.includes('elements')} onToggle={() => toggleFold('elements')}>
              <PhoneElementChart stats={element_stats} byGroup={element_stats_by_group} />
            </PhoneFold>
          )}
          {card_data?.length > 0 && (
            <PhoneFold id="card-usage" title="Card usage" summary={summaries.cards} open={openFolds.includes('cards')} onToggle={() => toggleFold('cards')}>
              {cardUsageSection}
            </PhoneFold>
          )}
          </div>
          {notices}
        </>
      )}

      {/* No data at all */}
      {!top8_decks?.length && !all_decks?.length && !card_data?.length && !is_admin && (
        <p className="text-center text-text-muted py-8">No data available for this event.</p>
      )}

      {/* Deck Management Modal */}
      {deckModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={() => setDeckModal(null)}>
          <div className="bg-bg-surface border border-border rounded-lg p-6 w-full max-w-lg mx-4" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-display text-secondary mb-1">
              {deckModal.mode === 'replace' ? 'Replace' : 'Add to'} {deckModal.table === 'top8' ? 'Top 8' : 'All Participants'}
            </h3>
            <p className="text-xs text-text-muted mb-4">
              {deckModal.mode === 'replace'
                ? 'This will replace all existing decks in this list.'
                : 'New decks will be appended to the existing list.'}
            </p>

            <label className="text-xs text-text-muted block mb-1">Curiosa Deck URLs (one per line)</label>
            <textarea
              className="w-full bg-bg-raised border border-border rounded px-3 py-2 text-sm mb-4 min-h-[120px]"
              placeholder={"https://curiosa.io/decks/...\nhttps://curiosa.io/decks/..."}
              value={deckUrls}
              onChange={(e) => setDeckUrls(e.target.value)}
            />

            {deckError && (
              <p className="text-accent-red text-xs mb-3">{deckError}</p>
            )}

            {deckResult && (
              <div className="mb-3 p-3 bg-bg-raised rounded border border-border">
                <p className="text-xs text-green-400 mb-1">{deckResult.decks_added} deck{deckResult.decks_added !== 1 ? 's' : ''} added successfully.</p>
                {deckResult.warnings?.length > 0 && (
                  <div className="mt-1">
                    <p className="text-xs text-yellow-400 mb-1">Failed to fetch {deckResult.warnings.length} URL{deckResult.warnings.length !== 1 ? 's' : ''}:</p>
                    <ul className="text-xs text-text-muted space-y-0.5">
                      {deckResult.warnings.map((w, i) => <li key={i} className="truncate">{w}</li>)}
                    </ul>
                  </div>
                )}
              </div>
            )}

            <div className="flex justify-end gap-2">
              <button
                className="text-xs px-3 py-1.5 rounded border border-border text-text-muted hover:text-text"
                onClick={() => setDeckModal(null)}
              >
                {deckResult ? 'Done' : 'Cancel'}
              </button>
              {!deckResult && (
              <button
                className={`text-xs px-3 py-1.5 rounded font-semibold disabled:opacity-50 ${
                  deckModal.mode === 'replace' ? 'bg-accent-red text-white' : 'bg-secondary text-black'
                }`}
                onClick={handleDeckSubmit}
                disabled={deckSaving || !deckUrls.trim()}
              >
                {deckSaving ? 'Saving...' : deckModal.mode === 'replace' ? 'Replace Decks' : 'Add Decks'}
              </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Match History Import Modal */}
      {historyModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={() => !historySaving && setHistoryModal(false)}>
          <div className="bg-bg-surface border border-border rounded-lg p-6 w-full max-w-lg mx-4" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-display text-secondary mb-1">Import Match History</h3>
            <p className="text-xs text-text-muted mb-4">
              Pulls every player's round-by-round pairings from the Play Network event page.
              Existing match history for this event is replaced.
            </p>

            <label className="text-xs text-text-muted block mb-1">Sorcery TCG Event URL</label>
            <input
              type="text"
              className="w-full bg-bg-raised border border-border rounded px-3 py-2 text-sm mb-4"
              placeholder="https://sorcerytcg.com/events/..."
              value={historyUrl}
              onChange={(e) => setHistoryUrl(e.target.value)}
            />

            {historyProgress && <p className="text-xs text-text-muted mb-3">{historyProgress}</p>}
            {historyError && <p className="text-accent-red text-xs mb-3">{historyError}</p>}

            <div className="flex justify-end gap-2">
              <button
                className="text-xs px-3 py-1.5 rounded border border-border text-text-muted hover:text-text"
                onClick={() => setHistoryModal(false)}
                disabled={historySaving}
              >
                Cancel
              </button>
              <button
                className="text-xs bg-secondary text-black px-3 py-1.5 rounded font-semibold disabled:opacity-50"
                onClick={handleImportHistory}
                disabled={historySaving || !historyUrl.trim()}
              >
                {historySaving ? 'Importing...' : 'Import'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deleteConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={() => setDeleteConfirm(false)}>
          <div className="bg-bg-surface border border-border rounded-lg p-6 w-full max-w-sm mx-4" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-lg font-display text-accent-red mb-2">Delete Event</h3>
            <p className="text-sm text-text-muted mb-4">
              Are you sure you want to delete <span className="font-semibold text-text-primary">{event_name}</span>? This will permanently remove all deck data, statistics, and metadata for this event.
            </p>
            <div className="flex justify-end gap-2">
              <button
                className="text-xs px-3 py-1.5 rounded border border-border text-text-muted hover:text-text"
                onClick={() => setDeleteConfirm(false)}
              >
                Cancel
              </button>
              <button
                className="text-xs bg-accent-red text-white px-3 py-1.5 rounded font-semibold disabled:opacity-50"
                onClick={handleDelete}
                disabled={deleting}
              >
                {deleting ? 'Deleting...' : 'Delete Permanently'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
