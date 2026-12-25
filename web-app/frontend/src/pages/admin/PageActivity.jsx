import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import ClickHeatMap from '@/components/admin/ClickHeatMap'
import { getPageActivity, getPageActivityDetail } from '@/api/pageActivity'

const RANGES = [
  { days: 1, label: 'Today' },
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
]
const DEVICES = [
  { key: '', label: 'All devices' },
  { key: 'desktop', label: 'Desktop' },
  { key: 'tablet', label: 'Tablet' },
  { key: 'phone', label: 'Phone' },
]
const card = 'bg-bg-surface border border-border rounded-lg'
const fmt = (n) => (n ?? 0).toLocaleString('en-US')

export function duration(seconds) {
  const s = Math.round(seconds || 0)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, '0')}s`
  return `${Math.floor(m / 60)}h ${m % 60}m`
}

function Pills({ items, value, onChange, label, keyOf = (i) => i.key, small }) {
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label={label}>
      {items.map((i) => (
        <button
          key={keyOf(i)}
          type="button"
          aria-pressed={value === keyOf(i)}
          onClick={() => onChange(keyOf(i))}
          className={`${small ? 'px-2.5 py-1 text-xs' : 'px-3 py-1.5 text-sm'} rounded-full border transition-colors ${
            value === keyOf(i) ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
          }`}
        >
          {i.label}
        </button>
      ))}
    </div>
  )
}

// "(not a link or button) text "Druid"" is too long for the side panel
const clickName = (label) => label.replace(/^\(not a link or button\) (?=.)/, 'Not a button: ')

function Tile({ label, value, sub }) {
  return (
    <div className={`${card} p-3`}>
      <p className="text-xs text-text-muted">{label}</p>
      <p className="text-xl font-semibold text-text-primary tabular-nums">{value}</p>
      {sub && <p className="text-xs text-text-muted">{sub}</p>}
    </div>
  )
}

function Bars({ rows, value, label, right }) {
  const max = Math.max(...rows.map(value), 1)
  return (
    <ol className="space-y-2">
      {rows.map((r) => (
        <li key={label(r)}>
          <div className="flex items-baseline justify-between gap-2 text-sm">
            <span className="truncate text-text-primary" title={label(r)}>{label(r)}</span>
            <span className="shrink-0 text-text-muted tabular-nums">{right(r)}</span>
          </div>
          <div className="mt-1 h-1.5 rounded bg-bg-raised overflow-hidden">
            <div className="h-full bg-secondary/70" style={{ width: `${(value(r) / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ol>
  )
}

