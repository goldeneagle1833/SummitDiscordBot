import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { get } from '@/api/client'

const fmt = (n) => (n ?? 0).toLocaleString('en-US')
const fmtDay = (day, opts = { month: 'short', day: 'numeric', year: 'numeric' }) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString('en-US', { ...opts, timeZone: 'UTC' })
const pct = (a, b) => (b ? `${Math.round((a / b) * 100)}%` : null)

function Tile({ value, label, sub }) {
  return (
    <div className="bg-bg-surface border border-border rounded-lg p-3 sm:p-4 text-center">
      <div className="text-xl sm:text-2xl font-bold text-secondary tabular-nums">{fmt(value)}</div>
      <div className="text-xs sm:text-sm text-text-primary leading-tight">{label}</div>
      {sub && <div className="text-[11px] text-text-muted mt-1 leading-tight">{sub}</div>}
    </div>
  )
}

function Card({ title, note, children }) {
  return (
    <section className="bg-bg-surface border border-border rounded-soft p-3 sm:p-4">
      <h2 className="font-semibold text-text-primary">{title}</h2>
      {note && <p className="text-xs text-text-muted mt-0.5">{note}</p>}
      <div className="mt-3">{children}</div>
    </section>
  )
}

/** Players who opened it each day; hover (or tap) a bar for the day's numbers. */
function DailyChart({ daily }) {
  const [hover, setHover] = useState(null)
  const rows = daily.slice(-62)
  if (!rows.length || rows.every((r) => !r.players && !r.views)) {
    return <p className="text-sm text-text-muted py-6 text-center">Nobody has opened it yet.</p>
  }
  const max = Math.max(...rows.map((r) => r.players), 1)
  const shown = hover != null ? rows[hover] : rows[rows.length - 1]
  return (
    <div>
      <div className="text-sm text-secondary mb-2 min-h-[1.25rem]" aria-live="polite">
        <span className="font-semibold">{fmtDay(shown.day, { weekday: 'short', month: 'short', day: 'numeric' })}</span>
        {' · '}{fmt(shown.players)} {shown.players === 1 ? 'player' : 'players'} · {fmt(shown.views)} views · {fmt(shown.shares)} {shown.shares === 1 ? 'share' : 'shares'}
      </div>
      <div className="flex items-end h-32 gap-[2px] border-b border-border" onMouseLeave={() => setHover(null)} data-testid="yr-daily-chart">
        {rows.map((r, i) => (
          <button
            key={r.day}
            type="button"
            onMouseEnter={() => setHover(i)}
            onFocus={() => setHover(i)}
            onClick={() => setHover(i)}
            aria-label={`${fmtDay(r.day)}: ${r.players} players, ${r.views} views, ${r.shares} shares`}
            className="flex-1 h-full flex items-end min-w-0 group"
          >
            <span
              className={`w-full rounded-t-[4px] ${hover === i ? 'bg-secondary' : 'bg-secondary/60 group-hover:bg-secondary'}`}
              style={{ height: `${r.players ? Math.max((r.players / max) * 100, 3) : 0}%` }}
            />
          </button>
        ))}
      </div>
      <div className="flex justify-between text-[11px] text-text-muted mt-1">
        <span>{fmtDay(rows[0].day, { month: 'short', day: 'numeric' })}</span>
        <span>Most in a day: {fmt(max)}</span>
        <span>{fmtDay(rows[rows.length - 1].day, { month: 'short', day: 'numeric' })}</span>
      </div>
    </div>
  )
}

function Bars({ rows }) {
  const max = Math.max(...rows.map((r) => r.value), 1)
  return (
    <ul className="divide-y divide-border">
      {rows.map((r) => (
        <li key={r.key} className="py-2 flex items-center gap-3">
          <div className="flex-1 min-w-0">
            <div className="text-sm text-text-primary">{r.label}</div>
            {r.sub && <div className="text-[11px] text-text-muted">{r.sub}</div>}
            <div className="mt-1 h-1.5 rounded bg-bg-raised overflow-hidden">
              <div className="h-full bg-secondary/70 rounded" style={{ width: `${(r.value / max) * 100}%` }} />
            </div>
          </div>
          <span className="font-bold text-secondary tabular-nums shrink-0">{fmt(r.value)}</span>
        </li>
      ))}
    </ul>
  )
}

