import { get, post, patch, del, ApiError } from './client'
import { ensureSiteSession, refreshSiteSession, isGateRejection } from './siteSession'

// { guilds: [...cards with season totals], mine, logged_in, can_create, limits }
export const listGuilds = () => get('/api/community-groups')

// One guild: info, approved media, members (with season records), my_role;
// leaders/officers/moderators also get media_review + invites
export const getGuild = (id) => get(`/api/community-groups/${id}`)

// { guild, problem, logged_in, already_member, guild_count, max_guilds } for an invite link
export const getInvite = (code) => get(`/api/community-groups/invite/${encodeURIComponent(code)}`)

// { guilds: [{ id, name, tag, role, emblem_url }] } for a profile
export const getPlayerGuilds = (playerId) => get(`/api/player/${playerId}/community-groups`)

// { guild: { id, name, tag } }
export const createGuild = (fields) => post('/api/community-groups', fields)
export const editGuild = (id, fields) => patch(`/api/community-groups/${id}`, fields)
export const disbandGuild = (id, reason) => request('DELETE', `/api/community-groups/${id}`, { reason })
export const joinGuild = (code, identityAvatar) =>
  post(`/api/community-groups/join/${encodeURIComponent(code)}`, { identity_avatar: identityAvatar || null })
export const leaveGuild = (id) => post(`/api/community-groups/${id}/leave`)
export const setMemberRole = (id, userId, role) => post(`/api/community-groups/${id}/members/${userId}/role`, { role })
export const kickMember = (id, userId) => post(`/api/community-groups/${id}/members/${userId}/kick`)
export const transferLeader = (id, userId) => post(`/api/community-groups/${id}/transfer`, { user_id: userId })

// { invite: { code, url, expires_at, max_uses, uses } }
export const createInvite = (id, days, maxUses) => post(`/api/community-groups/${id}/invites`, { days, max_uses: maxUses || null })
export const revokeInvite = (id, code) => del(`/api/community-groups/${id}/invites/${code}`)

// Video: a YouTube link, waits for a moderator
export const submitVideo = (id, url) => post(`/api/community-groups/${id}/media/video`, { url })
// Take down the live emblem / banner / video (leader, or a moderator with a reason)
export const removeMedia = (id, kind, reason) => request('DELETE', `/api/community-groups/${id}/media/${kind}`, { reason })

// { tags: { playerId: { id, name, tag } } } the guild tag beside each player's name
export const getGuildTags = () => get('/api/community-groups/tags')
// Show this guild's tag beside my name
export const setMainGuild = (id) => post(`/api/community-groups/${id}/me/main`)

// The Avatar this member stands for in the guild ('' clears it); one member per Avatar
export const setIdentityAvatar = (id, avatar) => post(`/api/community-groups/${id}/me/avatar`, { avatar: avatar || '' })

// Rivals (leader/officers, up to limits.max_rivals)
export const addRival = (id, rivalId) => post(`/api/community-groups/${id}/rivals`, { rival_id: rivalId })
// Give Props on an activity item, or take them back: { given, props }
export const giveProps = (id, key, userId) => post(`/api/community-groups/${id}/activity/props`, { key, user_id: userId })
// Reply to an activity item (up to 140 letters): { reply }
export const replyToActivity = (id, key, userId, body) => post(`/api/community-groups/${id}/activity/replies`, { key, user_id: userId, body })
// Remove a reply (author, leader/officers, moderators)
export const removeActivityReply = (id, replyId) => del(`/api/community-groups/${id}/activity/replies/${replyId}`)
// Show or hide your main guild's banner behind your profile and leaderboard row
export const setGuildBanner = (show) => post('/api/community-groups/me/banner', { show })
export const removeRival = (id, rivalId) => del(`/api/community-groups/${id}/rivals/${rivalId}`)

// Mod Tools > Guilds: { pending, recent, guilds }
export const getGuildReviewQueue = () => get('/api/mod/community-groups')
export const reviewGuildMedia = (mediaId, action, reason) => post(`/api/mod/community-groups/media/${mediaId}/${action}`, { reason })

// DELETE with a JSON body (the shared del() sends none)
async function request(method, url, body) {
  const send = () => fetch(`${import.meta.env.VITE_API_BASE_URL || ''}${url}`, {
    method,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  })
  await ensureSiteSession().catch(() => {})
  let res = await send()
  let data = await res.json().catch(() => ({}))
  if (!res.ok && isGateRejection(res, data)) {
    await refreshSiteSession().catch(() => {})
    res = await send()
    data = await res.json().catch(() => ({}))
  }
  if (!res.ok) throw new ApiError(res.status, data.error || res.statusText)
  return data
}

// Emblem or banner picture (multipart), waits for a moderator.
// crop = { x, y, w } in fractions of the picture, or null for the centre.
export async function uploadGuildPicture(id, kind, file, crop) {
  const form = () => {
    const fd = new FormData()
    fd.append('image', file, file.name || 'picture.jpg')
    if (crop) {
      fd.append('crop_x', String(crop.x))
      fd.append('crop_y', String(crop.y))
      fd.append('crop_w', String(crop.w))
    }
    return fd
  }
  const url = `${import.meta.env.VITE_API_BASE_URL || ''}/api/community-groups/${id}/media/${kind}`
  const send = () => fetch(url, { method: 'POST', credentials: 'include', body: form() })
  await ensureSiteSession().catch(() => {})
  let res = await send()
  let data = await res.json().catch(() => ({}))
  if (!res.ok && isGateRejection(res, data)) {
    await refreshSiteSession().catch(() => {})
    res = await send()
    data = await res.json().catch(() => ({}))
  }
  if (res.status === 413) throw new ApiError(413, 'That picture is too big. Try a smaller one.')
  if (!res.ok) throw new ApiError(res.status, data.error || res.statusText)
  return data
}
