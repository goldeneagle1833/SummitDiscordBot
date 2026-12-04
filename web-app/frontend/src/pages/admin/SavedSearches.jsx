import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { get } from '@/api/client'

const RANGES = [
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 365, label: 'Year' },
]
const KINDS = [
  { key: '', label: 'All searches' },
  { key: 'site', label: 'Site search' },
  { key: 'decks', label: 'Deck finder' },
  { key: 'players', label: 'Player finder' },
  { key: 'cards', label: 'Card finder' },
]
const TABS = [
  { key: 'top', label: 'Most searched' },
  { key: 'no_results', label: 'Found nothing' },
  { key: 'recent', label: 'Newest' },
]

const fmt = (n) => (n ?? 0).toLocaleString('en-US')
const when = (t) => new Date(t * 1000).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

const KIND_CHIP = {
  site: ['Site', 'bg-sky-500/15 text-sky-300'],
  decks: ['Deck finder', 'bg-amber-500/15 text-amber-300'],
  players: ['Player finder', 'bg-green-500/15 text-green-300'],
  cards: ['Card finder', 'bg-purple-500/15 text-purple-300'],
}

function KindChip({ kind }) {
  const [label, style] = KIND_CHIP[kind] || KIND_CHIP.site
  return <span className={`shrink-0 text-[11px] font-semibold px-1.5 py-0.5 rounded ${style}`}>{label}</span>
}

function searchLink(r) {
  const p = new URLSearchParams({ q: r.query })
  if (r.kind !== 'site') p.set('tab', r.kind)
  return `/search?${p}`
}

function Pills({ items, value, onChange, label }) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
      {items.map((it) => {
        const key = it.key ?? it.days
        return (
          <button
            key={key}
            type="button"
            onClick={() => onChange(key)}
            aria-pressed={value === key}
            className={`px-3 py-1.5 rounded-full text-sm border transition-colors ${
              value === key ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
            }`}
          >
            {it.label}
          </button>
        )
      })}
    </div>
  )
}

export default function SavedSearches() {
  usePageTitle('Saved Searches')
  const [days, setDays] = useState(30)
  const [kind, setKind] = useState('')
  const [tab, setTab] = useState('top')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    setData(null)
    setError(null)
    get(`/api/admin/searches?days=${days}&limit=100${kind ? `&kind=${kind}` : ''}`)
      .then(setData)
      .catch((e) => setError(e.message || 'Could not load searches'))
  }, [days, kind])

  const rows = data?.[tab] || []

  return (
    <div className="max-w-4xl mx-auto space-y-5">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">Saved Searches</h1>
        <p className="text-sm text-text-muted mt-1">
          What people search for on the search page, the deck finder and the player finder. Only the words are saved, never who searched.
          Deck finder questions are answered from saved readings when asked again, so repeats cost nothing.
        </p>
      </div>

      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Pills items={RANGES} value={days} onChange={setDays} label="Time range" />
        <Pills items={KINDS} value={kind} onChange={setKind} label="Search type" />
      </div>

      {error && <p className="text-accent-red text-sm">{error}</p>}
      {!data && !error && <Spinner className="py-12" />}

      {data && (
        <div className="bg-bg-surface border border-border rounded-soft">
          <div className="flex items-center justify-between gap-3 px-3 sm:px-4 pt-3">
            <span className="text-sm text-text-muted">{fmt(data.total)} searches</span>
          </div>
          <div className="flex overflow-x-auto border-b border-border" role="tablist">
            {TABS.map((t) => (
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
            {!rows.length ? (
              <p className="text-sm text-text-muted py-4 text-center">No searches in this time range yet.</p>
            ) : (
              <ol className="divide-y divide-border">
                {rows.map((r, i) => (
                  <li key={`${r.kind}-${r.query}-${r.at ?? i}`} className="py-2 flex items-center gap-3">
                    <span className="w-6 text-right text-sm text-text-muted tabular-nums">{i + 1}</span>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 min-w-0">
                        <KindChip kind={r.kind} />
                        <Link to={searchLink(r)} className="truncate text-text-primary hover:text-secondary hover:underline">
                          {r.query}
                        </Link>
                      </div>
                      <div className="text-xs text-text-muted truncate">
                        {tab === 'recent'
                          ? `${when(r.at)} · ${fmt(r.results)} results`
                          : `Last ${when(r.last_at)} · about ${fmt(r.avg_results)} results`}
                      </div>
                    </div>
                    {tab !== 'recent' && (
                      <span className="text-right shrink-0">
                        <span className="block font-bold text-secondary tabular-nums">{fmt(r.times)}</span>
                        <span className="block text-[11px] text-text-muted">{r.times === 1 ? 'time' : 'times'}</span>
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
