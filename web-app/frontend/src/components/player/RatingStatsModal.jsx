import { useEffect, useState } from 'react'
import { getRatingStats, setRatingStats } from '@/api/admin'

// Admin editor for every rated number a player has: the season player ladder,
// each season avatar, lifetime and each lifetime avatar. Glicko-2 entries have
// rating, variability (RD) and volatility; Elo entries only a rating.
// Each save is kept through later recalculations and goes in the audit log.

const fmt = (v, digits = 0) => (v === null || v === undefined ? '—' : Number(v).toFixed(digits))

function EntryRow({ entry, limits, onSave }) {
  const glicko = entry.system === 'glicko2'
  const [rating, setRating] = useState(fmt(entry.rating))
  const [rd, setRd] = useState(glicko ? fmt(entry.rd) : '')
  const [vol, setVol] = useState(glicko ? fmt(entry.vol, 3) : '')
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)

  useEffect(() => {
    setRating(fmt(entry.rating))
    setRd(glicko ? fmt(entry.rd) : '')
    setVol(glicko ? fmt(entry.vol, 3) : '')
  }, [entry, glicko])

  const changed = (text, current, digits) =>
    text.trim() !== '' && text.trim() !== '—' && text.trim() !== fmt(current, digits)

  const save = async () => {
    const body = { ladder: entry.ladder, avatar: entry.avatar }
    if (changed(rating, entry.rating, 0)) body.rating = Number(rating)
    if (glicko && changed(rd, entry.rd, 0)) body.rd = Number(rd)
    if (glicko && changed(vol, entry.vol, 3)) body.vol = Number(vol)
    if (body.rating === undefined && body.rd === undefined && body.vol === undefined) {
      setErr('Change a number first.'); setMsg(null); return
    }
    if (body.rating !== undefined && (isNaN(body.rating) || body.rating < limits.rating[0] || body.rating > limits.rating[1])) {
      setErr(`Rating must be ${limits.rating[0]}-${limits.rating[1]}.`); return
    }
    if (body.rd !== undefined && (isNaN(body.rd) || body.rd < limits.rd[0] || body.rd > limits.rd[1])) {
      setErr(`Variability must be ${limits.rd[0]}-${limits.rd[1]}.`); return
    }
    if (body.vol !== undefined && (isNaN(body.vol) || body.vol < limits.vol[0] || body.vol > limits.vol[1])) {
      setErr(`Volatility must be ${limits.vol[0]}-${limits.vol[1]}.`); return
    }
    setSaving(true); setErr(null); setMsg(null)
    try {
      const res = await setRatingStats(entry.playerId, body)
      setMsg(res.message || 'Saved')
      onSave?.()
    } catch (e) {
      setErr(e.message || 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const input = 'w-full bg-bg-raised border border-border rounded px-2 py-1.5 text-sm tabular-nums'
  return (
    <div className="border border-border rounded-md p-3" data-testid="rating-entry">
      <div className="flex items-baseline justify-between gap-2 mb-2">
        <span className="text-sm font-semibold text-text-primary truncate">{entry.label}</span>
        <span className="text-xs text-text-muted whitespace-nowrap">
          {entry.games} game{entry.games === 1 ? '' : 's'}
          {entry.decay ? ` · -${fmt(entry.decay)} idle` : ''}
          {glicko ? '' : ' · Elo'}
        </span>
      </div>
      <div className={`grid gap-2 ${glicko ? 'grid-cols-3' : 'grid-cols-1'}`}>
        <label className="text-xs text-text-muted">
          Rating
          <input type="number" value={rating} onChange={(e) => setRating(e.target.value)} className={input} />
        </label>
        {glicko && (
          <label className="text-xs text-text-muted">
            Variability (RD)
            <input type="number" value={rd} onChange={(e) => setRd(e.target.value)} className={input} />
          </label>
        )}
        {glicko && (
          <label className="text-xs text-text-muted">
            Volatility
            <input type="number" step="0.001" value={vol} onChange={(e) => setVol(e.target.value)} className={input} />
          </label>
        )}
      </div>
      <div className="flex items-center justify-between gap-2 mt-2">
        <p className={`text-xs ${err ? 'text-accent-red' : 'text-accent-green'} min-h-[1rem]`}>{err || msg || ''}</p>
        <button
          onClick={save}
          disabled={saving}
          className="px-3 py-1 text-xs rounded bg-secondary text-black hover:opacity-90 disabled:opacity-40 whitespace-nowrap"
        >
          {saving ? 'Saving...' : 'Save'}
        </button>
      </div>
    </div>
  )
}

export default function RatingStatsModal({ playerId, onClose, onChanged }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  const load = () => {
    getRatingStats(playerId)
      .then((d) => { setData(d); setError(null) })
      .catch((e) => setError(e.message || 'Could not load ratings'))
  }
  useEffect(load, [playerId])

  const saved = () => { load(); onChanged?.() }

  const section = (title, entries) => (
    entries?.length > 0 && (
      <div className="mb-4">
        <h4 className="text-xs font-semibold uppercase tracking-wide text-text-muted mb-2">{title}</h4>
        <div className="space-y-2">
          {entries.map((e) => (
            <EntryRow
              key={`${e.ladder}-${e.avatar || 'player'}`}
              entry={{ ...e, playerId }}
              limits={data.limits}
              onSave={saved}
            />
          ))}
        </div>
      </div>
    )
  )

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div
        className="bg-bg-surface border border-border rounded-lg w-full max-w-xl mx-4 mt-12 max-h-[80vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-4 border-b border-border">
          <h3 className="text-lg font-semibold text-text-primary">Rating Stats{data?.player_name ? ` · ${data.player_name}` : ''}</h3>
          <p className="text-xs text-text-muted mt-1">
            Change any number and press Save on that row. Blank or unchanged boxes stay as they are.
            Every save is kept when ratings are recalculated, and goes in the audit log.
          </p>
          {data?.limits && (
            <p className="text-xs text-text-muted mt-1">
              <b>Variability (RD)</b>: how far the next game moves the rating ({data.limits.rd[0]} settled, {data.limits.rd[1]} brand new).{' '}
              <b>Volatility</b>: how fast variability creeps back up while idle (start {data.limits.start_vol}).
            </p>
          )}
        </div>
        <div className="p-4 overflow-y-auto">
          {error && <p className="text-sm text-accent-red">{error}</p>}
          {!data && !error && <p className="text-sm text-text-muted">Loading...</p>}
          {data && (
            <>
              {section(data.event ? `Season · ${data.event.name}` : 'Season', data.season)}
              {section('Lifetime', data.lifetime)}
              {data.legacy_elo != null && (
                <p className="text-xs text-text-muted">Legacy rating (Seasons 1-8): {data.legacy_elo} (frozen, not editable)</p>
              )}
            </>
          )}
        </div>
        <div className="p-3 border-t border-border flex justify-end">
          <button onClick={onClose} className="px-3 py-1.5 text-sm bg-bg-raised border border-border rounded hover:border-secondary">Close</button>
        </div>
      </div>
    </div>
  )
}
