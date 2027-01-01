import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { adminGetCoachApplications, adminReviewCoachApplication } from '@/api/coaching'
import PaperEvents, { usePaperEvents } from '@/components/player/PaperEvents'
import { DELIVERY_NAMES } from '@/components/store/CoachApplication'

/**
 * Store Admin > Coaching > Coach applications: players who applied on
 * /coaching. Approve adds them as a coach (the bot DMs them next steps);
 * Not now sends them your note and lets them apply again later.
 */

const card = 'bg-bg-surface border border-border rounded-lg'
const btn = 'rounded-lg border border-border bg-bg-elevated px-3 py-2 text-sm hover:border-primary transition-colors disabled:opacity-50'
const input = 'rounded border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-primary'
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '')

const STATUS = {
  pending: { label: 'Waiting', cls: 'bg-secondary/20 text-secondary' },
  approved: { label: 'Approved', cls: 'bg-accent-green/20 text-accent-green' },
  rejected: { label: 'Not now', cls: 'bg-accent-red/20 text-accent-red' },
  withdrawn: { label: 'Withdrawn', cls: 'bg-bg-elevated text-text-muted' },
}

function Answer({ label, text }) {
  if (!text) return null
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-text-muted">{label}</dt>
      <dd className="text-sm text-text-primary whitespace-pre-wrap break-words">{text}</dd>
    </div>
  )
}

