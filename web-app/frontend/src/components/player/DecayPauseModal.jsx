import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getDecayPause, setDecayPause, liftDecayPause } from '@/api/admin'

const LENGTHS = [
  { value: '3', label: '3 days' },
  { value: '7', label: '1 week' },
  { value: '14', label: '2 weeks' },
  { value: 'date', label: 'Until a date' },
  { value: 'lifted', label: 'Until I lift it' },
]

export function pauseUntilText(pause) {
  if (!pause?.ends_at) return 'until lifted'
  const d = new Date(pause.ends_at)
  return `until ${d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}`
}

/**
 * Admin: stop a player's Season avatar rating decay (all their avatars) for a
 * while, e.g. when they're away at a paper event. Idle time inside the pause
 * doesn't count, points already lost stay lost, and no warning DM goes out.
 * Their next ranked game ends the pause.
 */
export default function DecayPauseModal({ playerId, playerName, onClose, onChanged }) {
  const [data, setData] = useState(null)
  const [length, setLength] = useState('7')
  const [date, setDate] = useState('')
  const [reason, setReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)

  const load = async () => {
    try {
      setData(await getDecayPause(playerId))
    } catch (err) {
      setData({ failed: true })
      setError(err.message || 'Could not load the pause')
    }
  }
  useEffect(() => { load() }, [playerId])

  const save = async () => {
    const body = { reason: reason.trim() || undefined }
    if (length === 'date') {
      if (!date) { setError('Pick an end date.'); return }
      body.until = date
    } else if (length !== 'lifted') {
      body.days = Number(length)
    }
    setSaving(true); setError(null)
    try {
      await setDecayPause(playerId, body)
      await load()
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not pause decay')
    } finally {
      setSaving(false)
    }
  }

  const lift = async () => {
    setSaving(true); setError(null)
    try {
      await liftDecayPause(playerId)
      await load()
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not lift the pause')
    } finally {
      setSaving(false)
    }
  }

  const pause = data?.pause
  const others = (data?.paused || []).filter((p) => String(p.user_id) !== String(playerId))

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="bg-bg-surface border border-border rounded-lg p-6 w-full max-w-sm mx-4 max-h-[90vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()} data-testid="decay-pause-modal">
        <h3 className="text-lg font-semibold text-text-primary mb-2">Pause Rating Decay</h3>
        {!data && <p className="text-sm text-text-muted mb-4">Loading...</p>}
        {data && !data.failed && (
          <div className="text-sm text-text-secondary space-y-3 mb-4">
            {pause ? (
              <div className="rounded border border-sky-500/40 bg-sky-500/10 p-3" data-testid="decay-pause-current">
                <p className="text-text-primary">
                  ⏸️ <span className="font-semibold">{playerName}</span>'s decay is paused {pauseUntilText(pause)}.
                </p>
                {pause.reason && <p className="text-xs text-text-muted mt-1">{pause.reason}</p>}
                <button onClick={lift} disabled={saving}
                  className="mt-2 px-3 py-1.5 text-xs rounded bg-bg-raised border border-border hover:border-secondary disabled:opacity-40">
                  Lift pause now
                </button>
              </div>
            ) : (
              <p>Stops the decay clock on all of <span className="font-semibold text-text-primary">{playerName}</span>'s avatars. Points already lost stay lost, and no warning DM goes out while paused. It ends early if they play a ranked game.</p>
            )}
            <div className="space-y-2">
              <p className="text-xs text-text-muted">{pause ? 'Change the end:' : 'How long?'}</p>
              <div className="flex flex-wrap gap-1.5">
                {LENGTHS.map((l) => (
                  <button key={l.value} type="button" onClick={() => setLength(l.value)}
                    className={`px-2.5 py-1 text-xs rounded border ${length === l.value
                      ? 'bg-secondary text-black border-secondary' : 'bg-bg-raised border-border text-text-muted hover:text-text-primary'}`}>
                    {l.label}
                  </button>
                ))}
              </div>
              {length === 'date' && (
                <input type="date" value={date} onChange={(e) => setDate(e.target.value)}
                  className="w-full bg-bg-raised border border-border rounded px-3 py-2 text-sm" />
              )}
              <input type="text" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200}
                placeholder="Reason (optional), e.g. At Siege"
                className="w-full bg-bg-raised border border-border rounded px-3 py-2 text-sm" />
            </div>
            {others.length > 0 && (
              <div className="pt-2 border-t border-border">
                <p className="text-xs text-text-muted mb-1">Also paused right now:</p>
                <ul className="text-xs space-y-1">
                  {others.map((p) => (
                    <li key={p.pause_id}>
                      <Link to={`/player/${p.user_id}`} className="text-text-primary hover:underline" onClick={onClose}>{p.name}</Link>
                      <span className="text-text-muted"> {pauseUntilText(p)}{p.reason ? ` · ${p.reason}` : ''}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
        {error && <p className="text-xs text-accent-red mb-3">{error}</p>}
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className="px-3 py-1.5 text-sm bg-bg-raised border border-border rounded hover:border-secondary">Close</button>
          <button onClick={save} disabled={saving || !data || data.failed}
            className="px-3 py-1.5 text-sm rounded bg-secondary text-black hover:opacity-90 disabled:opacity-40">
            {saving ? 'Saving...' : pause ? 'Update pause' : 'Pause decay'}
          </button>
        </div>
      </div>
    </div>
  )
}
