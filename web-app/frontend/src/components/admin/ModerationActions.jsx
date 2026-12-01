import { useState } from 'react'
import { post } from '@/api/client'

// Same choices as the bot's DM (discord-bot/cogs/moderation_alerts.py).
// Discord caps a timeout at 28 days.
export const TIMEOUT_CHOICES = [
  { minutes: 60, label: '1 hour' },
  { minutes: 1440, label: '1 day' },
  { minutes: 10080, label: '1 week' },
  { minutes: 40320, label: '28 days' },
]
const DEFAULT_MINUTES = 1440

// Same as the bot's !ban (discord-bot/repositories/pairing_bans_repo.py).
export const PAIRING_CHOICES = [
  { key: '24h', label: '24 hours' },
  { key: '48h', label: '48 hours' },
  { key: '72h', label: '72 hours' },
  { key: '1w', label: '1 week' },
  { key: 'lifetime', label: 'Lifetime' },
  { key: 'custom', label: 'Custom length' },
]
const CUSTOM_UNITS = [
  { hours: 1, label: 'hours' },
  { hours: 24, label: 'days' },
  { hours: 168, label: 'weeks' },
]
const MAX_CUSTOM_HOURS = 365 * 24

// Hours for a custom length, or null when it is not 1 hour .. 365 days.
export function customHours(amount, unitHours) {
  const n = Number(amount)
  if (!Number.isInteger(n) || n < 1) return null
  const hours = n * unitHours
  return hours <= MAX_CUSTOM_HOURS ? hours : null
}

// Wording: "Mute" is a Discord timeout (action 'timeout'); "Timeout" is a
// pairing block from Summit games (action 'pairing_block'), matching PSO's
// mod tools. Action keys stay the same.
const TITLES = {
  timeout: 'Mute', ban: 'Ban', pairing_block: 'Time out', shadow_ban: 'Shadow ban',
  remove_timeout: 'Unmute', unban: 'Unban', lift_pairing_block: 'Lift the timeout for',
  lift_shadow_ban: 'Lift the shadow ban for',
}
const CONFIRM = {
  timeout: 'Confirm mute', ban: 'Confirm ban', pairing_block: 'Confirm timeout',
  shadow_ban: 'Confirm shadow ban',
  remove_timeout: 'Unmute', unban: 'Unban', lift_pairing_block: 'Lift timeout',
  lift_shadow_ban: 'Lift shadow ban',
}
const UNDO = ['remove_timeout', 'unban', 'lift_pairing_block', 'lift_shadow_ban']
const BLURBS = {
  timeout: "They can't chat, react or join voice in the Summit Discord until it ends. The bot DMs them the reason.",
  ban: 'This bans them from the Summit Discord. The bot DMs them the reason first.',
  pairing_block: "They can't play Summit games (LFG queue, website/PSO queue or challenges) until it ends. The bot DMs them the reason.",
  remove_timeout: 'Their mute ends now. The bot DMs them that it was lifted.',
  unban: 'They can rejoin the Summit Discord with an invite link.',
  lift_pairing_block: 'They can queue again right away. The bot DMs them that it was lifted.',
  shadow_ban: "Everything looks normal to them: they can join any queue and appear to be searching, but they are never paired. They are not told, and nothing shows on their profile. Lasts until a mod lifts it.",
  lift_shadow_ban: 'They can be paired again right away. They are not told.',
}

function durationLabel(minutes) {
  return TIMEOUT_CHOICES.find(c => c.minutes === minutes)?.label ?? `${minutes} minutes`
}

