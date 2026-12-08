import { useEffect, useState } from 'react'
import { getEvents } from '@/api/events'

/**
 * Optional "Which tournament?" dropdown for Tournament Report articles.
 * Lists the events on the Top 8 page (newest first). Leaving it on
 * "Not on the Top 8 page" is fine: the report still publishes, it just
 * isn't shown on an event page.
 */
export default function TournamentEventPicker({ value, onChange, className }) {
  const [events, setEvents] = useState(null)
  const [failed, setFailed] = useState(false)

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

  return (
    <div>
      <label htmlFor="a-event" className="block text-xs text-text-muted mb-1">
        Which tournament? (optional)
      </label>
      <select
        id="a-event"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={!events}
        className={className}
      >
        <option value="">{events ? 'Not on the Top 8 page' : failed ? 'Could not load events' : 'Loading events…'}</option>
        {(events || []).map((e) => (
          <option key={e.folder} value={e.folder}>
            {e.name}{e.event_date_display ? ` (${e.event_date_display})` : ''}
          </option>
        ))}
      </select>
      <p className="text-xs text-text-muted mt-1">
        Pick the event if it's on the Top 8 page. Once your article is published, that event's page links to it.
      </p>
    </div>
  )
}
