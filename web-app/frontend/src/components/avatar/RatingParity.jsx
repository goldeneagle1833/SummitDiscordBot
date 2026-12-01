import { Link } from 'react-router-dom'

// Evenly matched ("rating parity") win rates: games where both players'
// ratings were within `even_gap` points of each other at game time.
// Backed by the `parity` block of /api/avatar/<name>/elo-matrix and by
// /api/avatars/parity (services/rating_parity.py).

export const SAMPLE_LABELS = {
  solid: { label: 'Solid', className: 'bg-accent-green/20 text-green-400' },
  rough: { label: 'Rough', className: 'bg-secondary/15 text-secondary' },
  thin: { label: 'Too few', className: 'bg-bg-elevated text-text-muted' },
}

// Gap boost at or above this many points earns the "beats lower rated" note
export const BOOST_WARNING = 8

export function SampleTag({ sample }) {
  const s = SAMPLE_LABELS[sample] || SAMPLE_LABELS.thin
  return <span className={`text-xs px-2 py-0.5 rounded-full whitespace-nowrap ${s.className}`}>{s.label}</span>
}

function pct(v) {
  return v == null ? '—' : `${Number(v).toFixed(1)}%`
}

function Bucket({ label, stat, color }) {
  return (
    <div>
      <div className="text-xs text-text-muted">{label}</div>
      <span className="text-base font-bold" style={stat.total ? { color: color(stat.win_rate) } : undefined}>
        {pct(stat.win_rate)}
      </span>
      <div className="text-xs text-text-muted">{stat.total} games</div>
    </div>
  )
}

/** Option A + B: the evenly matched number, and who the Avatar plays against. */
export function ParitySummary({ parity, getWinRateColor }) {
  if (!parity || !parity.overall?.total) return null
  const { overall, even, lower, higher, gap_boost: boost, margin, sample, even_gap: gap } = parity
  const segments = [
    { key: 'lower', stat: lower, label: 'lower', bg: 'bg-accent-green/40' },
    { key: 'even', stat: even, label: 'even', bg: 'bg-secondary/35' },
    { key: 'higher', stat: higher, label: 'higher', bg: 'bg-summit/40' },
  ].filter((s) => s.stat.total > 0)

  return (
    <div className="mb-5" data-testid="parity-summary">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="bg-bg-elevated rounded-soft p-3 ring-2 ring-secondary/70">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-text-muted">Evenly matched (ratings within {gap})</span>
            <SampleTag sample={sample} />
          </div>
          <div className="text-2xl font-bold" style={even.total ? { color: getWinRateColor(even.win_rate) } : undefined}>
            {pct(even.win_rate)}
          </div>
          <div className="text-xs text-text-muted">
            {even.total} games{margin != null && even.total > 0 ? ` · give or take ${margin} points` : ''}
          </div>
        </div>
        <div className="bg-bg-elevated rounded-soft p-3">
          <div className="text-xs text-text-muted">All rated games</div>
          <div className="text-2xl font-bold" style={{ color: getWinRateColor(overall.win_rate) }}>{pct(overall.win_rate)}</div>
          <div className="text-xs text-text-muted">{overall.total} games</div>
        </div>
      </div>

      <div className="mt-4 text-sm font-semibold">Who it plays against</div>
      <div className="flex h-8 rounded overflow-hidden mt-2 text-xs font-semibold" role="img"
        aria-label={segments.map((s) => `vs ${s.label} rated ${s.stat.share}%`).join(', ')}>
        {segments.map((s) => (
          <div key={s.key} className={`${s.bg} flex items-center justify-center overflow-hidden whitespace-nowrap px-1`}
            style={{ width: `${s.stat.share}%` }} title={`${s.label}: ${s.stat.share}% of games`}>
            {s.stat.share >= 14 ? `${s.label} ${Math.round(s.stat.share)}%` : ''}
          </div>
        ))}
      </div>
      <div className="grid grid-cols-3 gap-2 mt-2">
        <Bucket label="vs lower rated" stat={lower} color={getWinRateColor} />
        <Bucket label="evenly matched" stat={even} color={getWinRateColor} />
        <Bucket label="vs higher rated" stat={higher} color={getWinRateColor} />
      </div>

      {boost != null && boost >= BOOST_WARNING && lower.share > higher.share && (
        <p className="mt-3 text-sm rounded-soft border border-secondary/40 bg-secondary/10 text-secondary-light px-3 py-2">
          Most of this Avatar&apos;s games are against lower rated players, so its overall win rate runs about{' '}
          {Math.round(boost)} points above its evenly matched rate.
        </p>
      )}
      {boost != null && boost <= -BOOST_WARNING && higher.share > lower.share && (
        <p className="mt-3 text-sm rounded-soft border border-summit/40 bg-summit/10 text-summit-light px-3 py-2">
          This Avatar is often played against higher rated opponents, so its overall win rate sits about{' '}
          {Math.round(-boost)} points below its evenly matched rate.
        </p>
      )}
    </div>
  )
}

