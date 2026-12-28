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

/** Great-circle distance in miles. */
export function milesBetween(a, b) {
  const rad = (d) => (d * Math.PI) / 180
  const dLat = rad(b.latitude - a.latitude)
  const dLng = rad(b.longitude - a.longitude)
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.latitude)) * Math.cos(rad(b.latitude)) * Math.sin(dLng / 2) ** 2
  return 2 * 3958.8 * Math.asin(Math.sqrt(h))
}

export const monthOf = (iso) => (iso || '').slice(0, 7)

export function monthLabel(key) {
  const [y, m] = key.split('-').map(Number)
  return new Date(y, m - 1, 1).toLocaleString('en-US', { month: 'long', year: 'numeric' })
}

export function longDate(iso, opts = { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }) {
  if (!iso) return 'Date to be confirmed'
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString('en-US', opts)
}

/**
 * The Events page filters. `near` = { latitude, longitude } and `miles`
 * keep events within that distance (events with no pin drop out).
 */
export function filterEvents(events, { states = [], month = '', near = null, miles = null } = {}) {
  return events
    .map((e) => (near && typeof e.latitude === 'number' && typeof e.longitude === 'number'
      ? { ...e, miles: milesBetween(near, e) }
      : { ...e, miles: null }))
    .filter((e) => !states.length || states.includes(e.state))
    .filter((e) => !month || monthOf(e.confirmed_date) === month)
    .filter((e) => !near || !miles || (e.miles != null && e.miles <= miles))
}
