import { useEffect, useState } from 'react'
import { cardImageUrl, searchArticleCards } from '@/api/articles'
import { GUIDE_SECTIONS, GUIDE_STYLES } from './GuideView'

const inputCls = 'w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm focus:border-secondary/70 outline-none'
const NOTE_MAX = 4000
const MATCHUP_PICKS = 4

export function emptyGuide(avatar = '') {
  const sections = {}
  GUIDE_SECTIONS.forEach((s) => { sections[s.key] = { note: '', cards: [] } })
  return { avatar, style: '', sections, strong: [], weak: [] }
}

/** Guide state -> what the server reads (card names only). */
export function guidePayload(g) {
  const sections = {}
  Object.entries(g.sections || {}).forEach(([k, s]) => {
    sections[k] = { note: s.note || '', cards: (s.cards || []).map((c) => c.name) }
  })
  return JSON.stringify({ avatar: g.avatar, style: g.style, sections, strong: g.strong, weak: g.weak })
}

/** A saved guide (from the server) -> editable state. */
export function guideFromSaved(saved) {
  const g = emptyGuide(saved?.avatar || '')
  if (!saved) return g
  g.style = saved.style || ''
  GUIDE_SECTIONS.forEach((s) => {
    const sec = saved.sections?.[s.key]
    if (sec) g.sections[s.key] = { note: sec.note || '', cards: sec.cards || [] }
  })
  g.strong = saved.strong || []
  g.weak = saved.weak || []
  return g
}

