import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { get, post } from '@/api/client'

const RANGES = [
  { days: 1, label: 'Today' },
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 0, label: 'All time' },
]

const KIND_STYLE = {
  profile: 'bg-sky-500/15 text-sky-300',
  article: 'bg-amber-500/15 text-amber-300',
  deck_rec: 'bg-green-500/15 text-green-300',
  top8_event: 'bg-purple-500/15 text-purple-300',
  card: 'bg-rose-500/15 text-rose-300',
  avatar: 'bg-teal-500/15 text-teal-300',
  meta_report: 'bg-orange-500/15 text-orange-300',
  year_review: 'bg-yellow-500/15 text-yellow-300',
  store: 'bg-lime-500/15 text-lime-300',
  coaching: 'bg-indigo-500/15 text-indigo-300',
}
const KIND_NAME = {
  profile: 'Profile', article: 'Article', deck_rec: 'Deck Rec',
  top8_event: 'Top 8 Event', card: 'Card', avatar: 'Avatar', meta_report: 'Meta Report',
  year_review: 'Year in Review', store: 'Store', coaching: 'Coaching',
}

const fmt = (n) => (n ?? 0).toLocaleString('en-US')

function sinceText(day) {
  if (!day) return 'No views yet'
  const d = new Date(`${day}T00:00:00Z`)
  return `Counting since ${d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })}`
}

function KindChip({ kind }) {
  return (
    <span className={`shrink-0 text-[11px] font-semibold px-1.5 py-0.5 rounded ${KIND_STYLE[kind]}`}>
      {KIND_NAME[kind]}
    </span>
  )
}

function Rows({ rows, showKind = false, empty }) {
  if (!rows.length) return <p className="text-sm text-text-muted py-4 text-center">{empty}</p>
  const max = Math.max(...rows.map((r) => r.views), 1)
  return (
    <ol className="divide-y divide-border">
      {rows.map((r, i) => (
        <li key={`${r.kind}-${r.id}`} className="py-2 flex items-center gap-3">
          <span className="w-6 text-right text-sm text-text-muted tabular-nums">{i + 1}</span>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 min-w-0">
              {showKind && <KindChip kind={r.kind} />}
              <Link to={r.url} className="truncate text-text-primary hover:text-secondary hover:underline">
                {r.name}
              </Link>
            </div>
            {r.sub && <div className="text-xs text-text-muted truncate">by {r.sub}</div>}
            <div className="mt-1 h-1.5 rounded bg-bg-raised overflow-hidden">
              <div className="h-full bg-secondary/70" style={{ width: `${(r.views / max) * 100}%` }} />
            </div>
          </div>
          <span className="text-right shrink-0">
            <span className="block font-bold text-secondary tabular-nums">{fmt(r.views)}</span>
            <span className="block text-[11px] text-text-muted">views</span>
          </span>
        </li>
      ))}
    </ol>
  )
}

function fmtDay(day) {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
}

/** Fill in views from before counting started, from the site's page tracking. */
function BackfillPanel({ onDone }) {
  const [state, setState] = useState('idle') // idle | checking | preview | saving | done
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)

  const run = (write) => {
    setError(null)
    setState(write ? 'saving' : 'checking')
    post('/api/admin/view-counts/backfill', { write })
      .then((r) => {
        setResult(r)
        setState(write ? 'done' : 'preview')
        if (write) onDone()
      })
      .catch((e) => { setError(e.message || 'Something went wrong'); setState(result ? 'preview' : 'idle') })
  }

  const kinds = Object.entries(result?.kinds || {})
  const total = kinds.reduce((n, [, k]) => n + k.views, 0)

  return (
    <div className="bg-bg-surface border border-border rounded-soft p-3 sm:p-4 space-y-3">
      <div>
        <h2 className="font-semibold text-text-primary">Fill in past views</h2>
        <p className="text-sm text-text-muted mt-0.5">
          Uses the site&apos;s page tracking to count views from before counting started, with the same once-a-day rule.
          Only days before each page type started counting are added, so nothing counts twice.
        </p>
      </div>
      {state === 'idle' && (
        <button type="button" onClick={() => run(false)} className="px-4 py-2 rounded-lg border border-secondary text-secondary text-sm font-semibold hover:bg-secondary/10">
          Check past views
        </button>
      )}
      {(state === 'checking' || state === 'saving') && <Spinner className="py-2" />}
      {(state === 'preview' || state === 'done') && (
        <>
          {kinds.length === 0 ? (
            <p className="text-sm text-text-muted">No past views to add.</p>
          ) : (
            <ul className="text-sm divide-y divide-border">
              {kinds.map(([kind, k]) => (
                <li key={kind} className="py-1.5 flex items-center gap-2">
                  <KindChip kind={kind} />
                  <span className="flex-1 text-text-muted">{fmtDay(k.from)} to {fmtDay(k.to)}</span>
                  <span className="font-semibold text-text-primary tabular-nums">{fmt(k.views)}</span>
                </li>
              ))}
            </ul>
          )}
          {state === 'preview' && kinds.length > 0 && (
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => run(true)} className="px-4 py-2 rounded-lg bg-secondary text-black text-sm font-semibold hover:opacity-90">
                Add {fmt(total)} past views
              </button>
              <button type="button" onClick={() => { setState('idle'); setResult(null) }} className="px-4 py-2 rounded-lg border border-border text-text-muted text-sm hover:text-text-primary">
                Cancel
              </button>
            </div>
          )}
          {state === 'done' && <p className="text-sm text-accent-green">Added. The counts above now include them.</p>}
        </>
      )}
      {error && <p className="text-sm text-accent-red">{error}</p>}
    </div>
  )
}

