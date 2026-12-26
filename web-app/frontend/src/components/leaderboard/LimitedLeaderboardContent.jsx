import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { rowLink } from '@/utils/rowClick'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { cardImageUrl } from '@/api/articles'
import { useAvatarImageFiles } from '@/components/player/ProfileDecks'
import RingedPicture from '@/components/player/RingedPicture'

const SHOW_OPTIONS = [
  { value: 16, label: 'Top 16' },
  { value: 32, label: 'Top 32' },
  { value: 50, label: 'Top 50' },
  { value: Infinity, label: 'All' },
]

// Fewer Limited games than this and a rating has barely moved from 1500
export const PROVISIONAL_GAMES = 10

const PODIUM = [
  { label: '1st', text: 'text-secondary', border: 'border-t-secondary', ring: 'w-20 h-20 sm:w-24 sm:h-24', rating: 'text-4xl' },
  { label: '2nd', text: 'text-gray-300', border: 'border-t-gray-300', ring: 'w-16 h-16 sm:w-20 sm:h-20', rating: 'text-3xl' },
  { label: '3rd', text: 'text-amber-600', border: 'border-t-amber-600', ring: 'w-16 h-16 sm:w-20 sm:h-20', rating: 'text-3xl' },
]

const ELEMENT_DOT = { Air: 'bg-slate-200', Earth: 'bg-amber-700', Fire: 'bg-red-500', Water: 'bg-blue-500' }

/**
 * The background picture for a run: its Avatar's art, or for Spellslinger
 * runs (``art_image`` set by the API) the deck's costliest spell.
 */
export function runArtUrl(art, avatarFiles, width = 800) {
  if (!art) return null
  if (art.art_image) return cardImageUrl(art.art_image)
  const file = art.avatar ? getAvatarImagePath(art.avatar, avatarFiles) : null
  if (file) return sizedImage(`/avatar-images/${file}`, width)
  // Avatars with no art of their own (Lavamancer, newer sets): the Avatar card
  return art.avatar_image ? cardImageUrl(art.avatar_image) : null
}

function TrophyIcon({ className = 'w-3.5 h-3.5' }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
      <path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0V4z" />
      <path d="M17 5h3v2a3 3 0 0 1-3 3M7 5H4v2a3 3 0 0 0 3 3" />
    </svg>
  )
}

function Record({ wins = 0, losses = 0 }) {
  return (
    <span className="whitespace-nowrap">
      <span className="text-accent-green">{wins}</span>
      <span className="text-text-muted">-</span>
      <span className={losses ? 'text-accent-red' : 'text-text-muted'}>{losses}</span>
    </span>
  )
}

const winPct = (w = 0, l = 0) => (w + l > 0 ? (w / (w + l)) * 100 : 0)

export function StatBox({ label, value }) {
  return (
    <div className="bg-bg-surface border border-border rounded-soft p-3 text-center">
      <div className="text-lg font-display text-secondary">{value}</div>
      <div className="text-xs text-text-muted">{label}</div>
    </div>
  )
}

/** One slim strip of the Limited totals (players, runs, matches, trophies). */
export function LimitedStats({ stats, className = 'mb-6' }) {
  if (!stats?.unique_players) return null
  const items = [
    [stats.unique_players, 'Players'],
    [stats.total_runs, 'Runs completed'],
    [stats.total_matches, 'Matches played'],
    [stats.trophy_runs, 'Trophy runs'],
  ]
  return (
    <div className={`grid grid-cols-2 sm:grid-cols-4 bg-bg-surface border border-border rounded-soft overflow-hidden ${className}`}>
      {items.map(([value, label], i) => (
        <div
          key={label}
          className={`px-4 py-3 flex items-baseline gap-2 ${i % 2 ? 'border-l border-border' : ''} ${i > 1 ? 'border-t sm:border-t-0 border-border' : ''} ${i === 2 ? 'sm:border-l' : ''}`}
        >
          <span className="text-2xl font-display text-secondary">{Number(value || 0).toLocaleString()}</span>
          <span className="text-xs sm:text-sm text-text-muted">{label}</span>
        </div>
      ))}
    </div>
  )
}

