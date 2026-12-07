import { get, post } from './client'

// { pilots: { deck_page_layout: bool, ... } } — the front-end pilots, on or off
export const getPilots = () => get('/api/pilots')

// Admin: { pilots: [{ name, enabled, saved, label, description, where }] }
export const getAdminPilots = () => get('/api/admin/pilots')

// Admin: turn a pilot on/off (a new name creates it); returns the updated list
export const setPilot = (name, enabled) => post('/api/admin/pilots', { name, enabled })
