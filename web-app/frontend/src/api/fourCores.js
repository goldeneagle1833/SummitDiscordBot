import { get, post, put, del } from './client'

/** { enabled, linked, username?, linked_at? } for the signed-in player. */
export const getFourCoresAccount = () => get('/api/four-cores/account')

export const unlinkFourCores = () => del('/api/four-cores/account')

/** The signed-in player's Four Cores decks (Summit's saved copy, refreshed at most once a minute). */
export const listFourCoresDecks = () => get('/api/four-cores/decks')

/** One Four Cores deck in the Deck Visualizer's shape. */
export const loadFourCoresDeck = (id) => get(`/api/four-cores/decks/${encodeURIComponent(id)}`)

/** Starts the link: a full page visit to Four Cores' approve screen and back. */
export const fourCoresLinkHref = (returnPath) =>
  `/auth/fourcores/start?${new URLSearchParams({ next: returnPath || '/' })}`

/** A profile's Decks tab: the owner gets every deck, visitors only the ones shown on the profile. */
export const getProfileFourCoresDecks = (playerId) =>
  get(`/api/four-cores/profile/${encodeURIComponent(playerId)}`)

/** Owner: show or hide one deck on their profile. */
export const setFourCoresDeckShown = (deckId, shown) =>
  put(`/api/four-cores/decks/${encodeURIComponent(deckId)}/shown`, { shown })

const profileDeckPath = (playerId, deckId) =>
  `/api/four-cores/profile/${encodeURIComponent(playerId)}/decks/${encodeURIComponent(deckId)}`

/** One deck shown on a profile, in the Deck Rec page's shape (fast part). */
export const getProfileDeckInfo = (playerId, deckId) => get(`${profileDeckPath(playerId, deckId)}/info`)

/** The same deck plus community builds like it (slow part, loaded after). */
export const getProfileDeckRecommendations = (playerId, deckId) =>
  get(`${profileDeckPath(playerId, deckId)}/recommendations`)

/** Close the profile's "Link your Four Cores account" bar for good. */
export const dismissFourCoresPrompt = () => post('/api/four-cores/account/dismiss-prompt', {})
