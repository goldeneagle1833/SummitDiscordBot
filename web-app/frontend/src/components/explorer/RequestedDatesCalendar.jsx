import { useMemo, useState } from 'react'
import { STATUS_COLORS } from './statusColors'
import { COMPETING_MILES, buildCalendar, indexDays } from './calendarModel'

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const RANK = { 1: '1st', 2: '2nd', 3: '3rd' }
const toDate = (iso) => new Date(`${iso}T00:00:00Z`)
const fmt = (iso, opts) => toDate(iso).toLocaleDateString('en-US', { timeZone: 'UTC', ...opts })

const who = (a) =>
  a.lgs_name || [a.first_name, a.last_name].filter(Boolean).join(' ') || a.discord_handle || `Application ${a.id}`
const where = (a) => [a.city, a.state].filter(Boolean).join(', ')
const rankLabel = (rank) => `${RANK[rank] || `${rank}th`} choice`

function monthKeys(weeks) {
  const keys = []
  weeks.forEach((w) => {
    const key = w.saturday.slice(0, 7)
    if (!keys.includes(key)) keys.push(key)
  })
  return keys
}

/** Count applications asking for each month (exact dates only). */
function monthCounts(days) {
  const counts = new Map()
  days.forEach((day, date) => {
    const key = date.slice(0, 7)
    if (!counts.has(key)) counts.set(key, new Set())
    day.exact.forEach((e) => counts.get(key).add(e.application.id))
  })
  return counts
}

const STATUS_ORDER = ['approved', 'pre_approved', 'flagged', 'pending', 'rejected']
const STATUS_NAMES = { pending: 'Pending', pre_approved: 'Pre-approved', flagged: 'Flagged', approved: 'Approved', rejected: 'Rejected' }
const MODE_KEY = 'explorerApplications.calendarMode'

function readMode() {
  try {
    return localStorage.getItem(MODE_KEY) === 'year' ? 'year' : 'month'
  } catch {
    return 'month'
  }
}

/** Per month: applications asking for an exact day there, by status, and flexible ones. */
function monthTrend(days, monthList) {
  const rows = new Map(monthList.map((k) => [k, { exact: new Map(), flexible: new Set() }]))
  days.forEach((day, date) => {
    const row = rows.get(date.slice(0, 7))
    if (!row) return
    day.exact.forEach((e) => row.exact.set(e.application.id, e.application.status))
    day.flexibleEntries.forEach((e) => row.flexible.add(e.application.id))
  })
  return monthList.map((key) => {
    const row = rows.get(key)
    const byStatus = {}
    row.exact.forEach((status) => { byStatus[status] = (byStatus[status] || 0) + 1 })
    row.exact.forEach((_, id) => row.flexible.delete(id))
    return { key, total: row.exact.size, byStatus, flexible: row.flexible.size }
  })
}

const dayFill = (day) => {
  const n = day?.exact.length || 0
  if (day?.competing) return 'rgb(248 113 113)'
  if (n >= 3) return 'rgb(16 150 105)'
  if (n === 2) return 'rgb(52 211 153)'
  if (n === 1) return 'rgba(52, 211, 153, 0.55)'
  if (day?.flexible) return 'rgba(167, 139, 250, 0.35)'
  return null
}