export default function YearReviewStats() {
  usePageTitle('Year in Review Stats')
  const [year, setYear] = useState('')
  const [admins, setAdmins] = useState(false)
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    setData(null)
    setError(null)
    const q = new URLSearchParams()
    if (year) q.set('year', year)
    if (admins) q.set('admins', '1')
    get(`/api/admin/year-review-stats${q.toString() ? `?${q}` : ''}`)
      .then(setData)
      .catch((e) => setError(e.message || 'Could not load Year in Review stats'))
  }, [year, admins])

  const shareRows = (data?.share_actions || []).map((a) => ({
    key: a.key, label: a.label, value: a.count, sub: `${fmt(a.players)} ${a.players === 1 ? 'player' : 'players'}`,
  }))
  const n = data?.notice

  return (
    <div className="max-w-4xl mx-auto space-y-5">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">Year in Review Stats</h1>
        <p className="text-sm text-text-muted mt-1">
          How many players open their Year in Review, share the image and close the profile notice. Counts only: no names, nothing from anyone&apos;s review.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {data?.years?.length > 1 && (
          <select
            value={year || data.year}
            onChange={(e) => setYear(e.target.value)}
            aria-label="Year"
            className="bg-bg-surface border border-border rounded-soft px-3 py-1.5 text-sm text-text-primary"
          >
            {data.years.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        )}
        <label className="ml-auto inline-flex items-center gap-2 text-sm text-text-muted cursor-pointer">
          <input type="checkbox" checked={admins} onChange={(e) => setAdmins(e.target.checked)} className="accent-secondary" />
          Count admins too
        </label>
      </div>

      {error && <p className="text-accent-red text-sm">{error}</p>}
      {!data && !error && <Spinner className="py-12" />}

      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 sm:gap-3">
            <Tile
              value={data.players_opened}
              label="Players opened it"
              sub={data.players_with_games ? `${pct(data.players_opened, data.players_with_games)} of ${fmt(data.players_with_games)} with games in ${data.year}` : null}
            />
            <Tile value={data.views} label="Page views" sub="once a day per visitor" />
            <Tile value={data.shares} label="Images shared" sub={`by ${fmt(data.sharers)} ${data.sharers === 1 ? 'player' : 'players'} (share sheet or download)`} />
            <Tile value={n.dismissed} label="Closed the notice" sub={`${fmt(n.clicks)} tapped See it`} />
          </div>

          <Card title={`Players per day, ${data.year}`} note="Players who opened their Year in Review each day.">
            <DailyChart daily={data.daily} />
          </Card>

          <div className="grid gap-4 sm:grid-cols-2">
            <Card title="Share image" note="Taps on Share image and in its preview.">
              <Bars rows={shareRows} />
            </Card>
            <Card title="Profile notice" note={'"Your Year in Review is ready" on the player’s own profile.'}>
              <Bars rows={[
                { key: 'click', label: 'Tapped See it', value: n.clicks, sub: `${fmt(n.click_players)} ${n.click_players === 1 ? 'player' : 'players'}` },
                { key: 'dismissed', label: 'Closed it with the X', value: n.dismissed },
              ]} />
            </Card>
          </div>

          <p className="text-xs text-text-muted">
            {data.events_since
              ? `Daily opens, shares and See it taps counted since ${fmtDay(data.events_since)}. Players opened, views and closed notices go back to launch.`
              : 'Daily opens, shares and See it taps start counting once this update is live. Players opened, views and closed notices already go back to launch.'}
            {data.live_year == null && ' Year in Review is closed right now (open in December and January).'}
          </p>
        </>
      )}
    </div>
  )
}