function CardPicker({ cards, max, onChange, label }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const q = query.trim()
    if (q.length < 2) { setResults([]); return undefined }
    let live = true
    setBusy(true)
    const t = setTimeout(() => {
      searchArticleCards(q)
        .then((d) => { if (live) setResults(d.cards || []) })
        .catch(() => { if (live) setResults([]) })
        .finally(() => { if (live) setBusy(false) })
    }, 250)
    return () => { live = false; clearTimeout(t) }
  }, [query])

  const add = (c) => {
    if (!cards.some((x) => x.name === c.name) && cards.length < max) onChange([...cards, c])
    setQuery('')
    setResults([])
  }
  const remove = (name) => onChange(cards.filter((c) => c.name !== name))

  return (
    <div className="space-y-2">
      {cards.length > 0 && (
        <div className="flex gap-2 overflow-x-auto pb-1">
          {cards.map((c) => (
            <div key={c.name} className="relative shrink-0">
              <img src={cardImageUrl(c.image)} alt={c.name} title={c.name} className="h-24 w-auto rounded border border-border bg-bg-elevated" />
              <button
                type="button"
                onClick={() => remove(c.name)}
                aria-label={`Remove ${c.name}`}
                className="absolute -top-1.5 -right-1.5 w-6 h-6 rounded-full bg-bg-surface border border-border text-xs text-red-300 hover:border-red-400"
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}
      {cards.length < max ? (
        <div className="relative">
          <input
            aria-label={label}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className={inputCls}
            placeholder={`Add a card (${cards.length}/${max})`}
          />
          {query.trim().length >= 2 && (
            <ul className="absolute z-20 left-0 right-0 mt-1 max-h-64 overflow-y-auto rounded border border-border bg-bg-surface shadow-lg">
              {results.map((c) => (
                <li key={c.name}>
                  <button type="button" onClick={() => add(c)} className="w-full flex items-center gap-3 px-3 py-1.5 text-left text-sm hover:bg-bg-elevated">
                    <img src={cardImageUrl(c.image)} alt="" loading="lazy" className="w-8 h-11 object-cover rounded-sm bg-bg-elevated shrink-0" />
                    {c.name}
                  </button>
                </li>
              ))}
              {!results.length && <li className="px-3 py-2 text-sm text-text-muted">{busy ? 'Searching…' : 'No cards found.'}</li>}
            </ul>
          )}
        </div>
      ) : (
        <p className="text-xs text-text-muted">That's the most cards for this section ({max}).</p>
      )}
    </div>
  )
}

function AvatarPicks({ label, tone, value, onChange, avatars, exclude }) {
  const [pick, setPick] = useState('')
  const options = avatars.filter((a) => !value.includes(a) && !exclude.includes(a))
  const cls = tone === 'good' ? 'border-accent-green/40 bg-accent-green/10 text-green-300' : 'border-red-500/40 bg-red-500/10 text-red-300'
  return (
    <div className="rounded-lg border border-border bg-bg-surface p-3 space-y-2">
      <span className={`block text-xs font-bold uppercase tracking-wider ${tone === 'good' ? 'text-green-300' : 'text-red-300'}`}>{label}</span>
      <div className="flex flex-wrap gap-2">
        {value.map((a) => (
          <span key={a} className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full border text-sm ${cls}`}>
            {a}
            <button type="button" aria-label={`Remove ${a}`} onClick={() => onChange(value.filter((x) => x !== a))} className="ml-1 opacity-70 hover:opacity-100">✕</button>
          </span>
        ))}
      </div>
      {value.length < MATCHUP_PICKS && (
        <select
          aria-label={`${label}: add an Avatar`}
          value={pick}
          onChange={(e) => { if (e.target.value) onChange([...value, e.target.value]); setPick('') }}
          className={inputCls}
        >
          <option value="">Add an Avatar ({value.length}/{MATCHUP_PICKS})…</option>
          {options.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
      )}
    </div>
  )
}

/** The deck guide template as a form. value: guide state (see emptyGuide). */
export default function GuideForm({ value, onChange, avatars }) {
  const set = (patch) => onChange({ ...value, ...patch })
  const setSection = (key, patch) => set({ sections: { ...value.sections, [key]: { ...value.sections[key], ...patch } } })
  const others = avatars.filter((a) => a !== value.avatar)

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div>
          <label htmlFor="g-avatar" className="block text-xs text-text-muted mb-1">Avatar</label>
          <select id="g-avatar" value={value.avatar} onChange={(e) => set({ avatar: e.target.value })} required className={inputCls}>
            <option value="">Pick the Avatar…</option>
            {avatars.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        </div>
        <fieldset>
          <legend className="block text-xs text-text-muted mb-1">Deck style</legend>
          <div className="flex flex-wrap gap-1.5">
            {GUIDE_STYLES.map((s) => (
              <button
                key={s}
                type="button"
                aria-pressed={value.style === s}
                onClick={() => set({ style: value.style === s ? '' : s })}
                className={`px-3 py-1.5 rounded-full border text-sm transition-colors ${value.style === s ? 'border-secondary bg-secondary/15 text-secondary' : 'border-border text-text-muted hover:border-text-muted'}`}
              >
                {s}
              </button>
            ))}
          </div>
        </fieldset>
      </div>

      {GUIDE_SECTIONS.map((s, i) => {
        const sec = value.sections[s.key] || { note: '', cards: [] }
        return (
          <div key={s.key} className="rounded-lg border border-border bg-bg-surface overflow-hidden">
            <div className="px-3 py-2 border-b border-border bg-bg-elevated/40">
              <div className="font-semibold text-text-primary"><span className="text-secondary mr-1">{i + 1} /</span>{s.heading}{s.key === 'summary' && <span className="text-xs text-text-muted font-normal"> (required)</span>}</div>
              <div className="text-xs text-text-muted">{s.hint}</div>
            </div>
            <div className="p-3 space-y-2">
              {s.max_cards > 0 && (
                <CardPicker
                  label={`${s.heading} cards`}
                  cards={sec.cards}
                  max={s.max_cards}
                  onChange={(cards) => setSection(s.key, { cards })}
                />
              )}
              <textarea
                aria-label={`${s.heading} notes`}
                value={sec.note}
                onChange={(e) => setSection(s.key, { note: e.target.value })}
                maxLength={NOTE_MAX}
                rows={s.key === 'summary' ? 4 : 3}
                className={inputCls}
                placeholder="Notes"
              />
              <div className="flex justify-between text-[11px] text-text-muted">
                <span>Type [[Card Name]] to link a card.</span>
                <span>{sec.note.length.toLocaleString()}/{NOTE_MAX.toLocaleString()}</span>
              </div>
            </div>
          </div>
        )
      })}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <AvatarPicks label="Strong against" tone="good" value={value.strong} onChange={(strong) => set({ strong })} avatars={others} exclude={value.weak} />
        <AvatarPicks label="Weak against" tone="bad" value={value.weak} onChange={(weak) => set({ weak })} avatars={others} exclude={value.strong} />
      </div>
    </div>
  )
}
