import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import ShareLinkButton from '@/components/ui/ShareLinkButton'
import DeckDisplay from '@/components/deck/DeckDisplay'
import { ThresholdIcons, deckThreshold } from '@/components/deck/DeckList'
import { getAvatarImagePath } from '@/components/deck/deckPageHelpers'
import { BUILDER_DECK_KEY } from '@/components/deck/CopyToBuilderButton'
import TryBuilderDeckButton, { withChampion } from '@/components/deck/TryBuilderDeckButton'
import TryDeckButton from '@/components/deck/TryDeckButton'
import PsoDeckBuilderLink from '@/components/deck/PsoDeckBuilderLink'
import { getAvatarImageFiles } from '@/api/cards'
import { fetchAllCards, saveNewDeck, updateSavedDeck, loadSavedDeck } from '@/api/deckBuilder'
import usePageTitle from '@/hooks/usePageTitle'
import usePilot from '@/hooks/usePilot'
import { useAuth } from '@/context/AuthContext'
import Spinner from '@/components/ui/Spinner'
import { sizedImage } from '@/utils/sizedImage'
import { checkLegality } from '@/utils/deckLegality'

/*
 * Deck builder on the shared deck layout (mockup). Starts from a deck copied
 * with "Copy to deck builder", or empty with "Start building". Every card
 * has − / +, and the "Add cards" tab shows the full card list in the middle
 * with the deck on the right.
 */

const isAvatar = (card) => /avatar/i.test(card.type || '')

// Dragonlord: "Before setup, set aside a Unique Dragon." The champion isn't in the deck.
export const CHAMPION_AVATAR = 'Dragonlord'
export const isUniqueDragon = (card) =>
  /minion/i.test(card.type || '') && /unique/i.test(card.rarity || '') && /\bdragon\b/i.test(card.sub_types || '')

