const ELEMENT_IMG = '/static/images/elements/'
const ELEMENT_FILE = { Earth: 'earth.png', Fire: 'fire.png', Water: 'water.png', Air: 'wind.png' }

export function ElementIcons({ elements, size = 'w-4 h-4' }) {
  if (!elements?.length) return null
  return (
    <span className="inline-flex gap-0.5 align-middle">
      {elements.map((el) => {
        const file = ELEMENT_FILE[el]
        if (!file) return <span key={el} className="text-xs">{el}</span>
        return <img key={el} src={`${ELEMENT_IMG}${file}`} alt={el} title={el} className={size} />
      })}
    </span>
  )
}

// Display order and labels for result groups
export const GROUPS = [
  { key: 'players', label: 'Players' },
  { key: 'played_by', label: 'Players known for it' },
  { key: 'avatars', label: 'Avatars' },
  { key: 'cards', label: 'Cards' },
  { key: 'decks', label: 'Decks' },
  { key: 'events', label: 'Top 8 events' },
  { key: 'articles', label: 'Articles' },
]

export function resultTitle(type, item) {
  switch (type) {
    case 'players':
    case 'played_by': return item.display_name
    case 'decks': return item.deck_name
    case 'articles': return item.title
    default: return item.name
  }
}

export function resultSubtitle(type, item) {
  switch (type) {
    case 'cards': return [item.type, item.elements].filter(Boolean).join(' · ')
    case 'decks': return [item.avatar, item.player, item.featured ? 'Featured deck' : item.event].filter(Boolean).join(' · ')
    case 'played_by': return [item.for, item.reason].filter(Boolean).join(' · ')
    case 'events': return [item.date, item.players ? `${item.players} players` : null].filter(Boolean).join(' · ')
    case 'articles': return item.author ? `by ${item.author}` : ''
    default: return ''
  }
}

export function playerPicture(player) {
  if (player.picture_url) return player.picture_url
  if (player.provider === 'discord' && player.avatar)
    return `https://cdn.discordapp.com/avatars/${player.user_id}/${player.avatar}.png?size=32`
  if (player.provider === 'google' && player.avatar) return player.avatar
  return null
}

/** Questions about a person rather than a deck: "a player who plays ...", "someone who ...". */
export const PLAYER_QUESTION = /\b(players?|someone|somebody|people|anyone|who plays|opponent)\b/i

export const PLAYER_EXAMPLES = [
  'a player who plays aggressive Fire',
  'someone who plays Pathfinder',
  'control players who use lots of removal',
  'who plays flyers in Air',
]

/** Questions about single cards: "aggro cards", "a card that draws". */
export const CARD_QUESTION = /\b(cards?|minions?|spells?|artifacts?|auras?)\b/i

export const CARD_EXAMPLES = [
  'Cheap aggro Fire minions',
  'Water removal',
  'Flyers with haste',
  'Card draw in Air',
]

export const DECK_EXAMPLES = [
  'Fast fire deck with lots of flyers',
  'Slow water control with removal',
  'Big earth minions that win late',
  'Go wide with lots of cheap minions',
]

/** Site link for a search result (path parts encoded here, not by the API). */
export function resultLink(type, item) {
  const e = encodeURIComponent
  switch (type) {
    case 'players':
    case 'played_by': return `/player/${e(item.user_id)}`
    case 'avatars': return `/avatar/${e(item.name)}`
    case 'cards': return `/card/${e(item.name)}`
    case 'events': return `/top-8/${e(item.folder)}`
    case 'decks': return item.owner_id ? `/player/${e(item.owner_id)}` : `/deck-rec/${e(item.deck_id)}`
    case 'articles': return item.page
    default: return item.page || '/'
  }
}

export function resultKey(type, item) {
  return `${type}:${item.deck_id || item.user_id || item.folder || item.id || item.name}`
}
