import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { del, get, put } from '@/api/client'

const ORDER = ['aggro', 'midrange', 'control', 'big', 'swarm', 'spells', 'burn', 'removal', 'draw', 'artifacts', 'auras', 'undead']

const toForm = (d) => ({
  description: d.description || '',
  types: d.types || [],
  min_cost: d.min_cost ?? '',
  max_cost: d.max_cost ?? '',
  words: (d.words || []).join(', '),
  keywords: d.keywords || [],
  prefer_attack: !!d.prefer_attack,
})

function Checks({ options, value, onChange, label }) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
      {options.map((o) => {
        const on = value.includes(o)
        return (
          <button
            key={o}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((v) => v !== o) : [...value, o])}
            className={`px-2.5 py-1 rounded-full text-xs border transition-colors ${
              on ? 'border-secondary text-secondary bg-secondary/10' : 'border-border text-text-muted hover:text-text-primary'
            }`}
          >
            {o}
          </button>
        )
      })}
    </div>
  )
}

function StyleEditor({ name, def, cardTypes, keywords, onSaved }) {
  const [form, setForm] = useState(() => toForm(def))
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [open, setOpen] = useState(name === 'aggro')

  useEffect(() => { setForm(toForm(def)) }, [def])

  const set = (k) => (v) => setForm((f) => ({ ...f, [k]: v }))
  const save = async () => {
    setBusy(true); setMsg('')
    try {
      const r = await put(`/api/admin/search-styles/${name}`, form)
      onSaved(name, r.definition); setMsg('Saved')
    } catch (e) { setMsg(e.message || 'Save failed') }
    setBusy(false)
  }
  const reset = async () => {
    setBusy(true); setMsg('')
    try {
      const r = await del(`/api/admin/search-styles/${name}`)
      onSaved(name, r.definition); setMsg('Back to default')
    } catch (e) { setMsg(e.message || 'Reset failed') }
    setBusy(false)
  }
  const costText = (def.min_cost ?? null) === null && (def.max_cost ?? null) === null
    ? 'any cost'
    : def.min_cost == null ? `cost ${def.max_cost} or less` : def.max_cost == null ? `cost ${def.min_cost} or more` : `cost ${def.min_cost} to ${def.max_cost}`

  return (
    <section className="bg-bg-surface border border-border rounded-soft">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
        className="w-full flex items-center gap-3 px-3 sm:px-4 py-3 text-left">
        <span className="flex-1 min-w-0">
          <span className="flex items-center gap-2">
            <span className="font-semibold text-text-primary">{def.label}</span>
            {def.edited && <span className="text-[10px] uppercase tracking-wide px-1.5 py-0.5 rounded bg-secondary/15 text-secondary">Edited</span>}
          </span>
          <span className="block text-xs text-text-muted truncate">{def.types.join(', ')} · {costText}</span>
        </span>
        <span className="text-text-muted text-sm">{open ? '−' : '+'}</span>
      </button>
      {open && (
        <div className="px-3 sm:px-4 pb-4 space-y-4 border-t border-border pt-3">
          <label className="block space-y-1">
            <span className="text-xs uppercase tracking-wide text-text-muted">What it means</span>
            <textarea value={form.description} onChange={(e) => set('description')(e.target.value)} rows={3} maxLength={400}
              className="w-full bg-bg-elevated border border-border rounded-soft px-3 py-2 text-sm focus:outline-none focus:border-primary/60" />
            <span className="block text-[11px] text-text-muted">Claude reads this to decide when a search means {def.label.toLowerCase()}.</span>
          </label>
          <div className="space-y-1">
            <span className="text-xs uppercase tracking-wide text-text-muted">Card types that count</span>
            <Checks options={cardTypes} value={form.types} onChange={set('types')} label="Card types" />
          </div>
          <div className="flex flex-wrap gap-4">
            <label className="space-y-1">
              <span className="block text-xs uppercase tracking-wide text-text-muted">Lowest cost</span>
              <input type="number" min={0} max={20} value={form.min_cost} onChange={(e) => set('min_cost')(e.target.value)} placeholder="any"
                className="w-24 bg-bg-elevated border border-border rounded-soft px-3 py-1.5 text-sm" />
            </label>
            <label className="space-y-1">
              <span className="block text-xs uppercase tracking-wide text-text-muted">Highest cost</span>
              <input type="number" min={0} max={20} value={form.max_cost} onChange={(e) => set('max_cost')(e.target.value)} placeholder="any"
                className="w-24 bg-bg-elevated border border-border rounded-soft px-3 py-1.5 text-sm" />
            </label>
            <label className="flex items-center gap-2 self-end pb-1.5 text-sm">
              <input type="checkbox" checked={form.prefer_attack} onChange={(e) => set('prefer_attack')(e.target.checked)} />
              Prefer high attack for the cost
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-xs uppercase tracking-wide text-text-muted">Rules text words (any one, comma separated)</span>
            <input type="text" value={form.words} onChange={(e) => set('words')(e.target.value)} placeholder="e.g. destroy, banish, draw"
              className="w-full bg-bg-elevated border border-border rounded-soft px-3 py-1.5 text-sm" />
            <span className="block text-[11px] text-text-muted">Leave empty to count every card of these types and costs. When set, a card needs one of these words or a keyword below.</span>
          </label>
          <div className="space-y-1">
            <span className="text-xs uppercase tracking-wide text-text-muted">Keywords that fit (count extra)</span>
            <Checks options={keywords} value={form.keywords} onChange={set('keywords')} label="Keywords" />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={save} disabled={busy}
              className="h-9 px-4 rounded-soft bg-secondary hover:bg-secondary-light text-bg-dark font-bold disabled:opacity-50">Save</button>
            {def.edited && (
              <button type="button" onClick={reset} disabled={busy}
                className="h-9 px-4 rounded-soft border border-border text-text-muted hover:text-text-primary disabled:opacity-50">Reset to default</button>
            )}
            <Link to={`/search?tab=cards&q=${encodeURIComponent(`${def.label} cards`)}`} className="text-sm text-secondary hover:underline">
              Try it &rarr;
            </Link>
            {msg && <span className="text-sm text-text-muted">{msg}</span>}
          </div>
        </div>
      )}
    </section>
  )
}

export default function SearchStyles() {
  usePageTitle('Search Styles')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    get('/api/admin/search-styles').then(setData).catch((e) => setError(e.message || 'Could not load styles'))
  }, [])

  const onSaved = (name, def) => setData((d) => ({ ...d, styles: { ...d.styles, [name]: def } }))
  const names = data ? [...ORDER.filter((n) => data.styles[n]), ...Object.keys(data.styles).filter((n) => !ORDER.includes(n))] : []

  return (
    <div className="max-w-3xl mx-auto space-y-5">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-secondary">&larr; Admin</Link>
        <h1 className="text-2xl font-display text-secondary mt-1">Search Styles</h1>
        <p className="text-sm text-text-muted mt-1">
          What each play style means to search. Card rules change Find a card results right away. The description tells Claude
          when a question means that style; changing it makes searches that used the style get read again.
        </p>
      </div>
      {error && <p className="text-accent-red text-sm">{error}</p>}
      {!data && !error && <Spinner className="py-12" />}
      {data && (
        <div className="space-y-3">
          {names.map((n) => (
            <StyleEditor key={n} name={n} def={data.styles[n]} cardTypes={data.card_types} keywords={data.keywords} onSaved={onSaved} />
          ))}
        </div>
      )}
    </div>
  )
}
