import { useEffect, useState } from 'react'
import { adminGetCoachingStats } from '@/api/coaching'
import { formatMoney } from '@/api/store'
import Spinner from '@/components/ui/Spinner'

const RANGES = [
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 365, label: 'Year' },
  { days: 0, label: 'All time' },
]

const card = 'bg-bg-surface border border-border rounded-lg'
const fmt = (n) => (n ?? 0).toLocaleString('en-US')
const pct = (part, whole) => (whole ? `${Math.round((part / whole) * 100)}%` : '–')

export function turnaroundText(hours) {
  if (hours == null) return '–'
  if (hours < 48) return `${Math.round(hours)} h`
  return `${(hours / 24).toFixed(1)} days`
}

const ratingText = (avg) => (avg == null ? '–' : `${avg.toFixed(1)} ★`)

function Tile({ label, value, sub }) {
  return (
    <div className={`${card} p-3`}>
      <p className="text-xs text-text-muted">{label}</p>
      <p className="text-xl font-semibold text-text-primary tabular-nums">{value}</p>
      {sub && <p className="text-xs text-text-muted">{sub}</p>}
    </div>
  )
}

function Bars({ rows, label, value, sub }) {
  const max = Math.max(...rows.map(value), 1)
  return (
    <ol className="space-y-2">
      {rows.map((r) => (
        <li key={label(r)}>
          <div className="flex items-baseline justify-between gap-2 text-sm">
            <span className="truncate text-text-primary">{label(r)}</span>
            <span className="shrink-0 text-text-muted tabular-nums">{sub(r)}</span>
          </div>
          <div className="mt-1 h-1.5 rounded bg-bg-raised overflow-hidden">
            <div className="h-full bg-secondary/70" style={{ width: `${(value(r) / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ol>
  )
}

function monthLabel(m) {
  const [y, mo] = m.split('-').map(Number)
  return new Date(Date.UTC(y, mo - 1, 1)).toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' })
}

/** Store Admin > Coaching stats: bookings, buyers, ratings, turnaround and page views. */
export default function CoachingStats() {
  const [days, setDays] = useState(30)
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let active = true
    setData(null)
    setError(null)
    adminGetCoachingStats(days)
      .then((d) => { if (active) setData(d) })
      .catch((e) => { if (active) setError(e.message || 'Could not load coaching stats') })
    return () => { active = false }
  }, [days])

  const t = data?.totals
  const v = data?.views

  return (
    <section className="mb-8" aria-label="Coaching stats">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <h2 className="text-lg font-display text-secondary">Coaching stats</h2>
        <div className="flex gap-1" role="group" aria-label="Time range">
          {RANGES.map((r) => (
            <button
              key={r.days}
              type="button"
              aria-pressed={days === r.days}
              onClick={() => setDays(r.days)}
              className={`px-3 py-1 rounded-full text-xs font-medium border ${days === r.days ? 'bg-brand-blue border-brand-blue-light text-white' : 'border-border text-text-muted'}`}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="text-sm text-accent-red">{error}</p>}
      {!data && !error && <Spinner className="py-8" />}

      {data && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
            <Tile label="Bookings" value={fmt(t.bookings)} sub={`${fmt(t.open)} open · ${fmt(t.done)} done`} />
            <Tile label="Sales" value={formatMoney(t.sales_cents)} sub={`${formatMoney(t.avg_order_cents)} average booking`} />
            <Tile label="Buyers" value={fmt(t.buyers)} sub={`${fmt(t.repeat_buyers)} booked again`} />
            <Tile label="Rating" value={ratingText(t.avg_rating)} sub={`${fmt(t.ratings)} of ${fmt(t.done)} done sessions rated`} />
            <Tile
              label="Turnaround"
              value={turnaroundText(t.avg_turnaround_hours)}
              sub={t.on_time_known ? `${fmt(t.on_time)} of ${fmt(t.on_time_known)} on time` : 'paid to marked done'}
            />
            <Tile label="Refunds" value={fmt(t.refunded)} sub={`${pct(t.refunded, t.bookings + t.refunded)} of bookings`} />
            <Tile
              label="Coaching tab views"
              value={fmt(v.store_tab)}
              sub={v.store_tab ? `bookings per view: ${pct(t.bookings, v.store_tab)}` : 'no views yet'}
            />
            <Tile label="Apply page views" value={fmt(v.apply)} sub={`${fmt(v.coach_links)} coach link views`} />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className={`${card} p-4`}>
              <h3 className="font-semibold text-text-primary mb-3">By coach</h3>
              {data.coaches.length === 0 ? <p className="text-sm text-text-muted">No coaches yet.</p> : (
                <ul className="divide-y divide-border">
                  {data.coaches.map((c) => (
                    <li key={c.coach_id} className="py-2">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="font-medium text-text-primary truncate">{c.name}</span>
                        <span className="shrink-0 text-sm text-secondary font-semibold tabular-nums">{formatMoney(c.sales_cents)}</span>
                      </div>
                      <p className="text-xs text-text-muted mt-0.5">
                        {fmt(c.bookings)} booking{c.bookings === 1 ? '' : 's'}
                        {c.open > 0 && ` (${fmt(c.open)} open)`}
                        {c.avg_rating != null && ` · ${ratingText(c.avg_rating)} (${fmt(c.ratings)})`}
                        {c.avg_turnaround_hours != null && ` · ${turnaroundText(c.avg_turnaround_hours)} turnaround`}
                        {c.repeat_buyers > 0 && ` · ${fmt(c.repeat_buyers)} repeat`}
                        {c.refunded > 0 && ` · ${fmt(c.refunded)} refunded`}
                        {' · '}{fmt(c.link_views)} link view{c.link_views === 1 ? '' : 's'}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="space-y-4">
              <div className={`${card} p-4`}>
                <h3 className="font-semibold text-text-primary mb-3">Top services</h3>
                {data.services.length === 0 ? <p className="text-sm text-text-muted">Nothing booked in this time range.</p> : (
                  <Bars
                    rows={data.services}
                    label={(s) => s.name}
                    value={(s) => s.bookings}
                    sub={(s) => `${fmt(s.bookings)} · ${formatMoney(s.sales_cents)}`}
                  />
                )}
              </div>
              {data.by_month.length > 1 && (
                <div className={`${card} p-4`}>
                  <h3 className="font-semibold text-text-primary mb-3">By month</h3>
                  <Bars
                    rows={data.by_month}
                    label={(m) => monthLabel(m.month)}
                    value={(m) => m.bookings}
                    sub={(m) => `${fmt(m.bookings)} · ${formatMoney(m.sales_cents)}`}
                  />
                </div>
              )}
            </div>
          </div>
          <p className="text-xs text-text-muted mt-3">
            Bookings are paid sessions that weren&apos;t refunded, by the day they were paid. Turnaround is paid to marked done;
            &quot;on time&quot; counts services with a &quot;done within&quot; promise. Views count one person once a day
            {v.since ? `, since ${new Date(`${v.since}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })}` : ', starting now'}.
          </p>
        </>
      )}
    </section>
  )
}