function TrendChart({ trend, onPick }) {
  const max = Math.max(1, ...trend.map((m) => m.total))
  return (
    <div className="bg-bg-raised border border-border rounded-lg p-3" aria-label="Requests by month">
      <div className="text-xs text-text-muted mb-2">Applications asking for a date in each month (tap a month to open it)</div>
      <div className="grid grid-cols-12 gap-1 sm:gap-2 items-end h-36">
        {trend.map((m) => {
          const label = fmt(`${m.key}-01`, { month: 'short' })
          const parts = STATUS_ORDER.filter((s) => m.byStatus[s])
          const tip = [`${fmt(`${m.key}-01`, { month: 'long' })}: ${m.total} asking`,
            ...parts.map((s) => `${STATUS_NAMES[s]} ${m.byStatus[s]}`),
            ...(m.flexible ? [`${m.flexible} more with a flexible window`] : [])].join(' · ')
          return (
            <button
              key={m.key}
              type="button"
              onClick={() => onPick(m.key)}
              title={tip}
              aria-label={tip}
              className="h-full flex flex-col justify-end items-stretch group"
            >
              <span className="text-[11px] text-text-primary text-center mb-0.5">{m.total || ''}</span>
              <span
                className="flex flex-col-reverse gap-[2px] rounded-t overflow-hidden group-hover:opacity-80"
                style={{ height: `${(m.total / max) * 100}%` }}
              >
                {parts.map((s) => (
                  <span key={s} style={{ flexGrow: m.byStatus[s], backgroundColor: STATUS_COLORS[s] }} />
                ))}
              </span>
            </button>
          )
        })}
      </div>
      <div className="grid grid-cols-12 gap-1 sm:gap-2 mt-1 border-t border-border pt-1">
        {trend.map((m) => (
          <div key={m.key} className="text-center leading-tight">
            <div className="text-[10px] sm:text-xs text-text-muted">{fmt(`${m.key}-01`, { month: 'short' })}</div>
            {m.flexible > 0 && <div className="text-[9px] sm:text-[10px] text-violet-400" title="Only a flexible window">+{m.flexible}</div>}
          </div>
        ))}
      </div>
    </div>
  )
}

function YearGrid({ monthList, days, selected, onSelectDay, onPickMonth }) {
  return (
    <div className="grid grid-cols-3 sm:grid-cols-4 lg:grid-cols-6 gap-x-3 sm:gap-x-5 gap-y-4 p-3">
      {monthList.map((key) => {
        const first = toDate(`${key}-01`)
        const lead = (first.getUTCDay() + 6) % 7
        const length = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate()
        const cells = []
        for (let i = 0; i < lead; i += 1) cells.push(<div key={`lead-${i}`} />)
        for (let d = 1; d <= length; d += 1) {
          const date = `${key}-${String(d).padStart(2, '0')}`
          const day = days.get(date)
          const n = day?.exact.length || 0
          const bg = dayFill(day)
          const weekend = [0, 6].includes(toDate(date).getUTCDay())
          cells.push(
            <button
              key={date}
              type="button"
              onClick={() => onSelectDay(selected === date ? null : date)}
              aria-label={`${fmt(date, { month: 'long', day: 'numeric' })}: ${n} requested${day?.competing ? ', competing' : ''}`}
              aria-pressed={selected === date}
              title={[fmt(date, { month: 'short', day: 'numeric' }), ...(day?.exact || []).map((e) => who(e.application))].join(' · ')}
              className={`aspect-square rounded-[2px] text-[8px] leading-none flex items-center justify-center ${
                selected === date ? 'ring-2 ring-secondary' : ''} ${bg ? 'text-black/70' : 'bg-bg-surface'}`}
              style={bg ? { backgroundColor: bg } : weekend ? { backgroundColor: 'rgba(128, 128, 128, 0.25)' } : undefined}
            >
              {n > 1 ? n : ''}
            </button>
          )
        }
        return (
          <section key={key} aria-label={fmt(`${key}-01`, { month: 'long' })}>
            <button type="button" onClick={() => onPickMonth(key)} className="text-xs font-semibold text-secondary mb-1 hover:underline">
              {fmt(`${key}-01`, { month: 'long' })}
            </button>
            <div className="grid grid-cols-7 gap-[2px]">{cells}</div>
          </section>
        )
      })}
    </div>
  )
}

function Dot({ status }) {
  return (
    <span
      className="w-2 h-2 rounded-full shrink-0"
      style={{ backgroundColor: STATUS_COLORS[status] || '#9ca3af' }}
      aria-hidden="true"
    />
  )
}

