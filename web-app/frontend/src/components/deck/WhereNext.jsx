import { Link } from 'react-router-dom'
import { getAvatarImagePath } from '@/components/deck/deckPageHelpers'
import { sizedImage } from '@/utils/sizedImage'

const toTop = () => window.scrollTo(0, 0)
const q = encodeURIComponent

/**
 * "Where next" cards at the bottom of a deck page. Most visitors land on a
 * deck from a link and never open the menu, so the page itself offers the
 * next places to go: the Avatar's stats, more decks with that Avatar, the
 * player's other Top 8 finishes and the event the deck came from.
 */
export function whereNextLinks({ avatarName, playerName, eventName }) {
  const links = []
  if (avatarName) {
    links.push({
      key: 'avatar',
      to: `/avatar/${q(avatarName)}`,
      title: `${avatarName} stats`,
      text: 'Win rate, matchups and the deck guide',
      art: true,
    })
    links.push({
      key: 'avatar-decks',
      to: `/top-8?avatar=${q(avatarName)}`,
      title: `More ${avatarName} decks`,
      text: 'Every public Top 8 deck with this Avatar',
      art: true,
    })
  }
  if (playerName && eventName) {
    links.push({
      key: 'player',
      to: `/top-8?q=${q(playerName)}`,
      title: `${playerName}'s other decks`,
      text: 'Their other Top 8 finishes',
    })
  }
  if (eventName) {
    links.push({
      key: 'event',
      to: `/top-8/${q(eventName)}`,
      title: 'Back to the event',
      text: `${eventName}: standings and every deck`,
    })
  } else {
    links.push({
      key: 'meta',
      to: '/meta-report',
      title: 'Meta Report',
      text: 'Tiers and the deck to beat right now',
    })
  }
  return links
}

export default function WhereNext({ avatarName, playerName, eventName, imageFiles }) {
  const links = whereNextLinks({ avatarName, playerName, eventName })
  if (!links.length) return null
  const art = avatarName ? getAvatarImagePath(avatarName, imageFiles) : null

  return (
    <section className="border-t border-border pt-5 mb-8" data-testid="where-next">
      <h2 className="font-display text-xl text-text-primary mb-3">Where next</h2>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {links.map((l) => (
          <Link
            key={l.key}
            to={l.to}
            onClick={toTop}
            data-track-label={`Where next: ${l.key}`}
            className="flex items-center gap-3 bg-bg-surface border border-border rounded-lg p-3 hover:border-secondary/60 transition-colors"
          >
            {l.art && art ? (
              <img
                src={sizedImage(`/avatar-images/${art}`, 200)}
                alt=""
                loading="lazy"
                className="w-12 h-12 rounded-full object-cover object-[center_25%] shrink-0 border border-border"
              />
            ) : (
              <span aria-hidden="true" className="w-12 h-12 rounded-full bg-bg-raised border border-border shrink-0 flex items-center justify-center text-secondary text-lg">&rarr;</span>
            )}
            <span className="min-w-0">
              <span className="block text-sm font-semibold text-text-primary truncate">{l.title}</span>
              <span className="block text-xs text-text-muted line-clamp-2">{l.text}</span>
            </span>
          </Link>
        ))}
      </div>
    </section>
  )
}
