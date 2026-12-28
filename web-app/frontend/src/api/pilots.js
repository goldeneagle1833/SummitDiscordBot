import { get, post, del } from './client'

// { pilots: { name: bool, ... } } — the front-end pilots, on or off for this viewer
export const getPilots = () => get('/api/pilots')

// Admin: { pilots: [{ name, enabled, saved, label, description, where, users: [{ user_id, display_name }] }] }
export const getAdminPilots = () => get('/api/admin/pilots')

// Admin: turn a pilot on/off (a new name creates it); returns the updated list
export const setPilot = (name, enabled) => post('/api/admin/pilots', { name, enabled })

// Admin: add one player to a pilot (on for them even while off for everyone)
export const addPilotUser = (name, userId, displayName) =>
  post(`/api/admin/pilots/${encodeURIComponent(name)}/users`, { user_id: userId, display_name: displayName })

// Admin: take a player off a pilot
export const removePilotUser = (name, userId) =>
  del(`/api/admin/pilots/${encodeURIComponent(name)}/users/${encodeURIComponent(userId)}`)
