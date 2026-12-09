import { useCallback, useEffect, useState } from 'react'
import CardImagePopup from '@/components/deck/CardImagePopup'
import DeckVisualizer, { DeckStatsBar } from '@/components/deck/DeckVisualizer'
import DeckFullStats from '@/components/deck/DeckFullStats'
import DeckCardStats from '@/components/deck/DeckCardStats'
import DeckList, { splitDeck } from '@/components/deck/DeckList'
import CardBrowser from '@/components/deck/CardBrowser'
import { DeckEditContext } from '@/components/deck/deckEdit'
import ExportDeckButton from './ExportDeckButton'
import { checkLegality } from '@/utils/deckLegality'
import CopyToBuilderButton from '@/components/deck/CopyToBuilderButton'
import useDeckBuilderPilot from '@/hooks/useDeckBuilderPilot'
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
 * actions: shown at the right end of the tab row. Without edit, a
 *   "Copy to deck builder" button (named deckName) shows while the
 *   deck_builder_layout pilot is on (admins always).
 * edit: deck builder mode, { onAdd(card, section), onRemove(card, section),
 *   allCards, loadingCards }: − / + on every card and an "Add cards" tab with
 *   the full card list in the middle and the deck list on the right.
 */
/**
 * Full stats from the old Deck Visualizer, kept out of the way:
 * "More stats" opens them in the left bar; the pop-out button shows them
 * full width in a window.
 */
