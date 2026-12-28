import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getMyCoachApplication, submitCoachApplication, withdrawCoachApplication } from '@/api/coaching'
import PaperEvents, { usePaperEvents } from '@/components/player/PaperEvents'
import Spinner from '@/components/ui/Spinner'

/**
 * /coaching for a player who isn't a coach: an application to become one.
 * Who they are, their tournament finishes, and a short interview on the
 * feedback they'd give players. Store admins approve it in Store Admin >
 * Coaching, which makes them a coach (this page then shows their coach tools).
 */

const card = 'bg-bg-surface border border-border rounded-lg'
const input = 'w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-primary'
const btn = 'rounded-lg border border-border bg-bg-elevated px-3 py-2 text-sm hover:border-primary transition-colors disabled:opacity-50'
const primary = 'rounded-lg bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50'
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '')

export const DELIVERY_NAMES = {
  written: 'Written notes (deck or game review)',
  replay: 'Replay review (recorded video or voice-over)',
  video: 'Personalized video (record yourself going through their deck, draft or game and send it)',
  live: 'Live sessions (voice call or screen share)',
}

// Hints and placeholders for each question key the server sends
const HINTS = {
  about: {
    hint: 'How long you have played Sorcery, where you play, anything players should know about you.',
    placeholder: 'I have played since Alpha and run the Thursday night league at my local store...',
    rows: 4,
  },
  finishes: {
    hint: 'Your best results: event, size, placing and Avatar. Online ladder finishes count too.',
    placeholder: '1st, Ohio Regional (64 players), Avatar of Fire\nTop 8, Gen Con 2026\nTop 32 Summit ladder, Season 8',
    rows: 5,
  },
  feedback_focus: {
    hint: 'What would you look for in a player\'s deck or games? What do most players get wrong?',
    placeholder: 'Mulligan choices, threshold sequencing, when to race and when to defend...',
    rows: 4,
  },
  feedback_method: {
    hint: 'Written notes, a recorded replay voice-over, a live call? How long, and what does the player get at the end?',
    placeholder: 'Timestamped notes on the replay, then a 30 minute call to go through the three biggest mistakes...',
    rows: 4,
  },
  scenario: {
    hint: 'Walk us through what you would do and what you would send back.',
    placeholder: 'I would watch the whole game first, then find the turn the game was lost...',
    rows: 4,
  },
  communication: {
    hint: 'They are frustrated and can only say "I just lost." What questions do you ask, and how do you keep it positive?',
    placeholder: 'I would ask them to walk me through the game turn by turn...',
    rows: 4,
  },
  hard_truth: {
    hint: 'Maybe their favourite card is the problem, or they keep making the same mistake. What do you actually say?',
    placeholder: 'I would start with what is working, then show them the games where...',
    rows: 4,
  },
  disagreement: {
    hint: 'How do you handle it, and when would you offer a follow-up or ask Summit for a refund?',
    placeholder: 'First I would listen to why...',
    rows: 4,
  },
  why: { hint: 'Optional.', rows: 3 },
  availability: { hint: 'Optional. Days, times and your time zone.', placeholder: 'Weeknights after 7 PM Eastern', rows: 1 },
}

function Chips({ options, names, value, onChange, label }) {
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
            className={`px-3 py-1.5 rounded-full text-sm border transition-colors ${on ? 'bg-brand-blue border-brand-blue-light text-white' : 'border-border text-text-muted hover:border-primary'}`}
          >
            {on ? '✓ ' : ''}{names?.[o] || o}
          </button>
        )
      })}
    </div>
  )
}

function Intro() {
  return (
    <div className="text-center mb-6">
      <h1 className="text-2xl font-display text-secondary mb-2">Become a Summit coach</h1>
      <p className="text-text-muted max-w-xl mx-auto">
        Summit coaches help players get better through deck reviews, game reviews and live sessions
        booked in the Summit Store. Coaches set their own services and prices and are paid each month.
        Tell us about yourself and how you would coach, and the Summit team will get back to you on Discord.
      </p>
      <p className="text-sm text-text-muted mt-2">
        Looking to book a coach instead?{' '}
        <Link to="/store?storefront=coaching" className="text-primary hover:underline">Coaching in the Summit Store</Link>
      </p>
    </div>
  )
}