export function ApplicationCard({ app, questions, defaultPercent, onChanged, defaultOpen, bare }) {
  const pending = app.status === 'pending'
  const Wrap = bare ? 'div' : 'li'
  const [open, setOpen] = useState(defaultOpen ?? pending)
  const [percent, setPercent] = useState(defaultPercent)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const events = usePaperEvents(app.user_id)

  const review = async (action) => {
    const ask = action === 'approve'
      ? `Make ${app.display_name} a coach at ${percent}%? The bot DMs them next steps.`
      : `Turn down ${app.display_name}?${note ? '' : ' (No note: they just get a short "not right now" DM.)'}`
    if (!window.confirm(ask)) return
    setBusy(true)
    setError(null)
    try {
      await adminReviewCoachApplication(app.id, action, action === 'approve'
        ? { payout_percent: Number(percent), note } : { note })
      onChanged()
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  const st = STATUS[app.status] || STATUS.pending
  return (
    <Wrap className={bare ? '' : `${card} p-4 ${pending ? 'border-secondary/50' : ''}`}>
      <div className="flex items-center gap-3">
        {app.picture
          ? <img src={app.picture} alt="" className="w-10 h-10 rounded-full object-cover" />
          : <span className="w-10 h-10 rounded-full bg-bg-elevated" aria-hidden />}
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-text-primary truncate">
            {app.display_name}
            <span className="text-text-muted font-normal text-sm"> · @{app.username}</span>
          </p>
          <p className="text-xs text-text-muted">
            Applied {fmtDate(app.created_at)}
            {app.reviewed_at && ` · ${st.label.toLowerCase()} by ${app.reviewed_by_name} ${fmtDate(app.reviewed_at)}`}
          </p>
        </div>
        <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${st.cls}`}>{st.label}</span>
      </div>

      <div className="flex flex-wrap gap-1.5 mt-3">
        {app.formats.map((f) => <span key={f} className="text-xs px-2 py-0.5 rounded-full bg-brand-blue/30 text-[#9fb4ff]">{f}</span>)}
        {app.delivery.map((d) => <span key={d} className="text-xs px-2 py-0.5 rounded-full border border-border text-text-muted">{(DELIVERY_NAMES[d] || d).split(' (')[0]}</span>)}
        <span className="flex-1" />
        <Link to={`/player/${encodeURIComponent(app.user_id)}`} target="_blank" className="text-xs text-primary hover:underline">Summit profile ↗</Link>
        <button type="button" className="text-xs text-text-muted hover:text-secondary" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? 'Hide answers' : 'Show answers'}
        </button>
      </div>

      {open && (
        <>
          <dl className="space-y-3 mt-4">
            {questions.map((q) => <Answer key={q.key} label={q.label} text={app[q.key]} />)}
          </dl>
          {events && events.length > 0 && <div className="mt-4"><PaperEvents events={events} /></div>}
          {events && events.length === 0 && (
            <p className="text-xs text-text-muted mt-3">No paper events linked to this player on Summit yet.</p>
          )}
        </>
      )}

      {app.admin_note && !pending && (
        <p className="text-xs text-text-muted mt-3 border-l-2 border-border pl-2">Note: {app.admin_note}</p>
      )}

      {pending && (
        <div className="mt-4 pt-3 border-t border-border space-y-2">
          <textarea
            className={`${input} w-full`}
            rows={2}
            value={note}
            maxLength={1000}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Note to the player (sent if you turn them down; optional)"
            aria-label="Note to the player"
          />
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-sm text-text-muted flex items-center gap-1">
              Coach's cut
              <input type="number" min="0" max="100" className={`${input} w-20`} value={percent} onChange={(e) => setPercent(e.target.value)} aria-label="Coach's cut percent" />
              %
            </label>
            <span className="flex-1" />
            <button type="button" className={`${btn} text-accent-red`} disabled={busy} onClick={() => review('reject')}>Not now</button>
            <button type="button" className="rounded-lg bg-accent-green/90 hover:bg-accent-green text-black px-4 py-2 text-sm font-semibold disabled:opacity-50" disabled={busy} onClick={() => review('approve')}>
              Approve as coach
            </button>
          </div>
          {error && <p className="text-sm text-accent-red">{error}</p>}
        </div>
      )}
    </Wrap>
  )
}

/** The newest application from this player, preferring the one that was approved. */
export function applicationForUser(applications, userId) {
  const mine = (applications || []).filter((a) => String(a.user_id) === String(userId))
  return mine.find((a) => a.status === 'approved') || mine[0] || null
}

const FILTERS = [
  ['pending', 'Waiting'],
  ['approved', 'Approved'],
  ['rejected', 'Not now'],
  ['all', 'All'],
]

export default function CoachApplicationsAdmin({ onChanged }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [filter, setFilter] = useState(null)

  const load = useCallback(() => {
    adminGetCoachApplications().then(setData).catch((e) => setError(e.message))
  }, [])
  useEffect(load, [load])

  if (error) return <p className="text-sm text-accent-red mb-8">{error}</p>
  if (!data) return null

  const counts = { all: data.applications.length }
  for (const a of data.applications) counts[a.status] = (counts[a.status] || 0) + 1
  // Open on Waiting when someone is waiting, otherwise on Approved so past
  // applications (and the coaches they made) are one look away
  const active = filter || (data.pending > 0 || !counts.approved ? 'pending' : 'approved')
  const list = active === 'all' ? data.applications : data.applications.filter((a) => a.status === active)
  return (
    <section className="mb-8">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <h2 className="text-lg font-display text-secondary">
          Coach applications
          {data.pending > 0 && <span className="ml-2 text-xs align-middle font-sans font-semibold px-2 py-0.5 rounded-full bg-secondary text-black">{data.pending} waiting</span>}
        </h2>
        {counts.all > 0 && (
          <div className="flex flex-wrap gap-1" role="group" aria-label="Which applications">
            {FILTERS.map(([k, label]) => (
              <button
                key={k}
                type="button"
                aria-pressed={active === k}
                onClick={() => setFilter(k)}
                className={`px-3 py-1 rounded-full text-xs font-medium border ${active === k ? 'bg-brand-blue border-brand-blue-light text-white' : 'border-border text-text-muted hover:text-secondary'}`}
              >
                {label} ({counts[k] || 0})
              </button>
            ))}
          </div>
        )}
      </div>
      {list.length === 0 ? (
        <p className="text-sm text-text-muted">
          {active === 'pending' ? 'No applications waiting.' : 'None here.'} Players who aren't coaches see the application form at{' '}
          <Link to="/coaching" className="text-primary hover:underline">/coaching</Link>.
        </p>
      ) : (
        <ul className="grid gap-4 lg:grid-cols-2">
          {list.map((a) => (
            <ApplicationCard
              key={a.id}
              app={a}
              questions={data.questions}
              defaultPercent={data.default_coach_percent}
              onChanged={() => { load(); onChanged?.() }}
            />
          ))}
        </ul>
      )}
    </section>
  )
}
