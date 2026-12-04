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
export const findDecks = (q, limit = 12, { save = true, offset = 0 } = {}) => {
  const params = new URLSearchParams({ q, limit: String(limit) })
  if (!save) params.set('save', '0')
  if (offset) params.set('offset', String(offset)) // "Show more": the next page, nothing repeated
  return get(`/api/search/decks?${params}`)
}

/** "Find a player who plays like": public profile data only (Avatars, Card Stats, featured deck). */
export const findPlayers = (q, limit = 12, { save = true, offset = 0 } = {}) => {
  const params = new URLSearchParams({ q, limit: String(limit) })
  if (!save) params.set('save', '0')
  if (offset) params.set('offset', String(offset)) // "Show more": the next page, nothing repeated
  return get(`/api/search/players?${params}`)
}

/** "Find a card": single cards that fit a style, element or ability (styles set in Admin > Search Styles). */
export const findCards = (q, limit = 12, { save = true, offset = 0 } = {}) => {
  const params = new URLSearchParams({ q, limit: String(limit) })
  if (!save) params.set('save', '0')
  if (offset) params.set('offset', String(offset)) // "Show more": the next page, nothing repeated
  return get(`/api/search/cards?${params}`)
}

/** One saved entry for an Everything search, counting every section it showed. */
export const logSearch = (q, results) =>
  get(`/api/search/log?${new URLSearchParams({ q, results: String(results) })}`).catch(() => {})