function MoreStats({ cards, avatarName }) {
  const [open, setOpen] = useState(false)
  const [popped, setPopped] = useState(false)
  useEffect(() => {
    if (!popped) return undefined
    const onKey = (e) => { if (e.key === 'Escape') setPopped(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [popped])
  return (
    <div className="rounded-lg border border-border bg-bg-surface" data-testid="more-stats">
      <div className="flex items-center">
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open}
          className="flex-1 flex items-center justify-between px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-text-muted hover:text-secondary">
          More stats
          <span aria-hidden="true" className={`transition-transform ${open ? 'rotate-180' : ''}`}>▾</span>
        </button>
        <button type="button" onClick={() => setPopped(true)} aria-label="Open full stats in a window" title="Open full stats in a window"
          className="px-3 py-2.5 border-l border-border text-text-muted hover:text-secondary">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M9 2h5v5M14 2 8 8M7 3H3v10h10V9" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </button>
      </div>
      {open && (
        <div className="border-t border-border p-3">
          <DeckFullStats cards={cards} avatarName={avatarName} narrow bare />
        </div>
      )}
      {popped && (
        <div className="fixed inset-0 z-[1100] flex items-start justify-center overflow-y-auto bg-black/70 p-3 sm:p-8" onClick={() => setPopped(false)} role="dialog" aria-modal="true" aria-label="Full deck stats">
          <div className="w-full max-w-6xl rounded-2xl border border-border bg-bg-surface p-4 sm:p-6" onClick={(e) => e.stopPropagation()} data-testid="full-stats-window">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-display text-xl text-text-primary">Deck stats</h3>
              <button type="button" onClick={() => setPopped(false)} aria-label="Close" className="text-text-muted hover:text-text-primary text-xl leading-none">×</button>
            </div>
            <DeckFullStats cards={cards} avatarName={avatarName} bare />
          </div>
        </div>
      )}
    </div>
  )
}

export default function DeckDisplay({ cards, sideboard = [], avatarName = '', imageFiles, listNote = null, stacked = false, actions = null, edit = null, deckName = '' }) {
  const [view, setView] = useState(edit && !cards?.length ? 'add' : 'visual')
  const [popup, setPopup] = useState({ image: null, rect: null })
  const files = useAvatarFiles(imageFiles)
  const builderOn = useDeckBuilderPilot()
  const handleHover = useCallback((image, rect) => setPopup({ image, rect }), [])
  const handleLeave = useCallback(() => setPopup({ image: null, rect: null }), [])

  const main = (cards || []).map(withQty)
  const side = (sideboard || []).map(withQty)
  if (!main.length && !side.length && !edit) return null

  const { spellbook: spellCards } = splitDeck(main)
  const totals = deckTotals(main, side)
  const avatarImg = getAvatarImagePath(avatarName, files)
  const tabs = [
    { key: 'visual', label: 'Visual' },
    { key: 'deck', label: 'List', count: totals.spellbook + totals.atlas + totals.collection },
    { key: 'stats', label: 'Card stats' },
    ...(edit ? [{ key: 'add', label: '+ Add cards' }] : []),
  ]
  const lg = (cls) => (stacked ? '' : cls)
  const rarityOf = (() => {
    const map = new Map((edit?.allCards || []).map((c) => [c.name, c.rarity]))
    return (name) => map.get(name) || ''
  })()
  const legality = edit ? checkLegality(main, side, rarityOf) : null
  if (legality && !avatarName) {
    legality.problems.unshift('Pick an Avatar')
    legality.legal = false
  }
  const countOf = (card) => main.filter((c) => c.name === card.name).reduce((n, c) => n + c.qty, 0)

  const body = (
    <div data-testid="deck-display">
      <div className={`flex items-end gap-x-5 border-b border-border mb-5 ${edit ? 'flex-wrap sm:flex-nowrap sticky top-16 z-30 -mx-4 px-4 sm:mx-0 sm:px-0 pt-2 bg-bg-base/95 backdrop-blur' : ''}`} data-testid="deck-tabs">
      <div className="flex items-end gap-5 overflow-x-auto overflow-y-hidden no-scrollbar flex-1 min-w-0" role="tablist">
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
      {edit && (
        <div className="w-full sm:w-auto order-first sm:order-none pb-1.5 sm:pb-2 shrink-0 text-xs text-text-muted tabular-nums sm:text-right leading-tight" data-testid="deck-totals">
          <span className="text-text-primary font-semibold">{totals.spellbook}</span> spellbook
          <span className="mx-1">·</span><span className="text-text-primary font-semibold">{totals.atlas}</span> atlas
          {totals.collection > 0 && <><span className="mx-1">·</span><span className="text-text-primary font-semibold">{totals.collection}</span> coll.</>}
          <LegalBadge legality={legality} />
        </div>
      )}
      {(actions || !edit) && (
        <div className="pb-2 shrink-0 flex items-center gap-2">
          {actions}
          {!edit && <ExportDeckButton name={deckName} avatarName={avatarName} cards={main} sideboard={side} />}
          {!edit && builderOn && <CopyToBuilderButton name={deckName} avatarName={avatarName} cards={main} sideboard={side} />}
        </div>
      )}
      </div>
      {view === 'add' && edit ? (
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_340px] gap-5 lg:gap-8 mb-8">
          <CardBrowser allCards={edit.allCards} loading={edit.loadingCards} countOf={countOf} collectionCountOf={(card) => side.filter((c) => c.name === card.name).reduce((n, c) => n + c.qty, 0)} onAdd={edit.onAdd} onRemove={edit.onRemove}
            avatarName={avatarName} onSetAvatar={edit.onSetAvatar || null} />
          <aside className="lg:sticky lg:top-32 self-start lg:max-h-[calc(100vh-9rem)] lg:overflow-y-auto summit-scrollbar rounded-xl border border-border bg-bg-surface/40 p-3" data-testid="builder-side-list">
            <div className="flex items-baseline justify-between mb-3 px-1">
              <span className="font-display text-text-primary">Your deck</span>
              <span className="text-xs text-text-muted tabular-nums">{totals.spellbook} spellbook · {totals.atlas} atlas</span>
            </div>
            {edit.avatarPanel && <div className="mb-3">{edit.avatarPanel}</div>}
            {main.length || side.length ? (
              <DeckList cards={main} sideboard={side} onHover={handleHover} onLeave={handleLeave} narrow />
            ) : (
              <p className="text-sm text-text-muted px-1">Tap + on a card to add it.</p>
            )}
          </aside>
        </div>
      ) : view === 'stats' ? (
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
            {edit?.avatarPanel}
            {main.length > 0 && <DeckStatsBar cards={main} spellbookCards={spellCards} compact />}
            {main.length > 0 && <MoreStats cards={main} avatarName={avatarName} />}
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
  return edit ? <DeckEditContext.Provider value={edit}>{body}</DeckEditContext.Provider> : body
}

/** Legal / Not legal chip for the builder's sticky totals; tap to see why. */
function LegalBadge({ legality }) {
  const [open, setOpen] = useState(false)
  if (!legality) return null
  if (legality.legal) {
    return <span className="ml-2 inline-flex items-center rounded-full border border-accent-green/60 text-accent-green px-2 py-0.5 font-semibold" data-testid="legal-badge">✓ Legal</span>
  }
  return (
    <span className="relative ml-2 inline-block text-left">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center rounded-full border border-accent-red text-accent-red px-2 py-0.5 font-semibold hover:bg-accent-red/10"
        data-testid="legal-badge"
      >
        ⚠ Not legal ({legality.problems.length})
      </button>
      {open && (
        <ul className="absolute right-0 sm:right-0 left-0 sm:left-auto mt-1 w-72 max-h-64 overflow-y-auto summit-scrollbar bg-bg-surface border border-border rounded-lg shadow-lg p-2 space-y-1 z-40 text-xs text-text-primary">
          {legality.problems.map((p) => <li key={p}>• {p}</li>)}
          <li className="pt-1 text-text-muted">Max copies: Ordinary 4, Exceptional 3, Elite 2, Unique 1. Min 60 spellbook, 30 atlas, 10 collection.</li>
        </ul>
      )}
    </span>
  )
}
