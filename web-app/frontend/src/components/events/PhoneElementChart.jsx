import { useState } from 'react'

const ELEMENTS = ['Fire', 'Water', 'Earth', 'Air']
const COLORS = {
  Fire: { label: 'text-red-400', bar: 'bg-red-500' },
  Water: { label: 'text-blue-400', bar: 'bg-blue-500' },
  Earth: { label: 'text-amber-600', bar: 'bg-amber-700' },
  Air: { label: 'text-sky-300', bar: 'bg-sky-400' },
}
const MEASURES = [
  { key: 'dominant_element', label: 'Main element', help: 'Element with the most cards in each deck' },
  { key: 'element_presence', label: 'Any cards', help: 'Decks with at least one card of each element' },
]

const fmt = (n) => `${Math.round(Number(n) || 0)}%`

/**
 * Event elements on phones: one card instead of four charts. A toggle picks
 * the measure; each element gets full-width bars with the numbers printed
 * beside them (never inside, where short bars cut them off), and, when the
 * event has a Top 8, how far the Top 8 sits above or below the whole field.
 */
export default function PhoneElementChart({ stats, byGroup }) {
  const [measure, setMeasure] = useState(MEASURES[0].key)
  const hasGroups = Boolean(byGroup?.top8 && byGroup?.all)
  const all = hasGroups ? byGroup.all : stats
  if (!all?.[measure]?.length && !stats?.[measure]?.length) return null

  const map = (list) => Object.fromEntries((list || []).map((d) => [d.name, d]))
  const allMap = map(all?.[measure])
  const top8Map = hasGroups ? map(byGroup.top8[measure]) : {}
  const rows = ELEMENTS
    .map((name) => ({ name, all: allMap[name] || { percent: 0, count: 0 }, top8: hasGroups ? top8Map[name] || { percent: 0, count: 0 } : null }))
    .sort((a, b) => (b.top8?.percent ?? b.all.percent) - (a.top8?.percent ?? a.all.percent))
  const help = MEASURES.find((m) => m.key === measure).help

  return (
    <div data-testid="phone-element-chart">
      <div className="flex gap-1 rounded-full bg-bg-surface border border-border p-1 mb-2" role="tablist" aria-label="Element measure">
        {MEASURES.map((m) => (
          <button
            key={m.key}
            type="button"
            role="tab"
            aria-selected={measure === m.key}
            onClick={() => setMeasure(m.key)}
            className={`flex-1 rounded-full py-1.5 min-h-[36px] text-sm font-semibold ${measure === m.key ? 'bg-bg-elevated text-secondary' : 'text-text-muted'}`}
          >
            {m.label}
          </button>
        ))}
      </div>
      <p className="text-xs text-text-muted mb-3">
        {help}
        {hasGroups && <>. Thick bar: Top 8. Thin bar: all {all.total_decks} decks.</>}
      </p>
      <ul className="space-y-3">
        {rows.map((r) => {
          const c = COLORS[r.name]
          const diff = r.top8 ? Math.round(r.top8.percent - r.all.percent) : null
          return (
            <li key={r.name} data-testid={`element-row-${r.name}`}>
              <div className="flex items-baseline gap-2 text-sm">
                <span className={`font-bold w-14 ${c.label}`}>{r.name}</span>
                {r.top8 ? (
                  <span className="flex-1 min-w-0 text-text-secondary tabular-nums">
                    <span className="text-text-primary font-semibold">{fmt(r.top8.percent)}</span>
                    <span className="text-text-muted text-xs"> Top 8 · </span>
                    {fmt(r.all.percent)}
                    <span className="text-text-muted text-xs"> all</span>
                  </span>
                ) : (
                  <span className="flex-1 min-w-0 tabular-nums">
                    <span className="text-text-primary font-semibold">{fmt(r.all.percent)}</span>
                    <span className="text-text-muted text-xs"> · {r.all.count}/{all.total_decks} decks</span>
                  </span>
                )}
                {diff != null && (
                  <span className={`text-xs font-semibold tabular-nums ${diff > 0 ? 'text-accent-green' : diff < 0 ? 'text-red-400' : 'text-text-muted'}`}
                    title="Top 8 minus all decks, in percentage points">
                    {diff > 0 ? '+' : ''}{diff}
                  </span>
                )}
              </div>
              <div className="mt-1 space-y-0.5">
                {r.top8 && (
                  <div className="h-2.5 rounded-full bg-white/10 overflow-hidden">
                    <div className={`h-full rounded-full ${c.bar}`} style={{ width: `${Math.min(100, r.top8.percent)}%` }} />
                  </div>
                )}
                <div className={`${r.top8 ? 'h-1.5' : 'h-2.5'} rounded-full bg-white/10 overflow-hidden`}>
                  <div className={`h-full rounded-full ${c.bar} ${r.top8 ? 'opacity-50' : ''}`} style={{ width: `${Math.min(100, r.all.percent)}%` }} />
                </div>
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
