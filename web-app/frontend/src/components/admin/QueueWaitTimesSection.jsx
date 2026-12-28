import { useState, useEffect, useMemo } from 'react'
import { getQueueWaitTimes } from '@/api/admin'
import Spinner from '@/components/ui/Spinner'
import { parseServerTime } from '@/components/admin/DataExportsSection'

const RANGES = [
  { days: 1, label: 'Today' },
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 0, label: 'All time' },
]

const DAY_ROWS = 14

const fmt = (n) => (n ?? 0).toLocaleString()
const pct = (n, total) => (total ? Math.round((100 * n) / total) : 0)

/** 0 -> "0s", 75 -> "1m 15s", 3900 -> "1h 5m"; null -> "–" */
export function formatWait(seconds) {
  if (seconds == null) return '–'
  const s = Math.round(seconds)
  if (s < 60) return `${s}s`
  if (s < 3600) {
    const m = Math.floor(s / 60)
    const rest = s % 60
    return rest ? `${m}m ${String(rest).padStart(2, '0')}s` : `${m}m`
  }
  const h = Math.floor(s / 3600)
  const m = Math.round((s % 3600) / 60)
  return m ? `${h}h ${m}m` : `${h}h`
}

const hourLabel = (h) => `${h % 12 === 0 ? 12 : h % 12}${h < 12 ? 'am' : 'pm'}`

function Chip({ active, onClick, children }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`px-3 py-1.5 text-xs rounded-full border transition-colors ${
        active ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
      }`}
    >
      {children}
    </button>
  )
}

function Tile({ label, value, note, color = 'text-secondary' }) {
  return (
    <div className="bg-bg-raised border border-border rounded-lg p-4 text-center">
      <div className={`text-2xl font-bold ${color}`}>{value}</div>
      <div className="text-xs text-text-muted mt-1 leading-tight">{label}</div>
      {note && <div className="text-[11px] text-text-muted mt-0.5">{note}</div>}
    </div>
  )
}

/** Median wait for each hour of the day (viewer's time); tap a bar for its numbers. */
function HourChart({ hours }) {
  const busiest = useMemo(
    () => hours.reduce((best, h) => (h.matched > (best?.matched ?? 0) ? h : best), null),
    [hours],
  )
  const [picked, setPicked] = useState(null)
  const shown = hours.find((h) => h.hour === picked) || busiest
  const max = Math.max(1, ...hours.map((h) => h.waited_median_seconds ?? 0))

  return (
    <div className="space-y-2">
      <div className="flex items-end gap-[2px] h-32" role="list" aria-label="Median wait by hour of day">
        {hours.map((h) => {
          const height = h.matched ? Math.max(4, (100 * (h.waited_median_seconds ?? 0)) / max) : 0
          const active = shown?.hour === h.hour
          return (
            <button
              key={h.hour}
              type="button"
              role="listitem"
              onClick={() => setPicked(h.hour)}
              title={`${hourLabel(h.hour)}: ${h.matched} games, median ${formatWait(h.waited_median_seconds)} when nobody was waiting`}
              aria-label={`${hourLabel(h.hour)}: ${h.matched} games found, median wait ${formatWait(h.waited_median_seconds)}`}
              className="flex-1 h-full flex items-end group"
            >
              <div
                className={`w-full rounded-t-sm transition-colors ${
                  h.matched ? (active ? 'bg-secondary' : 'bg-secondary/40 group-hover:bg-secondary/70') : 'bg-border/40'
                }`}
                style={{ height: h.matched ? `${height}%` : '2px' }}
              />
            </button>
          )
        })}
      </div>
      <div className="flex text-[10px] text-text-muted">
        {hours.map((h) => (
          <div key={h.hour} className="flex-1 text-center">{h.hour % 6 === 0 ? hourLabel(h.hour) : ''}</div>
        ))}
      </div>
      {shown && (
        <p className="text-xs text-text-muted">
          <span className="text-text-primary font-medium">{hourLabel(shown.hour)}–{hourLabel((shown.hour + 1) % 24)}</span>
          {shown.matched
            ? `: ${fmt(shown.matched)} found a game, ${pct(shown.instant, shown.matched)}% instantly, median ${formatWait(shown.waited_median_seconds)} when nobody was waiting, 90% within ${formatWait(shown.p90_seconds)}`
            : ': no games found in this hour'}
          {shown.gave_up ? `, ${fmt(shown.gave_up)} gave up` : ''}.
          {!picked && ' (busiest hour; tap a bar for another)'}
        </p>
      )}
    </div>
  )
}

