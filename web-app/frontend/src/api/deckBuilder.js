import { get, post, put, del } from './client'

export const fetchDeckFromUrl = (url) =>
  post('/api/deck-builder/fetch', { url })

/** A deck picked from site search / the deck finder (event decks, staff picks, featured decks). */
export const fetchDeckFromSearch = (deckId) =>
  post('/api/deck-builder/from-search', { deck_id: deckId })

export const fetchAllCards = () =>
  get('/api/deck-builder/all-cards')

export const saveNewDeck = (data) =>
  post('/api/deck-builder/save', data)

export const updateSavedDeck = (id, data) =>
  put(`/api/deck-builder/${id}`, data)

export const listMyDecks = (search) =>
  get(`/api/deck-builder/my-decks${search ? `?q=${encodeURIComponent(search)}` : ''}`)

export const loadSavedDeck = (id) =>
  get(`/api/deck-builder/${id}`)

/** A player's public deck builder decks (profile Decks tab). */
export const getPlayerPublicDecks = (playerId) =>
  get(`/api/deck-builder/player/${encodeURIComponent(playerId)}/public`)

/** One saved deck: public ones for anyone, private ones for the owner. */
export const getPublicDeck = (id) =>
  get(`/api/deck-builder/public-deck/${id}`)

export const deleteSavedDeck = (id) =>
  del(`/api/deck-builder/${id}`)

/** Quick Public / Private switch; the deck's cards are not touched. */
export const setDeckVisibility = (id, isPublic) =>
  put(`/api/deck-builder/${id}/visibility`, { is_public: isPublic })

/**
 * Count a deck builder action for Admin > Deck Builder Usage (counts only).
 * Sent as a beacon so it survives the page changing right after (Copy to
 * deck builder). Never throws.
 */
export function trackBuilder(event, detail = '') {
  const body = JSON.stringify({ event, detail })
  try {
    if (typeof navigator !== 'undefined' && navigator.sendBeacon
      && navigator.sendBeacon('/api/deck-builder/track', new Blob([body], { type: 'application/json' }))) return
  } catch { /* fall through */ }
  post('/api/deck-builder/track', { event, detail }).catch(() => {})
}

/** First part of the page address (deck-rec, top-8, player ...) for "where from" counts. */
export const pageKind = () => {
  try {
    return (window.location.pathname.split('/')[1] || 'other').slice(0, 30)
  } catch {
    return 'other'
  }
}
