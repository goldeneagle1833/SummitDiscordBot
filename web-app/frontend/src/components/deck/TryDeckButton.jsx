import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { createPsoTable } from '@/api/decks'
import { getQueueStatus, joinQueue, leaveQueues } from '@/api/queue'
import { useOptionalAuth } from '@/context/AuthContext'
import { prepareQueueAlerts, queueTabName, startQueueWatch, stopQueueWatch } from '@/utils/queueWatch'

const sizeClassesFor = (size) => (size === 'sm' ? 'text-xs px-2.5 py-1' : 'text-sm px-4 py-2')
const baseClassesFor = (size) =>
  `inline-flex items-center justify-center gap-1 rounded transition-colors whitespace-nowrap ${sizeClassesFor(size)}`
const primaryClassesFor = (size) => `${baseClassesFor(size)} bg-secondary hover:bg-secondary/80 text-black font-medium`

const DURATIONS = [15, 30, 60, 120]
const VOICE_LABELS = { voice: 'Voice', no_voice: 'No voice' }
const POLL_MS = 5000

/**
 * "Try this Deck" — opens a box with two ways to play the deck:
 *   - Practice table: a Play Sorcery Online table with the deck preloaded
 *     (the button's original behaviour, see PracticeTableButton).
 *   - Join a queue: the same Summit LFG queues as Discord, with this deck.
 *
 * The deck is one of: `deckId` (Deck Rec / Top 8 / Curiosa deck),
 * `summitDeckId` (a saved deck builder deck, by its link id) or `psoDeckId`
 * (a Play Sorcery Online deck, e.g. a match snapshot). `practice` replaces the
 * practice table button for decks the server can't open a table for (builder
 * and PSO decks use a PSO /play link built from the list). `queueNote` adds a
 * line under the queue heading. With no deck to queue (an unsaved builder
 * deck), the queue part says to save it first.
 */
