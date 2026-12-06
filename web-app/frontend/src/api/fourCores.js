import { get, del } from './client'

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
