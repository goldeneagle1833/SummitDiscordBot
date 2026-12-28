// Helpers for the public Explorer Series event list
// (GET /api/explorer/applications/upcoming-events).

export function isoToday(now = new Date()) {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

export function addDays(iso, days) {
  const [y, m, d] = iso.split('-').map(Number)
  return isoToday(new Date(y, m - 1, d + days))
}

/** Town, State for an event card. */
export function eventPlace(e) {
  return [e.city, e.state].filter(Boolean).join(', ')
}

/** Events with a confirmed date from today through `days` days ahead, soonest first. */
export function upcomingWithin(events, days, now = new Date()) {
  const from = isoToday(now)
  const to = addDays(from, days)
  return events
    .filter((e) => e.confirmed_date && e.confirmed_date >= from && e.confirmed_date <= to)
    .sort((a, b) => a.confirmed_date.localeCompare(b.confirmed_date) || (a.store || '').localeCompare(b.store || ''))
}

/** Google Maps search link for the event's address. */
export function mapsUrl(e) {
  const q = e.address || [e.store, e.city, e.state].filter(Boolean).join(', ')
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(q)}`
}
