import { Link } from 'react-router-dom'
import { getAvatarImagePath } from '@/components/deck/deckPageHelpers'
import { sizedImage } from '@/utils/sizedImage'

const PLACES = ['1st', '2nd', '3rd', '4th', '5th', '6th', '7th', '8th']
const toTop = () => window.scrollTo(0, 0)

/**
 * Bottom of a deck page: a "Next deck" button and more of the same event's
 * Top 8, so people can keep browsing without going back. "Next" follows the
 * finishing order and wraps round; a deck outside the Top 8 starts at 1st.
 */
export default function MoreFromEvent({ decks, eventName, currentId, imageFiles }) {
  const list = decks || []
  const at = list.findIndex((d) => d.deck_id === currentId)
  const others = [...list.slice(at + 1), ...list.slice(0, Math.max(at, 0))]
  if (!others.length) return null
  const next = others[0]

  return (
    <section className="border-t border-border pt-5 mb-8" data-testid="more-from-event" data-pill="More decks">
      <Link
        to={`/deck-rec/${encodeURIComponent(next.deck_id)}`}
        onClick={toTop}
        className="block text-center sm:inline-block rounded-soft bg-secondary text-bg-base font-semibold text-sm px-5 py-2.5 hover:opacity-90"
      >
        Next deck: {next.avatar_name} by {next.player_name} &rarr;
      </Link>
      <h2 className="font-display text-xl text-text-primary mt-5 mb-3">More from {eventName}</h2>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {others.slice(0, 4).map((d) => {
          const art = getAvatarImagePath(d.avatar_name, imageFiles)
          return (
            <Link
              key={d.deck_id}
              to={`/deck-rec/${encodeURIComponent(d.deck_id)}`}
              onClick={toTop}
              className="bg-bg-surface border border-border rounded-lg overflow-hidden hover:border-secondary/60"
            >
              {art && (
                <img src={sizedImage(`/avatar-images/${art}`, 400)} alt="" loading="lazy" className="w-full h-24 sm:h-32 object-cover object-[center_30%]" />
              )}
              <div className="px-3 py-2">
                <div className="text-sm font-semibold text-text-primary truncate">{d.avatar_name}</div>
                <div className="text-xs text-text-muted truncate">{PLACES[d.place - 1]} &middot; {d.player_name}</div>
              </div>
            </Link>
          )
        })}
      </div>
    </section>
  )
}