function DayList({ date, day, onSelect }) {
  const label = fmt(date, { weekday: 'long', month: 'long', day: 'numeric' })
  const flexible = day?.flexibleEntries || []
  return (
    <div className="border-t border-border p-3 space-y-2" aria-label="Selected day">
      <div className="text-sm text-text-primary font-medium">{label}</div>
      {day?.competing && (
        <div className="text-xs text-red-400">Competing events within {COMPETING_MILES} miles this weekend</div>
      )}
      {day?.exact.length ? (
        <ul className="space-y-1.5">
          {day.exact.map((entry) => (
            <li key={`${entry.application.id}-${entry.rank}`}>
              <button
                type="button"
                onClick={() => onSelect?.(entry.application)}
                className="w-full text-left flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm rounded px-2 py-1.5 bg-bg-surface border border-border hover:border-secondary"
              >
                <Dot status={entry.application.status} />
                <span className="text-text-primary">{who(entry.application)}</span>
                <span className="text-xs text-text-muted">
                  {[where(entry.application), rankLabel(entry.rank)].filter(Boolean).join(' · ')}
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-text-muted">No one asked for this exact day.</p>
      )}
      {flexible.length > 0 && (
        <div className="text-xs text-violet-300">
          Flexible windows covering this day:{' '}
          {flexible.map((e, i) => (
            <button
              key={`${e.application.id}-${e.rank}`}
              type="button"
              onClick={() => onSelect?.(e.application)}
              className="underline decoration-dotted hover:text-secondary"
            >
              {who(e.application)}{e.row.raw_text ? ` (“${e.row.raw_text}”)` : ''}{i < flexible.length - 1 ? ', ' : ''}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * Month calendar of every date applicants asked for. Shows whichever
 * applications it is given, so the Review page's filters apply.
 * Desktop: names in each day. Phone: dots, tap a day for the list.
 */
export default function RequestedDatesCalendar({ applications, onSelect }) {
  const [firstChoiceOnly, setFirstChoiceOnly] = useState(false)
  const weeks = useMemo(
    () => buildCalendar(applications, { firstChoiceOnly }),
    [applications, firstChoiceOnly]
  )
  const days = useMemo(() => indexDays(weeks), [weeks])
  const keys = useMemo(() => monthKeys(weeks), [weeks])
  const counts = useMemo(() => monthCounts(days), [days])

  const busiest = keys.find((k) => counts.get(k)?.size) || keys[0]
  const [month, setMonth] = useState(null)
  const current = keys.includes(month) ? month : busiest
  const [selected, setSelected] = useState(null)
  const [mode, setModeState] = useState(readMode)
  const setMode = (value) => {
    setModeState(value)
    setSelected(null)
    try { localStorage.setItem(MODE_KEY, value) } catch { /* private mode */ }
  }

  const withDates = new Set()
  days.forEach((d) => {
    d.exact.forEach((e) => withDates.add(e.application.id))
    d.flexibleEntries.forEach((e) => withDates.add(e.application.id))
  })
  const noDates = applications.filter((a) => !withDates.has(a.id))

  if (!current) return <p className="text-sm text-text-muted">No requested dates to show.</p>

  const index = keys.indexOf(current)
  const first = toDate(`${current}-01`)
  const lead = (first.getUTCDay() + 6) % 7
  const length = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate()
  const cells = []
  for (let i = 0; i < lead; i += 1) cells.push(null)
  for (let d = 1; d <= length; d += 1) cells.push(`${current}-${String(d).padStart(2, '0')}`)
  while (cells.length % 7) cells.push(null)

  const go = (key) => { setMonth(key); setSelected(null) }
  const openMonth = (key) => { go(key); setMode('month') }
  const yearOf = current.slice(0, 4)
  const yearMonths = Array.from({ length: 12 }, (_, i) => `${yearOf}-${String(i + 1).padStart(2, '0')}`)
  const trend = mode === 'year' ? monthTrend(days, yearMonths) : []
  const navButton = 'px-2.5 py-1 text-sm rounded border border-border hover:border-secondary disabled:opacity-30'

  return (
    <div className="space-y-3" aria-label="Requested dates calendar">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="inline-flex rounded border border-border overflow-hidden" role="group" aria-label="Calendar range">
          {[['month', 'Month'], ['year', 'Year']].map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={mode === value}
              onClick={() => setMode(value)}
              className={`px-3 py-1 text-sm ${mode === value ? 'bg-secondary text-black font-medium' : 'text-text-muted hover:text-text-primary'}`}
            >
              {label}
            </button>
          ))}
        </div>
        {mode === 'year' ? (
          <h2 className="text-lg font-display text-secondary">{yearOf}</h2>
        ) : (
        <div className="flex items-center gap-2">
          <button type="button" className={navButton} onClick={() => go(keys[index - 1])} disabled={index <= 0} aria-label="Previous month">‹</button>
          <h2 className="text-lg font-display text-secondary min-w-[9rem] text-center">
            {fmt(`${current}-01`, { month: 'long', year: 'numeric' })}
          </h2>
          <button type="button" className={navButton} onClick={() => go(keys[index + 1])} disabled={index >= keys.length - 1} aria-label="Next month">›</button>
        </div>
        )}
        <label className="inline-flex items-center gap-2 text-sm text-text-primary">
          <input type="checkbox" checked={firstChoiceOnly} onChange={(e) => setFirstChoiceOnly(e.target.checked)} />
          First choices only
        </label>
      </div>

      {mode === 'year' ? (
        <>
          <TrendChart trend={trend} onPick={openMonth} />
          <div className="bg-bg-raised border border-border rounded-lg overflow-hidden">
            <YearGrid
              monthList={yearMonths}
              days={days}
              selected={selected}
              onSelectDay={setSelected}
              onPickMonth={openMonth}
            />
            {selected && <DayList date={selected} day={days.get(selected)} onSelect={onSelect} />}
          </div>
        </>
      ) : (
      <>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Jump to month">
        {keys.map((key) => {
          const n = counts.get(key)?.size || 0
          return (
            <button
              key={key}
              type="button"
              onClick={() => go(key)}
              aria-pressed={key === current}
              className={`px-2 py-0.5 text-xs rounded border ${
                key === current ? 'bg-secondary text-black border-secondary font-medium' : 'border-border text-text-muted hover:text-text-primary'
              }`}
            >
              {fmt(`${key}-01`, { month: 'short' })}{n ? ` · ${n}` : ''}
            </button>
          )
        })}
      </div>

      <div className="bg-bg-raised border border-border rounded-lg overflow-hidden">
        <div className="grid grid-cols-7 border-b border-border text-[11px] text-text-muted">
          {WEEKDAYS.map((d, i) => (
            <div key={d} className={`px-1 sm:px-2 py-1 text-center sm:text-left ${i >= 5 ? 'text-text-primary' : ''}`}>{d}</div>
          ))}
        </div>
        <div className="grid grid-cols-7">
          {cells.map((date, i) => {
            if (!date) return <div key={`blank-${i}`} className="border-b border-r border-border/40 bg-bg-base min-h-[3rem] sm:min-h-[6.5rem]" />
            const day = days.get(date)
            const exact = day?.exact || []
            const soft = day?.flexible || 0
            const weekend = i % 7 >= 5
            const isSelected = selected === date
            return (
              <div
                key={date}
                role="button"
                tabIndex={0}
                onClick={() => setSelected(isSelected ? null : date)}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelected(isSelected ? null : date) } }}
                aria-label={`${fmt(date, { month: 'long', day: 'numeric' })}: ${exact.length} requested${day?.competing ? ', competing' : ''}`}
                aria-pressed={isSelected}
                className={`border-b border-r border-border/40 min-h-[3rem] sm:min-h-[6.5rem] p-1 cursor-pointer text-left align-top transition-colors ${
                  day?.competing ? 'bg-red-400/10' : weekend ? 'bg-bg-surface' : ''
                } ${isSelected ? 'ring-2 ring-inset ring-secondary' : 'hover:ring-1 hover:ring-inset hover:ring-secondary/60'}`}
              >
                <div className="flex items-center justify-between">
                  <span className={`text-[11px] ${exact.length ? 'text-text-primary font-semibold' : 'text-text-muted'}`}>
                    {toDate(date).getUTCDate()}
                  </span>
                  {day?.competing && <span className="text-[10px] text-red-400" title="Competing">!</span>}
                </div>
                {/* Phone: dots only */}
                {exact.length > 0 && (
                  <div className="sm:hidden flex flex-wrap gap-0.5 mt-0.5">
                    {exact.slice(0, 4).map((e) => <Dot key={`${e.application.id}-${e.rank}`} status={e.application.status} />)}
                    {exact.length > 4 && <span className="text-[9px] leading-none text-text-muted">+{exact.length - 4}</span>}
                  </div>
                )}
                {/* Desktop: names */}
                <ul className="hidden sm:block space-y-0.5 mt-0.5">
                  {exact.slice(0, 3).map((e) => (
                    <li key={`${e.application.id}-${e.rank}`}>
                      <button
                        type="button"
                        onClick={(ev) => { ev.stopPropagation(); onSelect?.(e.application) }}
                        title={`${who(e.application)}${where(e.application) ? ` · ${where(e.application)}` : ''} · ${rankLabel(e.rank)}`}
                        className={`w-full flex items-center gap-1 text-[11px] leading-tight rounded px-1 py-0.5 bg-bg-surface border border-border hover:border-secondary ${
                          e.rank === 1 ? 'text-text-primary' : 'text-text-muted'
                        }`}
                      >
                        <Dot status={e.application.status} />
                        <span className="truncate">{who(e.application)}</span>
                        {e.rank !== 1 && <span className="shrink-0 text-[10px]">{RANK[e.rank] || e.rank}</span>}
                      </button>
                    </li>
                  ))}
                  {exact.length > 3 && <li className="text-[10px] text-text-muted px-1">+{exact.length - 3} more</li>}
                </ul>
                {soft > 0 && (
                  <div className="mt-0.5 h-1 rounded-full bg-violet-400/40" title={`${soft} flexible window${soft === 1 ? '' : 's'}`} />
                )}
              </div>
            )
          })}
        </div>
        {selected && <DayList date={selected} day={days.get(selected)} onSelect={onSelect} />}
      </div>
      </>
      )}

      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-text-muted" aria-label="Calendar key">
        {[['pending', 'Pending'], ['pre_approved', 'Pre-approved'], ['flagged', 'Flagged'], ['approved', 'Approved'], ['rejected', 'Rejected']].map(([s, label]) => (
          <span key={s} className="inline-flex items-center gap-1.5"><Dot status={s} />{label}</span>
        ))}
        <span className="inline-flex items-center gap-1.5"><span className="w-3 h-1 rounded-full bg-violet-400/40" />Flexible window like “mid-June”</span>
        <span className="inline-flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-red-400/30" />Competing (same weekend, under {COMPETING_MILES} mi)</span>
        {mode === 'year' ? (
          <>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: 'rgba(52, 211, 153, 0.55)' }} />
              <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: 'rgb(16 150 105)' }} />
              Days asked for (darker = more, number = how many)
            </span>
            <span>Bars count each application once per month. Tap a day for who, a month to open it.</span>
          </>
        ) : (
          <span>Faded names are 2nd or 3rd choices. Tap a day for the full list, a name to open the application.</span>
        )}
      </div>

      {noDates.length > 0 && (
        <details className="text-xs text-text-muted">
          <summary className="cursor-pointer">{noDates.length} shown application{noDates.length === 1 ? ' has' : 's have'} no dates on this calendar</summary>
          <ul className="flex flex-wrap gap-1.5 mt-1.5">
            {noDates.map((a) => (
              <li key={a.id}>
                <button type="button" onClick={() => onSelect?.(a)} className="px-2 py-0.5 rounded border border-border hover:border-secondary">
                  {who(a)}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