function readCopiedDeck() {
  try {
    const raw = sessionStorage.getItem(BUILDER_DECK_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function bump(list, card, delta) {
  const i = list.findIndex((c) => c.name === card.name)
  if (i === -1) return delta > 0 ? [...list, { ...card, qty: delta, quantity: delta }] : list
  const qty = (Number(list[i].qty ?? list[i].quantity) || 1) + delta
  if (qty <= 0) return list.filter((_, j) => j !== i)
  return list.map((c, j) => (j === i ? { ...c, qty, quantity: qty } : c))
}

/** Builder deck -> the saved_decks payload (same shape the Deck Visualizer saves). */
export function savePayload(deck) {
  const strip = (c) => {
    const qty = Number(c.qty ?? c.quantity) || 1
    return { ...c, qty, quantity: qty }
  }
  return {
    name: (deck.name || '').trim() || 'Untitled deck',
    avatar: deck.avatarName
      ? {
        name: deck.avatarName,
        quantity: 1,
        type: 'Avatar',
        ...(deck.avatarName === CHAMPION_AVATAR && deck.champion ? { champion: deck.champion } : {}),
      }
      : null,
    mainboard: (deck.cards || []).map(strip),
    sideboard: (deck.sideboard || []).map(strip),
    card_tags: deck.cardTags || {},
    source_url: deck.sourceUrl || null,
    is_public: Boolean(deck.isPublic),
  }
}

/** A saved deck (GET /api/deck-builder/<id>) -> builder deck. */
export function fromSaved(saved) {
  return {
    name: saved.name || 'Untitled deck',
    avatarName: saved.avatar?.name || '',
    champion: saved.avatar?.champion || '',
    cards: saved.mainboard || [],
    sideboard: saved.sideboard || [],
    cardTags: saved.card_tags || {},
    sourceUrl: saved.source_url || '',
    savedId: saved.id,
    isPublic: Boolean(saved.is_public),
    // Public as last saved: only then can other people open the share link
    savedPublic: Boolean(saved.is_public),
  }
}

/** Private / Public switch: Public decks show on your profile Decks tab for everyone. */
export function PublicToggle({ value, onChange, className = '' }) {
  const opt = (on) => `px-3 py-1.5 text-sm transition-colors ${on ? 'bg-secondary text-black font-semibold' : 'text-text-muted hover:text-text-primary'}`
  return (
    <div role="radiogroup" aria-label="Who can see this deck" className={`inline-flex rounded-lg border border-border bg-bg-raised/80 overflow-hidden ${className}`}>
      <button type="button" role="radio" aria-checked={!value} className={opt(!value)} onClick={() => onChange(false)}>Private</button>
      <button type="button" role="radio" aria-checked={value} className={opt(value)} onClick={() => onChange(true)}>Public</button>
    </div>
  )
}

/** Dragonlord's set-aside Unique Dragon: a picker plus the card. */
export function ChampionPicker({ dragons, value, onChange, loading }) {
  const card = dragons.find((d) => d.name === value)
  return (
    <div className="rounded-xl border border-secondary/40 bg-bg-surface/60 p-3" data-testid="champion-picker">
      <label className="block text-[11px] uppercase tracking-[0.2em] text-secondary mb-1" htmlFor="champion-select">Dragonlord&apos;s Dragon</label>
      <p className="text-xs text-text-muted mb-2">Dragonlord sets aside a Unique Dragon before setup. It isn&apos;t part of the deck.</p>
      <select
        id="champion-select"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={loading}
        className="w-full rounded-lg border border-border bg-bg-surface px-2 py-1.5 text-sm text-text-primary focus:outline-none focus:border-secondary"
      >
        <option value="">{loading ? 'Loading dragons…' : 'Pick a Unique Dragon'}</option>
        {dragons.map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}
      </select>
      {card?.image && (
        <img src={`/card-images/${card.image}`} alt={card.name} loading="lazy" className="mt-3 w-32 mx-auto rounded" />
      )}
    </div>
  )
}

export default function DeckBuilderBuild() {
  const [searchParams, setSearchParams] = useSearchParams()
  const savedParam = searchParams.get('deck')
  const [deck, setDeck] = useState(() => (savedParam ? null : readCopiedDeck()))
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const justSavedId = useRef(null)
  const [allCards, setAllCards] = useState([])
  const [loadingCards, setLoadingCards] = useState(true)
  const [files, setFiles] = useState([])
  const [copied, setCopied] = useState(false)

  const pilotOn = usePilot('deck_builder_layout')
  const { user, loading: authLoading } = useAuth()
  const allowed = pilotOn || user?.is_admin

  usePageTitle(deck?.name || 'Deck Builder')

  // Open a saved deck: /deck-builder/build?deck=<id> (profile My decks)
  useEffect(() => {
    if (!savedParam || !user) return undefined
    // Already showing it (the URL changed because we just saved it)
    if (justSavedId.current === String(savedParam)) return undefined
    let alive = true
    setLoadError(null)
    loadSavedDeck(savedParam)
      .then((d) => {
        if (!alive) return
        setDeck(fromSaved(d))
        // Old number links (?deck=36) switch to the deck's random link id
        if (d?.id != null && String(d.id) !== String(savedParam)) {
          justSavedId.current = String(d.id)
          setSearchParams({ deck: String(d.id) }, { replace: true })
        }
      })
      .catch((err) => alive && setLoadError(err.message || 'Could not open that deck'))
    return () => { alive = false }
  }, [savedParam, user])

  // Keep the work in progress across a refresh
  useEffect(() => {
    if (!deck) return
    try { sessionStorage.setItem(BUILDER_DECK_KEY, JSON.stringify(deck)) } catch { /* full or blocked */ }
  }, [deck])

  const save = async () => {
    if (!user) {
      setSaveMsg('Log in to save decks')
      return
    }
    const base = savePayload(deck)
    if (!base.mainboard.length) {
      setSaveMsg('Add some cards first')
      return
    }
    // Usage counts only (Admin > Deck Builder Usage): where it was saved from + legal or not
    const rarity = new Map(allCards.map((c) => [c.name, c.rarity]))
    const legal = checkLegality(base.mainboard, base.sideboard, (n) => rarity.get(n) || '').legal && Boolean(deck.avatarName)
    const payload = { ...base, origin: 'builder', legal }
    setSaving(true)
    setSaveMsg(null)
    try {
      if (deck.savedId) {
        await updateSavedDeck(deck.savedId, payload)
        setDeck((d) => ({ ...d, savedPublic: Boolean(payload.is_public) }))
      } else {
        const res = await saveNewDeck(payload)
        setDeck((d) => ({ ...d, savedId: res.id, savedPublic: Boolean(payload.is_public) }))
        justSavedId.current = String(res.id)
        setSearchParams({ deck: String(res.id) }, { replace: true })
      }
      setSaveMsg('Saved ✓ Find it under Decks on your profile.')
      setTimeout(() => setSaveMsg(null), 4000)
    } catch (err) {
      setSaveMsg(err.message || 'Could not save')
    } finally {
      setSaving(false)
    }
  }

  useEffect(() => {
    fetchAllCards().then((c) => setAllCards(c || [])).catch(() => {}).finally(() => setLoadingCards(false))
    getAvatarImageFiles().then((f) => setFiles(f || [])).catch(() => {})
  }, [])

  const update = useCallback((fn) => setDeck((d) => fn(d || { name: 'New deck', avatarName: '', cards: [], sideboard: [] })), [])
  const onAdd = useCallback((card, section) => update((d) => (
    isAvatar(card) ? { ...d, avatarName: card.name }
      : section === 'collection' ? { ...d, sideboard: bump(d.sideboard || [], card, 1) }
        : { ...d, cards: bump(d.cards || [], card, 1) }
  )), [update])
  const onRemove = useCallback((card, section) => update((d) => (
    isAvatar(card) ? (d.avatarName === card.name ? { ...d, avatarName: '' } : d)
      : section === 'collection' ? { ...d, sideboard: bump(d.sideboard || [], card, -1) }
        : { ...d, cards: bump(d.cards || [], card, -1) }
  )), [update])
  // "Set" on an Avatar card: makes it the deck's Avatar (not a card in the deck)
  const onSetAvatar = useCallback((card) => update((d) => ({
    ...d,
    avatarName: card?.name || '',
    champion: card?.name === CHAMPION_AVATAR ? d.champion || '' : '',
  })), [update])
  const setChampion = useCallback((name) => update((d) => ({ ...d, champion: name })), [update])
  const dragons = useMemo(
    () => allCards.filter(isUniqueDragon).sort((a, b) => (a.name || '').localeCompare(b.name || '')),
    [allCards],
  )
  const avatarName = deck?.avatarName || ''
  const champion = deck?.champion || ''
  const avatarPanel = useMemo(() => (avatarName === CHAMPION_AVATAR ? (
    <ChampionPicker dragons={dragons} value={champion} onChange={setChampion} loading={loadingCards} />
  ) : null), [avatarName, champion, dragons, setChampion, loadingCards])
  const edit = useMemo(
    () => ({ onAdd, onRemove, onSetAvatar, avatarPanel, allCards, loadingCards }),
    [onAdd, onRemove, onSetAvatar, avatarPanel, allCards, loadingCards],
  )

  // Behind the deck_builder_layout pilot (Admin > Pilots); admins always see it
  if (!allowed) {
    if (pilotOn === null || authLoading) return <Spinner className="py-20" />
    // A builder link someone shared (?deck=<id>): show them the deck page instead
    if (savedParam) return <Navigate to={`/decks/${encodeURIComponent(savedParam)}`} replace />
    return <Navigate to="/deck-builder" replace />
  }

  if (!deck && savedParam) {
    // Not logged in, or not their deck: open the deck page (Public decks show for anyone)
    if ((!user && !authLoading) || loadError) return <Navigate to={`/decks/${encodeURIComponent(savedParam)}`} replace />
    return <Spinner className="py-20" />
  }

  if (!deck) {
    return (
      <div className="max-w-xl mx-auto text-center py-16">
        <h1 className="text-3xl font-display text-text-primary mb-3">Deck Builder</h1>
        <p className="text-text-muted mb-6">Build a deck from scratch, or open any deck on the site and tap “Copy to deck builder”.</p>
        <button
          type="button"
          onClick={() => update((d) => d)}
          className="rounded-lg bg-secondary text-black font-semibold px-6 py-3 hover:bg-secondary/80"
        >
          Start building
        </button>
        <p className="mt-6 text-sm"><Link to="/deck-rec" className="text-secondary hover:underline">Browse Deck Recs →</Link></p>
      </div>
    )
  }

  const avatarImg = getAvatarImagePath(deck.avatarName, files)
  const heroArt = avatarImg ? sizedImage(`/avatar-images/${avatarImg}`, 800) : null
  const threshold = deckThreshold(deck.cards)
  const listText = [
    deck.avatarName && `1 ${deck.avatarName}`,
    deck.avatarName === CHAMPION_AVATAR && deck.champion && `Dragonlord's Dragon: ${deck.champion}`,
    ...(deck.cards || []).map((c) => `${c.qty ?? c.quantity} ${c.name}`),
    ...((deck.sideboard || []).length ? ['', 'Collection', ...deck.sideboard.map((c) => `${c.qty ?? c.quantity} ${c.name}`)] : []),
  ].filter((l) => l !== false && l !== undefined).join('\n')

  return (
    <div>
      <div className="relative -mx-4 sm:mx-0 sm:rounded-xl overflow-hidden border-y sm:border border-border mb-4" data-testid="deck-hero">
        {heroArt && <img src={heroArt} alt="" aria-hidden="true" className="absolute inset-0 w-full h-full object-cover object-[center_30%] scale-105 blur-sm opacity-70" />}
        <div className="absolute inset-0 bg-gradient-to-b from-bg-base/10 via-bg-base/55 to-bg-base" />
        <div className="relative px-4 sm:px-6 pt-4 pb-5 sm:pt-5 sm:pb-6">
          <span className="text-[11px] uppercase tracking-[0.25em] text-secondary">Deck Builder</span>
          <div className="mt-3 flex flex-col lg:flex-row lg:items-end justify-between gap-4">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-3">
                <input
                  value={deck.name || ''}
                  onChange={(e) => update((d) => ({ ...d, name: e.target.value }))}
                  aria-label="Deck name"
                  className="min-w-0 flex-1 bg-transparent border-b border-dashed border-border focus:border-secondary outline-none text-2xl sm:text-4xl font-display text-text-primary"
                />
                <ThresholdIcons thresholds={Object.fromEntries(Object.entries(threshold).map(([el, n]) => [el, n > 0 ? 1 : 0]))} size="w-5 h-5 sm:w-6 sm:h-6" />
              </div>
              <p className="mt-2 text-sm text-text-muted">
                {deck.avatarName ? <>Avatar: <span className="text-text-primary font-semibold">{deck.avatarName}</span></> : 'No Avatar yet: tap Set on one in Add cards (Avatar filter).'}
                {deck.avatarName === CHAMPION_AVATAR && (
                  <> · Dragonlord&apos;s Dragon: <span className={deck.champion ? 'text-text-primary font-semibold' : 'text-secondary'}>{deck.champion || 'pick a Unique Dragon'}</span></>
                )}
              </p>
              {deck.avatarName && (
                <div className="mt-2" data-testid="builder-open-elsewhere">
                  <PsoDeckBuilderLink
                    deckName={deck.name}
                    avatarName={deck.avatarName}
                    cards={deck.cards}
                    collection={withChampion(deck.sideboard, deck.avatarName === CHAMPION_AVATAR ? deck.champion : null)}
                  />
                </div>
              )}
            </div>
            <div className="shrink-0 flex flex-col items-start lg:items-end gap-1.5">
            <div className="flex flex-wrap gap-2">
              <PublicToggle value={Boolean(deck.isPublic)} onChange={(v) => update((d) => ({ ...d, isPublic: v }))} />
              <button
                type="button"
                onClick={() => {
                  try { sessionStorage.removeItem(BUILDER_DECK_KEY) } catch { /* blocked */ }
                  setSearchParams({}, { replace: true })
                  setDeck({ name: 'New deck', avatarName: '', cards: [], sideboard: [] })
                }}
                className="text-sm px-3 py-1.5 rounded border border-border bg-bg-raised/80 text-text-primary hover:text-secondary"
              >
                New deck
              </button>
              <button
                type="button"
                onClick={() => navigator.clipboard?.writeText(listText).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) })}
                className="text-sm px-3 py-1.5 rounded border border-border bg-bg-raised/80 text-text-primary hover:text-secondary"
              >
                {copied ? 'Copied ✓' : 'Copy list'}
              </button>
              {deck.savedId && (deck.savedPublic ? (
                <ShareLinkButton
                  path={`/decks/${deck.savedId}`}
                  nativeShare
                  shareTitle={deck.name}
                  shareText={`${deck.name}${deck.avatarName ? ` (${deck.avatarName})` : ''} on Sorcerers Summit`}
                  hint="Copy a link to this deck"
                  className="text-sm px-3 py-1.5 border border-border bg-bg-raised/80 text-text-primary hover:text-secondary"
                />
              ) : (
                <button
                  type="button"
                  onClick={() => setSaveMsg('Only you can open a Private deck. Switch to Public and save to share it.')}
                  className="text-sm px-3 py-1.5 rounded border border-border bg-bg-raised/80 text-text-muted hover:text-secondary"
                  title="Make this deck Public to share it"
                >
                  Share
                </button>
              ))}
              {deck.avatarName && (deck.cards || []).length > 0 && (
                <TryDeckButton
                  summitDeckId={deck.savedId || undefined}
                  avatarName={deck.avatarName}
                  size="sm"
                  className="!text-sm !px-3 !py-1.5"
                  queueNote={deck.savedId ? 'The queue uses the last saved version of this deck.' : undefined}
                  practice={(
                    <TryBuilderDeckButton
                      practice
                      deckName={deck.name}
                      avatarName={deck.avatarName}
                      cards={deck.cards}
                      sideboard={deck.sideboard}
                      champion={deck.avatarName === CHAMPION_AVATAR ? deck.champion : null}
                    />
                  )}
                />
              )}
              <button
                type="button"
                onClick={save}
                disabled={saving}
                className="text-sm px-3 py-1.5 rounded bg-secondary text-black font-medium hover:bg-secondary/80 disabled:opacity-60"
              >
                {saving ? 'Saving...' : deck.savedId ? 'Save changes' : 'Save deck'}
              </button>
            </div>
            {saveMsg && (
              <p role="status" className="text-xs text-text-muted">
                {saveMsg.startsWith('Saved') && user?.user_id
                  ? <>Saved ✓ <Link to={`/player/${encodeURIComponent(user.user_id)}?tab=decks`} className="text-secondary hover:underline">See it on your profile</Link></>
                  : saveMsg}
              </p>
            )}
            </div>
          </div>
        </div>
      </div>

      <DeckDisplay
        cards={deck.cards || []}
        sideboard={deck.sideboard || []}
        avatarName={deck.avatarName || ''}
        imageFiles={files}
        edit={edit}
      />
    </div>
  )
}
