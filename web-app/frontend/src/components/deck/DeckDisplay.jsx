import { useCallback, useEffect, useState } from 'react'
import CardImagePopup from '@/components/deck/CardImagePopup'
import DeckVisualizer, { DeckStatsBar } from '@/components/deck/DeckVisualizer'
import DeckCardStats from '@/components/deck/DeckCardStats'
import DeckList, { splitDeck } from '@/components/deck/DeckList'
import { getAvatarImagePath } from '@/components/deck/deckPageHelpers'
import { getAvatarImageFiles } from '@/api/cards'
import { sizedImage } from '@/utils/sizedImage'

/*
 * The one way the site shows a deck: Visual / List / Card stats tabs, the
 * avatar card with spellbook/atlas/collection counts and Deck Stats on the
 * left, and the deck beside it. Used by the Deck Rec / profile deck page,
 * match deck snapshots, player deck stats, the featured deck and bracket decks.
 */

const qtyOf = (card) => Number(card.qty ?? card.quantity) || 1
const withQty = (card) => ({ ...card, qty: qtyOf(card) })
const asSite = (card) => (/site/i.test(card.type || '') ? card : { ...card, type: 'Site' })

/**
 * A saved deck in { spellbook, atlas, sideboard } form (snapshots, featured
 * deck, bracket decks, deck stats) as the { cards, sideboard } DeckDisplay takes.
 * Atlas cards count as sites even when the saved copy has no type on them.
 */
export function deckSections(deck) {
  return {
    cards: [...(deck?.spellbook || []).map(withQty), ...(deck?.atlas || []).map(withQty).map(asSite)],
    sideboard: (deck?.sideboard || []).map(withQty),
  }
}

/** Card totals for the header line (spellbook / atlas / collection). */
export function deckTotals(cards, sideboard) {
  const { spellbook, atlas } = splitDeck(cards)
  const sum = (list) => list.reduce((n, c) => n + qtyOf(c), 0)
  return { spellbook: sum(spellbook), atlas: sum(atlas), collection: sum(sideboard || []) }
}

let avatarFilesRequest = null
function useAvatarFiles(given) {
  const [files, setFiles] = useState(given || [])
  useEffect(() => {
    if (given) {
      setFiles(given)
      return undefined
    }
    let alive = true
    if (!avatarFilesRequest) avatarFilesRequest = getAvatarImageFiles().catch(() => { avatarFilesRequest = null; return [] })
    avatarFilesRequest.then((f) => alive && setFiles(f || []))
    return () => { alive = false }
  }, [given])
  return files
}

/**
 * cards: the main deck (spellbook + atlas sites), each with name, qty (or
 *   quantity), type, image and, where known, cost/thresholds/rarity.
 * sideboard: the collection.
 * avatarName: shown as the avatar card on the left and used by Card stats.
 * imageFiles: avatar image list, if the page already has it.
 * listNote: shown under the deck stats on the List tab only.
 * stacked: always one column (for modals and side panels).
 */
export default function DeckDisplay({ cards, sideboard = [], avatarName = '', imageFiles, listNote = null, stacked = false }) {
  const [view, setView] = useState('visual')
  const [popup, setPopup] = useState({ image: null, rect: null })
  const files = useAvatarFiles(imageFiles)
  const handleHover = useCallback((image, rect) => setPopup({ image, rect }), [])
  const handleLeave = useCallback(() => setPopup({ image: null, rect: null }), [])

  const main = (cards || []).map(withQty)
  const side = (sideboard || []).map(withQty)
  if (!main.length && !side.length) return null

  const { spellbook: spellCards } = splitDeck(main)
  const totals = deckTotals(main, side)
  const avatarImg = getAvatarImagePath(avatarName, files)
  const tabs = [
    { key: 'visual', label: 'Visual' },
    { key: 'deck', label: 'List', count: totals.spellbook + totals.atlas },
    { key: 'stats', label: 'Card stats' },
  ]
  const lg = (cls) => (stacked ? '' : cls)

  return (
    <div data-testid="deck-display">
      <div className="flex items-end gap-5 border-b border-border mb-5 overflow-x-auto" role="tablist">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={view === t.key}
            onClick={() => setView(t.key)}
            className={`pb-2 -mb-px border-b-2 text-sm font-medium whitespace-nowrap transition-colors ${
              view === t.key ? 'border-secondary text-secondary' : 'border-transparent text-text-muted hover:text-text-primary'
            }`}
          >
            {t.label}
            {t.count != null && <span className="ml-1.5 text-xs tabular-nums opacity-70">{t.count}</span>}
          </button>
        ))}
      </div>
      {view === 'stats' ? (
        <DeckCardStats cards={main} avatarName={avatarName} />
      ) : (
        <div className={`grid grid-cols-1 ${lg('lg:grid-cols-[260px_minmax(0,1fr)]')} gap-5 ${lg('lg:gap-8')} mb-8`}>
          <aside className="flex flex-col gap-4 self-start min-w-0">
            <div className={`flex ${lg('lg:flex-col')} items-center ${lg('lg:items-stretch')} gap-4 ${lg('lg:gap-3')}`}>
              {avatarImg ? (
                <img
                  src={sizedImage(`/avatar-images/${avatarImg}`, 400)}
                  alt={avatarName}
                  className={`w-28 sm:w-36 ${lg('lg:w-full')} rounded-xl border border-border shadow-lg shrink-0`}
                  loading="lazy"
                />
              ) : null}
              <div className={`min-w-0 flex-1 ${lg('lg:flex-none')}`}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className={`font-display text-text-primary text-lg ${lg('lg:text-base')}`}>{avatarName || 'Avatar'}</span>
                  <span className="text-[11px] uppercase tracking-[0.2em] text-secondary">Avatar</span>
                </div>
                <div className="mt-2 inline-flex flex-wrap items-center gap-x-3 gap-y-1 rounded-full border border-border bg-bg-surface px-3 py-1.5 text-xs text-text-muted">
                  <span><strong className="text-text-primary tabular-nums">{totals.spellbook}</strong> spellbook</span>
                  <span><strong className="text-text-primary tabular-nums">{totals.atlas}</strong> atlas</span>
                  {totals.collection > 0 && <span><strong className="text-text-primary tabular-nums">{totals.collection}</strong> collection</span>}
                </div>
              </div>
            </div>
            {main.length > 0 && <DeckStatsBar cards={main} spellbookCards={spellCards} compact />}
            {view === 'deck' && listNote}
          </aside>
          {view === 'deck' ? (
            <DeckList cards={main} sideboard={side} onHover={handleHover} onLeave={handleLeave} />
          ) : (
            <DeckVisualizer cards={main} sideboard={side} showStats={false} />
          )}
        </div>
      )}
      <CardImagePopup imageFile={popup.image} anchorRect={popup.rect} />
    </div>
  )
}
