import { useEffect, useState } from 'react'
import { getAvatarImageFiles } from '@/api/cards'
import { getWinRateColor } from '@/utils/winRateColor'
import AvatarArtCard from './AvatarArtCard'
import { DeckListModal } from './FeaturedDeck'
import PsoDeckBuilderLink from '@/components/deck/PsoDeckBuilderLink'
import { getProfileFourCoresDecks, setFourCoresDeckShown, fourCoresLinkHref } from '@/api/fourCores'

const ELEMENT_COLORS = {
  AIR: 'text-sky-300 border-sky-300/40',
  EARTH: 'text-amber-300 border-amber-300/40',
  FIRE: 'text-red-400 border-red-400/40',
  WATER: 'text-blue-400 border-blue-400/40',
}

/** Avatar art file names, loaded once for the tiles. */
export function useAvatarImageFiles() {
  const [files, setFiles] = useState([])
  useEffect(() => {
    let active = true
    getAvatarImageFiles().then((f) => active && setFiles(f || [])).catch(() => {})
    return () => { active = false }
  }, [])
  return files
}

const count = (rows = []) => rows.reduce((n, c) => n + (Number(c.quantity ?? c.qty) || 0), 0)

/** One deck as a tile in the same style as the Featured Deck: avatar art, name, record. */
function DeckTile({ deck: d, imageFiles, onOpen, toggle }) {
  const rec = d.record
  return (
    <section aria-label={d.name} className="relative">
      {toggle}
      <button type="button" onClick={onOpen} aria-label={`Show the cards in ${d.name}`} className="block w-full h-full text-left">
        <AvatarArtCard name={d.avatar || ''} imageFiles={imageFiles} className="h-full min-h-[170px] hover:border-secondary/60 transition-colors">
          <div className="flex flex-wrap items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-gray-300 pr-36">
            {d.elements?.length ? d.elements.map((el) => (
              <span key={el} className={`px-1.5 rounded border normal-case font-semibold bg-black/40 ${ELEMENT_COLORS[el] || 'border-white/20'}`}>
                {el.charAt(0) + el.slice(1).toLowerCase()}
              </span>
            )) : <span>Deck</span>}
            {d.format === 'limited' && <span>Limited</span>}
          </div>
          <h3 className="text-xl font-bold text-white leading-tight mt-1 break-words">{d.name}</h3>
          <div className="text-sm text-gray-300 mt-0.5">
            {d.avatar}{d.avatar ? ' · ' : ''}{count(d.spellbook)} spells, {count(d.atlas)} sites
          </div>
          <div className="mt-auto pt-4 flex items-end justify-between gap-3">
            {rec?.games > 0 ? (
              <div data-testid="deck-record">
                <div className="text-3xl font-extrabold tabular-nums leading-none" style={{ color: getWinRateColor(rec.win_rate) }}>
                  {Math.round(rec.win_rate)}%
                </div>
                <div className="text-sm text-gray-200 mt-1 tabular-nums">{rec.wins}W · {rec.losses}L</div>
              </div>
            ) : (
              <span className="text-xs text-gray-400">No games yet</span>
            )}
            <span className="text-sm font-semibold text-secondary">View cards &rarr;</span>
          </div>
        </AvatarArtCard>
      </button>
    </section>
  )
}

/** The profile's Four Cores decks for the Decks tab, or null while loading. */
export function useProfileDecks(playerId, key = 0) {
  const [data, setData] = useState(null)
  useEffect(() => {
    let active = true
    setData(null)
    getProfileFourCoresDecks(playerId)
      .then((d) => active && setData(d))
      .catch(() => active && setData({ decks: [], linked: false, is_owner: false }))
    return () => { active = false }
  }, [playerId, key])
  return data
}

/** Show the tab to the owner once linking is on, and to visitors when something is shared. */
export const hasProfileDecksTab = (data) =>
  Boolean(data && ((data.is_owner && (data.enabled || data.linked)) || data.decks?.length > 0))

/**
 * Decks tab. The owner sees every Four Cores deck with a "Show on profile"
 * switch (private Four Cores decks can't be shown); visitors see only the
 * decks the owner shared. Tapping a deck opens its list.
 */
export default function ProfileDecks({ playerId, data, onChanged }) {
  const [open, setOpen] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [shown, setShown] = useState({})
  const imageFiles = useAvatarImageFiles()

  if (!data) return <p className="text-sm text-text-muted">Loading decks...</p>
  const owner = data.is_owner

  if (owner && !data.linked) {
    return (
      <div className="bg-bg-surface border border-border rounded-lg p-6 text-center space-y-3">
        <p className="text-sm text-text-muted">
          Link your Four Cores account to see your decks here. You pick which ones visitors can see.
        </p>
        <a
          href={fourCoresLinkHref(`/player/${encodeURIComponent(playerId)}?tab=decks`)}
          className="inline-block px-4 py-2 rounded-lg bg-secondary text-black font-medium text-sm hover:bg-secondary/80"
        >
          Link Four Cores
        </a>
      </div>
    )
  }

  const decks = data.decks || []
  const openDeck = decks.find((d) => d.id === open)
  const isShown = (d) => (d.id in shown ? shown[d.id] : d.shown)

  const toggle = async (d) => {
    const next = !isShown(d)
    setBusy(d.id)
    setError(null)
    try {
      await setFourCoresDeckShown(d.id, next)
      setShown((s) => ({ ...s, [d.id]: next }))
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not change that deck')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-display text-text-primary">Decks</h2>
        {owner && (
          <span className="text-xs text-text-muted">
            From Four Cores{data.username ? ` (${data.username})` : ''}. Only decks you turn on show to visitors.
          </span>
        )}
      </div>
      {error && <p className="text-sm text-accent-red">{error}</p>}
      {decks.length === 0 && (
        <p className="text-sm text-text-muted">
          {owner ? 'No decks on your Four Cores account yet.' : 'No decks shared yet.'}
        </p>
      )}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {decks.map((d) => (
          <DeckTile
            key={d.id}
            deck={d}
            imageFiles={imageFiles}
            onOpen={() => setOpen(d.id)}
            toggle={owner ? (
              <label
                className={`absolute top-3 right-3 z-10 flex items-center gap-2 h-8 px-3 rounded-lg border border-white/20 bg-black/60 text-xs whitespace-nowrap ${d.is_private ? 'text-gray-400' : 'text-gray-200'}`}
                title={d.is_private ? 'Private on Four Cores. Make it public there to show it here.' : undefined}
              >
                <input
                  type="checkbox"
                  checked={isShown(d) && !d.is_private}
                  disabled={d.is_private || busy === d.id}
                  onChange={() => toggle(d)}
                  className="accent-secondary"
                />
                {d.is_private ? 'Private' : 'Show on profile'}
              </label>
            ) : null}
          />
        ))}
      </div>
      {openDeck && (
        <DeckListModal
          label="Four Cores Deck"
          deck={{ name: openDeck.name, avatar: openDeck.avatar, spellbook: openDeck.spellbook, atlas: openDeck.atlas, sideboard: openDeck.collection }}
          onClose={() => setOpen(null)}
          actions={(
            <>
              {openDeck.url && (
                <a href={openDeck.url} target="_blank" rel="noopener noreferrer" className="text-sm text-secondary hover:underline">
                  View on Four Cores &rarr;
                </a>
              )}
              <PsoDeckBuilderLink
                deckName={openDeck.name}
                avatarName={openDeck.avatar}
                spellbook={openDeck.spellbook}
                atlas={openDeck.atlas}
                collection={openDeck.collection}
              />
            </>
          )}
        />
      )}
    </div>
  )
}
