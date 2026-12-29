import { get, post, put, patch, del } from './client'

export const removePlayer = (userId) => del(`/api/admin/remove-player/${userId}`)

export const removeMatch = (matchId) => del(`/api/admin/remove-match/${matchId}`)

export const resetElo = (userId, newElo) =>
  post(`/api/admin/reset-elo/${userId}`, { new_elo: newElo })

// Every rating entry (season, avatars, lifetime) with rating, RD and volatility
export const getRatingStats = (userId) => get(`/api/admin/rating-stats/${userId}`)

// { ladder: 'season'|'lifetime', avatar, rating, rd, vol } (leave one out to keep it)
export const setRatingStats = (userId, body) => post(`/api/admin/rating-stats/${userId}`, body)

// This season's ticket role without the late-ticket 1500 cap
export const getSeasonTicket = (userId) => get(`/api/admin/season-ticket/${userId}`)
export const giveSeasonTicket = (userId) => post(`/api/admin/season-ticket/${userId}`, {})

// Pause a player's Season avatar rating decay: { days } | { until: 'YYYY-MM-DD' } | {} (until lifted)
export const getDecayPause = (userId) => get(`/api/admin/decay-pause/${userId}`)
export const setDecayPause = (userId, body) => post(`/api/admin/decay-pause/${userId}`, body)
export const liftDecayPause = (userId) => del(`/api/admin/decay-pause/${userId}`)

export const recalculateRatings = () => post('/api/admin/recalculate-ratings', {})

export const renamePlayer = (userId, newName) =>
  post(`/api/admin/rename-player/${userId}`, { new_name: newName })

// Creator access management
export const getCreatorAccess = () => get('/api/admin/creator-access')

export const addCreatorAccess = (userId, displayName) =>
  post('/api/admin/creator-access', { user_id: userId, display_name: displayName })

export const removeCreatorAccess = (userId) =>
  del(`/api/admin/creator-access/${userId}`)

export const searchUsers = (q) =>
  get(`/api/admin/search-users?q=${encodeURIComponent(q)}`)

// User profiles (admin "add user by Discord name" page)
export const getUserProfiles = (q = '', limit = 50, offset = 0) =>
  get(`/api/admin/user-profiles?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`)

export const getUserProfileCandidates = (q) =>
  get(`/api/admin/user-profiles/candidates?q=${encodeURIComponent(q)}`)

export const addUserProfile = (userId, displayName, avatar) =>
  post('/api/admin/user-profiles', { user_id: userId, display_name: displayName, avatar })

export const deleteUserProfile = (userId) =>
  del(`/api/admin/user-profiles/${encodeURIComponent(userId)}`)

// Avatar image display settings
export const getAvatarImageSettings = () => get('/api/admin/avatar-image-settings')

export const updateAvatarImageSettings = (avatarName, settings) =>
  put(`/api/admin/avatar-image-settings/${encodeURIComponent(avatarName)}`, settings)

export const resetAvatarImageSettings = (avatarName) =>
  del(`/api/admin/avatar-image-settings/${encodeURIComponent(avatarName)}`)

export const deleteAccount = (userId) => del(`/api/admin/delete-account/${userId}`)

export const getMatchesWithNotes = (page = 1, perPage = 50) =>
  get(`/api/admin/matches-with-notes?page=${page}&per_page=${perPage}`)

// Reaction roles
export const getReactionRoleMessages = () => get('/api/reaction-roles/messages')
export const addReactionRoleMessage = (channelId, messageId, label) =>
  post('/api/reaction-roles/messages', { channel_id: channelId, message_id: messageId, label })
export const deleteReactionRoleMessage = (messageId) =>
  del(`/api/reaction-roles/messages/${messageId}`)
export const addReactionRoleMapping = (messageId, emoji, roleId, roleName, emojiId) =>
  post('/api/reaction-roles/mappings', { message_id: messageId, emoji, role_id: roleId, role_name: roleName, emoji_id: emojiId })
export const deleteReactionRoleMapping = (mappingId) =>
  del(`/api/reaction-roles/mappings/${mappingId}`)
export const updateReactionRoleMessage = (messageId, title, body) =>
  patch(`/api/reaction-roles/messages/${messageId}`, { title, body })
export const createReactionRolePost = (channelId, title, body) =>
  post('/api/reaction-roles/posts', { channel_id: channelId, title, body })
export const deleteReactionRolePost = (postId) =>
  del(`/api/reaction-roles/posts/${postId}`)
export const getReactionRoleDiscordOptions = () => get('/api/reaction-roles/discord-options')
export const refreshReactionRoleDiscordOptions = () => post('/api/reaction-roles/discord-options/refresh', {})

// Monitoring dashboard (requests, outbound services, resources, errors)
export const getMonitoring = (hours = 24) => get(`/api/admin/monitoring?hours=${hours}`)

// Bot traffic: clients by user agent / IP, and the API block list
export const getBotTraffic = (hours = 24) => get(`/api/admin/bots?hours=${hours}`)
export const blockClient = (kind, pattern, reason = '') => post('/api/admin/bots/blocks', { kind, pattern, reason })
export const unblockClient = (id) => del(`/api/admin/bots/blocks/${id}`)

// Queue wait times: { matched, median_seconds, p90_seconds, queues: [...], by_hour: [...], by_day: [...] }
// days 0 = all time; queue = one queue type or '' for all; tz = minutes east of UTC
export const getQueueWaitTimes = ({ days = 30, queue = '', tz = 0 } = {}) =>
  get(`/api/admin/queue-wait-times?days=${days}&tz=${tz}${queue ? `&queue=${encodeURIComponent(queue)}` : ''}`)

// No contest games with who reported and how soon each player queued again (moderators + admins)
export const getNoContestSummary = (days = 30) => get(`/api/mod-tools/no-contests?days=${days}`)

// Admins: record a no contest game with this winner (bot rates it within ~30 s)
export const pickNoContestWinner = (noContestId, winnerId) =>
  post(`/api/mod-tools/no-contests/${noContestId}/winner`, { winner_id: winnerId, confirm: true })

// Site deploys: { available, release, rollout, history, now } (Admin > Deploys)
export const getDeploys = () => get('/api/admin/deploys')

// Force deploy: put a rolling-out canary live now, or deploy all at once ({ bot } restarts the bot too)
export const forceDeploy = ({ bot = false } = {}) => post('/api/admin/deploys/force', { bot })
