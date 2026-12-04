import { get } from './client'

/** Site-wide search: matches grouped by type (players, cards, avatars, events, decks, articles). */
export const searchSite = (q, { types, limit, save } = {}) => {
  const params = new URLSearchParams({ q })
  if (types) params.set('types', types.join(','))
  if (limit) params.set('limit', String(limit))
  if (save) params.set('save', '1') // a finished search, kept in Admin > Saved Searches
  return get(`/api/search?${params}`)
}

/** "Plays like" deck finder: public event decks and staff picks only. */
export const findDecks = (q, limit = 12) =>
  get(`/api/search/decks?${new URLSearchParams({ q, limit: String(limit) })}`)

/** "Find a player who plays like": public profile data only (Avatars, Card Stats, featured deck). */
export const findPlayers = (q, limit = 12) =>
  get(`/api/search/players?${new URLSearchParams({ q, limit: String(limit) })}`)