function formatDate(value) {
  if (!value) return ''
  const d = new Date(value.includes('T') ? value : value.replace(' ', 'T') + 'Z')
  if (isNaN(d.getTime())) return value
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

const UNDONE = {
  remove_timeout: 'Unmuted', unban: 'Unbanned', lift_pairing_block: 'Timeout lifted',
  lift_shadow_ban: 'Shadow ban lifted',
}

export function moderationSummary(m) {
  if (!m) return null
  const what = UNDONE[m.action] ?? (m.action === 'ban'
    ? 'Banned'
    : m.action === 'shadow_ban'
      ? 'Shadow banned'
    : m.action === 'pairing_block'
      ? `Timed out ${m.duration_label ?? ''}`.trim()
      : `Muted ${durationLabel(m.duration_minutes)}`)
  const who = m.by_name ? ` by ${m.by_name}` : ''
  const where = m.via === 'discord' ? ' (Discord)' : ''
  return `${what}${who}${where}, ${formatDate(m.created_at)}`
}

function ConfirmDialog({ action, userName, userId, defaultReason, onCancel, onConfirm, busy, error }) {
  const [minutes, setMinutes] = useState(DEFAULT_MINUTES)
  const [duration, setDuration] = useState('24h')
  const [customAmount, setCustomAmount] = useState('')
  const [customUnit, setCustomUnit] = useState(24)
  const [reason, setReason] = useState(action === 'shadow_ban' ? '' : (defaultReason ?? ''))
  const isPairing = action === 'pairing_block'
  const isShadow = action === 'shadow_ban'
  const isCustom = isPairing && duration === 'custom'
  const custom = isCustom ? customHours(customAmount, customUnit) : null
  const isUndo = UNDO.includes(action)
  const needsReason = !isUndo && reason.trim().length < 3
  const needsLength = isCustom && custom === null

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="moderation-dialog-title"
    >
      <div className="w-full max-w-md bg-bg-raised border border-border rounded-lg p-5 space-y-4 shadow-xl">
        <div className="space-y-1">
          <h3 id="moderation-dialog-title" className="text-base font-semibold text-text-primary">
            {TITLES[action]} {userName}?
          </h3>
          <p className="text-sm text-text-muted">{BLURBS[action]}</p>
          <p className="text-xs text-text-muted font-mono">{userId}</p>
        </div>

        {isPairing && (
          <label className="block space-y-1">
            <span className="text-xs text-text-muted">How long</span>
            <select
              value={duration}
              onChange={e => setDuration(e.target.value)}
              className="w-full bg-bg-elevated border border-border rounded px-2 py-1.5 text-sm text-text-primary"
            >
              {PAIRING_CHOICES.map(c => (
                <option key={c.key} value={c.key}>{c.label}</option>
              ))}
            </select>
          </label>
        )}

        {isCustom && (
          <div className="space-y-1">
            <span className="text-xs text-text-muted">Custom length (1 hour up to 365 days)</span>
            <div className="flex gap-2">
              <input
                type="number"
                inputMode="numeric"
                min="1"
                step="1"
                value={customAmount}
                onChange={e => setCustomAmount(e.target.value)}
                aria-label="Custom length amount"
                placeholder="e.g. 10"
                className="w-24 bg-bg-elevated border border-border rounded px-2 py-1.5 text-sm text-text-primary"
              />
              <select
                value={customUnit}
                onChange={e => setCustomUnit(Number(e.target.value))}
                aria-label="Custom length unit"
                className="flex-1 bg-bg-elevated border border-border rounded px-2 py-1.5 text-sm text-text-primary"
              >
                {CUSTOM_UNITS.map(u => (
                  <option key={u.hours} value={u.hours}>{u.label}</option>
                ))}
              </select>
            </div>
            {customAmount !== '' && custom === null && (
              <p className="text-xs text-accent-red">Pick 1 hour up to 365 days.</p>
            )}
          </div>
        )}

        {action === 'timeout' && (
          <label className="block space-y-1">
            <span className="text-xs text-text-muted">How long</span>
            <select
              value={minutes}
              onChange={e => setMinutes(Number(e.target.value))}
              className="w-full bg-bg-elevated border border-border rounded px-2 py-1.5 text-sm text-text-primary"
            >
              {TIMEOUT_CHOICES.map(c => (
                <option key={c.minutes} value={c.minutes}>{c.label}</option>
              ))}
            </select>
          </label>
        )}

        {!isUndo && <label className="block space-y-1">
          <span className="text-xs text-text-muted">
            {isShadow
              ? 'Reason (only mods see this; the player is not told)'
              : isPairing ? 'Reason (sent to the player)' : 'Reason (sent to the player and kept in the Discord audit log)'}
          </span>
          <textarea
            value={reason}
            onChange={e => setReason(e.target.value)}
            placeholder={isShadow ? 'Why, for the other mods.' : "Don't name who reported or blocked them."}
            maxLength={1000}
            rows={3}
            className="w-full bg-bg-elevated border border-border rounded px-2 py-1.5 text-sm text-text-primary"
          />
        </label>}

        {error && <p className="text-sm text-accent-red">{error}</p>}

        <div className="flex justify-end gap-2">
          <button
            onClick={onCancel}
            disabled={busy}
            className="px-3 py-1.5 text-sm border border-border rounded hover:bg-bg-elevated disabled:opacity-40"
          >
            Cancel
          </button>
          <button
            onClick={() => onConfirm({
              minutes: action === 'timeout' ? minutes : undefined,
              duration: isPairing ? duration : undefined,
              customHours: isCustom ? custom : undefined,
              reason: isUndo ? undefined : reason,
            })}
            disabled={busy || needsReason || needsLength}
            className={`px-3 py-1.5 text-sm rounded text-white hover:opacity-90 disabled:opacity-50 ${isUndo ? 'bg-brand-blue' : 'bg-accent-red'}`}
          >
            {busy ? 'Working...' : CONFIRM[action]}
          </button>
        </div>
      </div>
    </div>
  )
}

