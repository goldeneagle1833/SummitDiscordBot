import { get } from './client'

/** Site-wide search: matches grouped by type (players, cards, avatars, events, decks, articles). */
export const searchSite = (q, { types, limit } = {}) => {
  const params = new URLSearchParams({ q })
  if (types) params.set('types', types.join(','))
  if (limit) params.set('limit', String(limit))
  return get(`/api/search?${params}`)
}

/** "Plays like" deck finder: public event decks and staff picks only. */
export const findDecks = (q, limit = 12) =>
  get(`/api/search/decks?${new URLSearchParams({ q, limit: String(limit) })}`)
