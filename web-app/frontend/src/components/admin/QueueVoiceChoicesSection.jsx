import { useState, useEffect } from 'react'
import { get } from '@/api/client'
import Spinner from '@/components/ui/Spinner'
import { parseServerTime } from '@/components/admin/DataExportsSection'

const RANGES = [
  { days: 1, label: 'Today' },
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 0, label: 'All time' },
]

const fmt = (n) => (n ?? 0).toLocaleString()
const pct = (n, total) => (total ? Math.round((100 * n) / total) : 0)

function Tile({ label, value, note, color = 'text-secondary' }) {
  return (
    <div className="bg-bg-raised border border-border rounded-lg p-4 text-center">
      <div className={`text-2xl font-bold ${color}`}>{value}</div>
      <div className="text-xs text-text-muted mt-1 leading-tight">{label}</div>
      {note && <div className="text-[11px] text-text-muted mt-0.5">{note}</div>}
    </div>
  )
}

/** Admin: which voice boxes players tick when they join a queue. Both boxes count for both. */
export default function QueueVoiceChoicesSection() {
  const [days, setDays] = useState(30)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  useEffect(() => {
    setLoading(true)
    setError(null)
    get(`/api/admin/queue-voice-choices?days=${days}`)
      .then(setData)
      .catch((e) => setError(e.message || 'Failed to load queue voice choices'))
      .finally(() => setLoading(false))
  }, [days])

  const since = data?.logging_since ? parseServerTime(data.logging_since) : null

  return (
    <section className="space-y-4">
      <p className="text-xs text-text-muted">
        One row per queue join. Ticking one box counts for that option; ticking both counts for both.
        Website-only players (always no voice) are left out. Limited joins count from 17 Dec 2026.
        {since && !isNaN(since.getTime()) && ` Counting since ${since.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}.`}
      </p>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Time range">
        {RANGES.map((r) => (
          <button
            key={r.days}
            type="button"
            onClick={() => setDays(r.days)}
            aria-pressed={days === r.days}
            className={`px-3 py-1.5 text-xs rounded-full border transition-colors ${
              days === r.days ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
            }`}
          >
            {r.label}
          </button>
        ))}
      </div>

      {loading && <div className="flex justify-center py-6"><Spinner /></div>}
      {error && <p className="text-sm text-red-400">{error}</p>}

      {!loading && !error && data && (
        data.joins === 0 ? (
          <p className="text-sm text-text-muted">No queue joins in this range yet.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3">
              <Tile label="🔊 Voice picked" value={fmt(data.voice)} note={`${pct(data.voice, data.joins)}% of joins`} color="text-green-400" />
              <Tile label="🔇 No voice picked" value={fmt(data.no_voice)} note={`${pct(data.no_voice, data.joins)}% of joins`} color="text-text-primary" />
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Tile label="Queue joins" value={fmt(data.joins)} note={`${fmt(data.players)} players`} />
              <Tile label="Voice only" value={fmt(data.voice_only)} />
              <Tile label="No voice only" value={fmt(data.no_voice_only)} />
              <Tile label="Both boxes" value={fmt(data.both)} />
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-text-muted border-b border-border">
                    <th className="py-2 pr-3 font-medium">Queue</th>
                    <th className="py-2 px-2 font-medium text-right">Joins</th>
                    <th className="py-2 px-2 font-medium text-right">🔊 Voice</th>
                    <th className="py-2 px-2 font-medium text-right">🔇 No voice</th>
                    <th className="py-2 pl-2 font-medium text-right">Both</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.queues.map((q) => (
                    <tr key={q.queue_type}>
                      <td className="py-2 pr-3 text-text-primary">{q.label}</td>
                      <td className="py-2 px-2 text-right">{fmt(q.joins)}</td>
                      <td className="py-2 px-2 text-right">{fmt(q.voice)}</td>
                      <td className="py-2 px-2 text-right">{fmt(q.no_voice)}</td>
                      <td className="py-2 pl-2 text-right">{fmt(q.both)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )
      )}
    </section>
  )
}