function ApplicationForm({ meta, initial, userId, defaultName, onSaved, onCancel }) {
  const [form, setForm] = useState(() => ({
    display_name: initial?.display_name || defaultName || '',
    formats: initial?.formats || [],
    delivery: initial?.delivery || [],
    ...Object.fromEntries(meta.questions.map((q) => [q.key, initial?.[q.key] || ''])),
  }))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const events = usePaperEvents(userId)
  const set = (k) => (v) => setForm((f) => ({ ...f, [k]: v }))

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await submitCoachApplication(form)
      onSaved()
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  const question = (q) => {
    const h = HINTS[q.key] || {}
    const value = form[q.key]
    const Field = h.rows === 1 ? 'input' : 'textarea'
    return (
      <label key={q.key} className="block">
        <span className="block text-sm font-semibold text-text-primary">
          {q.label}{q.required && <span className="text-accent-red"> *</span>}
        </span>
        {h.hint && <span className="block text-xs text-text-muted mb-1">{h.hint}</span>}
        <Field
          className={input}
          rows={h.rows > 1 ? h.rows : undefined}
          value={value}
          maxLength={q.max}
          placeholder={h.placeholder || ''}
          onChange={(e) => set(q.key)(e.target.value)}
          aria-label={q.label}
        />
        {Field === 'textarea' && value.length > q.max * 0.8 && (
          <span className="block text-right text-[11px] text-text-muted">{value.length} / {q.max}</span>
        )}
      </label>
    )
  }

  // Which section each question goes in; anything new from the server goes in the interview
  const GROUPS = {
    about: ['about', 'finishes'],
    coaching: ['feedback_focus', 'feedback_method'],
    extra: ['why', 'availability'],
  }
  const inGroup = (g) => meta.questions.filter((q) => GROUPS[g].includes(q.key))
  const before = inGroup('about')
  const coaching = inGroup('coaching')
  const extra = inGroup('extra')
  const grouped = Object.values(GROUPS).flat()
  const interview = meta.questions.filter((q) => !grouped.includes(q.key))

  return (
    <form onSubmit={save} className="space-y-6">
      <section className={`${card} p-4 sm:p-5 space-y-4`}>
        <h2 className="text-lg font-display text-secondary">About you</h2>
        <label className="block max-w-sm">
          <span className="block text-sm font-semibold text-text-primary">Name you'd coach under <span className="text-accent-red">*</span></span>
          <input className={input} value={form.display_name} maxLength={60} onChange={(e) => set('display_name')(e.target.value)} aria-label="Name you'd coach under" />
        </label>
        {before.map(question)}
        {events && events.length > 0 && (
          <div>
            <p className="text-xs text-text-muted mb-1">
              We'll also show the reviewers the paper events Summit already has for you:
            </p>
            <PaperEvents events={events} />
          </div>
        )}
      </section>

      <section className={`${card} p-4 sm:p-5 space-y-4`}>
        <h2 className="text-lg font-display text-secondary">What you'd coach</h2>
        <div>
          <span className="block text-sm font-semibold text-text-primary mb-1">Formats <span className="text-accent-red">*</span></span>
          <Chips options={meta.formats} value={form.formats} onChange={set('formats')} label="Formats" />
        </div>
        <div>
          <span className="block text-sm font-semibold text-text-primary mb-1">How you'd coach <span className="text-accent-red">*</span></span>
          <Chips options={meta.delivery} names={DELIVERY_NAMES} value={form.delivery} onChange={set('delivery')} label="How you'd coach" />
        </div>
        {coaching.map(question)}
      </section>

      <section className={`${card} p-4 sm:p-5 space-y-4`}>
        <div>
          <h2 className="text-lg font-display text-secondary">Interview</h2>
          <p className="text-xs text-text-muted">
            Like a job interview: real situations coaches run into. Tell us what you would actually do and say.
            There are no perfect answers; we want to see how you communicate.
          </p>
        </div>
        {interview.map(question)}
      </section>

      {extra.length > 0 && (
        <section className={`${card} p-4 sm:p-5 space-y-4`}>
          <h2 className="text-lg font-display text-secondary">Last bits</h2>
          {extra.map(question)}
        </section>
      )}

      {error && <p className="text-sm text-accent-red" role="alert">{error}</p>}
      <div className="flex flex-wrap gap-2 justify-end">
        {onCancel && <button type="button" className={btn} onClick={onCancel}>Cancel</button>}
        <button type="submit" className={primary} disabled={busy}>
          {initial?.status === 'pending' ? 'Save changes' : 'Send application'}
        </button>
      </div>
    </form>
  )
}

