import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { getUpcomingEvents } from '@/api/explorerApplications'

const SeriesMap = lazy(() => import('./SeriesMap'))

const EVENT_COLOR = '#2f6b4f'
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

const place = (e) => [e.city, e.state].filter(Boolean).join(', ')
const monthOf = (iso) => (iso || '').slice(0, 7)
const todayIso = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function monthLabel(key) {
  const [y, m] = key.split('-').map(Number)
  return new Date(y, m - 1, 1).toLocaleString('en-US', { month: 'long', year: 'numeric' })
}

function longDate(iso) {
  if (!iso) return 'Date to be confirmed'
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
}

/** The month's days as weeks (Sun-Sat), null for blanks. */
function weeksOf(key) {
  const [y, m] = key.split('-').map(Number)
  const first = new Date(y, m - 1, 1).getDay()
  const days = new Date(y, m, 0).getDate()
  const cells = [...Array(first).fill(null), ...Array.from({ length: days }, (_, i) => i + 1)]
  while (cells.length % 7) cells.push(null)
  const weeks = []
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7))
  return weeks
}

function EventRow({ event }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5 border-t es-rule first:border-t-0">
      <span className="w-28 shrink-0 text-sm es-muted">{longDate(event.confirmed_date)}</span>
      <div className="flex-1 min-w-[10rem]">
        <p className="font-medium">{event.store || 'Explorer Series event'}</p>
        {place(event) && <p className="text-xs es-muted">{place(event)}</p>}
      </div>
      {event.event_url && (
        <a href={event.event_url} target="_blank" rel="noopener noreferrer" className="text-sm es-link whitespace-nowrap">
          Register now ↗
        </a>
      )}
    </li>
  )
}

/**
 * Upcoming Explorer Series events that approved Navigators have linked:
 * a map (each dot opens the event page), a month calendar and a list.
 */
export default function UpcomingEvents({ showMap = true, title = 'Upcoming events', emptyText = null }) {
  const [events, setEvents] = useState(null)
  const [month, setMonth] = useState(null)

  useEffect(() => {
    getUpcomingEvents()
      .then((data) => setEvents(data.events || []))
      .catch(() => setEvents([]))
  }, [])

  const months = useMemo(
    () => [...new Set((events || []).map((e) => monthOf(e.confirmed_date)).filter(Boolean))].sort(),
    [events]
  )

  useEffect(() => {
    if (month || !months.length) return
    const now = monthOf(todayIso())
    setMonth(months.find((m) => m >= now) || months[months.length - 1])
  }, [months, month])

  if (!events) return null
  if (events.length === 0) {
    return emptyText ? <div className="es-card p-8 text-center es-muted">{emptyText}</div> : null
  }

  const points = events
    .filter((e) => typeof e.latitude === 'number' && typeof e.longitude === 'number')
    .map((e) => ({
      id: e.id,
      latitude: e.latitude,
      longitude: e.longitude,
      color: EVENT_COLOR,
      radius: 9,
      title: e.store || 'Explorer Series event',
      lines: [place(e), longDate(e.confirmed_date)],
      url: e.event_url || undefined,
      linkLabel: 'Register now',
    }))

  const byDay = {}
  events.forEach((e) => {
    if (e.confirmed_date) (byDay[e.confirmed_date] ||= []).push(e)
  })
  const idx = months.indexOf(month)
  const inMonth = events.filter((e) => monthOf(e.confirmed_date) === month)
  const undated = events.filter((e) => !e.confirmed_date)
  const today = todayIso()

  return (
    <section className="es-card p-4 sm:p-5 space-y-4" aria-label={title}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="es-heading text-xl font-bold">{title}</h2>
        <span className="text-sm es-muted">{events.length} approved event{events.length === 1 ? '' : 's'}</span>
      </div>

      {showMap && points.length > 0 && (
        <div className="space-y-1">
          <Suspense fallback={<div className="h-80 rounded-lg border border-[color:var(--es-rule)]" />}>
            <SeriesMap points={points} height="h-80" fitToPoints storageKey="explorer-site-map-style" defaultStyle="street" />
          </Suspense>
          <p className="text-xs es-muted">Tap a dot for the store and its sign-up page.</p>
        </div>
      )}

      {month && (
        <div className="grid grid-cols-1 [&>*]:min-w-0 lg:grid-cols-[1.2fr_1fr] gap-5">
          <div>
            <div className="flex items-center justify-between gap-2 mb-2">
              <button
                type="button"
                onClick={() => setMonth(months[idx - 1])}
                disabled={idx <= 0}
                aria-label="Previous month with events"
                className="es-btn-ghost !py-1 !px-3 text-sm disabled:opacity-30"
              >
                ←
              </button>
              <h3 className="es-heading text-lg font-bold">{monthLabel(month)}</h3>
              <button
                type="button"
                onClick={() => setMonth(months[idx + 1])}
                disabled={idx >= months.length - 1}
                aria-label="Next month with events"
                className="es-btn-ghost !py-1 !px-3 text-sm disabled:opacity-30"
              >
                →
              </button>
            </div>
            <table className="w-full table-fixed text-sm" aria-label={`${monthLabel(month)} calendar`}>
              <thead>
                <tr>
                  {WEEKDAYS.map((d) => (
                    <th key={d} className="py-1 text-[11px] font-medium es-muted">{d}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {weeksOf(month).map((week, wi) => (
                  <tr key={wi}>
                    {week.map((day, di) => {
                      if (!day) return <td key={di} />
                      const iso = `${month}-${String(day).padStart(2, '0')}`
                      const list = byDay[iso] || []
                      return (
                        <td key={di} className="p-0.5 align-top">
                          <div
                            className={`h-14 sm:h-16 rounded border px-1 py-0.5 overflow-hidden ${
                              list.length
                                ? 'border-[color:var(--es-rust)] bg-[color:var(--es-card-2)]'
                                : 'border-[color:var(--es-rule-soft)]'
                            } ${iso === today ? 'ring-1 ring-[color:var(--es-rust)]' : ''}`}
                          >
                            <span className={`block text-[11px] leading-tight ${list.length ? 'font-semibold' : 'es-muted'}`}>{day}</span>
                            {list.slice(0, 2).map((e) => (
                              <a
                                key={e.id}
                                href={e.event_url || undefined}
                                target="_blank"
                                rel="noopener noreferrer"
                                title={`${e.store} · ${place(e)}`}
                                className="block truncate text-[10px] sm:text-[11px] leading-tight es-link"
                              >
                                {e.store || 'Event'}
                              </a>
                            ))}
                            {list.length > 2 && <span className="block text-[10px] es-muted">+{list.length - 2} more</span>}
                          </div>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div>
            <h3 className="text-sm font-semibold mb-1">{monthLabel(month)}</h3>
            <ul>
              {inMonth.map((e) => <EventRow key={e.id} event={e} />)}
            </ul>
          </div>
        </div>
      )}

      {undated.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold mb-1">Date to be confirmed</h3>
          <ul>{undated.map((e) => <EventRow key={e.id} event={e} />)}</ul>
        </div>
      )}
    </section>
  )
}
