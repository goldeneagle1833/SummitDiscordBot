import { useState, useEffect, useMemo } from 'react'
import { get } from '@/api/client'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'
import { isNum } from '@/utils/provisional'
import CardPickList from '@/components/stats/CardPickList'
import ActivityHeatmap, { localActivityGrid, localNow, localZoneName } from '@/components/stats/ActivityHeatmap'
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from 'recharts'

function StatCard({ title, children }) {
  return (
    <div className="bg-bg-surface border border-border rounded-lg p-4">
      <h3 className="text-base font-semibold text-text-primary mb-3">{title}</h3>
      {children}
    </div>
  )
}

/** The logged-in player's own spot, pinned at the top of a tile. */
function YouRow({ me, children, empty = 'Not on this board yet' }) {
  if (me === undefined) return null // logged out
  return (
    <div className="flex items-center gap-3 mb-3 px-3 py-2 rounded-lg border border-secondary/40 bg-secondary/10 text-sm" data-testid="you-row">
      <span className="text-xs font-bold uppercase tracking-wider text-secondary shrink-0">You</span>
      {me ? (
        <>
          {me.rank != null && <span className="text-text-muted shrink-0">#{me.rank}</span>}
          <span className="flex-1 min-w-0 truncate text-text-primary">{children}</span>
        </>
      ) : (
        <span className="flex-1 text-text-muted">{empty}</span>
      )}
    </div>
  )
}

function RankTable({ headers, rows }) {
  if (!rows?.length) return <p className="text-sm text-text-muted text-center py-3">No data.</p>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left">
            <th className="py-1.5 px-2 text-text-muted font-semibold w-8">#</th>
            {headers.map((h) => (
              <th key={h} className="py-1.5 px-2 text-text-muted font-semibold">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-b border-border/50">
              <td className="py-1.5 px-2 text-text-muted">{i + 1}</td>
              {row.map((cell, j) => (
                <td key={j} className="py-1.5 px-2">{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function WinStreaks({ data, me }) {
  const [view, setView] = useState('best')
  if (!data?.best?.length && !data?.active?.length) return null

  return (
    <StatCard title="Win Streaks">
      <div className="inline-flex bg-bg-raised border border-border rounded-lg overflow-hidden mb-3">
        <button onClick={() => setView('best')} className={`px-3 py-1 text-xs font-medium transition-colors ${view === 'best' ? 'bg-secondary text-black' : 'text-text-muted hover:text-text-primary'}`}>
          Best All-Time
        </button>
        <button onClick={() => setView('active')} className={`px-3 py-1 text-xs font-medium transition-colors ${view === 'active' ? 'bg-secondary text-black' : 'text-text-muted hover:text-text-primary'}`}>
          Active Streaks
        </button>
      </div>
      {view === 'best' ? (
        <YouRow me={me && me.win_streak_best} empty="No 3+ win streak yet">
          Best <span className="font-semibold">{me?.win_streak_best?.best_streak}</span>
          {me?.win_streak_best?.current_streak > 0 && <span className="text-accent-green"> · current {me.win_streak_best.current_streak}</span>}
        </YouRow>
      ) : (
        <YouRow me={me && me.win_streak_active} empty="No active streak">
          <span className="text-accent-green font-semibold">{me?.win_streak_active?.current_streak}</span> wins in a row
        </YouRow>
      )}
      {view === 'best' ? (
        <RankTable
          headers={['Player', 'Best', 'Current']}
          rows={(data.best || []).map((p) => [
            p.name,
            <span key="b" className="font-medium">{p.best_streak}</span>,
            p.current_streak > 0 ? <span key="c" className="text-accent-green">{p.current_streak}</span> : '-',
          ])}
        />
      ) : (
        <RankTable
          headers={['Player', 'Streak']}
          rows={(data.active || []).map((p) => [
            p.name,
            <span key="s" className="text-accent-green font-medium">{p.current_streak}</span>,
          ])}
        />
      )}
    </StatCard>
  )
}

function MostDiverse({ data, me }) {
  if (!data?.length) return null
  return (
    <StatCard title="Most Diverse">
      <YouRow me={me && me.most_diverse} empty="One Avatar so far">
        <span className="font-semibold">{me?.most_diverse?.unique_avatars}</span> Avatars
      </YouRow>
      <RankTable
        headers={['Player', 'Avatars', 'Used']}
        rows={data.map((p) => [
          p.name,
          <span key="n" className="font-medium">{p.unique_avatars}</span>,
          <span key="a" className="text-xs text-text-muted">{(p.avatars || []).join(', ')}</span>,
        ])}
      />
    </StatCard>
  )
}

function MostActive({ data, me }) {
  if (!data?.length) return null
  const m = me?.most_active
  return (
    <StatCard title="Most Active">
      <YouRow me={me && m} empty="No games yet">
        <span className="font-semibold">{m?.games}</span> games · <span className="text-accent-green">{m?.wins}</span>-<span className="text-accent-red">{m?.losses}</span>
      </YouRow>
      <RankTable
        headers={['Player', 'Games', 'Record']}
        rows={data.map((p) => [
          p.name,
          <span key="g" className="font-medium">{p.games}</span>,
          <span key="r"><span className="text-accent-green">{p.wins}</span>{'-'}<span className="text-accent-red">{p.losses}</span></span>,
        ])}
      />
    </StatCard>
  )
}

function BiggestUpsets({ data: all, me }) {
  // Hidden (provisional) changes are left out
  const data = all?.filter((m) => isNum(m.elo_change))
  if (!data?.length) return null
  const u = me?.biggest_upset && isNum(me.biggest_upset.elo_change) ? me.biggest_upset : null
  return (
    <StatCard title="Biggest Upsets">
      <YouRow me={me && u} empty="No rated win yet">
        Best win <span className="text-accent-green font-semibold">+{u?.elo_change}</span>
      </YouRow>
      <RankTable
        headers={['Player', 'Rating Gained']}
        rows={data.map((m) => [
          m.winner_name,
          <span key="e" className="text-accent-green font-medium">+{m.elo_change}</span>,
        ])}
      />
    </StatCard>
  )
}

function RivalryTable({ rows }) {
  if (!rows?.length) return <p className="text-sm text-text-muted text-center py-3">No data.</p>
  return (
    <RankTable
      headers={['Player', '', 'Player', 'Games', 'H2H']}
      rows={rows.map((p) => [
        p.player1_name,
        <span key="vs" className="text-text-muted">vs</span>,
        p.player2_name,
        <span key="e" className="font-medium">{p.encounters}</span>,
        `${p.p1_wins}-${p.p2_wins}`,
      ])}
    />
  )
}

function NemesisPairs({ data, me }) {
  const [view, setView] = useState('top')
  // Support old format (array) and new format (object with categories)
  const isLegacy = Array.isArray(data)
  if (isLegacy && !data?.length) return null
  if (!isLegacy && !data?.top?.length) return null

  if (isLegacy) {
    return (
      <StatCard title="Rivalries">
        <RivalryTable rows={data} />
      </StatCard>
    )
  }

  const tabs = [
    { key: 'top', label: 'Top Rivals' },
    { key: 'closest', label: 'Closest' },
    { key: 'lopsided', label: 'Lopsided' },
  ]

  const r = me?.rival
  return (
    <StatCard title="Rivalries">
      <YouRow me={me && r} empty="No games yet">
        Most played: <span className="font-semibold">{r?.opponent_name}</span> · {r?.encounters} games · {r?.wins}-{r?.losses}
      </YouRow>
      <div className="inline-flex bg-bg-raised border border-border rounded-lg overflow-hidden mb-3">
        {tabs.map((t) => (
          <button key={t.key} onClick={() => setView(t.key)} className={`px-3 py-1 text-xs font-medium transition-colors ${view === t.key ? 'bg-secondary text-black' : 'text-text-muted hover:text-text-primary'}`}>
            {t.label}
          </button>
        ))}
      </div>
      <RivalryTable rows={data[view] || []} />
      {data.random && (
        <div className="mt-4 pt-3 border-t border-border">
          <p className="text-xs text-text-muted mb-2">Random Rivalry of the Day</p>
          <div className="flex items-center justify-between bg-bg-raised rounded-lg px-3 py-2 text-sm">
            <span>{data.random.player1_name}</span>
            <span className="text-text-muted mx-2">vs</span>
            <span>{data.random.player2_name}</span>
            <span className="text-text-muted mx-2">|</span>
            <span className="font-medium">{data.random.encounters} games</span>
            <span className="text-text-muted mx-2">|</span>
            <span>{data.random.p1_wins}-{data.random.p2_wins}</span>
          </div>
        </div>
      )}
    </StatCard>
  )
}

function MatchDuration({ data, me }) {
  if (!data) return null
  const d = me?.match_duration
  return (
    <StatCard title="Match Duration">
      <YouRow me={me && d} empty="No timed games yet">
        Your average <span className="font-semibold">{d?.average_minutes} min</span> over {d?.total_with_data} games
      </YouRow>
      <div className="text-center py-2">
        <div className="text-3xl font-display text-secondary">{data.average_minutes} min</div>
        <div className="text-xs text-text-muted mb-4">Average match time</div>
        <div className="grid grid-cols-3 gap-4">
          <div>
            <div className="text-lg font-semibold text-text-primary">{data.fastest_minutes} min</div>
            <div className="text-xs text-text-muted">Fastest</div>
          </div>
          <div>
            <div className="text-lg font-semibold text-text-primary">{data.longest_minutes} min</div>
            <div className="text-xs text-text-muted">Longest</div>
          </div>
          <div>
            <div className="text-lg font-semibold text-text-primary">{data.total_with_data}</div>
            <div className="text-xs text-text-muted">Matches</div>
          </div>
        </div>
      </div>
    </StatCard>
  )
}

function MostImproved({ data: all, me }) {
  const data = all?.filter((p) => isNum(p.elo_change))
  if (!data?.length) return null
  const m = me?.most_improved && isNum(me.most_improved.elo_change) ? me.most_improved : null
  return (
    <StatCard title={<>Most Improved <span className="text-xs text-text-muted font-normal">Last 7 Days</span></>}>
      <YouRow me={me && m} empty="No rating gained this week">
        <span className="text-accent-green font-semibold">+{m?.elo_change}</span> this week
      </YouRow>
      <RankTable
        headers={['Player', 'Rating']}
        rows={data.map((p) => [
          p.name,
          <span key="e" className="text-accent-green font-medium">+{p.elo_change}</span>,
        ])}
      />
    </StatCard>
  )
}

function IronmanStreak({ data, me }) {
  if (!data?.length) return null
  return (
    <StatCard title="Ironman Streak">
      <YouRow me={me && me.ironman_streak} empty="No back-to-back days yet">
        <span className="font-semibold">{me?.ironman_streak?.consecutive_days}</span> days in a row
      </YouRow>
      <RankTable
        headers={['Player', 'Streak']}
        rows={data.map((p) => [
          p.name,
          <span key="d" className="font-medium">{p.consecutive_days} days</span>,
        ])}
      />
    </StatCard>
  )
}

function fmtDate(d, withYear = true) {
  if (!d) return ''
  const dt = new Date(`${d}T12:00:00`)
  const opts = withYear ? { month: 'short', day: 'numeric', year: 'numeric' } : { month: 'short', day: 'numeric' }
  return isNaN(dt) ? d : dt.toLocaleDateString(undefined, opts)
}

function SnapTile({ label, value, sub }) {
  return (
    <div className="bg-bg-raised border border-border rounded-lg px-3 py-3 min-w-0">
      <div className="text-xs text-text-muted">{label}</div>
      <div className="text-xl font-semibold text-text-primary truncate">{value ?? '-'}</div>
      {sub && <div className="text-xs text-text-muted truncate">{sub}</div>}
    </div>
  )
}

/** Headline numbers for the season/event picked in the filter. */
function SeasonSnapshot({ data, label }) {
  if (!data) return null
  const gf = data.going_first || {}
  return (
    <div className="lg:col-span-2">
      <StatCard title={<>Season Snapshot <span className="text-xs text-text-muted font-normal">{label}</span></>}>
        {gf.win_rate != null && (
          <div className="flex flex-col sm:flex-row sm:items-center gap-3 mb-4">
            <div className="text-center sm:text-left sm:pr-6 sm:border-r border-border">
              <div className="text-3xl font-display text-secondary">{gf.win_rate}%</div>
              <div className="text-xs text-text-muted">Going first win rate</div>
            </div>
            <div className="flex-1">
              <div className="h-2.5 rounded-full bg-white/5 overflow-hidden relative">
                <div className="h-full bg-secondary/70 rounded-full" style={{ width: `${gf.win_rate}%` }} />
                <div className="absolute inset-y-0 left-1/2 w-px bg-text-muted/60" />
              </div>
              <div className="mt-1 text-xs text-text-muted">
                Player going first won {gf.wins.toLocaleString()} of {gf.games.toLocaleString()} games with turn order recorded. 50% would be perfectly even.
              </div>
            </div>
          </div>
        )}
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
          <SnapTile label="Games" value={data.games?.toLocaleString()} sub={data.first_date ? `${fmtDate(data.first_date, false)} - ${fmtDate(data.last_date)}` : null} />
          <SnapTile label="Players" value={data.players?.toLocaleString()} />
          <SnapTile label="Games per day" value={data.games_per_day} />
          <SnapTile label="Most played Avatar" value={data.top_avatar?.name} sub={data.top_avatar ? `${data.top_avatar.games.toLocaleString()} decks` : null} />
          <SnapTile label="Mirror matches" value={data.mirror_rate != null ? `${data.mirror_rate}%` : null} sub="Same Avatar both sides" />
          <SnapTile label="Busiest day" value={data.busiest_day ? fmtDate(data.busiest_day.date) : null} sub={data.busiest_day ? `${data.busiest_day.games} games` : null} />
        </div>
      </StatCard>
    </div>
  )
}

const AXIS = { tick: { fill: 'rgba(255,255,255,0.45)', fontSize: 10 }, tickLine: false, axisLine: false }

function GameTimeTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const p = payload[0].payload
  return (
    <div className="bg-bg-raised border border-border rounded px-2.5 py-1.5 text-xs shadow-lg">
      <div className="font-semibold text-text-primary">{fmtDate(p.date)}</div>
      <div className="text-text-muted">That day: <span className="text-text-primary">{p.average_minutes} min</span> ({p.games} {p.games === 1 ? 'game' : 'games'})</div>
      <div className="text-text-muted">7-day average: <span className="text-secondary">{p.rolling_average_minutes} min</span></div>
    </div>
  )
}

/** Average match length for each calendar day in the picked season/event. */
function GameTimeByDay({ data }) {
  if (!data?.length) return null
  const points = data.map((d) => ({ ...d, label: fmtDate(d.date, false) }))
  const showDots = points.length < 20
  return (
    <div className="lg:col-span-2" data-testid="game-time-by-day">
      <StatCard title="Average Game Time by Day">
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-muted mb-2">
          <span className="flex items-center gap-1.5"><span className="inline-block w-3 h-0.5 bg-white/40" />Each day</span>
          <span className="flex items-center gap-1.5"><span className="inline-block w-3 h-0.5 bg-secondary" />7-day average</span>
        </div>
        <ResponsiveContainer width="100%" height={240}>
          <LineChart data={points} margin={{ top: 5, right: 8, left: -12, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
            <XAxis dataKey="label" {...AXIS} interval="preserveStartEnd" minTickGap={24} />
            <YAxis {...AXIS} unit="m" width={44} allowDecimals={false} domain={[0, 'auto']} />
            <Tooltip content={<GameTimeTooltip />} cursor={{ stroke: 'rgba(255,255,255,0.15)' }} />
            <Line dataKey="average_minutes" stroke="rgba(255,255,255,0.35)" strokeWidth={1.25} dot={showDots ? { r: 2 } : false} isAnimationActive={false} />
            <Line dataKey="rolling_average_minutes" stroke="#ffd700" strokeWidth={2.5} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
        <p className="text-xs text-text-muted mt-2">
          Minutes from pairing to result for ranked games, by day. Games under 4 or over 180 minutes are left out, same as Match Duration.
        </p>
      </StatCard>
    </div>
  )
}

/** Games by day of week and hour, in the visitor's own time zone. */
function PeakActivityHours({ data, label }) {
  const grid = useMemo(() => localActivityGrid(data?.hours), [data])
  if (!data?.total) return null
  const zone = localZoneName()
  const scope = label ? ` for ${label === 'Current season' ? 'the current season' : label}` : ''
  return (
    <div className="lg:col-span-2" data-testid="peak-activity-hours">
      <StatCard title="Peak Activity Hours">
        <p className="text-xs text-text-muted mb-3">
          {data.total.toLocaleString()} games by day of week and hour in your time{zone ? ` (${zone})` : ''}{scope}. The outlined square is now. Scroll sideways on a phone to see every hour.
        </p>
        <ActivityHeatmap data={grid} now={localNow()} />
      </StatCard>
    </div>
  )
}

/** Public Favorite / Least Favorite card picks from profile showcases. Counts only. */
function CardPicks() {
  const [data, setData] = useState(null)
  useEffect(() => {
    get('/api/fun-stats/card-picks').then(setData).catch(() => {})
  }, [])
  if (!data || (!data.favorite_players && !data.least_favorite_players)) return null
  return (
    <section className="space-y-3">
      <div className="text-center">
        <h2 className="text-xl font-display text-secondary">Favorite &amp; Least Favorite Cards</h2>
        <p className="text-xs text-text-muted mt-1">
          From the cards players pick in their profile showcase. Counts only, never who picked what. All time.
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <CardPickList title="Favorite" rows={data.favorite || []} players={data.favorite_players || 0}
          others={data.favorite_others || 0} accent="text-secondary" emptyText="No card picked by more than one player yet." />
        <CardPickList title="Least Favorite" rows={data.least_favorite || []} players={data.least_favorite_players || 0}
          others={data.least_favorite_others || 0} accent="text-red-300" emptyText="No card picked by more than one player yet." />
      </div>
    </section>
  )
}

export default function FunStats() {
  usePageTitle('Fun Stats')
  const [stats, setStats] = useState(null)
  const [filters, setFilters] = useState(null)
  const [eventFilter, setEventFilter] = useState('')
  const [sourceFilter, setSourceFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  useEffect(() => {
    get('/api/fun-stats/filters').then(setFilters).catch(() => {})
  }, [])

  useEffect(() => {
    setLoading(true)
    const params = new URLSearchParams()
    // Blank = the "Current" option, so ask for the running season
    params.set('event', eventFilter || 'current')
    if (sourceFilter) params.set('source', sourceFilter)
    const qs = params.toString()
    get(`/api/fun-stats${qs ? '?' + qs : ''}`)
      .then((d) => { setStats(d.stats); setError(null) })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [eventFilter, sourceFilter])

  const eventLabel = !eventFilter
    ? 'Current season'
    : eventFilter === 'all'
    ? 'All time'
    : (filters?.events?.find((ev) => String(ev.event_id) === String(eventFilter))?.event_name || '')

  return (
    <div className="space-y-6">
      {/* Hero */}
      <div className="text-center py-6">
        <h1 className="text-3xl font-display text-secondary">Fun Stats</h1>
        <p className="text-text-muted mt-1">Community records, rivalries, and bragging rights</p>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-4 justify-center">
        <div className="flex items-center gap-2">
          <label className="text-sm text-text-muted">Event</label>
          <select
            value={eventFilter}
            onChange={(e) => setEventFilter(e.target.value)}
            className="bg-bg-raised border border-border rounded px-3 py-1.5 text-sm"
          >
            <option value="">Current</option>
            {filters?.events?.map((ev) => (
              <option key={ev.event_id} value={ev.event_id}>
                {ev.event_name}{ev.is_active ? ' (Active)' : ''}
              </option>
            ))}
            <option value="all">All Time</option>
          </select>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-sm text-text-muted">Source</label>
          <select
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
            className="bg-bg-raised border border-border rounded px-3 py-1.5 text-sm"
          >
            <option value="">All Sources</option>
            {filters?.sources?.map((src) => (
              <option key={src} value={src}>{src}</option>
            ))}
          </select>
        </div>
      </div>

      {loading && <Spinner className="py-12" />}
      {error && <p className="text-center text-accent-red py-8">{error}</p>}

      {stats && !loading && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <SeasonSnapshot data={stats.season_snapshot} label={eventLabel} />
          <WinStreaks data={stats.win_streaks} me={stats.me} />
          <MostActive data={stats.most_active} me={stats.me} />
          <MatchDuration data={stats.match_duration} me={stats.me} />
          <BiggestUpsets data={stats.biggest_upsets} me={stats.me} />
          <GameTimeByDay data={stats.match_time_by_day} />
          <PeakActivityHours data={stats.activity_hours} label={eventLabel} />
          <NemesisPairs data={stats.nemesis_pairs} me={stats.me} />
          <MostDiverse data={stats.most_diverse} me={stats.me} />
          <MostImproved data={stats.most_improved} me={stats.me} />
          <IronmanStreak data={stats.ironman_streak} me={stats.me} />
        </div>
      )}

      <CardPicks />
    </div>
  )
}
