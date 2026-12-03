import { get, post, put, del } from './client'

export const fetchDeckFromUrl = (url) =>
  post('/api/deck-builder/fetch', { url })

// The full card list is big and the same for everyone: fetch it once per page load
let allCardsPromise = null
export const fetchAllCards = () => {
  if (!allCardsPromise) {
    allCardsPromise = get('/api/deck-builder/all-cards').catch((err) => {
      allCardsPromise = null
      throw err
    })
  }
  return allCardsPromise
}

export const saveNewDeck = (data) =>
  post('/api/deck-builder/save', data)

export const updateSavedDeck = (id, data) =>
  put(`/api/deck-builder/${id}`, data)

export const listMyDecks = (search) =>
  get(`/api/deck-builder/my-decks${search ? `?q=${encodeURIComponent(search)}` : ''}`)

export const loadSavedDeck = (id) =>
  get(`/api/deck-builder/${id}`)

export const deleteSavedDeck = (id) =>
  del(`/api/deck-builder/${id}`)

// deck_builder pilot
let pilotPromise = null
/** Whether this visitor gets the new Deck Builder. Asked once per page load. */
export const fetchBuilderPilot = () => {
  if (!pilotPromise) {
    pilotPromise = get('/api/deck-builder/pilot')
      .then((r) => !!r?.enabled)
      .catch(() => { pilotPromise = null; return false })
  }
  return pilotPromise
}

export const setDeckSharing = (id, enabled) =>
  post(`/api/deck-builder/${id}/share`, { enabled })

export const loadSharedDeck = (token) =>
  get(`/api/deck-builder/shared/${encodeURIComponent(token)}`)

export const fetchSuggestions = ({ avatar, cards, limit }) =>
  post('/api/deck-builder/suggestions', { avatar, cards, limit })

export const setDeckOnProfile = (id, enabled) =>
  post(`/api/deck-builder/${id}/profile`, { enabled })

export const fetchPlayerBuilderDecks = (playerId) =>
  get(`/api/deck-builder/player/${encodeURIComponent(playerId)}/decks`)
