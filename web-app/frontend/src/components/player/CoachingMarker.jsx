import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { bookCoachHref, getCoachCard } from '@/api/coaching'

/**
 * "Coaching services available" on a coach's profile. Opens the store's booking
 * window with this coach already picked. The coach sees a link to their coach page.
 */
export default function CoachingMarker({ playerId, isSelf = false }) {
  const [card, setCard] = useState(null)

  useEffect(() => {
    let live = true
    setCard(null)
    getCoachCard(playerId).then((d) => { if (live) setCard(d) }).catch(() => null)
    return () => { live = false }
  }, [playerId])

  if (!card?.coach) return null
  const to = isSelf ? '/coaching' : bookCoachHref(card.product_id, card.coach.id)

  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-secondary/50 bg-secondary/10 px-4 py-3">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="text-secondary shrink-0" aria-hidden="true">
        <path d="M22 10 12 5 2 10l10 5 10-5Z" /><path d="M6 12v5c3 2 9 2 12 0v-5" />
      </svg>
      <div className="min-w-0 flex-1">
        <p className="font-semibold text-secondary">Coaching services available</p>
        <p className="text-xs text-text-muted">
          {isSelf
            ? 'Players can book you from your profile. Manage your services on your coach page.'
            : `${card.coach.display_name} is a Summit coach. Book a session through the Summit Store.`}
        </p>
      </div>
      <Link
        to={to}
        className="rounded-lg bg-primary hover:bg-primary-dark text-white text-sm font-semibold px-4 py-2 transition-colors"
      >
        {isSelf ? 'My coaching' : 'Book coaching'}
      </Link>
    </div>
  )
}
