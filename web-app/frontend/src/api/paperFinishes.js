import { get, post, put, del } from './client'

// Paper tournament finishes: Top 8 page results matched to Summit profiles
export const getPaperFinishes = () => get('/api/paper-finishes')

// Admin review of how each result matched, and the admin's calls on it
export const getPaperFinishesReview = () => get('/api/admin/paper-finishes')
export const linkPaperName = (paperName, userId) =>
  post('/api/admin/paper-finishes/link', { paper_name: paperName, user_id: userId })
export const rejectPaperName = (paperName, userId) =>
  post('/api/admin/paper-finishes/link', { paper_name: paperName, user_id: userId, status: 'rejected' })
export const unlinkPaperName = (nameKey, userId) =>
  post('/api/admin/paper-finishes/unlink', { name_key: nameKey, user_id: userId })
export const assignPaperResult = (folder, deckId, userId) =>
  post('/api/admin/paper-finishes/assign', { folder, deck_id: deckId, user_id: userId || '' })
export const clearPaperResult = (folder, deckId) =>
  post('/api/admin/paper-finishes/assign', { folder, deck_id: deckId, clear: true })
export const setPaperEventBadges = (folder, awardsBadges) =>
  post('/api/admin/paper-finishes/event', { folder, awards_badges: awardsBadges })

// Results an admin types in by hand for events not on the Top 8 page
// ({ user_id, event, event_date, place, avatar }; place 1 = Winner)
export const addManualPaperResult = (result) => post('/api/admin/paper-finishes/manual', result)
export const updateManualPaperResult = (id, result) => put(`/api/admin/paper-finishes/manual/${id}`, result)
export const deleteManualPaperResult = (id) => del(`/api/admin/paper-finishes/manual/${id}`)

// One event's Top 8 entries with the Summit profile each one matched
export const getEventProfiles = (folder) =>
  get(`/api/paper-finishes/event/${encodeURIComponent(folder)}`)

// sorcerytcg.com events with no deck lists, kept for profile badges only and
// never listed on the Top 8 page ({ event_url, name?, top_cut? })
export const importBadgeOnlyEvent = (body) => post('/api/admin/paper-finishes/badge-only', body)
export const updateBadgeOnlyEvent = (eventId, body) =>
  put(`/api/admin/paper-finishes/badge-only/${encodeURIComponent(eventId)}`, body)
export const deleteBadgeOnlyEvent = (eventId) =>
  del(`/api/admin/paper-finishes/badge-only/${encodeURIComponent(eventId)}`)

// Top avatar badges for one event: the best finisher on each avatar in the
// whole field earns "Top <avatar> · <event>" (admin preview, award, undo)
export const getEventAvatarBadges = () => get('/api/event-avatar-badges')
export const previewEventAvatarBadges = (folder) =>
  get(`/api/admin/event-avatar-badges/${encodeURIComponent(folder)}`)
export const awardEventAvatarBadges = (folder, picks) =>
  post(`/api/admin/event-avatar-badges/${encodeURIComponent(folder)}`, picks ? { picks } : {})
export const undoEventAvatarBadges = (folder) =>
  del(`/api/admin/event-avatar-badges/${encodeURIComponent(folder)}`)
// Rainbow foils given by hand ({ user_id, avatar, event, event_date? }); GET also lists avatar names
export const getManualFoils = () => get('/api/admin/manual-foils')
export const addManualFoil = (foil) => post('/api/admin/manual-foils', foil)
export const deleteManualFoil = (folder) => del(`/api/admin/manual-foils/${encodeURIComponent(folder)}`)
// Awarded badges that miss the winning record rule (admin review, removes nothing)
export const getAvatarBadgeRecordCheck = () => get('/api/admin/event-avatar-badges-record-check')

// Sorcery TCG account names a player links to their own profile. The name is
// typed (or picked from an event's players), so one name = one player.
export const getMySorceryAccount = () => get('/api/sorcery-account')
export const previewSorceryName = (name) =>
  get(`/api/sorcery-account/preview?name=${encodeURIComponent(name)}`)
export const linkSorceryName = (name) => post('/api/sorcery-account', { name })
export const unlinkSorceryName = (nameKey) => del(`/api/sorcery-account/${encodeURIComponent(nameKey)}`)
// One event page: its player names and whether the viewer is already in it
export const getEventLinkStatus = (folder) =>
  get(`/api/sorcery-account/event/${encodeURIComponent(folder)}`)
// The paper events a player played, newest first
export const getPlayerPaperEvents = (playerId) =>
  get(`/api/player/${encodeURIComponent(playerId)}/paper-events`)
// Admin: approve or turn down a player's name ({ action: 'approve' | 'reject', note })
export const reviewSorceryName = (nameKey, userId, action, note = '') =>
  post('/api/admin/sorcery-accounts/review', { name_key: nameKey, user_id: userId, action, note })

// Rainbow Foil Winners tab on the Top 8 page: { events: [{ name, folder, winners, extra_players }], total_foils }
export const getRainbowFoils = () => get('/api/rainbow-foils')
