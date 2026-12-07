import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { getAdminPilots, setPilot, addPilotUser, removePilotUser } from '@/api/pilots'
import PlayerPicker from '@/components/admin/PlayerPicker'
import { resetPilotCache } from '@/hooks/usePilot'

// Admin > Pilots: every feature flag, with a switch. Changes save straight
// away and are the same flags the bot's !pilot_on / !pilot_off flip.

const WHERE_LABEL = {
  website: 'Website',
  bot: 'Discord bot',
  unknown: 'Other',
}

// Pilots that are worth a preview link while off
const PREVIEW = {}

/** Players added to one pilot: chips with × and a player search to add more. */
function PilotPlayers({ pilot, busy, onAdd, onRemove }) {
  const users = pilot.users || []
  return (
    <div className="mt-2" data-testid={`pilot-users-${pilot.name}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-text-muted">{pilot.enabled ? 'On for everyone.' : users.length ? 'On for:' : 'Only for players you add:'}</span>
        {users.map((u) => (
          <span key={u.user_id} className="inline-flex items-center gap-1 rounded-full border border-border bg-bg-raised pl-2.5 pr-1 py-0.5 text-xs text-text-primary">
            {u.display_name || u.user_id}
            <button
              type="button"
              disabled={busy}
              onClick={() => onRemove(u)}
              aria-label={`Remove ${u.display_name || u.user_id} from ${pilot.label}`}
              className="w-5 h-5 rounded-full text-text-muted hover:text-accent-red"
            >
              ×
            </button>
          </span>
        ))}
        {!pilot.enabled && <PlayerPicker label="+ Add player" buttonClassName="text-xs rounded-full" onPick={(p) => onAdd(p)} />}
      </div>
    </div>
  )
}

function Switch({ on, busy, onChange, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={busy}
      onClick={() => onChange(!on)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors disabled:opacity-50 ${
        on ? 'bg-green-600 border-green-500' : 'bg-bg-raised border-border'
      }`}
    >
      <span className={`inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${on ? 'translate-x-6' : 'translate-x-1'}`} />
    </button>
  )
}

export default function PilotsAdmin() {
  usePageTitle('Pilots')
  const [pilots, setPilots] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(null)
  const [newName, setNewName] = useState('')

  useEffect(() => {
    getAdminPilots()
      .then((r) => setPilots(r.pilots || []))
      .catch((e) => setError(e.message || 'Could not load pilots'))
  }, [])

  const toggle = useCallback(async (p, enabled) => {
    if (p.where === 'bot' && !enabled
      && !window.confirm(`Turn off ${p.label}? Players can't use it until it's back on.`)) return
    setBusy(p.name)
    setError(null)
    try {
      const r = await setPilot(p.name, enabled)
      setPilots(r.pilots || [])
      resetPilotCache()
    } catch (e) {
      setError(e.message || 'Could not save')
    } finally {
      setBusy(null)
    }
  }, [])

  const changeUsers = useCallback(async (p, fn) => {
    setBusy(p.name)
    setError(null)
    try {
      const r = await fn()
      setPilots(r.pilots || [])
      resetPilotCache()
    } catch (e) {
      setError(e.message || 'Could not save')
    } finally {
      setBusy(null)
    }
  }, [])

  const addPilot = async (e) => {
    e.preventDefault()
    const name = newName.trim()
    if (!name) return
    await toggle({ name, label: name, where: 'unknown' }, false)
    setNewName('')
  }

  const groups = ['website', 'bot', 'unknown']
    .map((where) => ({ where, items: (pilots || []).filter((p) => p.where === where) }))
    .filter((g) => g.items.length)

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">Pilots</h1>
        <p className="text-sm text-text-muted mt-1">
          Turn new features on or off for everyone, or add single players to a website pilot to let
          just them try it. Changes save straight away. The switches are the same as the
          bot&apos;s <code>!pilot_on</code> / <code>!pilot_off</code>.
        </p>
      </div>

      {error && <p className="text-sm text-accent-red">{error}</p>}
      {!pilots && !error && <Spinner className="py-10" />}

      {groups.map(({ where, items }) => (
        <section key={where}>
          <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-2">{WHERE_LABEL[where]}</h2>
          <ul className="bg-bg-surface border border-border rounded-lg divide-y divide-border">
            {items.map((p) => (
              <li key={p.name} className="flex items-start gap-4 p-4" data-testid={`pilot-${p.name}`}>
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <span className="font-semibold text-text-primary">{p.label}</span>
                    <code className="text-xs text-text-muted">{p.name}</code>
                  </div>
                  {p.description && <p className="text-sm text-text-muted mt-0.5">{p.description}</p>}
                  {!p.enabled && PREVIEW[p.name] && (
                    <p className="text-xs text-text-muted mt-1">Admins: {PREVIEW[p.name].text}.</p>
                  )}
                  {p.where === 'website' && (
                    <PilotPlayers
                      pilot={p}
                      busy={busy === p.name}
                      onAdd={(player) => changeUsers(p, () => addPilotUser(p.name, player.user_id, player.display_name))}
                      onRemove={(u) => changeUsers(p, () => removePilotUser(p.name, u.user_id))}
                    />
                  )}
                </div>
                <div className="flex items-center gap-2 pt-0.5">
                  <span className={`text-xs font-semibold ${p.enabled ? 'text-green-400' : 'text-text-muted'}`}>
                    {p.enabled ? 'On' : 'Off'}
                  </span>
                  <Switch on={p.enabled} busy={busy === p.name} label={`${p.label} on or off`} onChange={(v) => toggle(p, v)} />
                </div>
              </li>
            ))}
          </ul>
        </section>
      ))}

      {pilots && (
        <form onSubmit={addPilot} className="flex flex-wrap items-center gap-2 text-sm">
          <label htmlFor="new-pilot" className="text-text-muted">Add a pilot (starts off):</label>
          <input
            id="new-pilot"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="pilot_name"
            pattern="[A-Za-z][A-Za-z0-9_]{1,63}"
            className="bg-bg-base border border-border rounded px-2 py-1 text-text-primary"
          />
          <button type="submit" className="px-3 py-1 rounded border border-border text-text-primary hover:text-secondary">Add</button>
        </form>
      )}
    </div>
  )
}
