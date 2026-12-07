// Shared by the deck pages (Deck Rec / profile decks and match deck snapshots)

const TCGPLAYER_IMPACT_LINK = 'https://partner.tcgplayer.com/c/5746741/1780961/21018'

function normalize(str) {
  return str.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]/g, '')
}

/** The avatar image file for an avatar name, from the avatar image list. */
export function getAvatarImagePath(name, files) {
  if (!name || !files?.length) return null
  const norm = normalize(name)
  for (const img of files) {
    if (normalize(img.replace(/\.(png|jpg|jpeg|webp)$/i, '')) === norm) return img
  }
  for (const img of files) {
    if (normalize(img.replace(/\.(png|jpg|jpeg|webp)$/i, '')).includes(norm)) return img
  }
  return null
}

/** TCGPlayer mass-entry link (affiliate) for cards given as { name, qty }. */
export function buildTcgPlayerUrl(cards) {
  if (!cards?.length) return null
  const cardList = cards.map((c) => `${c.qty || c.quantity || 1} ${c.name}`).join('||')
  const massEntryUrl =
    'https://www.tcgplayer.com/massentry?productline=Sorcery+Contested+Realm&c=' +
    encodeURIComponent(cardList)
  return TCGPLAYER_IMPACT_LINK + '?u=' + encodeURIComponent(massEntryUrl)
}