function Pending({ app, onEdit, onWithdrawn }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  return (
    <div className={`${card} p-5 text-center border-secondary/40`}>
      <p className="text-3xl mb-2" aria-hidden>📨</p>
      <h2 className="text-lg font-semibold text-text-primary">Application sent</h2>
      <p className="text-sm text-text-muted mt-1">
        Sent {fmtDate(app.created_at)}{app.updated_at !== app.created_at && `, last changed ${fmtDate(app.updated_at)}`}.
        The Summit team will review it and message you on Discord.
      </p>
      <div className="flex flex-wrap justify-center gap-2 mt-4">
        <button type="button" className={btn} onClick={onEdit}>Edit my answers</button>
        <button
          type="button"
          className={`${btn} text-accent-red`}
          disabled={busy}
          onClick={async () => {
            if (!window.confirm('Withdraw your coach application?')) return
            setBusy(true)
            try { await withdrawCoachApplication(); onWithdrawn() } catch (e) { setError(e.message); setBusy(false) }
          }}
        >
          Withdraw
        </button>
      </div>
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
    </div>
  )
}

export default function CoachApplication({ user }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [editing, setEditing] = useState(false)

  const load = () => {
    getMyCoachApplication().then((d) => { setData(d); setEditing(false) }).catch((e) => setError(e.message))
  }
  useEffect(() => { if (user) load() }, [user])

  if (!user) {
    return (
      <div className="max-w-2xl mx-auto py-6">
        <Intro />
        <p className="text-center">
          <a href={`/auth/discord?next=${encodeURIComponent('/coaching')}`} className={primary}>Log in with Discord to apply</a>
        </p>
      </div>
    )
  }
  if (error) return <p className="text-center text-accent-red py-8">{error}</p>
  if (!data) return <Spinner className="py-20" />
  if (data.is_coach) {
    return <p className="text-center text-text-muted py-8">You're a coach now. Refresh the page to see your coach tools.</p>
  }

  const app = data.application
  const status = app?.status
  const showForm = editing || !app || status === 'withdrawn' || status === 'approved'

  return (
    <div className="max-w-2xl mx-auto">
      <Intro />
      {status === 'rejected' && !editing && (
        <div className={`${card} p-5 mb-6`}>
          <h2 className="text-lg font-semibold text-text-primary">Not this time</h2>
          <p className="text-sm text-text-muted mt-1">
            Your application from {fmtDate(app.created_at)} wasn't approved.
          </p>
          {app.admin_note && (
            <p className="text-sm mt-3 border-l-2 border-secondary pl-3"><span className="text-text-muted">Note from the Summit team:</span> {app.admin_note}</p>
          )}
          <button type="button" className={`${primary} mt-4`} onClick={() => setEditing(true)}>Apply again</button>
        </div>
      )}
      {status === 'pending' && !editing && (
        <Pending app={app} onEdit={() => setEditing(true)} onWithdrawn={load} />
      )}
      {showForm && (
        <ApplicationForm
          meta={data}
          initial={app && status !== 'approved' ? app : null}
          userId={user.user_id}
          defaultName={user.username || user.display_name || ''}
          onSaved={load}
          onCancel={editing ? () => setEditing(false) : null}
        />
      )}
    </div>
  )
}