function PodiumCard({ entry, place, avatarFiles }) {
  const style = PODIUM[place]
  const art = runArtUrl(entry.last_trophy, avatarFiles)
  const artName = entry.last_trophy?.art_card || entry.last_trophy?.avatar
  return (
    <Link
      to={`/player/${entry.id}`}
      data-testid={`podium-${place + 1}`}
      className={`relative overflow-hidden rounded-xl border border-border border-t-4 ${style.border} bg-bg-surface hover:border-secondary/60 transition-colors ${place === 0 ? 'sm:order-2 sm:pt-6' : place === 1 ? 'sm:order-1' : 'sm:order-3'}`}
    >
      {art && (
        <img
          src={art}
          alt=""
          title={artName ? `${entry.last_trophy?.from_trophy === false ? 'Latest run' : 'Last trophy run'}: ${artName}` : undefined}
          className="absolute inset-0 w-full h-full object-cover object-[50%_25%] opacity-45"
        />
      )}
      <span aria-hidden="true" className="absolute inset-0 bg-gradient-to-t from-bg-base via-bg-base/80 to-bg-base/30" />
      <span className="relative flex flex-col items-center gap-2 px-4 pt-5 pb-5 text-center">
        <span className={`text-xs font-bold uppercase tracking-[0.14em] ${style.text}`}>{style.label}</span>
        <RingedPicture playerId={entry.id} name={entry.name} className={style.ring} large eager />
        <span className="text-base sm:text-lg font-bold text-white break-all">{entry.name}</span>
        <span className={`font-display leading-none ${style.rating} ${style.text}`}>{entry.elo}</span>
        <span className="flex flex-wrap justify-center items-center gap-x-4 gap-y-1 text-sm text-text-muted">
          <Record wins={entry.wins} losses={entry.losses} />
          <span>{winPct(entry.wins, entry.losses).toFixed(1)}%</span>
          {entry.trophies != null && (
            <span className="flex items-center gap-1" title="Trophy runs">
              <TrophyIcon className="w-3.5 h-3.5 text-secondary" />
              {entry.trophies}
            </span>
          )}
        </span>
      </span>
    </Link>
  )
}

