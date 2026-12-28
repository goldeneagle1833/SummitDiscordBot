import { useEffect, useState } from 'react'
import { searchTop8Card } from '@/api/events'
import DecksLink from '@/components/deck/DecksLink'

/**
 * Card page: on to the Top 8 page filtered to decks that run this card.
 * Stays hidden until we know at least one event deck does.
 */
export default function CardDecksLink({ cardName }) {
  const [found, setFound] = useState(null)

  useEffect(() => {
    let cancelled = false
    setFound(null)
    searchTop8Card(cardName)
      .then((r) => {
        const events = Object.values(r?.matches || {})
        const decks = events.reduce((n, list) => n + list.length, 0)
        if (!cancelled && decks > 0) setFound({ decks, events: events.length })
      })
      .catch(() => {}) // the card page works without it
    return () => { cancelled = true }
  }, [cardName])

  if (!found) return null
  return (
    <div className="pb-2" data-testid="card-decks">
      <DecksLink to={`/top-8?card=${encodeURIComponent(cardName)}`}>Decks that run this card</DecksLink>
      <p className="text-xs text-text-muted mt-1 text-center sm:text-left">
        {found.decks} tournament {found.decks === 1 ? 'deck' : 'decks'} across {found.events} {found.events === 1 ? 'event' : 'events'}
      </p>
    </div>
  )
}
