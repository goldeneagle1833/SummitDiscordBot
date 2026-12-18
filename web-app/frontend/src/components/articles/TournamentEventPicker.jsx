import { useEffect, useMemo, useState } from 'react'
import { getEvents } from '@/api/events'

const MAX_RESULTS = 8

/** Every word typed must appear in the event's name, folder or date. */
export function matchEvents(events, query) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return []
  return events.filter((e) => {
    const hay = `${e.name || ''} ${e.folder || ''} ${e.event_date_display || ''} ${e.tag || ''}`.toLowerCase()
    return words.every((w) => hay.includes(w))
  })
}

/**
 * Optional "Which tournament?" search for Tournament Report articles.
 * Searches the events on the Top 8 page (newest first). Leaving it empty
 * is fine: the report still publishes, it just isn't shown on an event page.
 */
export default function TournamentEventPicker({ value, onChange, className }) {
  const [events, setEvents] = useState(null)
  const [failed, setFailed] = useState(false)
  const [query, setQuery] = useState('')

  useEffect(() => {
    let active = true
    getEvents()
      .then((list) => active && setEvents(Array.isArray(list) ? list : []))
      .catch(() => active && setFailed(true))
    return () => { active = false }
  }, [])

  // An event that has since left the Top 8 page can't stay picked
  useEffect(() => {
    if (events && value && !events.some((e) => e.folder === value)) onChange('')
  }, [events, value, onChange])

  const picked = value && events ? events.find((e) => e.folder === value) : null
  const results = useMemo(() => matchEvents(events || [], query), [events, query])

  const pick = (e) => {
    onChange(e.folder)
    setQuery('')
  }

  return (
    <div>
      <label htmlFor="a-event" className="block text-xs text-text-muted mb-1">
        Which tournament? (optional)
      </label>
      {picked ? (
        <div className={`${className} flex items-center justify-between gap-3`}>
          <span className="min-w-0 truncate text-text-primary">
            {picked.name}
            {picked.event_date_display && <span className="text-text-muted"> · {picked.event_date_display}</span>}
          </span>
          <button type="button" onClick={() => onChange('')} className="shrink-0 text-xs text-red-400 hover:underline">
            Remove
          </button>
        </div>
      ) : (
        <div className="relative">
          <input
            id="a-event"
            type="search"
            autoComplete="off"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            disabled={!events}
            className={className}
            placeholder={events ? 'Search Top 8 events, e.g. Cold Foil' : failed ? 'Could not load events' : 'Loading events…'}
          />
          {query.trim() && events && (
            <ul className="absolute z-20 left-0 right-0 mt-1 max-h-72 overflow-y-auto rounded border border-border bg-bg-surface shadow-lg">
              {results.slice(0, MAX_RESULTS).map((e) => (
                <li key={e.folder}>
                  <button
                    type="button"
                    onClick={() => pick(e)}
                    className="w-full px-3 py-2 text-left text-sm hover:bg-bg-elevated"
                  >
                    <span className="text-text-primary">{e.name}</span>
                    {e.event_date_display && <span className="text-text-muted"> · {e.event_date_display}</span>}
                  </button>
                </li>
              ))}
              {results.length > MAX_RESULTS && (
                <li className="px-3 py-2 text-xs text-text-muted">
                  {results.length - MAX_RESULTS} more. Keep typing to narrow it down.
                </li>
              )}
              {!results.length && (
                <li className="px-3 py-2 text-sm text-text-muted">
                  No Top 8 event matches. That's fine, leave it blank.
                </li>
              )}
            </ul>
          )}
        </div>
      )}
      <p className="text-xs text-text-muted mt-1">
        Find the event if it's on the Top 8 page. Once your article is published, that event's page links to it.
      </p>
    </div>
  )
}