/**
 * Mute / Ban (Discord), Timeout (pairing block, !ban) and Shadow ban (silent:
 * queues as normal, never paired, never told) buttons for a blocked or
 * reported player, each with a confirm dialog and a reason box. The reason is
 * DMed to the player, so it starts from ``playerReason``, which never names
 * who reported or blocked them. Shows the last action taken (from the website
 * or the bot's DM). When ``status`` says a timeout, ban or pairing block is
 * in force, a button to lift it shows too. ``endpoint`` lets Mod Tools post
 * to its own route (same body).
 */
export default function ModerationActions({
  userId,
  userName,
  canModerate,
  moderation,
  sourceKind,
  sourceRef,
  playerReason,
  status,
  endpoint = '/api/admin/moderation',
}) {
  const [current, setCurrent] = useState(moderation ?? null)
  const [live, setLive] = useState(status ?? null)
  const [pending, setPending] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [dmNote, setDmNote] = useState(null)

  const close = () => { setPending(null); setError(null) }

  const confirm = ({ minutes, duration, customHours: custom_hours, reason }) => {
    setBusy(true)
    setError(null)
    setDmNote(null)
    post(endpoint, {
      action: pending,
      user_id: userId,
      minutes,
      duration,
      custom_hours,
      reason,
      source_kind: sourceKind,
      source_ref: sourceRef,
      confirm: true,
    })
      .then(d => {
        setCurrent(d.moderation ?? { action: pending, duration_minutes: minutes })
        if (d.status) setLive(d.status)
        if (pending === 'shadow_ban' || pending === 'lift_shadow_ban') setDmNote('Silent: the player was not told.')
        else if (d.dm_sent === true) setDmNote(UNDO.includes(pending) ? 'They were DMed that it was lifted.' : 'They were DMed the reason.')
        else if (d.dm_sent === false) setDmNote("Couldn't DM them (their DMs are closed).")
        setPending(null)
      })
      .catch(e => setError(e.message))
      .finally(() => setBusy(false))
  }

  const summary = moderationSummary(current)
  const undoCls = 'px-2 py-1 text-xs border border-brand-blue/60 text-brand-blue rounded hover:bg-brand-blue/10 whitespace-nowrap'

  return (
    <div className="space-y-1.5 min-w-[200px]">
      {canModerate ? (
        <div className="flex flex-wrap gap-1.5">
          <button
            onClick={() => setPending('timeout')}
            className="px-2 py-1 text-xs border border-border rounded hover:bg-bg-elevated text-text-primary"
          >
            Mute
          </button>
          <button
            onClick={() => setPending('ban')}
            className="px-2 py-1 text-xs rounded bg-accent-red text-white hover:opacity-90"
          >
            Ban
          </button>
          <button
            onClick={() => setPending('pairing_block')}
            className="px-2 py-1 text-xs border border-border rounded hover:bg-bg-elevated text-text-primary whitespace-nowrap"
          >
            Timeout
          </button>
          {!live?.shadow_ban && (
            <button
              onClick={() => setPending('shadow_ban')}
              className="px-2 py-1 text-xs border border-purple-400/60 text-purple-300 rounded hover:bg-purple-400/10 whitespace-nowrap"
            >
              Shadow ban
            </button>
          )}
          {live?.timed_out_until && (
            <button onClick={() => setPending('remove_timeout')} className={undoCls}>Unmute</button>
          )}
          {live?.banned && (
            <button onClick={() => setPending('unban')} className={undoCls}>Unban</button>
          )}
          {live?.pairing_block && (
            <button onClick={() => setPending('lift_pairing_block')} className={undoCls}>Lift timeout</button>
          )}
          {live?.shadow_ban && (
            <button onClick={() => setPending('lift_shadow_ban')} className={undoCls}>Lift shadow ban</button>
          )}
        </div>
      ) : (
        <span className="text-xs text-text-muted opacity-70">No Discord account</span>
      )}
      {summary && <div className="text-xs text-text-muted">{summary}</div>}
      {dmNote && <div className="text-xs text-text-muted">{dmNote}</div>}
      {pending && (
        <ConfirmDialog
          action={pending}
          userId={userId}
          userName={userName}
          defaultReason={playerReason ?? ''}
          busy={busy}
          error={error}
          onCancel={close}
          onConfirm={confirm}
        />
      )}
    </div>
  )
}
