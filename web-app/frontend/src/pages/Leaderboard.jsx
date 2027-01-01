import { useState, useEffect, useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import LeaderboardTable from '@/components/leaderboard/LeaderboardTable'
import { DECAY_RULE } from '@/components/common/DecayTag'
import { LimitedStats, TrophyRuns, LimitedLeaderboardTable } from '@/components/leaderboard/LimitedLeaderboardContent'
import { PreconLadder, preconSeasonText } from '@/components/leaderboard/PreconLadderContent'
import Spinner from '@/components/ui/Spinner'
import LifetimeAvatarLeaderboard from '@/components/leaderboard/LifetimeAvatarLeaderboard'
import { useOptionalAuth } from '@/context/AuthContext'
import useLifetimeAvatarPilot from '@/hooks/useLifetimeAvatarPilot'
import { getAvatarImageFiles } from '@/api/cards'
import {
  getCombinedLeaderboard,
  getLimitedLeaderboard,
  getEvents,
  getArchivedLeaderboard,
  getPreconStandings,
  getLifetimeAvatarLeaderboards,
} from '@/api/leaderboard'
import usePageTitle from '@/hooks/usePageTitle'
import { isNum } from '@/utils/provisional'

// The page shows one board at a time, picked from the sidebar (a select on
// phones). The pick lives in the URL (?board=...) so a board can be linked.
const CURRENT = 'current'
const LIFETIME = 'lifetime'
const LIMITED = 'limited'
const LIFETIME_AVATARS = 'lifetime-avatars'
const eventKey = (eventId) => `event:${eventId}`
const preconKey = (seasonId) => `precon:${seasonId}`

function formatDate(value) {
  return value ? new Date(value).toLocaleDateString() : 'N/A'
}

function formatDateRange(start, end) {
  return `${formatDate(start)} - ${formatDate(end)}`
}

function plural(count, word, words = `${word}s`) {
  return `${count} ${count === 1 ? word : words}`
}

// ── ELO Distribution helpers ──────────────────────────────────

function calculateDistribution(elos, startValue, bandSize) {
  if (!elos.length) return []
  const maxElo = Math.max(...elos)
  const bands = []
  for (let lower = startValue; lower <= maxElo + bandSize; lower += bandSize) {
    const upper = lower + bandSize - 1
    const count = elos.filter((e) => e >= lower && e <= upper).length
    bands.push({ range: `${lower}-${upper}`, count, percentage: ((count / elos.length) * 100).toFixed(2) })
  }
  return bands.filter((b) => b.count > 0 || parseInt(b.range) <= 1600).reverse()
}

const GROUPING_OPTIONS = [
  { value: '100-standard', label: '100pt (1100, 1200, ...)', start: 1100, size: 100 },
  { value: '100-offset', label: '100pt offset (1050, 1150, ...)', start: 1050, size: 100 },
  { value: '50-standard', label: '50pt (1100, 1150, ...)', start: 1100, size: 50 },
  { value: 'custom', label: 'Custom' },
]

function EloDistribution({ elos }) {
  const [grouping, setGrouping] = useState('100-standard')
  const [customStart, setCustomStart] = useState(1100)
  const [customSize, setCustomSize] = useState(100)

  const preset = GROUPING_OPTIONS.find((o) => o.value === grouping)
  const start = grouping === 'custom' ? customStart : preset.start
  const size = grouping === 'custom' ? customSize : preset.size
  const bands = calculateDistribution(elos, start, size)

  return (
    <section className="mt-8">
      <h3 className="text-lg font-display text-secondary mb-2">Rating Distribution</h3>
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <label className="text-sm text-text-muted">Grouping:</label>
        <select
          value={grouping}
          onChange={(e) => setGrouping(e.target.value)}
          className="bg-bg-surface border border-border rounded px-2 py-1 text-sm"
        >
          {GROUPING_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
        {grouping === 'custom' && (
          <div className="flex items-center gap-2">
            <label className="text-sm text-text-muted">Start:</label>
            <input type="number" value={customStart} onChange={(e) => setCustomStart(Number(e.target.value))} step={50} min={1000} max={2000} className="bg-bg-surface border border-border rounded px-2 py-1 text-sm w-20" />
            <label className="text-sm text-text-muted">Size:</label>
            <input type="number" value={customSize} onChange={(e) => setCustomSize(Number(e.target.value))} step={25} min={25} max={500} className="bg-bg-surface border border-border rounded px-2 py-1 text-sm w-20" />
          </div>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="border-b border-border">
            <tr>
              <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase">Rating Range</th>
              <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase">Players (of {elos.length})</th>
              <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase">% of players</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {bands.map((b) => (
              <tr key={b.range} className="hover:bg-bg-elevated transition-colors">
                <td className="px-3 py-2 text-sm">{b.range}</td>
                <td className="px-3 py-2 text-sm">{b.count}</td>
                <td className="px-3 py-2 text-sm">{b.percentage}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

// ── Board navigation ──────────────────────────────────────────

function BoardNav({ groups, selected, onSelect }) {
  return (
    <>
      {/* Phones: one picker */}
      <div className="lg:hidden mb-6">
        <label htmlFor="board-select" className="sr-only">Leaderboard</label>
        <select
          id="board-select"
          value={selected}
          onChange={(e) => onSelect(e.target.value)}
          className="w-full bg-bg-surface border border-border rounded px-3 py-2 text-sm"
        >
          {groups.map((group) => (
            <optgroup key={group.label} label={group.label}>
              {group.items.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.title}{item.meta ? ` · ${item.meta}` : ''}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </div>

      {/* Desktop: sidebar */}
      <nav aria-label="Leaderboards" className="hidden lg:flex flex-col gap-6 w-72 shrink-0">
        {groups.map((group) => (
          <div key={group.label}>
            <div className="text-[10px] uppercase tracking-wider text-text-muted mb-2 px-1">{group.label}</div>
            <div className="flex flex-col gap-2">
              {group.items.map((item) => {
                const active = item.key === selected
                return (
                  <button
                    type="button"
                    key={item.key}
                    aria-current={active ? 'true' : undefined}
                    onClick={() => onSelect(item.key)}
                    className={`text-left rounded-soft border px-4 py-3 transition-colors ${
                      active ? 'bg-bg-elevated border-primary' : 'bg-bg-surface border-border hover:border-primary/50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold">{item.title}</span>
                      {item.badge && (
                        <span className="text-[10px] uppercase tracking-wide px-1.5 py-0.5 rounded bg-green-900/30 text-green-400">{item.badge}</span>
                      )}
                    </div>
                    {item.meta && <div className="text-xs text-text-muted mt-0.5">{item.meta}</div>}
                    {item.detail && <div className="text-xs text-text-muted">{item.detail}</div>}
                    {item.champion && (
                      <div className="text-xs text-yellow-300 mt-1 inline-flex items-center gap-1.5">
                        <span className="w-2 h-2 rounded-full bg-yellow-300" aria-hidden="true" />
                        {item.champion}
                      </div>
                    )}
                  </button>
                )
              })}
            </div>
          </div>
        ))}
      </nav>
    </>
  )
}

function BoardHeader({ title, meta, badge, children }) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 mb-4">
      <h2 className="text-xl font-display text-secondary">{title}</h2>
      {badge && (
        <span className="self-center text-[10px] uppercase tracking-wide px-1.5 py-0.5 rounded bg-green-900/30 text-green-400">{badge}</span>
      )}
      {meta && <span className="text-sm text-text-muted">{meta}</span>}
      {children}
    </div>
  )
}

// ── Boards ────────────────────────────────────────────────────

function CurrentEventBoard({ eventData }) {
  const info = eventData?.info
  const rows = eventData?.leaderboard || []
  if (!info) {
    return (
      <section>
        <BoardHeader title="No Active Event" meta="Rating tracking is paused between events" />
        <p className="text-text-muted text-center py-8">The next event's standings will appear here once it starts.</p>
      </section>
    )
  }
  const players = new Set(rows.map((p) => p.id || p.user_id)).size
  const matches = rows.reduce((n, p) => n + (p.wins || 0), 0)
  return (
    <section>
      <BoardHeader
        title={info.event_name}
        badge="Live"
        meta={`Started ${formatDate(info.start_date)} · ${plural(players, 'player')} · ${plural(matches, 'match', 'matches')}`}
      />
      {rows.length > 0 ? (
        <LeaderboardTable
          data={rows}
          columns="event"
          topCutMinGames={eventData?.top_cut_min_games || 0}
        />
      ) : (
        <p className="text-text-muted text-center py-8">No matches played yet</p>
      )}
      {rows.some((r) => r.decay > 0 || r.decay_in_days > 0) && (
        <p className="mt-2 text-xs text-text-muted" data-testid="decay-note">
          <span className="text-amber-400">-N idle</span>: {DECAY_RULE}
        </p>
      )}
    </section>
  )
}

function LifetimeBoard({ lifetimeData, elos }) {
  return (
    <section>
      <BoardHeader title="Lifetime Rating Leaderboard" meta="Cumulative rankings across all events" />
      <LeaderboardTable data={lifetimeData} columns="lifetime" />
      <EloDistribution elos={elos} />
    </section>
  )
}

// Lifetime Avatar ratings (behind the lifetime_avatar_ratings pilot): loads
// when picked, not with the rest of the page
function LifetimeAvatarBoard() {
  const auth = useOptionalAuth()
  const [data, setData] = useState(null)
  const [files, setFiles] = useState([])
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let cancelled = false
    getLifetimeAvatarLeaderboards()
      .then((d) => { if (!cancelled) setData(d) })
      .catch(() => { if (!cancelled) setFailed(true) })
    getAvatarImageFiles()
      .then((f) => { if (!cancelled) setFiles(f || []) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])
  return (
    <section>
      <BoardHeader title="Lifetime Avatar Ratings" meta="The best pilots of every avatar across seasons" />
      {failed ? (
        <p className="text-text-muted text-center py-8">Couldn't load lifetime Avatar ratings.</p>
      ) : data ? (
        <LifetimeAvatarLeaderboard data={data} avatarImageFiles={files} userId={auth?.user?.user_id ?? null} />
      ) : (
        <Spinner className="py-12" />
      )}
    </section>
  )
}

function LimitedBoard({ limitedData }) {
  const leaderboard = limitedData.leaderboard || limitedData
  const trophyRuns = limitedData.trophy_runs || []
  const stats = limitedData.stats || {}
  return (
    <section>
      <BoardHeader title="Limited Format Leaderboard" meta="Arena draft rankings - lifetime rating">
        <Link to="/elo/limited" className="text-sm text-primary hover:text-primary-light transition-colors">Full limited page</Link>
      </BoardHeader>
      <LimitedStats stats={stats} className="mb-6" />
      <LimitedLeaderboardTable data={Array.isArray(leaderboard) ? leaderboard : []} />
      <TrophyRuns runs={trophyRuns} />
    </section>
  )
}

function PreconSeasonBoard({ season }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(false)
  const seasonId = season.season_id

  useEffect(() => {
    let active = true
    setData(null)
    setError(false)
    getPreconStandings(seasonId)
      .then((d) => { if (active) setData(d) })
      .catch(() => { if (active) setError(true) })
    return () => { active = false }
  }, [seasonId])

  return (
    <section>
      <BoardHeader title={season.name} meta={`Lavamancer vs Frostmage · ${preconSeasonText(season)}`} />
      {!data && !error && <Spinner className="py-8" />}
      {error && <p className="text-text-muted text-center py-8">Couldn't load this precon ladder.</p>}
      {data && <PreconLadder data={data} />}
    </section>
  )
}

function ArchivedEventBoard({ event }) {
  const [archivedData, setArchivedData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const eventId = event.event_id

  useEffect(() => {
    let active = true
    setLoading(true)
    setError(false)
    setArchivedData(null)
    getArchivedLeaderboard(eventId)
      .then((data) => { if (active) setArchivedData(data) })
      .catch(() => { if (active) setError(true) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [eventId])

  const info = archivedData?.event_info || event
  const rows = archivedData?.leaderboard || []
  const totalMatches = archivedData?.total_matches || 0
  const meta = [formatDateRange(info.start_date, info.end_date)]
  if (archivedData) {
    meta.push(plural(rows.length, 'player'))
    if (totalMatches > 0) meta.push(plural(totalMatches, 'match', 'matches'))
  }

  return (
    <section>
      <BoardHeader title={info.event_name} meta={meta.join(' · ')} />
      {loading && <Spinner className="py-8" />}
      {error && !loading && (
        <p className="text-text-muted text-center py-8">Couldn't load standings for this event.</p>
      )}
      {archivedData && !loading && (
        rows.length > 0 ? (
          <LeaderboardTable data={rows} columns="event" eloLabel={info.value_label || 'Event Rating'} />
        ) : (
          <p className="text-text-muted text-center py-8">No standings were archived for this event.</p>
        )
      )}
    </section>
  )
}

// ── Main Leaderboard Page ─────────────────────────────────────

function pastEventSummary(ev) {
  const parts = []
  if (ev.players != null) parts.push(plural(ev.players, 'player'))
  if (ev.matches != null) parts.push(plural(ev.matches, 'match', 'matches'))
  if (ev.value_label === 'Wins' || String(ev.event_id).startsWith('season_')) parts.push('ranked by wins')
  return parts.join(' · ')
}

export default function Leaderboard() {
  usePageTitle('Rating Leaderboards')
  const [searchParams, setSearchParams] = useSearchParams()
  const [lifetimeData, setLifetimeData] = useState([])
  const [eloValues, setEloValues] = useState([])
  const [eventData, setEventData] = useState(null)
  const [limitedData, setLimitedData] = useState(null)
  const [pastEvents, setPastEvents] = useState([])
  const [preconSeasons, setPreconSeasons] = useState([])
  const [loading, setLoading] = useState(true)
  const lifetimeAvatarPilot = useLifetimeAvatarPilot()

  useEffect(() => {
    const fetchAll = async () => {
      const [combined, limited, events, precon] = await Promise.allSettled([
        getCombinedLeaderboard(),
        getLimitedLeaderboard(),
        getEvents(),
        getPreconStandings(),
      ])
      if (precon.status === 'fulfilled') setPreconSeasons(precon.value.seasons || [])
      if (combined.status === 'fulfilled') {
        const data = combined.value
        setLifetimeData(data.lifetime || [])
        setEloValues(data.elos || (data.lifetime || []).map((p) => p.elo))
        setEventData(data.event || null)
      }
      if (limited.status === 'fulfilled') setLimitedData(limited.value)
      else setLimitedData(null)
      if (events.status === 'fulfilled') {
        setPastEvents((events.value.events || []).filter((e) => !e.is_active))
      }
    }
    fetchAll().finally(() => setLoading(false))
  }, [])

  // Provisional players have no rating (null): keep them out of the distribution
  const elos = (eloValues.length > 0 ? eloValues : lifetimeData.map((p) => p.elo)).filter(isNum)
  const eventInfo = eventData?.info
  const eventLeaderboard = eventData?.leaderboard || []

  const groups = useMemo(() => {
    const result = []
    if (eventInfo) {
      const players = new Set(eventLeaderboard.map((p) => p.id || p.user_id)).size
      const matches = eventLeaderboard.reduce((n, p) => n + (p.wins || 0), 0)
      result.push({
        label: 'Now',
        items: [{
          key: CURRENT,
          title: eventInfo.event_name,
          badge: 'Live',
          meta: `Started ${formatDate(eventInfo.start_date)}`,
          detail: `${plural(players, 'player')} · ${plural(matches, 'match', 'matches')}`,
        }],
      })
    } else {
      result.push({
        label: 'Now',
        items: [{ key: CURRENT, title: 'No active event', meta: 'Rating tracking is paused between events' }],
      })
    }
    const allTime = [{ key: LIFETIME, title: 'Lifetime Rating', meta: `${plural(lifetimeData.length, 'player')} · every event` }]
    if (lifetimeAvatarPilot) {
      allTime.push({ key: LIFETIME_AVATARS, title: 'Lifetime Avatar ratings', meta: 'Each player on each avatar' })
    }
    if (limitedData) {
      const stats = limitedData.stats || {}
      allTime.push({
        key: LIMITED,
        title: 'Limited format',
        meta: stats.unique_players ? `Arena draft · ${plural(stats.unique_players, 'player')}` : 'Arena draft',
      })
    }
    result.push({ label: 'All time', items: allTime })
    if (preconSeasons.length > 0) {
      result.push({
        label: 'LM / FM precon ladder',
        items: preconSeasons.map((season) => ({
          key: preconKey(season.season_id),
          title: season.name,
          badge: season.is_open ? 'Live' : undefined,
          meta: preconSeasonText(season),
        })),
      })
    }
    if (pastEvents.length > 0) {
      result.push({
        label: 'Past events',
        items: pastEvents.map((ev) => ({
          key: eventKey(ev.event_id),
          title: ev.event_name,
          meta: formatDateRange(ev.start_date, ev.end_date),
          detail: pastEventSummary(ev),
          champion: ev.champion,
        })),
      })
    }
    return result
  }, [eventInfo, eventLeaderboard, lifetimeData, limitedData, pastEvents, preconSeasons, lifetimeAvatarPilot])

  const keys = useMemo(() => groups.flatMap((g) => g.items.map((i) => i.key)), [groups])
  const requested = searchParams.get('board') || CURRENT
  const selected = keys.includes(requested) ? requested : CURRENT

  const selectBoard = (key) => {
    const next = new URLSearchParams(searchParams)
    if (key === CURRENT) next.delete('board')
    else next.set('board', key)
    setSearchParams(next)
  }

  if (loading) return <Spinner className="py-20" />

  const selectedPrecon = selected.startsWith('precon:')
    ? preconSeasons.find((season) => preconKey(season.season_id) === selected)
    : null
  const selectedEvent = selected.startsWith('event:')
    ? pastEvents.find((ev) => eventKey(ev.event_id) === selected)
    : null

  return (
    <div>
      <section className="mb-6">
        <h1 className="text-2xl font-display text-secondary">Rating Leaderboards</h1>
        <p className="text-sm text-text-muted">Track player rankings across events</p>
      </section>

      <div className="lg:flex lg:gap-8 lg:items-start">
        <BoardNav groups={groups} selected={selected} onSelect={selectBoard} />
        <div className="flex-1 min-w-0">
          {selected === CURRENT && <CurrentEventBoard eventData={eventData} />}
          {selected === LIFETIME && <LifetimeBoard lifetimeData={lifetimeData} elos={elos} />}
          {selected === LIFETIME_AVATARS && <LifetimeAvatarBoard />}
          {selected === LIMITED && limitedData && <LimitedBoard limitedData={limitedData} />}
          {selectedEvent && <ArchivedEventBoard key={selectedEvent.event_id} event={selectedEvent} />}
          {selectedPrecon && <PreconSeasonBoard key={selectedPrecon.season_id} season={selectedPrecon} />}
        </div>
      </div>
    </div>
  )
}