export default function TryDeckButton({
  deckId, summitDeckId, psoDeckId, avatarName = '', practice, queueNote, className = '', size = 'md',
}) {
  const [open, setOpen] = useState(false)

  const openBox = (e) => {
    e.preventDefault()
    e.stopPropagation()
    setOpen(true)
  }

  return (
    <>
      <button
        type="button"
        onClick={openBox}
        aria-label="Try this Deck"
        aria-haspopup="dialog"
        title="Play this deck on a practice table or join a Summit queue with it"
        className={`${primaryClassesFor(size)} ${className}`}
      >
        Try this Deck ↗
      </button>
      {open && (
        <PlayDeckDialog
          deck={{ deckId, summitDeckId, psoDeckId }}
          avatarName={avatarName}
          practice={practice}
          queueNote={queueNote}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

function PlayDeckDialog({ deck, avatarName, practice, queueNote, onClose }) {
  const practiceButton = practice ?? (deck.deckId ? <PracticeTableButton deckId={deck.deckId} /> : null)
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  // Rendered on <body>, but React events still bubble to the card the button
  // sits in (some are links), so they stop here.
  return createPortal(
    <div
      className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/60 p-4"
      onClick={(e) => { e.stopPropagation(); if (e.target === e.currentTarget) onClose() }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="play-deck-title"
        className="bg-bg-base border border-border rounded-lg w-full max-w-lg max-h-[90vh] overflow-y-auto p-5 space-y-5 text-left"
      >
        <div className="flex items-start justify-between gap-3">
          <h2 id="play-deck-title" className="text-lg font-display text-secondary">Play this deck</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="text-text-muted hover:text-text-primary text-xl leading-none px-1"
          >
            ×
          </button>
        </div>

        <section className="space-y-2">
          <h3 className="font-semibold text-text-primary">Join a queue</h3>
          <p className="text-sm text-text-muted">
            Get paired in the Summit queues with this deck, just like joining from Discord.
          </p>
          {queueNote && <p className="text-xs text-text-muted">{queueNote}</p>}
          <QueuePanel deck={deck} avatarName={avatarName} />
        </section>

        {practiceButton && <section className="space-y-2 border-t border-border pt-4">
          <h3 className="font-semibold text-text-primary">Practice table</h3>
          <p className="text-sm text-text-muted">
            Opens a Play Sorcery Online table with this deck loaded. Send the invite link to a friend
            to play them. Nothing is recorded.
          </p>
          {practiceButton}
        </section>}
      </div>
    </div>,
    document.body,
  )
}

function QueuePanel({ deck, avatarName }) {
  const hasDeck = Boolean(deck.deckId || deck.summitDeckId || deck.psoDeckId)
  const auth = useOptionalAuth()
  const user = auth?.user
  const [status, setStatus] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [queueType, setQueueType] = useState('')
  const [voice, setVoice] = useState('')
  const [voiceFlexible, setVoiceFlexible] = useState(false)
  const [duration, setDuration] = useState(30)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    try {
      setStatus(await getQueueStatus())
      setLoadError(null)
    } catch (err) {
      setLoadError(err.message || 'Could not load the queues.')
    }
  }, [])

  const discordUser = Boolean(user) && isDiscordLogin(user)
  useEffect(() => {
    if (discordUser && hasDeck) load()
  }, [discordUser, hasDeck, load])

  const queues = (status?.queues || []).filter((q) => q.uses_page_deck !== false)
  const joined = queues.filter((q) => q.joined)
  const match = status?.result?.game_url ? status.result : null

  // While queued, keep checking so the match link shows up here
  useEffect(() => {
    if (!joined.length || match) return undefined
    const timer = setInterval(load, POLL_MS)
    return () => clearInterval(timer)
  }, [joined.length, match, load])

  // Pick the first queue the deck can still join (on load, and after joining one)
  useEffect(() => {
    const current = queues.find((q) => q.type === queueType)
    if (current && !current.joined) return
    const next = queues.find((q) => !q.joined && !wrongAvatar(q, avatarName))
    if (next && next.type !== queueType) setQueueType(next.type)
  }, [queues, queueType, avatarName])

  const selected = queues.find((q) => q.type === queueType)
  const voiceChoices = selected?.voice_options ? (selected.voice_choices || []) : []

  useEffect(() => {
    if (!selected) return
    const choices = selected.voice_options ? (selected.voice_choices || []) : []
    if (choices.length && !choices.includes(voice)) {
      setVoice(choices.includes(selected.default_voice) ? selected.default_voice : choices[0])
    }
  }, [selected, voice])

  if (!hasDeck) {
    return <p className="text-sm text-text-muted">Save this deck first, then you can join a queue with it.</p>
  }
  if (!auth) return null
  if (auth.loading) return <p className="text-sm text-text-muted">Loading...</p>
  if (!user || !isDiscordLogin(user)) {
    const next = encodeURIComponent(window.location.pathname + window.location.search)
    return (
      <div className="space-y-2">
        {user && <p className="text-sm text-text-muted">Queues are for Discord accounts.</p>}
        <a href={`/auth/discord?next=${next}`} className={primaryClassesFor('md')}>
          Log in with Discord to join a queue
        </a>
      </div>
    )
  }
  if (loadError && !status) {
    return <p className="text-sm text-accent-red">{loadError}</p>
  }
  if (!status) return <p className="text-sm text-text-muted">Loading queues...</p>
  if (status.membership === 'unavailable') {
    return <p className="text-sm text-text-muted">The queues are offline right now. Try again in a minute.</p>
  }
  if (status.membership === 'not_member') {
    return (
      <div className="space-y-2">
        <p className="text-sm text-text-muted">Join the Summit Discord server to play in the queues.</p>
        <a href={status.summit_invite_url} target="_blank" rel="noopener noreferrer" className={primaryClassesFor('md')}>
          Join the Summit Discord ↗
        </a>
      </div>
    )
  }

  if (match) {
    return (
      <div role="status" className="space-y-2 rounded p-3 border bg-accent-green/10 border-accent-green/30">
        <p className="text-sm text-accent-green font-semibold">
          Match found{match.opponent_name ? ` vs ${match.opponent_name}` : ''}!
        </p>
        {match.meta_warning && <p className="text-xs text-text-muted">{match.meta_warning}</p>}
        <a href={match.game_url} target={queueTabName()} rel="noopener noreferrer" className={primaryClassesFor('md')}>
          Open your game ↗
        </a>
      </div>
    )
  }

  if (status.game_open) {
    // The bot refuses joins until the open game is reported (PSO: joining again
    // mid-game took the tab away from the open table)
    return (
      <div role="status" className="rounded p-3 border bg-secondary/10 border-secondary/30">
        <p className="text-sm text-text-primary">
          You still have a game open on Play Sorcery Online. Finish it, and you can join again
          once the result is in.
        </p>
      </div>
    )
  }

  const join = async () => {
    if (!selected || busy) return
    setBusy(true)
    setError(null)
    // Needs this click: opens Play Sorcery Online in a new tab (it becomes the
    // game once paired), asks to allow notifications and unlocks the match sound.
    prepareQueueAlerts()
    try {
      const next = await joinQueue({
        deckId: deck.deckId,
        summitDeckId: deck.summitDeckId,
        psoDeckId: deck.psoDeckId,
        queueType: selected.type,
        voice: voiceChoices.length ? voice : undefined,
        voiceFlexible: selected.voice_flexible_supported && voiceFlexible,
        durationMinutes: duration,
      })
      setStatus(next)
      const nowJoined = (next?.queues || []).some((q) => q.type === selected.type && q.joined)
      if (!nowJoined && !next?.result?.game_url) {
        // The bot turned the join down without an error (a game still open, ...)
        throw new Error(next?.game_open
          ? 'You still have a game open on Play Sorcery Online. Finish it first.'
          : "Couldn't join the queue. Try again in a minute.")
      }
      startQueueWatch(duration)
      navigator.sendBeacon?.(
        '/api/analytics/banner-click',
        new Blob([JSON.stringify({ banner_type: 'site_queue_join' })], { type: 'application/json' }),
      )
    } catch (err) {
      if (!joined.length) stopQueueWatch({ closeTab: true })
      setError(err.message || 'Could not join the queue.')
    } finally {
      setBusy(false)
    }
  }

  const leave = async () => {
    setBusy(true)
    setError(null)
    try {
      setStatus(await leaveQueues())
      stopQueueWatch({ closeTab: true })
    } catch (err) {
      setError(err.message || 'Could not leave the queues.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3">
      {joined.length > 0 && (
        <div role="status" className="rounded p-3 border bg-secondary/10 border-secondary/30 space-y-2">
          <p className="text-sm text-text-primary">
            You're in the <strong>{joined.map((q) => q.label).join(', ')}</strong> queue
            {joined.length > 1 ? 's' : ''}. When you're paired, the Play Sorcery Online tab switches
            to your game with a sound and a notification, even if you close this box. Summit Bot DMs you on Discord too.
          </p>
          <button
            type="button"
            onClick={leave}
            disabled={busy}
            className={`${baseClassesFor('sm')} border border-border text-text-muted hover:text-accent-red disabled:opacity-60`}
          >
            Leave queue{joined.length > 1 ? 's' : ''}
          </button>
        </div>
      )}

      <fieldset className="space-y-1.5">
        <legend className="text-xs uppercase tracking-wider text-text-muted mb-1">Queue</legend>
        {queues.map((q) => {
          const wrong = wrongAvatar(q, avatarName)
          return (
            <label
              key={q.type}
              className={`flex items-center gap-2 rounded border px-3 py-2 text-sm cursor-pointer ${
                q.type === queueType ? 'border-secondary bg-secondary/10' : 'border-border'
              } ${wrong || q.joined ? 'opacity-50 cursor-not-allowed' : ''}`}
            >
              <input
                type="radio"
                name="queue-type"
                value={q.type}
                checked={q.type === queueType}
                disabled={wrong || q.joined}
                onChange={() => setQueueType(q.type)}
                className="accent-secondary"
              />
              <span className="flex-1">
                {q.emoji ? `${q.emoji} ` : ''}{q.label}
                {wrong && <span className="block text-xs text-text-muted">{q.required_avatar} decks only</span>}
              </span>
              <span className="text-xs text-text-muted">
                {q.joined ? 'Joined' : `${q.waiting_count || 0} waiting`}
              </span>
            </label>
          )
        })}
        {!queues.length && <p className="text-sm text-text-muted">No queues are open right now.</p>}
      </fieldset>

      {voiceChoices.length > 0 && (
        <div className="space-y-1.5">
          <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Voice">
            {voiceChoices.map((choice) => (
              <button
                key={choice}
                type="button"
                role="radio"
                aria-checked={voice === choice}
                onClick={() => setVoice(choice)}
                className={`${baseClassesFor('sm')} border ${
                  voice === choice ? 'border-secondary text-secondary' : 'border-border text-text-muted'
                }`}
              >
                {VOICE_LABELS[choice] || choice}
              </button>
            ))}
          </div>
          {selected?.voice_flexible_supported && voiceChoices.length > 1 && (
            <label className="flex items-center gap-2 text-xs text-text-muted">
              <input
                type="checkbox"
                checked={voiceFlexible}
                onChange={(e) => setVoiceFlexible(e.target.checked)}
                className="accent-secondary"
              />
              Also OK with {voice === 'voice' ? 'no voice' : 'voice'}
            </label>
          )}
        </div>
      )}

      <label className="flex items-center gap-2 text-sm text-text-muted">
        Wait up to
        <select
          value={duration}
          onChange={(e) => setDuration(Number(e.target.value))}
          className="bg-bg-surface border border-border rounded px-2 py-1 text-text-primary"
        >
          {DURATIONS.map((m) => (
            <option key={m} value={m}>{m < 60 ? `${m} minutes` : `${m / 60} hour${m > 60 ? 's' : ''}`}</option>
          ))}
        </select>
      </label>

      <button
        type="button"
        onClick={join}
        disabled={busy || !selected || selected.joined}
        className={`${primaryClassesFor('md')} disabled:opacity-60`}
      >
        {busy ? 'Joining...' : `${joined.length ? 'Also join' : 'Join'} ${selected?.label || 'queue'}`}
      </button>
      {error && <p className="text-sm text-accent-red">{error}</p>}
    </div>
  )
}

// Discord accounts only: a Discord login, or an email-code login to a Discord account
function isDiscordLogin(user) {
  const provider = user.auth_provider
  if (provider && provider !== 'discord') return false
  const id = String(user.user_id ?? user.id ?? '')
  // 16-digit Summit player numbers belong to Google/email accounts
  return /^\d{17,20}$/.test(id)
}

function wrongAvatar(queue, avatarName) {
  if (!queue.required_avatar || !avatarName) return false
  return queue.required_avatar.toLowerCase() !== String(avatarName).toLowerCase()
}

/**
 * Opens a Play Sorcery Online table with the deck preloaded.
 *
 * Play Sorcery Online tables always seat two, so the visitor takes the seat holding
 * the deck and the other seat stays open; its link is offered as an invite.
 *
 * The tab is opened synchronously on click (before the request) so popup
 * blockers treat it as user-initiated, and the table URL is swapped in once
 * Play Sorcery Online answers. If the browser blocked the tab anyway, the button
 * turns into a plain link the visitor can click.
 */
export function PracticeTableButton({ deckId, className = '', size = 'md' }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [table, setTable] = useState(null)
  const [copied, setCopied] = useState(false)

  const baseClasses = baseClassesFor(size)
  const primaryClasses = primaryClassesFor(size)

  const launch = useCallback(async (e) => {
    e.preventDefault()
    e.stopPropagation()
    if (busy) return
    setBusy(true)
    setError(null)

    const tab = window.open('', '_blank')
    try {
      const { game_url: gameUrl, invite_url: inviteUrl } = await createPsoTable(deckId)
      if (!gameUrl) throw new Error('No table link came back.')
      navigator.sendBeacon?.(
        '/api/analytics/banner-click',
        new Blob([JSON.stringify({ banner_type: 'pso_try_deck' })], { type: 'application/json' }),
      )
      const opened = Boolean(tab) && !tab.closed
      if (opened) tab.location.replace(gameUrl)
      setTable({ gameUrl, inviteUrl, opened })
    } catch (err) {
      if (tab && !tab.closed) tab.close()
      setError(err.message || 'Could not open a table.')
    } finally {
      setBusy(false)
    }
  }, [busy, deckId])

  const copyInvite = useCallback(async (e) => {
    e.preventDefault()
    e.stopPropagation()
    try {
      await navigator.clipboard.writeText(table.inviteUrl)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard blocked (insecure context, denied permission) — the link is
      // still shown, so the visitor can copy it by hand.
      setCopied(false)
    }
  }, [table])

  if (table) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        {!table.opened && (
          <a
            href={table.gameUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className={`${primaryClasses} ${className}`}
          >
            Open your table ↗
          </a>
        )}
        {table.inviteUrl && (
          <button
            type="button"
            onClick={copyInvite}
            title={table.inviteUrl}
            className={`${baseClasses} border border-border text-text-muted hover:text-secondary`}
          >
            {copied ? 'Invite link copied' : 'Copy invite link'}
          </button>
        )}
      </span>
    )
  }

  return (
    <span className="inline-flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={launch}
        disabled={busy}
        aria-label="Open a practice table"
        title="Opens a Play Sorcery Online table with this deck already loaded"
        className={`${baseClasses} border border-secondary text-secondary hover:bg-secondary/10 disabled:opacity-60 disabled:cursor-wait ${className}`}
      >
        {busy ? 'Opening table...' : 'Open a practice table ↗'}
      </button>
      {error && <span className="text-xs text-accent-red max-w-[16rem]">{error}</span>}
    </span>
  )
}