export function LimitedLeaderboardTable({ data }) {
  const navigate = useNavigate()
  const avatarFiles = useAvatarImageFiles()
  const [showCount, setShowCount] = useState(16)
  const [hideProvisional, setHideProvisional] = useState(false)

  if (!data.length) {
    return <p className="text-text-muted text-center py-8">No data available.</p>
  }

  const games = (e) => (e.wins || 0) + (e.losses || 0)
  const field = hideProvisional ? data.filter((e) => games(e) >= PROVISIONAL_GAMES) : data
  const visible = field.slice(0, showCount === Infinity ? field.length : showCount)
  const podium = visible.slice(0, 3)
  const rest = visible.slice(3)
  const hasTrophies = data.some((e) => e.trophies != null)

  return (
    <div>
      {podium.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 sm:items-end mb-8">
          {podium.map((entry, i) => (
            <PodiumCard key={entry.id} entry={entry} place={i} avatarFiles={avatarFiles} />
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
        <h3 className="text-xl font-display text-white">Rankings</h3>
        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="How many players to show" className="flex gap-1.5">
            {SHOW_OPTIONS.map(({ value, label }) => (
              <button
                key={label}
                type="button"
                aria-pressed={showCount === value}
                onClick={() => setShowCount(value)}
                className={`text-xs sm:text-sm px-3 py-1.5 rounded-full border transition-colors ${
                  showCount === value
                    ? 'bg-bg-elevated border-text-muted text-white'
                    : 'border-border text-text-muted hover:text-white'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-1.5 text-xs sm:text-sm text-text-muted ml-1">
            <input
              type="checkbox"
              checked={hideProvisional}
              onChange={(e) => setHideProvisional(e.target.checked)}
            />
            Hide provisional
          </label>
        </div>
      </div>

      {rest.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-border">
              <tr>
                <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider w-10">#</th>
                <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider">Player</th>
                <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider">Rating</th>
                <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider hidden md:table-cell w-[26%]">Record</th>
                <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider hidden sm:table-cell">Win %</th>
                {hasTrophies && (
                  <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider">
                    <span className="hidden sm:inline">Trophies</span>
                    <span className="sm:hidden inline-flex"><TrophyIcon /><span className="sr-only">Trophies</span></span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rest.map((entry, index) => {
                const pct = winPct(entry.wins, entry.losses)
                const provisional = games(entry) < PROVISIONAL_GAMES
                const elements = entry.last_trophy?.elements || []
                return (
                  <tr
                    key={entry.id}
                    className="hover:bg-bg-elevated transition-colors cursor-pointer"
                    onClick={rowLink(navigate, `/player/${entry.id}`)}
                    data-track-label="Leaderboard row"
                  >
                    <td className="px-3 py-2.5 text-sm text-text-muted font-semibold">{index + 4}</td>
                    <td className="px-3 py-2.5">
                      <div className="flex items-center gap-3 min-w-0">
                        <RingedPicture playerId={entry.id} name={entry.name} className="w-9 h-9" />
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                            <Link
                              to={`/player/${entry.id}`}
                              className="text-sm font-semibold hover:text-primary transition-colors break-all"
                            >
                              {entry.name}
                            </Link>
                            {provisional && (
                              <span
                                title={`Fewer than ${PROVISIONAL_GAMES} Limited games`}
                                className="text-[11px] leading-4 px-2 rounded-full border border-amber-500/40 text-amber-400"
                              >
                                Provisional
                              </span>
                            )}
                          </div>
                          {elements.length > 0 && (
                            <div className="flex items-center gap-2 mt-0.5 text-[11px] text-text-muted" title="Last trophy run deck">
                              {elements.map((el) => (
                                <span key={el} className="flex items-center gap-1">
                                  <span className={`w-1.5 h-1.5 rounded-full ${ELEMENT_DOT[el] || 'bg-gray-500'}`} />
                                  {el}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right font-bold">{entry.elo}</td>
                    <td className="px-3 py-2.5 hidden md:table-cell">
                      <div className="flex items-center gap-3">
                        <div className="flex-1 h-1.5 rounded-full bg-red-900/50 overflow-hidden" aria-hidden="true">
                          <div className="h-full bg-accent-green" style={{ width: `${pct}%` }} />
                        </div>
                        <span className="text-sm min-w-[56px]"><Record wins={entry.wins} losses={entry.losses} /></span>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-sm text-right hidden sm:table-cell">
                      {pct.toFixed(1)}%
                      <span className="md:hidden block text-xs"><Record wins={entry.wins} losses={entry.losses} /></span>
                    </td>
                    {hasTrophies && (
                      <td className="px-3 py-2.5 text-sm text-right">
                        <span className="inline-flex items-center gap-1">
                          <TrophyIcon className="w-3.5 h-3.5 text-secondary" />
                          {entry.trophies || 0}
                        </span>
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

const RUN_FILTERS = [
  { key: 'all', label: 'All' },
  { key: '4-0', label: 'Perfect 4-0' },
  { key: '4-1', label: '4-1' },
  { key: '4-2', label: '4-2' },
]

function TrophyRunCard({ run, avatarFiles }) {
  const perfect = run.wins === 4 && run.losses === 0
  const art = runArtUrl(run, avatarFiles, 400)
  const elements = run.elements || []
  return (
    <article
      data-testid="trophy-run"
      className={`relative overflow-hidden rounded-xl border bg-bg-surface flex flex-col ${perfect ? 'border-secondary' : 'border-border'}`}
    >
      {art && (
        <img
          src={art}
          alt=""
          loading="lazy"
          title={run.art_card || run.avatar || undefined}
          className="absolute inset-0 w-full h-full object-cover object-[50%_20%] opacity-60"
        />
      )}
      <span aria-hidden="true" className="absolute inset-0 bg-gradient-to-t from-bg-base via-bg-base/75 to-bg-base/10" />
      {elements.length > 0 && (
        <span aria-hidden="true" className="relative flex h-1.5">
          {elements.map((el) => <span key={el} className={`flex-1 ${ELEMENT_DOT[el] || 'bg-gray-500'}`} />)}
        </span>
      )}
      <div className="relative p-4 flex flex-col gap-3 flex-1">
        <div className="flex items-center justify-between gap-2">
          <span className={`text-3xl font-extrabold leading-none ${perfect ? 'text-secondary' : 'text-white'}`}>
            {run.wins}-{run.losses}
          </span>
          {perfect && (
            <span className="text-[11px] font-bold uppercase tracking-wider text-bg-base bg-secondary px-2 py-0.5 rounded-full">Perfect</span>
          )}
        </div>
        <div className="flex gap-1" aria-label={`${run.wins} wins, ${run.losses} losses`}>
          {Array.from({ length: run.wins }, (_, i) => <span key={`w${i}`} className="w-3 h-3 rounded-full bg-accent-green" />)}
          {Array.from({ length: run.losses }, (_, i) => <span key={`l${i}`} className="w-3 h-3 rounded-full bg-accent-red" />)}
        </div>
        <div className="flex items-center gap-2.5 min-w-0 mt-auto">
          <RingedPicture playerId={run.user_id} name={run.user_display_name} className="w-9 h-9" />
          <div className="min-w-0">
            <Link
              to={`/player/${run.user_id}`}
              className="block text-sm font-bold text-white hover:text-primary transition-colors truncate"
            >
              {run.user_display_name}
            </Link>
            {run.avatar && (
              <div className="text-xs text-gray-300 truncate">
                {run.avatar}
                {run.art_card && <span className="text-text-muted"> · {run.art_card}</span>}
              </div>
            )}
          </div>
        </div>
        <div className="flex justify-between text-xs text-text-muted border-t border-white/10 pt-2">
          <span>Started at {run.starting_elo}</span>
          <span>{run.completed_at ? new Date(run.completed_at).toLocaleDateString() : '-'}</span>
        </div>
        {run.deck_url ? (
          <a
            href={run.deck_url}
            target="_blank"
            rel="noopener noreferrer"
            className="block text-center text-sm font-bold border border-white/20 rounded-lg py-2 text-white hover:border-secondary hover:text-secondary transition-colors bg-bg-base/40"
          >
            View Deck
          </a>
        ) : null}
      </div>
    </article>
  )
}

export function TrophyRuns({ runs }) {
  const avatarFiles = useAvatarImageFiles()
  const [filter, setFilter] = useState('all')
  if (!runs?.length) return null
  const shown = filter === 'all' ? runs : runs.filter((r) => `${r.wins}-${r.losses}` === filter)

  return (
    <section className="mt-10 mb-8">
      <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
        <div>
          <h2 className="text-2xl font-display text-secondary">Trophy Runs</h2>
          <p className="text-sm text-text-muted">Arena runs that reached 4 wins. Gold marks a perfect 4-0.</p>
        </div>
        <div role="group" aria-label="Filter trophy runs" className="flex flex-wrap gap-1.5">
          {RUN_FILTERS.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              aria-pressed={filter === key}
              onClick={() => setFilter(key)}
              className={`text-xs sm:text-sm font-semibold px-3 py-1.5 rounded-full border transition-colors ${
                filter === key ? 'bg-secondary border-secondary text-bg-base' : 'border-border text-text-muted hover:text-white'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {shown.length ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {shown.map((run) => <TrophyRunCard key={run.run_id} run={run} avatarFiles={avatarFiles} />)}
        </div>
      ) : (
        <p className="text-sm text-text-muted py-6 text-center">No {filter} runs in the latest {runs.length}.</p>
      )}
    </section>
  )
}