/** Admin: how long players wait in each queue before they get a game. */
export default function QueueWaitTimesSection() {
  const [days, setDays] = useState(30)
  const [queue, setQueue] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [allDays, setAllDays] = useState(false)

  useEffect(() => {
    setLoading(true)
    setError(null)
    getQueueWaitTimes({ days, queue, tz: -new Date().getTimezoneOffset() })
      .then(setData)
      .catch((e) => setError(e.message || 'Failed to load queue wait times'))
      .finally(() => setLoading(false))
  }, [days, queue])

  const since = data?.logging_since ? parseServerTime(data.logging_since) : null
  const gaveUp = (data?.left ?? 0) + (data?.expired ?? 0)
  const queueLabel = data?.queues?.find((q) => q.queue_type === queue)?.label
  const dayRows = data?.by_day ? (allDays ? data.by_day : data.by_day.slice(0, DAY_ROWS)) : []

  return (
    <section className="space-y-4">
      <p className="text-xs text-text-muted">
        Each wait is one player in one queue, from when they joined until they got a game, left, or their time ran out.
        Joining when someone is already waiting counts as an instant (0s) wait. Wait times are for players who found a game;
        &ldquo;gave up&rdquo; is players who left or whose time ran out.
        {since && !isNaN(since.getTime())
          ? ` Counting since ${since.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}.`
          : ' Counting starts once the bot update is live.'}
      </p>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Time range">
        {RANGES.map((r) => (
          <Chip key={r.days} active={days === r.days} onClick={() => setDays(r.days)}>{r.label}</Chip>
        ))}
      </div>
      {data?.queues?.length > 0 && (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Queue">
          <Chip active={!queue} onClick={() => setQueue('')}>All queues</Chip>
          {data.queues.map((q) => (
            <Chip key={q.queue_type} active={queue === q.queue_type} onClick={() => setQueue(q.queue_type)}>
              {q.label}
            </Chip>
          ))}
        </div>
      )}

      {loading && <div className="flex justify-center py-6"><Spinner /></div>}
      {error && <p className="text-sm text-red-400">{error}</p>}

      {!loading && !error && data && (
        data.waits === 0 ? (
          <p className="text-sm text-text-muted">No finished queue waits in this range yet.</p>
        ) : (
          <>
            {queue && <h3 className="text-sm font-semibold text-text-primary">{queueLabel || queue}</h3>}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Tile
                label="Found a game the moment they joined"
                value={`${pct(data.instant, data.matched)}%`}
                note={`${fmt(data.instant)} of ${fmt(data.matched)}, someone was already waiting`}
                color="text-green-400"
              />
              <Tile label="Median wait when nobody was waiting" value={formatWait(data.waited_median_seconds)} />
              <Tile label="90% found a game within" value={formatWait(data.p90_seconds)} />
              <Tile
                label="Found a game within 1 min"
                value={`${pct(data.within_minute, data.matched)}%`}
                note={`median ${formatWait(data.median_seconds)} · average ${formatWait(data.avg_seconds)}`}
              />
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Tile label="Found a game" value={fmt(data.matched)} note={`${fmt(data.players)} players`} color="text-text-primary" />
              <Tile
                label="Gave up"
                value={fmt(gaveUp)}
                note={`${pct(gaveUp, data.waits)}% · ${fmt(data.left)} left, ${fmt(data.expired)} timed out`}
                color="text-text-primary"
              />
              <Tile label="Median wait before giving up" value={formatWait(data.gave_up_median_seconds)} color="text-text-primary" />
              <Tile label="Longest wait for a game" value={formatWait(data.longest_seconds)} color="text-text-primary" />
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-text-muted border-b border-border">
                    <th className="py-2 pr-3 font-medium">Queue</th>
                    <th className="py-2 px-2 font-medium text-right">Games found</th>
                    <th className="py-2 px-2 font-medium text-right">Instant</th>
                    <th className="py-2 px-2 font-medium text-right">Median wait</th>
                    <th className="py-2 px-2 font-medium text-right">90%</th>
                    <th className="py-2 pl-2 font-medium text-right">Gave up</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.queues.map((q) => (
                    <tr key={q.queue_type} className={queue === q.queue_type ? 'bg-secondary/5' : ''}>
                      <td className="py-2 pr-3 text-text-primary whitespace-nowrap">{q.label}</td>
                      <td className="py-2 px-2 text-right">{fmt(q.matched)}</td>
                      <td className="py-2 px-2 text-right whitespace-nowrap">{pct(q.instant, q.matched)}%</td>
                      <td className="py-2 px-2 text-right whitespace-nowrap">{formatWait(q.waited_median_seconds)}</td>
                      <td className="py-2 px-2 text-right whitespace-nowrap">{formatWait(q.p90_seconds)}</td>
                      <td className="py-2 pl-2 text-right whitespace-nowrap">
                        {fmt(q.left + q.expired)} <span className="text-text-muted text-xs">({pct(q.left + q.expired, q.waits)}%)</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-[11px] text-text-muted -mt-2">Median wait and the hour bars leave out instant games, so they show how long players wait when nobody is already in the queue.</p>

            <div className="space-y-2">
              <h3 className="text-sm font-semibold text-text-primary">Wait by hour of day</h3>
              <p className="text-xs text-text-muted">Your local time. Bars show the median wait when nobody was already waiting; taller means longer.</p>
              <HourChart hours={data.by_hour} />
            </div>

            {data.by_day.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-sm font-semibold text-text-primary">By day</h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-xs text-text-muted border-b border-border">
                        <th className="py-2 pr-3 font-medium">Day</th>
                        <th className="py-2 px-2 font-medium text-right">Games found</th>
                        <th className="py-2 px-2 font-medium text-right">Instant</th>
                        <th className="py-2 px-2 font-medium text-right">Median wait</th>
                        <th className="py-2 px-2 font-medium text-right">90%</th>
                        <th className="py-2 pl-2 font-medium text-right">Gave up</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {dayRows.map((d) => (
                        <tr key={d.date}>
                          <td className="py-2 pr-3 text-text-primary whitespace-nowrap">
                            {new Date(`${d.date}T12:00:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}
                          </td>
                          <td className="py-2 px-2 text-right">{fmt(d.matched)}</td>
                          <td className="py-2 px-2 text-right whitespace-nowrap">{pct(d.instant, d.matched)}%</td>
                          <td className="py-2 px-2 text-right whitespace-nowrap">{formatWait(d.waited_median_seconds)}</td>
                          <td className="py-2 px-2 text-right whitespace-nowrap">{formatWait(d.p90_seconds)}</td>
                          <td className="py-2 pl-2 text-right">{fmt(d.gave_up)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {data.by_day.length > DAY_ROWS && (
                  <button type="button" onClick={() => setAllDays((v) => !v)} className="text-xs text-secondary hover:underline">
                    {allDays ? 'Show fewer days' : `Show all ${data.by_day.length} days`}
                  </button>
                )}
              </div>
            )}
          </>
        )
      )}
    </section>
  )
}
