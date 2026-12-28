import { useEffect, useMemo, useState } from 'react'
import useMediaQuery from '@/hooks/useMediaQuery'
import { fourCoresLink } from './FourCoresDeckLink'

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

const beacon = (bannerType) => navigator.sendBeacon?.('/api/analytics/banner-click',
  new Blob([JSON.stringify({ banner_type: bannerType })], { type: 'application/json' }))

/** Phones and tablets open decks in Four Cores first; computers in PSO first. */
export const PHONE_QUERY = '(max-width: 767px), (hover: none) and (pointer: coarse)'

/**
 * "Open this deck elsewhere" links. On a computer the main link is Play
 * Sorcery Online's deck builder with a small Four Cores link beside it; on a
 * phone it is the other way round. `source` (the page's own https link) is
 * passed to Four Cores only on public Top 8 pages. `fourCoresUrl` is for a
 * deck that already lives on Four Cores: the Four Cores link opens it there
 * instead of importing a copy.
 */
export default function PsoDeckBuilderLink({
  deckName, avatarName, cards, spellbook, atlas, collection, className = '', label, source, fourCores = true, fourCoresUrl,
}) {
  const decklist = useMemo(
    () => psoDecklist({ deckName, avatarName, cards, spellbook, atlas, collection }),
    [deckName, avatarName, cards, spellbook, atlas, collection],
  )
  const hasCards = Boolean(decklist.avatar) || decklist.atlas.length > 0 || decklist.spellbook.length > 0
  const plain = useMemo(() => psoPlainLink(decklist), [decklist])
  const [href, setHref] = useState(plain)
  const fourCoresHref = useMemo(
    () => (fourCoresUrl && fourCoresUrl.startsWith('https://fourcores.gg/') ? fourCoresUrl : fourCoresLink(decklist, { source })),
    [decklist, source, fourCoresUrl],
  )
  const isPhone = useMediaQuery(PHONE_QUERY)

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
  // Decks already on Four Cores link there themselves; only offer PSO
  const showFourCores = fourCores

  const mainClass = className || 'text-sm text-secondary hover:underline'
  const smallClass = 'text-xs text-text-muted hover:text-secondary hover:underline whitespace-nowrap'
  const pso = (main) => (
    <a
      key="pso"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title="Saves a copy in your Play Sorcery Online My Decks and opens it in the deck builder"
      className={main ? mainClass : smallClass}
      onClick={() => beacon('pso_deck_builder')}
    >
      {main ? (label || 'Open in PSO deck builder ↗') : 'or PSO ↗'}
    </a>
  )
  const fourCoresLinkEl = (main) => (
    <a
      key="fourcores"
      href={fourCoresHref}
      target="_blank"
      rel="noopener noreferrer"
      title={fourCoresUrl ? 'Opens this deck on Four Cores' : 'Opens this list in Four Cores, where you can save it to your decks'}
      className={main ? mainClass : smallClass}
      onClick={() => beacon('four_cores_deck')}
    >
      {main ? 'Open in Four Cores ↗' : 'or Four Cores ↗'}
    </a>
  )

  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
      {!showFourCores ? pso(true) : isPhone ? [fourCoresLinkEl(true), pso(false)] : [pso(true), fourCoresLinkEl(false)]}
    </span>
  )
}
