// Four Cores' import link: opening it shows the list as a deck on
// fourcores.gg, and the visitor taps "Save to My Decks" to keep it (signing in
// first if needed). No key or account link needed; the link is built here from
// the list already on the page, so nothing calls Four Cores until it is tapped.
export const FOUR_CORES_IMPORT_URL = 'https://fourcores.gg/deck/import'

/**
 * Plain-text list in Four Cores' grammar: "<count> <name>" lines under
 * Avatar / Spellbook / Atlas / Collection headings. Takes the same decklist
 * object psoDecklist() builds ({ avatar, spellbook, atlas, collection } with
 * [name, qty] pairs).
 */
export function fourCoresList(decklist) {
  const lines = []
  const section = (heading, rows) => {
    if (!rows?.length) return
    lines.push(heading)
    for (const [name, qty] of rows) lines.push(`${qty} ${name}`)
  }
  if (decklist?.avatar) lines.push('Avatar', `1 ${decklist.avatar}`)
  section('Spellbook', decklist?.spellbook)
  section('Atlas', decklist?.atlas)
  section('Collection', decklist?.collection)
  return lines.join('\n')
}

/** `source` is only sent for public pages (Top 8 decks); never for ranked decks. */
export function fourCoresLink(decklist, { source } = {}) {
  const params = new URLSearchParams()
  const name = (decklist?.name || '').trim().slice(0, 100)
  if (name) params.set('name', name)
  if (source && source.startsWith('https://')) params.set('source', source)
  params.set('list', fourCoresList(decklist))
  return FOUR_CORES_IMPORT_URL + '?' + params
}
