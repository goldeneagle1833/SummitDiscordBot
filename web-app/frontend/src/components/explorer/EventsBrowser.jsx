import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { getUpcomingEvents, locatePlace } from '@/api/explorerApplications'
import Spinner from '@/components/ui/Spinner'
import {
  eventPlace, filterEvents, isoToday, longDate, mapsUrl, monthLabel, monthOf,
} from './publicEvents'

const SeriesMap = lazy(() => import('./SeriesMap'))

const EVENT_COLOR = '#2f6b4f'
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const VIEWS = [
  { value: 'map', label: 'Map' },
  { value: 'calendar', label: 'Calendar' },
  { value: 'list', label: 'List' },
]
const MILE_CHOICES = [25, 50, 100, 200, 500]
const VIEW_KEY = 'explorerEvents.view'

function readView() {
  try {
    const v = localStorage.getItem(VIEW_KEY)
    return VIEWS.some((o) => o.value === v) ? v : 'map'
  } catch {
    return 'map'
  }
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

const milesText = (e) => (e.miles == null ? '' : `${Math.round(e.miles)} mi away`)

/** Details for one event, the same from the map, calendar and list. */
export function EventModal({ event, onClose }) {
  const closeRef = useRef(null)
  useEffect(() => {
    closeRef.current?.focus()
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="fixed inset-0 z-[1100] flex items-end sm:items-center justify-center bg-black/50 p-0 sm:p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="es-event-title"
        className="es-card w-full sm:max-w-md p-5 space-y-4 rounded-b-none sm:rounded-b-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="es-kicker">Explorer Series event</p>
            <h2 id="es-event-title" className="es-heading text-2xl font-bold mt-1">{event.store || 'Explorer Series event'}</h2>
          </div>
          <button ref={closeRef} type="button" onClick={onClose} className="es-btn-ghost !px-3 !py-1 text-sm" aria-label="Close">✕</button>
        </div>
        <dl className="space-y-3 text-sm">
          <div>
            <dt className="text-xs es-muted">Confirmed date</dt>
            <dd className="font-semibold">{longDate(event.confirmed_date)}</dd>
          </div>
          <div>
            <dt className="text-xs es-muted">Location</dt>
            <dd>
              <span className="block">{event.address || eventPlace(event)}</span>
              {event.miles != null && <span className="block text-xs es-muted">{milesText(event)}</span>}
              <a href={mapsUrl(event)} target="_blank" rel="noopener noreferrer" className="es-link text-sm">
                See on Google Maps ↗
              </a>
            </dd>
          </div>
        </dl>
        {event.event_url ? (
          <a href={event.event_url} target="_blank" rel="noopener noreferrer" className="es-btn w-full text-center block">
            Register now ↗
          </a>
        ) : (
          <p className="text-sm es-muted text-center">Registration opens once the Navigator posts the sign-up page.</p>
        )}
      </div>
    </div>
  )
}

function Filters({ events, view, filters, setFilters, near, setNear }) {
  const states = useMemo(() => [...new Set(events.map((e) => e.state).filter(Boolean))].sort(), [events])
  const months = useMemo(
    () => [...new Set(events.map((e) => monthOf(e.confirmed_date)).filter(Boolean))].sort(),
    [events]
  )
  const [place, setPlace] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const search = async (e) => {
    e.preventDefault()
    if (!place.trim()) return
    setBusy(true)
    setError(null)
    try {
      const found = await locatePlace(place.trim())
      setNear({ latitude: found.latitude, longitude: found.longitude, label: found.label })
    } catch (err) {
      setError(err.message || "Couldn't find that place")
    }
    setBusy(false)
  }

  const useMyLocation = () => {
    if (!navigator.geolocation) { setError('Your browser cannot share its location.'); return }
    setBusy(true)
    setError(null)
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setNear({ latitude: pos.coords.latitude, longitude: pos.coords.longitude, label: 'your location' })
        setBusy(false)
      },
      () => { setError('Location was not shared. Type a ZIP code instead.'); setBusy(false) },
      { timeout: 10000, maximumAge: 600000 }
    )
  }

  const selectCls = 'border rounded-md px-2.5 py-1.5 text-sm bg-[color:var(--es-card)]'
  return (
    <div className="space-y-2" aria-label="Event filters">
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1">
          <span className="block text-xs es-muted">State</span>
          <select
            className={selectCls}
            value={filters.states[0] || ''}
            onChange={(e) => setFilters((f) => ({ ...f, states: e.target.value ? [e.target.value] : [] }))}
            aria-label="State"
          >
            <option value="">All states</option>
            {states.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        {view !== 'map' && (
          <label className="space-y-1">
            <span className="block text-xs es-muted">Month</span>
            <select
              className={selectCls}
              value={filters.month}
              onChange={(e) => setFilters((f) => ({ ...f, month: e.target.value }))}
              aria-label="Month"
            >
              <option value="">All months</option>
              {months.map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
            </select>
          </label>
        )}
        <form onSubmit={search} className="flex flex-wrap items-end gap-2">
          <label className="space-y-1">
            <span className="block text-xs es-muted">Within</span>
            <select
              className={selectCls}
              value={filters.miles}
              onChange={(e) => setFilters((f) => ({ ...f, miles: Number(e.target.value) }))}
              aria-label="Miles"
            >
              {MILE_CHOICES.map((m) => <option key={m} value={m}>{m} miles</option>)}
            </select>
          </label>
          <label className="space-y-1">
            <span className="block text-xs es-muted">of ZIP code or City, State</span>
            <input
              className={`${selectCls} w-44`}
              value={place}
              onChange={(e) => setPlace(e.target.value)}
              placeholder="e.g. 43215"
              aria-label="ZIP code or City, State"
            />
          </label>
          <button type="submit" className="es-btn !py-1.5 !px-3 text-sm" disabled={busy || !place.trim()}>Search</button>
          <button type="button" className="es-btn-ghost !py-1.5 !px-3 text-sm" onClick={useMyLocation} disabled={busy}>Use my location</button>
        </form>
      </div>
      {near && (
        <p className="text-sm">
          Showing events within {filters.miles} miles of <span className="font-semibold">{near.label}</span>.{' '}
          <button type="button" className="es-link underline text-sm" onClick={() => { setNear(null); setPlace('') }}>Clear</button>
        </p>
      )}
      {error && <p className="text-sm text-red-600" role="alert">{error}</p>}
    </div>
  )
}

function MapView({ events, onOpen, fitKey }) {
  const points = events
    .filter((e) => typeof e.latitude === 'number' && typeof e.longitude === 'number')
    .map((e) => ({
      id: e.id,
      latitude: e.latitude,
      longitude: e.longitude,
      color: EVENT_COLOR,
      radius: 9,
      title: e.store,
      event: e,
    }))
  const unpinned = events.length - points.length
  return (
    <div className="space-y-1">
      <Suspense fallback={<div className="h-[28rem] rounded-lg border border-[color:var(--es-rule)]" />}>
        <SeriesMap
          points={points}
          onSelect={(p) => onOpen(p.event)}
          popups={false}
          height="h-[28rem]"
          fitToPoints
          fitKey={fitKey}
          storageKey="explorer-site-map-style"
          defaultStyle="street"
        />
      </Suspense>
      <p className="text-xs es-muted">
        Tap a dot for the date, address and sign-up link.
        {unpinned > 0 && ` ${unpinned} event${unpinned === 1 ? ' is' : 's are'} not on the map yet; see the List.`}
      </p>
    </div>
  )
}

function CalendarView({ events, month, setMonth, months, onOpen }) {
  const today = isoToday()
  if (!month) return <p className="text-sm es-muted py-6 text-center">No events with a confirmed date match these filters.</p>
  const byDay = {}
  events.forEach((e) => { if (e.confirmed_date) (byDay[e.confirmed_date] ||= []).push(e) })
  const idx = months.indexOf(month)
  return (
    <div>
      <div className="flex items-center justify-between gap-2 mb-2">
        <button type="button" onClick={() => setMonth(months[idx - 1])} disabled={idx <= 0} aria-label="Previous month" className="es-btn-ghost !py-1 !px-3 text-sm disabled:opacity-30">←</button>
        <h3 className="es-heading text-xl font-bold">{monthLabel(month)}</h3>
        <button type="button" onClick={() => setMonth(months[idx + 1])} disabled={idx >= months.length - 1} aria-label="Next month" className="es-btn-ghost !py-1 !px-3 text-sm disabled:opacity-30">→</button>
      </div>
      <table className="w-full table-fixed text-sm" aria-label={`${monthLabel(month)} calendar`}>
        <thead>
          <tr>{WEEKDAYS.map((d) => <th key={d} className="py-1 text-[11px] font-medium es-muted">{d}</th>)}</tr>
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
                    <div className={`min-h-[4.5rem] sm:min-h-[6rem] rounded border px-1 py-0.5 ${list.length ? 'border-[color:var(--es-rust)] bg-[color:var(--es-card-2)]' : 'border-[color:var(--es-rule-soft)]'} ${iso === today ? 'ring-1 ring-[color:var(--es-rust)]' : ''}`}>
                      <span className={`block text-[11px] leading-tight ${list.length ? 'font-semibold' : 'es-muted'}`}>{day}</span>
                      {list.map((e) => (
                        <button
                          key={e.id}
                          type="button"
                          onClick={() => onOpen(e)}
                          title={`${e.store} · ${eventPlace(e)}`}
                          className="block w-full text-left mt-0.5 leading-tight hover:underline"
                        >
                          <span className="block truncate text-[10px] sm:text-xs font-medium es-link">{e.store || 'Event'}</span>
                          <span className="hidden sm:block truncate text-[10px] es-muted">{eventPlace(e)}</span>
                        </button>
                      ))}
                    </div>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {/* Phones have no room for the town in each day box, so list the month under it */}
      <ul className="sm:hidden mt-3">
        {events.filter((e) => monthOf(e.confirmed_date) === month).map((e) => (
          <li key={e.id} className="border-t es-rule first:border-t-0">
            <button type="button" onClick={() => onOpen(e)} className="w-full text-left flex gap-3 py-2">
              <span className="w-10 shrink-0 text-sm font-semibold">{Number(e.confirmed_date.slice(8))}</span>
              <span className="min-w-0">
                <span className="block text-sm font-medium truncate">{e.store || 'Explorer Series event'}</span>
                <span className="block text-xs es-muted">{eventPlace(e)}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function ListView({ events, onOpen }) {
  if (!events.length) return <p className="text-sm es-muted py-6 text-center">No events match these filters.</p>
  const groups = []
  for (const e of events) {
    const key = monthOf(e.confirmed_date) || 'tbc'
    const last = groups[groups.length - 1]
    if (last && last.key === key) last.events.push(e)
    else groups.push({ key, events: [e] })
  }
  return (
    <div className="space-y-4">
      {groups.map((g) => (
        <div key={g.key}>
          <h3 className="es-heading text-lg font-bold mb-1">{g.key === 'tbc' ? 'Date to be confirmed' : monthLabel(g.key)}</h3>
          <ul>
            {g.events.map((e) => (
              <li key={e.id} className="border-t es-rule first:border-t-0">
                <button type="button" onClick={() => onOpen(e)} className="w-full text-left flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5 hover:bg-black/[0.03]">
                  <span className="w-32 shrink-0 text-sm es-muted">{longDate(e.confirmed_date, { weekday: 'short', month: 'short', day: 'numeric' })}</span>
                  <span className="flex-1 min-w-[10rem]">
                    <span className="block font-medium">{e.store || 'Explorer Series event'}</span>
                    <span className="block text-xs es-muted">{eventPlace(e)}{e.miles != null ? ` · ${milesText(e)}` : ''}</span>
                  </span>
                  <span className="text-sm es-link whitespace-nowrap">{e.event_url ? 'Details · Register' : 'Details'}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

/**
 * Every approved Explorer Series event as a map, a month calendar or a list,
 * with State / Month / "within X miles" filters. Clicking an event anywhere
 * opens the same details box.
 */
export default function EventsBrowser({ title = 'Events', emptyText = null }) {
  const [events, setEvents] = useState(null)
  const [view, setViewState] = useState(readView)
  const [filters, setFilters] = useState({ states: [], month: '', miles: 100 })
  const [near, setNear] = useState(null)
  const [open, setOpen] = useState(null)
  const [month, setMonth] = useState(null)

  useEffect(() => {
    getUpcomingEvents().then((d) => setEvents(d.events || [])).catch(() => setEvents([]))
  }, [])

  const setView = (v) => {
    setViewState(v)
    try { localStorage.setItem(VIEW_KEY, v) } catch { /* storage blocked */ }
  }

  const shown = useMemo(() => {
    const list = filterEvents(events || [], { ...filters, month: view === 'map' ? '' : filters.month, near })
    return list.sort((a, b) => (
      (a.confirmed_date || '9999').localeCompare(b.confirmed_date || '9999')
      || (near ? (a.miles ?? 1e9) - (b.miles ?? 1e9) : 0)
      || (a.store || '').localeCompare(b.store || '')
    ))
  }, [events, filters, near, view])

  const months = useMemo(
    () => [...new Set(shown.map((e) => monthOf(e.confirmed_date)).filter(Boolean))].sort(),
    [shown]
  )

  // Calendar month: the picked Month filter, else the first month from now on.
  useEffect(() => {
    if (filters.month) { setMonth(filters.month); return }
    if (month && months.includes(month)) return
    const now = monthOf(isoToday())
    setMonth(months.find((m) => m >= now) || months[months.length - 1] || null)
  }, [months, filters.month, month])

  if (!events) return <Spinner className="py-12" />
  if (!events.length) {
    return <div className="es-card p-8 text-center es-muted">{emptyText || 'No events yet.'}</div>
  }

  return (
    <section className="es-card p-4 sm:p-5 space-y-4" aria-label={title}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="es-heading text-xl font-bold">
          {title}
          <span className="ml-2 text-sm font-sans font-normal es-muted">{shown.length} of {events.length}</span>
        </h2>
        <div role="tablist" aria-label="View" className="inline-flex rounded-lg border border-[color:var(--es-rule)] overflow-hidden">
          {VIEWS.map((v) => (
            <button
              key={v.value}
              type="button"
              role="tab"
              aria-selected={view === v.value}
              onClick={() => setView(v.value)}
              className={`px-4 py-1.5 text-sm ${view === v.value ? 'bg-[color:var(--es-rust)] text-white font-semibold' : 'es-muted hover:text-[color:var(--es-ink)]'}`}
            >
              {v.label}
            </button>
          ))}
        </div>
      </div>

      <Filters events={events} view={view} filters={filters} setFilters={setFilters} near={near} setNear={setNear} />

      {view === 'map' && <MapView events={shown} onOpen={setOpen} fitKey={`${filters.states.join(',')}|${near?.label || ''}|${filters.miles}`} />}
      {view === 'calendar' && <CalendarView events={shown} month={month} setMonth={setMonth} months={months} onOpen={setOpen} />}
      {view === 'list' && <ListView events={shown} onOpen={setOpen} />}

      {open && <EventModal event={open} onClose={() => setOpen(null)} />}
    </section>
  )
}
