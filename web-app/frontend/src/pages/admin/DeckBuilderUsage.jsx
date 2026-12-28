import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { get } from '@/api/client'

const RANGES = [
  { days: 1, label: 'Today' },
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 0, label: 'All time' },
]

const fmt = (n) => (n ?? 0).toLocaleString('en-US')
const fmtDay = (day, opts = { month: 'short', day: 'numeric', year: 'numeric' }) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString('en-US', { ...opts, timeZone: 'UTC' })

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

/** People who opened a builder page each day; hover (or tap) a bar for the day's numbers. */
function DailyChart({ daily }) {
  const [hover, setHover] = useState(null)
  const rows = daily.slice(-90)
  if (!rows.length || rows.every((r) => !r.people && !r.decks)) {
    return <p className="text-sm text-text-muted py-6 text-center">No visits in this time range.</p>
  }
  const max = Math.max(...rows.map((r) => r.people), 1)
  const shown = hover != null ? rows[hover] : rows[rows.length - 1]
  return (
    <div>
      <div className="text-sm text-text-muted mb-2 min-h-[1.25rem]" aria-live="polite">
        <span className="text-text-primary font-semibold">{fmtDay(shown.day, { weekday: 'short', month: 'short', day: 'numeric' })}</span>
        {' · '}{fmt(shown.people)} {shown.people === 1 ? 'person' : 'people'} · {fmt(shown.visits)} page visits · {fmt(shown.decks)} new {shown.decks === 1 ? 'deck' : 'decks'}
      </div>
      <div className="flex items-end h-32 gap-[2px] border-b border-border" onMouseLeave={() => setHover(null)} data-testid="usage-daily-chart">
        {rows.map((r, i) => (
          <button
            key={r.day}
            type="button"
            onMouseEnter={() => setHover(i)}
            onFocus={() => setHover(i)}
            onClick={() => setHover(i)}
            aria-label={`${fmtDay(r.day)}: ${r.people} people, ${r.decks} new decks`}
            className="flex-1 h-full flex items-end min-w-0 group"
          >
            <span
              className={`w-full rounded-t-[4px] ${hover === i ? 'bg-secondary' : 'bg-secondary/60 group-hover:bg-secondary'}`}
              style={{ height: `${r.people ? Math.max((r.people / max) * 100, 3) : 0}%` }}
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

function Bars({ rows, unit = '' }) {
  if (!rows.length) return <p className="text-sm text-text-muted py-3 text-center">Nothing yet.</p>
  const max = Math.max(...rows.map((r) => r.value), 1)
  return (
    <ul className="divide-y divide-border">
      {rows.map((r) => (
        <li key={r.key} className="py-2 flex items-center gap-3">
          <div className="flex-1 min-w-0">
            <div className="text-sm text-text-primary truncate">{r.label}</div>
            {r.sub && <div className="text-[11px] text-text-muted">{r.sub}</div>}
            <div className="mt-1 h-1.5 rounded bg-bg-raised overflow-hidden">
              <div className="h-full bg-secondary/70 rounded" style={{ width: `${(r.value / max) * 100}%` }} />
            </div>
          </div>
          <span className="text-right shrink-0">
            <span className="block font-bold text-secondary tabular-nums">{fmt(r.value)}</span>
            {unit && <span className="block text-[11px] text-text-muted">{unit}</span>}
          </span>
        </li>
      ))}
    </ul>
  )
}

export default function DeckBuilderUsage() {
  usePageTitle('Deck Builder Usage')
  const [days, setDays] = useState(7)
  const [admins, setAdmins] = useState(false)
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    setData(null)
    setError(null)
    get(`/api/admin/deck-builder-usage?days=${days}${admins ? '&admins=1' : ''}`)
      .then(setData)
      .catch((e) => setError(e.message || 'Could not load deck builder usage'))
  }, [days, admins])

  const v = data?.visits
  const d = data?.decks
  const pages = (v?.pages || []).map((p) => ({
    key: p.key, label: p.label, sub: `${p.path}${p.key === 'saved' ? '…' : ''} · ${fmt(p.people)} ${p.people === 1 ? 'person' : 'people'}`, value: p.visits,
  }))
  const actions = (data?.actions || []).map((a) => ({
    key: a.key,
    label: a.label,
    sub: [
      `${fmt(a.people)} ${a.people === 1 ? 'person' : 'people'}`,
      ...a.details.map((x) => `${x.label} ${fmt(x.count)}`),
    ].join(' · '),
    value: a.count,
  }))
  const avatars = (d?.avatars || []).map((a) => ({ key: a.name, label: a.name, value: a.count }))

  return (
    <div className="max-w-4xl mx-auto space-y-5">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">Deck Builder Usage</h1>
        <p className="text-sm text-text-muted mt-1">
          Who opens the deck builder and Deck Visualizer, the decks they save, and what they do there. Counts only, no deck lists.
          One person counts once a day per page.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-2" role="group" aria-label="Time range">
          {RANGES.map((r) => (
            <button
              key={r.days}
              type="button"
              onClick={() => setDays(r.days)}
              aria-pressed={days === r.days}
              className={`px-3 py-1.5 rounded-full text-sm border transition-colors ${
                days === r.days ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
              }`}
            >
              {r.label}
            </button>
          ))}
        </div>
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
            <Tile value={v.people} label="People" sub={`${fmt(v.logged_in)} logged in`} />
            <Tile value={v.builder_visits} label="Page visits" sub="Builder, Visualizer, Create deck" />
            <Tile value={d.created} label="New decks saved" sub={`by ${fmt(d.builders)} ${d.builders === 1 ? 'player' : 'players'}`} />
            <Tile value={d.edited} label="Decks edited" sub="saved again later" />
          </div>

          <Card title="People per day" note="People who opened the deck builder, Deck Visualizer or Create deck.">
            <DailyChart daily={data.daily} />
          </Card>

          <div className="grid gap-4 sm:grid-cols-2">
            <Card title="Pages" note="Page visits (once a day per person).">
              <Bars rows={pages} unit="visits" />
            </Card>
            <Card
              title="Saved decks"
              note={`All time: ${fmt(d.saved_total)} saved decks from ${fmt(d.builders_total)} players, ${fmt(d.public_total)} Public.${d.empty ? ` ${fmt(d.empty)} new ${d.empty === 1 ? 'deck is' : 'decks are'} still empty.` : ''}`}
            >
              <p className="text-xs text-text-muted mb-1">Most picked Avatars in new decks</p>
              <Bars rows={avatars} unit="decks" />
            </Card>
          </div>

          <Card
            title="What people do"
            note={data.actions_since
              ? `Counting since ${fmtDay(data.actions_since)}.`
              : 'Starts counting once this update is live. Visits and saved decks above already include the past.'}
          >
            <Bars rows={actions} unit="times" />
          </Card>
        </>
      )}
    </div>
  )
}
