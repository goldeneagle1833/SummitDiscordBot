import { useEffect, useMemo, useState } from 'react'
import { PSO_DECK_BUILDER_URL, psoCompactLink, psoDecklist } from './PsoDeckBuilderLink'

// Play Sorcery Online's /play?decklist= link saves a copy of the deck, opens a
// private table and seats the visitor with it: the same thing "Try this Deck"
// does on Top 8 decks. Top 8 decks go through our server because Play Sorcery
// Online loads them from their Curiosa link; a builder deck lives only here, so
// the list itself goes in the link. Nothing calls Play Sorcery Online until the
// visitor taps it.
export const PSO_PLAY_URL = `${PSO_DECK_BUILDER_URL}play`

export const tryDeckLink = (decklist) =>
  `${PSO_PLAY_URL}?${new URLSearchParams({ decklist: JSON.stringify(decklist) })}`

/** The collection plus Dragonlord's Dragon, which is set aside before the game. */
export function withChampion(sideboard, champion) {
  const collection = [...(sideboard || [])]
  if (champion && !collection.some((c) => c?.name === champion)) collection.push({ name: champion, qty: 1 })
  return collection
}

/**
 * "Try this Deck" for a deck in the builder. `champion` (Dragonlord's Dragon)
 * is set aside before the game, so it goes in the collection.
 */
export default function TryBuilderDeckButton({
  deckName, avatarName, cards, spellbook, atlas, sideboard, champion, practice = false,
}) {
  const decklist = useMemo(() => {
    return psoDecklist({ deckName, avatarName, cards, spellbook, atlas, collection: withChampion(sideboard, champion) })
  }, [deckName, avatarName, cards, spellbook, atlas, sideboard, champion])
  const hasCards = decklist.atlas.length > 0 || decklist.spellbook.length > 0
  const plain = useMemo(() => tryDeckLink(decklist), [decklist])
  const [href, setHref] = useState(plain)

  useEffect(() => {
    setHref(plain)
    if (!hasCards || typeof CompressionStream === 'undefined') return undefined
    let alive = true
    psoCompactLink(decklist)
      .then((link) => { if (alive) setHref(link.replace(PSO_DECK_BUILDER_URL + '?', PSO_PLAY_URL + '?')) })
      .catch(() => { /* keep the plain link */ })
    return () => { alive = false }
  }, [decklist, plain, hasCards])

  if (!hasCards || !avatarName) return null
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      data-testid="try-builder-deck"
      aria-label={practice ? 'Open a practice table' : 'Try this Deck'}
      title="Opens a Play Sorcery Online table with this deck already loaded"
      onClick={() => navigator.sendBeacon?.(
        '/api/analytics/banner-click',
        new Blob([JSON.stringify({ banner_type: 'pso_try_builder_deck' })], { type: 'application/json' }),
      )}
      className={practice
        ? 'inline-flex items-center gap-1 text-sm px-4 py-2 rounded border border-secondary text-secondary hover:bg-secondary/10 whitespace-nowrap'
        : 'inline-flex items-center gap-1 text-sm px-3 py-1.5 rounded bg-secondary hover:bg-secondary/80 text-black font-medium whitespace-nowrap'}
    >
      {practice ? 'Open a practice table ↗' : 'Try this Deck ↗'}
    </a>
  )
}
