import { get, post, put, patch, del } from './client'

// Public
export const listBrackets = () => get('/api/brackets')
export const getBracket = (slug) => get(`/api/brackets/${slug}`)

export const getBracketMarks = () => get('/api/brackets/marks')
// The running season's weakest avatars and who each sends to the underdog bracket (home page board)
export const getUnderdogLeaderboard = () => get('/api/brackets/underdog-leaderboard')
export const getPlayerPostseason = (userId) =>
  get(`/api/brackets/player/${encodeURIComponent(userId)}`)
export const getBracketDecks = (slug) => get(`/api/brackets/${slug}/decks`)
export const getBracketDeck = (slug, seed) => get(`/api/brackets/${slug}/decks/${seed}`)

// Logged-in players
export const getMyBracketMatches = () => get('/api/brackets/my-matches')
export const reportBracketMatch = (slug, matchNo, winnerUserId) =>
  post(`/api/brackets/${slug}/matches/${matchNo}/report`, { winner_user_id: winnerUserId })
export const confirmBracketMatch = (slug, matchNo, agree) =>
  post(`/api/brackets/${slug}/matches/${matchNo}/confirm`, { agree })
export const submitBracketDeck = (slug, deckUrl) =>
  post(`/api/brackets/${slug}/deck`, { deck_url: deckUrl })
export const openBracketMatchTable = (slug, matchNo) =>
  post(`/api/brackets/${slug}/matches/${matchNo}/table`, {})

// Bracket organizers (and admins): their own community brackets
export const organizerSearchPlayers = (q) =>
  get(`/api/brackets/organizer/search-players?q=${encodeURIComponent(q)}`)

// Admin. Organizers use the same calls for the community brackets they run.
export const adminListBrackets = (mine = false) =>
  get(`/api/admin/brackets${mine ? '?mine=1' : ''}`)
export const adminGetBracket = (slug) => get(`/api/admin/brackets/${slug}`)
export const adminPreviewBracket = (slug) => get(`/api/admin/brackets/${slug}/preview`)
export const adminGetSeedPool = (source, event, exclude = []) =>
  get(
    `/api/admin/brackets/seed-pool?source=${encodeURIComponent(source)}` +
      (event ? `&event=${encodeURIComponent(event)}` : '') +
      (exclude.length ? `&exclude=${encodeURIComponent(exclude.join(','))}` : ''),
  )
export const adminSyncTickets = () => post('/api/admin/brackets/sync-tickets', {})
export const adminCreateBracket = (body) => post('/api/admin/brackets', body)
export const adminUpdateBracket = (slug, body) => patch(`/api/admin/brackets/${slug}`, body)
export const adminSetEntrants = (slug, entrants) =>
  put(`/api/admin/brackets/${slug}/entrants`, { entrants })
export const adminShuffleSeeds = (slug) => post(`/api/admin/brackets/${slug}/shuffle`, {})
export const adminMoveEntrant = (slug, seed, toSeed) =>
  post(`/api/admin/brackets/${slug}/move`, { seed, to_seed: toSeed })
export const adminPublishBracket = (slug) => post(`/api/admin/brackets/${slug}/publish`, {})
export const adminUnpublishBracket = (slug) => post(`/api/admin/brackets/${slug}/unpublish`, {})
export const adminSwapBracketPlayers = (slug, seed, withSeed) =>
  post(`/api/admin/brackets/${slug}/swap`, { seed, with_seed: withSeed })
export const adminReplaceBracketPlayer = (slug, seed, player) =>
  post(`/api/admin/brackets/${slug}/replace`, {
    seed,
    user_id: player.user_id,
    display_name: player.display_name,
  })
export const adminPublishBracketToTop8 = (slug) =>
  post(`/api/admin/brackets/${slug}/top8`, {})
export const adminSetMatchResult = (slug, matchNo, winnerUserId) =>
  post(`/api/admin/brackets/${slug}/matches/${matchNo}/result`, { winner_user_id: winnerUserId })
export const adminResetMatch = (slug, matchNo) =>
  post(`/api/admin/brackets/${slug}/matches/${matchNo}/reset`, {})
export const adminSetMatchReplay = (slug, matchNo, replayUrl) =>
  post(`/api/admin/brackets/${slug}/matches/${matchNo}/replay`, { replay_url: replayUrl })
export const adminClearMatchReplay = (slug, matchNo) =>
  del(`/api/admin/brackets/${slug}/matches/${matchNo}/replay`)
export const adminSubmitBracketDeck = (slug, seed, deckUrl) =>
  post(`/api/admin/brackets/${slug}/decks`, { seed, deck_url: deckUrl })
export const adminDeleteBracketDeck = (slug, seed) =>
  del(`/api/admin/brackets/${slug}/decks/${seed}`)
export const adminDeleteBracket = (slug) => del(`/api/admin/brackets/${slug}`)
