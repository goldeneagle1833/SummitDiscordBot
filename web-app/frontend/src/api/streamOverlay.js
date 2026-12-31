import { get, post } from './client'

// { version, server_time, state? } for the OBS overlay pages; state is left
// out (unchanged: true) when nothing changed since version `since`
export const getOverlayState = (key, since) => {
  const params = new URLSearchParams({ key })
  if (since != null) params.set('v', since)
  return get(`/api/stream-overlay/state?${params}`)
}

// Admin: { key, version, state } (creates the overlay key the first time)
export const getOverlayAdmin = () => get('/api/stream-overlay/admin')

// Admin: change any of card, hidden, players, players_hidden, period,
// period_label, title, settings. Returns { version, state }
export const updateOverlay = (changes) => post('/api/stream-overlay/admin', changes)

// Admin: a new overlay key ({ key }); the old OBS links and script key stop working
export const rotateOverlayKey = () => post('/api/stream-overlay/admin/rotate-key', {})