function PageDetail({ page, days, device }) {
  // The heat map needs one screen size; "All devices" shows desktop clicks
  const [heatDevice, setHeatDevice] = useState(device || 'desktop')
  const [data, setData] = useState(null)
  const [heat, setHeat] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => { setHeatDevice(device || 'desktop') }, [device])
  useEffect(() => {
    let live = true
    setData(null)
    setError(null)
    getPageActivityDetail(page, days, device).then((d) => live && setData(d)).catch((e) => live && setError(e.message))
    return () => { live = false }
  }, [page, days, device])
  useEffect(() => {
    let live = true
    setHeat(null)
    getPageActivityDetail(page, days, heatDevice).then((d) => live && setHeat(d)).catch(() => live && setHeat({ points: [], doc_h: 0, top_clicked: [] }))
    return () => { live = false }
  }, [page, days, heatDevice])

  if (error) return <p className="text-sm text-accent-red">{error}</p>
  if (!data) return <Spinner className="py-8" />
  const total = data.time_buckets.reduce((n, b) => n + b.visits, 0)

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <Tile label="Visits" value={fmt(data.visits)} />
        <Tile label="Typical time" value={duration(data.median_seconds)} sub="half stay longer, half less" />
        <Tile label="Average time" value={duration(data.avg_seconds)} />
        <Tile label="Left the site here" value={`${data.left_site_pct}%`} sub="closed the tab or went away" />
        <Tile label="Scrolled" value={`${data.avg_scroll}%`} sub="of the page, on average" />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className={`${card} p-4`}>
          <h3 className="font-semibold text-text-primary mb-3">How long they stayed</h3>
          <Bars rows={data.time_buckets} value={(b) => b.visits} label={(b) => b.label}
            right={(b) => `${fmt(b.visits)} · ${total ? Math.round((b.visits / total) * 100) : 0}%`} />
        </div>
        <div className={`${card} p-4`}>
          <h3 className="font-semibold text-text-primary mb-3">Where they went next</h3>
          {data.next_pages.length === 0 ? <p className="text-sm text-text-muted">Nothing yet.</p> : (
            <Bars rows={data.next_pages} value={(n) => n.visits} label={(n) => n.page} right={(n) => fmt(n.visits)} />
          )}
        </div>
      </div>

      <div className={`${card} p-4`}>
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h3 className="font-semibold text-text-primary">Click heat map</h3>
          <Pills small label="Heat map screen size" items={DEVICES.slice(1)} value={heatDevice} onChange={setHeatDevice} />
        </div>
        {!heat ? <Spinner className="py-8" /> : (
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_16rem]">
            <div className="min-w-0">
              <p className="text-xs text-text-muted mb-2">
                {fmt(heat.total_clicks)} clicks on {DEVICES.find((d) => d.key === heatDevice)?.label.toLowerCase()} screens.
                Red is where most clicks land. The page underneath is how it looks now, to you.
              </p>
              <ClickHeatMap page={page} points={heat.points} docH={heat.doc_h} device={heatDevice} />
            </div>
            <div>
              <h4 className="text-sm font-semibold text-text-primary mb-2">Most clicked</h4>
              {heat.top_clicked.length === 0 ? <p className="text-sm text-text-muted">No clicks yet.</p> : (
                <Bars rows={heat.top_clicked} value={(c) => c.clicks} label={(c) => clickName(c.label)} right={(c) => fmt(c.clicks)} />
              )}
              <p className="text-[11px] text-text-muted mt-3">{heat.dead_clicks > 0 && <>{fmt(heat.dead_clicks)} of {fmt(heat.total_clicks)} clicks were not on a link or button. </>}&quot;Not a button&quot; is a click on something that does nothing, often a sign people expected it to. The words after it say what was under the click. Older clicks only say &quot;(not a link or button)&quot;.</p>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default function PageActivity() {
  usePageTitle('Page Activity')
  const [days, setDays] = useState(7)
  const [device, setDevice] = useState('')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [page, setPage] = useState(null)

  useEffect(() => {
    let live = true
    setData(null)
    setError(null)
    getPageActivity(days, device).then((d) => live && setData(d)).catch((e) => live && setError(e.message || 'Could not load page activity'))
    return () => { live = false }
  }, [days, device])

  const pages = data?.pages || []
  const current = page || pages[0]?.page

  return (
    <div className="max-w-6xl mx-auto space-y-5">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">Page Activity</h1>
        <p className="text-sm text-text-muted mt-1 max-w-3xl">
          How long people stay on each page, how far they scroll, where they go next or whether they leave, and where they click.
          Time only counts while the page is on screen. Admin, checkout, order and account pages aren&apos;t tracked, and nothing typed into a box is saved.
          See <Link to="/admin/views" className="text-primary hover:underline">View Counts</Link> for views per page.
        </p>
      </div>

      <div className="flex flex-wrap gap-3 justify-between">
        <Pills label="Time range" items={RANGES} keyOf={(r) => r.days} value={days} onChange={setDays} />
        <Pills label="Device" items={DEVICES} value={device} onChange={setDevice} />
      </div>

      {error && <p className="text-accent-red text-sm">{error}</p>}
      {!data && !error && <Spinner className="py-12" />}

      {data && pages.length === 0 && <p className="text-sm text-text-muted">No visits in this time range yet. Counting starts when this goes live.</p>}

      {data && pages.length > 0 && (
        <>
          <div className={`${card} overflow-x-auto`}>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-text-muted border-b border-border">
                  <th className="px-3 py-2 font-medium">Page</th>
                  <th className="px-3 py-2 font-medium text-right">Visits</th>
                  <th className="px-3 py-2 font-medium text-right">Avg time</th>
                  <th className="px-3 py-2 font-medium text-right">Left site</th>
                  <th className="px-3 py-2 font-medium text-right hidden sm:table-cell">Scrolled</th>
                  <th className="px-3 py-2 font-medium text-right hidden sm:table-cell">Clicks</th>
                </tr>
              </thead>
              <tbody>
                {pages.slice(0, 30).map((p) => (
                  <tr
                    key={p.page}
                    className={`border-b border-border last:border-0 cursor-pointer hover:bg-bg-elevated ${p.page === current ? 'bg-secondary/10' : ''}`}
                    onClick={() => setPage(p.page)}
                  >
                    <td className="px-3 py-2 max-w-[11rem] sm:max-w-none truncate">
                      <button type="button" className={`text-left truncate ${p.page === current ? 'text-secondary font-semibold' : 'text-text-primary'}`} aria-pressed={p.page === current}>
                        {p.page}
                      </button>
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{fmt(p.visits)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{duration(p.avg_seconds)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{p.left_site_pct}%</td>
                    <td className="px-3 py-2 text-right tabular-nums hidden sm:table-cell">{p.avg_scroll}%</td>
                    <td className="px-3 py-2 text-right tabular-nums hidden sm:table-cell">{fmt(p.clicks)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h2 className="text-lg font-display text-secondary">{current}</h2>
          <PageDetail key={current} page={current} days={days} device={device} />
        </>
      )}
    </div>
  )
}
