import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getNoContestSummary } from '@/api/admin'
import Spinner from '@/components/ui/Spinner'
import { parseServerTime } from '@/components/admin/DataExportsSection'

const RANGES = [
  { days: 1, label: 'Today' },
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 0, label: 'All time' },
]

function when(value) {
  const d = parseServerTime(value)
  if (isNaN(d.getTime())) return value || '-'
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

function requeueText(min) {
  if (min == null) return 'no requeue'
  if (min < 1) return 'requeued in under 1 min'
  if (min < 60) return `requeued in ${Math.round(min)} min`
  return `requeued in ${Math.floor(min / 60)} h ${Math.round(min % 60)} min`
}

function Tile({ label, value, color = 'text-secondary' }) {
  return (
    <div className="bg-bg-raised border border-border rounded-lg p-4 text-center">
      <div className={`text-2xl font-bold ${color}`}>{value}</div>
      <div className="text-xs text-text-muted mt-1 leading-tight">{label}</div>
    </div>
  )
}

function PlayerSide({ p }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
      <Link to={`/player/${p.id}`} className="text-secondary hover:underline font-medium">{p.name}</Link>
      {p.avatar && <span className="text-xs text-text-muted">{p.avatar}</span>}
      {p.reported && (
        <span className="text-[11px] font-semibold px-1.5 py-0.5 rounded bg-secondary/15 text-secondary">Reported it</span>
      )}
      <span className={`text-xs ${p.quick_requeue ? 'text-accent-red font-semibold' : 'text-text-muted'}`}>
        {requeueText(p.requeue_minutes)}
      </span>
    </div>
  )
}

/** Mods/admins: PSO no contest games, who reported them and how soon each player queued again. */
export default function NoContestsSection() {
  const [days, setDays] = useState(30)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  useEffect(() => {
    setLoading(true)
    setError(null)
    getNoContestSummary(days)
      .then(setData)
      .catch((e) => setError(e.message || 'Failed to load no contest games'))
      .finally(() => setLoading(false))
  }, [days])

  const quick = data?.quick_requeue_minutes ?? 10

  return (
    <section className="space-y-4" data-testid="no-contests-section">
      <p className="text-xs text-text-muted">
        Games Play Sorcery Online reported as a no contest. They are never rated. A player who reports a
        no contest and queues again within {quick} minutes is shown in red, which can mean they are dodging
        an opponent. &quot;Reported it&quot; shows only when Play Sorcery Online said who reported.
      </p>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Time range">
        {RANGES.map((r) => (
          <button
            key={r.days}
            type="button"
            onClick={() => setDays(r.days)}
            aria-pressed={days === r.days}
            className={`px-3 py-1.5 text-xs rounded-full border transition-colors ${
              days === r.days ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
            }`}
          >
            {r.label}
          </button>
        ))}
      </div>

      {loading && <div className="flex justify-center py-6"><Spinner /></div>}
      {error && <p className="text-sm text-red-400">{error}</p>}

      {!loading && !error && data && (data.total === 0 ? (
        <p className="text-sm text-text-muted">No no contest games in this range.</p>
      ) : (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            <Tile label="No contest games" value={data.total} />
            <Tile label={`With a requeue within ${quick} min`} value={data.quick_requeue_games} color="text-accent-red" />
            <Tile label="Players involved" value={data.players.length} color="text-text-primary" />
          </div>

          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-text-primary">By player</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-text-muted border-b border-border">
                    <th className="py-2 pr-3 font-medium">Player</th>
                    <th className="py-2 px-2 font-medium text-right">No contests</th>
                    <th className="py-2 px-2 font-medium text-right">Reported</th>
                    <th className="py-2 px-2 font-medium text-right">Quick requeues</th>
                    <th className="py-2 pl-2 font-medium text-right hidden sm:table-cell">Opponents</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.players.slice(0, 50).map((p) => (
                    <tr key={p.id}>
                      <td className="py-2 pr-3"><Link to={`/player/${p.id}`} className="text-secondary hover:underline">{p.name}</Link></td>
                      <td className="py-2 px-2 text-right">{p.no_contests}</td>
                      <td className="py-2 px-2 text-right">{p.reported}</td>
                      <td className={`py-2 px-2 text-right ${p.quick_requeues ? 'text-accent-red font-semibold' : ''}`}>{p.quick_requeues}</td>
                      <td className="py-2 pl-2 text-right hidden sm:table-cell">{p.opponents}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-text-primary">Games</h3>
            <ul className="divide-y divide-border/50 border-y border-border/50">
              {data.games.map((g) => (
                <li key={g.id} className="py-2.5 text-sm space-y-1">
                  <div className="flex flex-wrap items-center gap-x-3 text-xs text-text-muted">
                    <span className="font-semibold text-text-primary">{when(g.reported_at)}</span>
                    <span>{g.queue_label}</span>
                    {g.minutes_at_table != null && <span>{Math.round(g.minutes_at_table)} min after pairing</span>}
                    {!g.reporter_known && <span>reporter not sent</span>}
                  </div>
                  {g.players.map((p) => <PlayerSide key={p.id} p={p} />)}
                </li>
              ))}
            </ul>
          </div>
        </>
      ))}
    </section>
  )
}
