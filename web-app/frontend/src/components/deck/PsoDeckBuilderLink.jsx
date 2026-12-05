import { useEffect, useMemo, useState } from 'react'

// Play Sorcery Online's deck link: opening it saves an editable copy of the
// deck in the visitor's PSO "My Decks" and opens it in PSO's deck builder.
// No sign-in or key needed; the link is built here from the list already on
// the page, so nothing calls PSO until the visitor taps it.
export const PSO_DECK_BUILDER_URL = 'https://playsorceryonline.com/'

const isSite = (card) => /site/i.test(card?.type || '')
const isAvatar = (card) => /avatar/i.test(card?.type || '')

function pairs(cards) {
  const totals = new Map()
  for (const c of cards || []) {
    const name = (c?.name || '').trim()
    // Saved lists use qty, Curiosa lists use quantity, event JSON has one row per copy
    const qty = Number(c?.qty ?? c?.quantity ?? 1) || 0
    if (!name || qty <= 0) continue
    totals.set(name, (totals.get(name) || 0) + qty)
  }
  return [...totals.entries()]
}

/**
 * PSO's decklist JSON: { name, avatar, atlas, spellbook, collection } with
 * [card name, quantity] pairs. Pass either `cards` (spellbook + atlas in one
 * list, each card with a `type`) or `spellbook` and `atlas` separately;
 * `collection` is the deck's sideboard.
 */
export function psoDecklist({ deckName, avatarName, cards, spellbook, atlas, collection }) {
  const merged = cards || [...(spellbook || []), ...(atlas || []).map((c) => ({ ...c, type: c?.type || 'Site' }))]
  const main = merged.filter((c) => !isAvatar(c))
  const decklist = {}
  const name = (deckName || '').trim().slice(0, 120)
  if (name) decklist.name = name
  if (avatarName && avatarName !== 'Unknown') decklist.avatar = avatarName
  decklist.atlas = pairs(main.filter(isSite))
  decklist.spellbook = pairs(main.filter((c) => !isSite(c)))
  const coll = pairs((collection || []).filter((c) => !isAvatar(c)))
  if (coll.length) decklist.collection = coll
  return decklist
}

export function psoPlainLink(decklist) {
  return PSO_DECK_BUILDER_URL + '?' + new URLSearchParams({ decklist: JSON.stringify(decklist) })
}

function toBase64Url(bytes) {
  let bin = ''
  for (let i = 0; i < bytes.length; i += 0x8000) {
    bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  }
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

/** Compact form PSO recommends: z.<base64url(deflate-raw(JSON))>. */
export async function psoCompactLink(decklist) {
  const json = new TextEncoder().encode(JSON.stringify(decklist))
  const stream = new ReadableStream({
    start(controller) { controller.enqueue(json); controller.close() },
  }).pipeThrough(new CompressionStream('deflate-raw'))
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer())
  return PSO_DECK_BUILDER_URL + '?' + new URLSearchParams({ decklist: 'z.' + toBase64Url(bytes) })
}

export default function PsoDeckBuilderLink({
  deckName, avatarName, cards, spellbook, atlas, collection, className = '', label = 'Open in PSO deck builder ↗',
}) {
  const decklist = useMemo(
    () => psoDecklist({ deckName, avatarName, cards, spellbook, atlas, collection }),
    [deckName, avatarName, cards, spellbook, atlas, collection],
  )
  const hasCards = Boolean(decklist.avatar) || decklist.atlas.length > 0 || decklist.spellbook.length > 0
  const plain = useMemo(() => psoPlainLink(decklist), [decklist])
  const [href, setHref] = useState(plain)

  useEffect(() => {
    setHref(plain)
    if (!hasCards || typeof CompressionStream === 'undefined') return undefined
    let alive = true
    psoCompactLink(decklist)
      .then((link) => { if (alive) setHref(link) })
      .catch(() => { /* keep the plain link */ })
    return () => { alive = false }
  }, [decklist, plain, hasCards])

  if (!hasCards) return null

  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title="Saves a copy in your Play Sorcery Online My Decks and opens it in the deck builder"
      className={className || 'text-sm text-secondary hover:underline'}
      onClick={() => navigator.sendBeacon?.('/api/analytics/banner-click',
        new Blob([JSON.stringify({ banner_type: 'pso_deck_builder' })], { type: 'application/json' }))}
    >
      {label}
    </a>
  )
}