export default function ViewCounts() {
  usePageTitle('View Counts')
  const [days, setDays] = useState(7)
  const [tab, setTab] = useState('top')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    setData(null)
    setError(null)
    get(`/api/admin/view-counts?days=${days}`)
      .then(setData)
      .catch((e) => setError(e.message || 'Could not load view counts'))
  }, [days, reload])

  const kinds = data?.kinds || []
  const current = kinds.find((k) => k.kind === tab)
  const tabs = [{ key: 'top', label: 'Most viewed' }, ...kinds.map((k) => ({ key: k.kind, label: k.label }))]

  return (
    <div className="max-w-4xl mx-auto space-y-5">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">View Counts</h1>
        <p className="text-sm text-text-muted mt-1">
          How many people opened each profile, article, Deck Rec page, Top 8 event, card, Avatar, Meta Report, store tab and coaching page. One person counts once a day per page; bots and
          players opening their own profile or article don&apos;t count. The same counts show on each page, except the store and coaching pages, which only show here.
          For how long people stay, where they go next and what they click, see{' '}
          <Link to="/admin/page-activity" className="text-primary hover:underline">Page Activity</Link>.
        </p>
      </div>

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

      {error && <p className="text-accent-red text-sm">{error}</p>}
      {!data && !error && <Spinner className="py-12" />}

      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 sm:gap-3">
            {kinds.map((k) => (
              <button
                key={k.kind}
                type="button"
                onClick={() => setTab(k.kind)}
                aria-pressed={tab === k.kind}
                className={`bg-bg-surface border rounded-lg p-3 sm:p-4 text-center transition-colors hover:border-secondary/60 ${
                  tab === k.kind ? 'border-secondary' : 'border-border'
                }`}
              >
                <div className="text-xl sm:text-2xl font-bold text-secondary tabular-nums">{fmt(k.views)}</div>
                <div className="text-xs sm:text-sm text-text-primary leading-tight">{KIND_NAME[k.kind]} views</div>
                <div className="text-[11px] text-text-muted mt-1 leading-tight">
                  {fmt(k.pages)} {k.pages === 1 ? 'page' : 'pages'} · {fmt(k.visitors)} {k.visitors === 1 ? 'person' : 'people'}
                </div>
              </button>
            ))}
          </div>

          <div className="bg-bg-surface border border-border rounded-soft">
            <div className="flex overflow-x-auto border-b border-border" role="tablist">
              {tabs.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  aria-selected={tab === t.key}
                  onClick={() => setTab(t.key)}
                  className={`px-4 py-2.5 text-sm whitespace-nowrap border-b-2 -mb-px transition-colors ${
                    tab === t.key ? 'border-secondary text-secondary font-semibold' : 'border-transparent text-text-muted hover:text-text-primary'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div className="p-3 sm:p-4">
              {tab === 'top' ? (
                <Rows rows={data.top} showKind empty="No views in this time range yet." />
              ) : (
                <>
                  <p className="text-xs text-text-muted mb-2">
                    Top {Math.min(25, current?.pages || 0)} of {fmt(current?.pages)} · {sinceText(current?.since)}
                    {tab === 'article' && days === 0 && ' · All time uses the reads number shown on each article'}
                  </p>
                  <Rows rows={current?.rows || []} empty="No views in this time range yet." />
                </>
              )}
            </div>
          </div>
        </>
      )}

      <BackfillPanel onDone={() => setReload((n) => n + 1)} />
    </div>
  )
}
