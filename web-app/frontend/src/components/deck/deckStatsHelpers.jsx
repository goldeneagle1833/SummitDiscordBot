// Card list helpers for the player deck stats page (pages/DeckStats.jsx).
export const TCGPLAYER_IMPACT_LINK = 'https://partner.tcgplayer.com/c/5746741/1780961/21018'

export function buildTcgPlayerUrl(cards) {
  if (!cards?.length) return null
  const cardList = cards.map((c) => `${c.quantity || 1} ${c.name}`).join('||')
  const massEntryUrl =
    'https://www.tcgplayer.com/massentry?productline=Sorcery+Contested+Realm&c=' +
    encodeURIComponent(cardList)
  return TCGPLAYER_IMPACT_LINK + '?u=' + encodeURIComponent(massEntryUrl)
}

export function collectAllCards(deck) {
  const all = []
  for (const section of ['spellbook', 'atlas', 'sideboard']) {
    if (deck[section]) all.push(...deck[section])
  }
  return all
}