/** Option C: every Avatar's overall vs evenly matched rate, sortable. */
export function ParityTable({ avatars, getWinRateColor, minGames = 50, sort, onSort }) {
  const rows = (avatars || []).filter((a) => a.overall.total >= minGames)
  if (!rows.length) return <p className="text-text-muted text-sm text-center py-4">Not enough rated games for this event yet.</p>

  const keyOf = {
    name: (a) => a.name.toLowerCase(),
    overall: (a) => a.overall.win_rate ?? -1,
    even: (a) => (a.sample === 'thin' ? -1000 : 0) + (a.even.win_rate ?? -1),
    boost: (a) => a.gap_boost ?? -999,
    lower: (a) => a.lower.share ?? -1,
  }
  const sorted = [...rows].sort((a, b) => {
    const ka = keyOf[sort.col](a)
    const kb = keyOf[sort.col](b)
    const cmp = ka < kb ? -1 : ka > kb ? 1 : 0
    return sort.asc ? cmp : -cmp
  })
  const th = (col, label, extra = '') => (
    <th className={`px-1.5 sm:px-2 py-2 text-xs font-semibold text-text-muted uppercase sm:whitespace-nowrap cursor-pointer select-none ${extra}`}
      onClick={() => onSort(col)} aria-sort={sort.col === col ? (sort.asc ? 'ascending' : 'descending') : 'none'}>
      {label}{sort.col === col ? (sort.asc ? ' ▲' : ' ▼') : ''}
    </th>
  )

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="border-b border-border">
            {th('name', 'Avatar', 'text-left')}
            {th('overall', 'Overall', 'text-center')}
            {th('even', 'Evenly matched', 'text-center')}
            {th('boost', 'Gap boost', 'text-center')}
            {th('lower', 'Games vs lower', 'text-center hidden sm:table-cell')}
            <th className="px-2 py-2 text-xs font-semibold text-text-muted uppercase text-center hidden sm:table-cell">Sample</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((a) => {
            const thin = a.sample === 'thin'
            const boost = a.gap_boost
            const boostClass = boost == null ? '' : boost >= 3 ? 'text-secondary font-bold' : boost <= -3 ? 'text-summit-light font-bold' : ''
            return (
              <tr key={a.name} className={`border-b border-border/50 hover:bg-bg-elevated/50 ${thin ? 'opacity-50' : ''}`}>
                <td className="px-1.5 sm:px-2 py-2 font-semibold sm:whitespace-nowrap">
                  <Link to={`/avatar/${encodeURIComponent(a.name)}`} className="text-primary hover:underline">{a.name}</Link>
                </td>
                <td className="px-1.5 sm:px-2 py-2 text-center" style={{ color: getWinRateColor(a.overall.win_rate) }}>{pct(a.overall.win_rate)}</td>
                <td className="px-1.5 sm:px-2 py-2 text-center whitespace-nowrap">
                  <span className="font-bold" style={{ color: getWinRateColor(a.even.win_rate) }}>{pct(a.even.win_rate)}</span>
                  <div className="text-xs text-text-muted">{a.even.total} games{a.margin != null ? ` · ±${a.margin}` : ''}</div>
                  <div className="sm:hidden mt-0.5"><SampleTag sample={a.sample} /></div>
                </td>
                <td className={`px-1.5 sm:px-2 py-2 text-center ${boostClass}`}>{boost == null ? '—' : `${boost > 0 ? '+' : ''}${Number(boost).toFixed(1)}`}</td>
                <td className="px-2 py-2 text-center hidden sm:table-cell">{a.lower.share == null ? '—' : `${Math.round(a.lower.share)}%`}</td>
                <td className="px-2 py-2 text-center hidden sm:table-cell"><SampleTag sample={a.sample} /></td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
