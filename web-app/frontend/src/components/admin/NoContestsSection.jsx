import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getNoContestSummary, pickNoContestWinner } from '@/api/admin'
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

/** Admins: pick who won a no contest game; the bot records it like a normal result. */
function WinnerPick({ game, canPick, onPicked }) {
  const [open, setOpen] = useState(false)
  const [choice, setChoice] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const pick = game.winner_pick

  if (pick && pick.status === 'done') {
    return (
      <div className="text-xs text-secondary font-semibold" data-testid="winner-picked">
        Winner: {pick.winner_name}{pick.match_id ? ` · Match #${pick.match_id}` : ''}
        {pick.picked_by && <span className="font-normal text-text-muted"> · picked by {pick.picked_by}</span>}
      </div>
    )
  }
  if (pick && pick.status === 'pending') {
    return (
      <div className="text-xs text-text-muted" data-testid="winner-pending">
        Recording {pick.winner_name} as the winner. This takes up to a minute.
      </div>
    )
  }
  if (!canPick) return null

  const save = () => {
    setSaving(true)
    setError(null)
    pickNoContestWinner(game.id, choice)
      .then((res) => { setOpen(false); onPicked(game.id, res.winner_pick) })
      .catch((e) => setError(e.message || 'Could not pick the winner'))
      .finally(() => setSaving(false))
  }
  const chosen = game.players.find((p) => p.id === choice)
  const other = game.players.find((p) => p.id !== choice)

  return (
    <div className="space-y-1.5">
      {pick && pick.status === 'error' && (
        <div className="text-xs text-accent-red">Last pick was not recorded: {pick.result}</div>
      )}
      {!open ? (
        <button
          type="button"
          onClick={() => { setOpen(true); setChoice(null); setError(null) }}
          className="px-2.5 py-1 text-xs rounded border border-border text-text-muted hover:text-secondary hover:border-secondary"
        >
          Pick winner
        </button>
      ) : (
        <div className="rounded-lg border border-secondary/40 bg-bg-raised p-3 space-y-2" data-testid="winner-picker">
          <div className="text-xs font-semibold text-text-primary">Who won this game?</div>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Winner">
            {game.players.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setChoice(p.id)}
                aria-pressed={choice === p.id}
                className={`px-3 py-1.5 text-xs rounded-full border transition-colors ${
                  choice === p.id ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
                }`}
              >
                {p.name}
              </button>
            ))}
          </div>
          {chosen && (
            <p className="text-xs text-text-muted">
              Records a {game.queue_label} game: <span className="text-text-primary">{chosen.name}</span> beat{' '}
              <span className="text-text-primary">{other?.name}</span>. It counts and is rated like any other{' '}
              {game.queue_label} game, and both players get a DM. To undo it later, flip or remove the match.
            </p>
          )}
          {error && <p className="text-xs text-red-400">{error}</p>}
          <div className="flex gap-2">
            <button
              type="button"
              disabled={!choice || saving}
              onClick={save}
              className="px-3 py-1.5 text-xs rounded bg-secondary text-bg-base font-semibold disabled:opacity-40"
            >
              {saving ? 'Saving…' : 'Record result'}
            </button>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="px-3 py-1.5 text-xs rounded border border-border text-text-muted hover:text-text-primary"
            >
              Cancel
            </button>
          </div>
        </div>
      )}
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

  // While a winner pick is waiting for the bot, check again every 15 s
  const waiting = !!data?.games?.some((g) => g.winner_pick?.status === 'pending')
  useEffect(() => {
    if (!waiting) return undefined
    const t = setTimeout(() => {
      getNoContestSummary(days).then(setData).catch(() => {})
    }, 15000)
    return () => clearTimeout(t)
  }, [waiting, data, days])

  const onPicked = (id, pick) => setData((d) => ({
    ...d,
    games: d.games.map((g) => (g.id === id ? { ...g, winner_pick: pick } : g)),
  }))

  const quick = data?.quick_requeue_minutes ?? 10

  return (
    <section className="space-y-4" data-testid="no-contests-section">
      <p className="text-xs text-text-muted">
        Games Play Sorcery Online reported as a no contest. They are never rated. A player who reports a
        no contest and queues again within {quick} minutes is shown in red, which can mean they are dodging
        an opponent. &quot;Reported it&quot; shows only when Play Sorcery Online said who reported, and the reason is
        the option the reporter picked on Play Sorcery Online. A summary is posted in the mod channel every night.
        {data?.can_pick_winner && ' If you know who really won, use Pick winner to record the game as a normal result.'}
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

          {data.reasons?.length > 0 && (
            <div className="space-y-1.5" data-testid="by-reason">
              <h3 className="text-sm font-semibold text-text-primary">Why they were reported</h3>
              <div className="flex flex-wrap gap-2">
                {data.reasons.map((r) => (
                  <span key={r.label} className="text-xs px-2.5 py-1 rounded-full border border-border bg-bg-raised text-text-muted">
                    {r.label} <span className="font-semibold text-text-primary">{r.count}</span>
                  </span>
                ))}
              </div>
            </div>
          )}

          <details className="group space-y-2" data-testid="by-player">
            <summary className="cursor-pointer select-none list-none flex items-center gap-2 text-sm font-semibold text-text-primary hover:text-secondary">
              <span className="inline-block transition-transform group-open:rotate-90" aria-hidden="true">&#9656;</span>
              By player <span className="font-normal text-text-muted">({data.players.length})</span>
            </summary>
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
          </details>

          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-text-primary">Games</h3>
            <ul className="divide-y divide-border/50 border-y border-border/50">
              {data.games.map((g) => (
                <li key={g.id} className="py-2.5 text-sm space-y-1">
                  <div className="flex flex-wrap items-center gap-x-3 text-xs text-text-muted">
                    <span className="font-semibold text-text-primary">{when(g.reported_at)}</span>
                    {g.pairing_id != null && (
                      <span className="font-mono text-text-primary" title="Summit pairing ID (the Play Sorcery Online table)">
                        Pairing #{g.pairing_id}
                      </span>
                    )}
                    <span>{g.queue_label}</span>
                    {g.minutes_at_table != null && <span>{Math.round(g.minutes_at_table)} min after pairing</span>}
                    {!g.reporter_known && <span>reporter not sent</span>}
                    {g.replay_url ? (
                      <a href={g.replay_url} target="_blank" rel="noopener noreferrer" className="text-secondary hover:underline font-medium">
                        Watch replay &#8599;
                      </a>
                    ) : (
                      <span>no replay</span>
                    )}
                  </div>
                  <div className="text-xs" data-testid="no-contest-reason">
                    <span className={g.reason ? 'text-text-primary font-medium' : 'text-text-muted'}>
                      Reason: {g.reason_label || 'No reason given'}
                    </span>
                    {g.reason_note && <span className="text-text-muted"> &ldquo;{g.reason_note}&rdquo;</span>}
                  </div>
                  {g.players.map((p) => <PlayerSide key={p.id} p={p} />)}
                  <WinnerPick game={g} canPick={!!data.can_pick_winner} onPicked={onPicked} />
                </li>
              ))}
            </ul>
          </div>
        </>
      ))}
    </section>
  )
}
