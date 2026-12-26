import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  getMyCoaching, startCoachPayoutSetup, refreshCoachPayouts, openCoachStripeDashboard,
  markCoachingSessionDone, addMyCoachService, updateMyCoachService, updateMyCoachProfile,
} from '@/api/coaching'
import { DELIVERY_LABELS, ratingLabel, serviceSummary } from '@/components/store/coachingLabels'
import { formatMoney } from '@/api/store'
import { useAuth } from '@/context/AuthContext'
import useViewCount from '@/hooks/useViewCount'
import Spinner from '@/components/ui/Spinner'
import CoachApplication from '@/components/store/CoachApplication'
import usePageTitle from '@/hooks/usePageTitle'

const card = 'bg-bg-surface border border-border rounded-lg'
const btn = 'rounded-lg border border-border bg-bg-elevated px-3 py-2 text-sm hover:border-primary transition-colors disabled:opacity-50'
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '')

const STATUS = {
  paid: { label: 'To do', cls: 'bg-brand-blue/20 text-[#9fb4ff]' },
  done: { label: 'Done', cls: 'bg-accent-green/20 text-accent-green' },
  refunded: { label: 'Refunded', cls: 'bg-accent-red/20 text-accent-red' },
}

function PayoutSetup({ coach, onChanged }) {
  const [email, setEmail] = useState(coach.email || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const go = async (fn) => {
    setBusy(true)
    setError(null)
    try {
      const { url } = await fn()
      window.location.assign(url)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <div className={`${card} p-4 mb-6`}>
      <h2 className="font-semibold text-text-primary mb-1">Getting paid</h2>
      {coach.payouts_enabled ? (
        <p className="text-sm text-text-muted">
          <span className="text-accent-green font-medium">Payouts are set up.</span>{' '}
          You're paid on the 1st of each month for the month before. Stripe then sends it to your bank.
        </p>
      ) : coach.has_stripe ? (
        <p className="text-sm text-text-muted">
          Stripe still needs a few details before it can pay you. Pick up where you left off.
        </p>
      ) : (
        <p className="text-sm text-text-muted">
          Summit pays you through Stripe. Stripe asks for your ID details and bank account on its
          own secure page. Summit never sees them.
        </p>
      )}
      {!coach.has_stripe && (
        <label className="block text-xs text-text-muted mt-3 max-w-sm">
          Email for Stripe
          <input
            type="email"
            className="mt-1 w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-primary"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            aria-label="Email for Stripe"
          />
        </label>
      )}
      <div className="flex flex-wrap gap-2 mt-3">
        {!coach.payouts_enabled && (
          <button type="button" className="rounded-lg bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50" disabled={busy || (!coach.has_stripe && !email.includes('@'))} onClick={() => go(() => startCoachPayoutSetup(email))}>
            {coach.has_stripe ? 'Finish Stripe sign-up' : 'Set up payouts'}
          </button>
        )}
        {coach.has_stripe && (
          <button type="button" className={btn} disabled={busy} onClick={() => go(openCoachStripeDashboard)}>
            Open my Stripe dashboard
          </button>
        )}
        {coach.has_stripe && !coach.payouts_enabled && (
          <button
            type="button"
            className={btn}
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              try { await refreshCoachPayouts(); onChanged() } catch (e) { setError(e.message) } finally { setBusy(false) }
            }}
          >
            Check again
          </button>
        )}
      </div>
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
    </div>
  )
}

const input = 'w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-primary'
const toCents = (v) => Math.round(parseFloat(v) * 100)

const MAX_QUESTIONS = 5

function AvatarLimit({ choices, value, onChange }) {
  const limited = value !== null
  const picked = new Set((value || []).map((a) => a.toLowerCase()))
  const toggle = (name) => onChange(picked.has(name.toLowerCase())
    ? value.filter((a) => a.toLowerCase() !== name.toLowerCase())
    : [...value, name])
  return (
    <fieldset className="sm:col-span-2">
      <legend className="text-xs text-text-muted mb-1">Which Avatars you take for this service</legend>
      <div className="flex flex-wrap gap-4 text-sm text-text-primary mb-2">
        <label className="flex items-center gap-2">
          <input type="radio" checked={!limited} onChange={() => onChange(null)} /> Any Avatar
        </label>
        <label className="flex items-center gap-2">
          <input type="radio" checked={limited} onChange={() => onChange(value || [])} /> Only these Avatars
        </label>
      </div>
      {limited && (
        <>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Avatars you take">
            {choices.map((name) => {
              const on = picked.has(name.toLowerCase())
              return (
                <button
                  key={name}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggle(name)}
                  className={`rounded-full border px-3 py-1 text-xs ${on ? 'border-secondary bg-secondary/15 text-secondary' : 'border-border text-text-muted hover:text-text-primary'}`}
                >
                  {name}
                </button>
              )
            })}
          </div>
          <p className="text-xs text-text-muted mt-1">
            {picked.size
              ? `Players can only book this with ${value.join(', ')}. They pick their Avatar when booking.`
              : 'Pick at least one Avatar.'}
          </p>
        </>
      )}
    </fieldset>
  )
}

function ServiceForm({ initial, submitLabel, onSubmit, onCancel, avatarChoices = [] }) {
  const [name, setName] = useState(initial?.name || '')
  const [price, setPrice] = useState(initial ? (initial.price_cents / 100).toFixed(2) : '')
  const [description, setDescription] = useState(initial?.description || '')
  const [delivery, setDelivery] = useState(initial?.delivery || '')
  const [turnaround, setTurnaround] = useState(initial?.turnaround_days ?? '')
  const [duration, setDuration] = useState(initial?.duration_minutes ?? '')
  const [questions, setQuestions] = useState(initial?.questions || [])
  // null = any Avatar; a list = only these
  const [avatars, setAvatars] = useState(initial?.avatars?.length ? initial.avatars : null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const cents = toCents(price)
  const ok = name.trim() && Number.isFinite(cents) && cents >= 100 && cents <= 100000 &&
    (avatars === null || avatars.length > 0)
  const live = delivery === 'live'

  const reset = () => {
    setName(''); setPrice(''); setDescription(''); setDelivery(''); setTurnaround(''); setDuration(''); setQuestions([]); setAvatars(null)
  }

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await onSubmit({
        name: name.trim(),
        price_cents: cents,
        description: description.trim(),
        delivery: delivery || null,
        turnaround_days: !live && turnaround !== '' ? Number(turnaround) : null,
        duration_minutes: live && duration !== '' ? Number(duration) : null,
        questions: questions.map((q) => q.trim()).filter(Boolean),
        avatars: avatars || [],
      })
      if (!initial) reset()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="grid gap-2 sm:grid-cols-[1fr_8rem]">
      <input className={input} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="Service name, e.g. Deck review" aria-label="Service name" />
      <div className="relative">
        <span className="absolute left-3 top-1/2 -translate-y-1/2 text-sm text-text-muted">$</span>
        <input className={`${input} pl-6`} value={price} inputMode="decimal" onChange={(e) => setPrice(e.target.value)} placeholder="25.00" aria-label="Price" />
      </div>
      <textarea className={`${input} sm:col-span-2 min-h-16`} value={description} maxLength={300} onChange={(e) => setDescription(e.target.value)} placeholder="What the player gets (optional)" aria-label="Service description" />
      <div className="sm:col-span-2 grid gap-2 sm:grid-cols-2">
        <label className="text-xs text-text-muted">
          How you deliver it
          <select className={`${input} mt-1`} value={delivery} onChange={(e) => setDelivery(e.target.value)} aria-label="Delivery">
            <option value="">Not set</option>
            {Object.entries(DELIVERY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        {live ? (
          <label className="text-xs text-text-muted">
            Length (minutes)
            <input className={`${input} mt-1`} value={duration} inputMode="numeric" onChange={(e) => setDuration(e.target.value.replace(/\D/g, ''))} placeholder="60" aria-label="Length in minutes" />
          </label>
        ) : (
          <label className="text-xs text-text-muted">
            Done within (days)
            <input className={`${input} mt-1`} value={turnaround} inputMode="numeric" onChange={(e) => setTurnaround(e.target.value.replace(/\D/g, ''))} placeholder="3" aria-label="Done within days" />
          </label>
        )}
        {delivery === 'video' && (
          <p className="sm:col-span-2 text-xs text-text-muted">
            Record yourself going through it, upload the video (for example unlisted on YouTube or a Google Drive link), then paste the link when you mark the session done. The player gets it in a Discord DM and under My orders.
          </p>
        )}
      </div>
      <AvatarLimit choices={avatarChoices} value={avatars} onChange={setAvatars} />
      <fieldset className="sm:col-span-2">
        <legend className="text-xs text-text-muted mb-1">
          Questions for the player (they answer when booking; answers go in your private channel)
        </legend>
        <div className="space-y-2">
          {questions.map((q, i) => (
            <div key={i} className="flex gap-2">
              <input
                className={input}
                value={q}
                maxLength={200}
                onChange={(e) => setQuestions((qs) => qs.map((x, j) => (j === i ? e.target.value : x)))}
                placeholder="e.g. Link to your deck"
                aria-label={`Question ${i + 1}`}
              />
              <button type="button" className={btn} onClick={() => setQuestions((qs) => qs.filter((_, j) => j !== i))} aria-label={`Remove question ${i + 1}`}>
                Remove
              </button>
            </div>
          ))}
          {questions.length < MAX_QUESTIONS && (
            <button type="button" className="text-sm text-primary hover:underline" onClick={() => setQuestions((qs) => [...qs, ''])}>
              + Add a question
            </button>
          )}
        </div>
      </fieldset>
      <div className="sm:col-span-2 flex flex-wrap items-center gap-2">
        <button type="submit" className="rounded-lg bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50" disabled={busy || !ok}>
          {submitLabel}
        </button>
        {onCancel && <button type="button" className={btn} onClick={onCancel}>Cancel</button>}
        <span className="text-xs text-text-muted">Price $1 to $1,000</span>
      </div>
      {error && <p className="sm:col-span-2 text-sm text-accent-red">{error}</p>}
    </form>
  )
}

function ServiceRow({ s, onChanged, avatarChoices }) {
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState(null)
  if (editing) {
    return (
      <li className={`${card} p-3`}>
        <ServiceForm
          initial={s}
          avatarChoices={avatarChoices}
          submitLabel="Save"
          onCancel={() => setEditing(false)}
          onSubmit={async (d) => { await updateMyCoachService(s.id, d); setEditing(false); onChanged() }}
        />
      </li>
    )
  }
  return (
    <li className={`${card} p-3 ${s.is_active ? '' : 'opacity-60'}`}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="font-medium text-text-primary">{s.name}</span>
            <span className="text-secondary font-semibold">{formatMoney(s.price_cents)}</span>
            {!s.is_active && <span className="text-xs px-2 py-0.5 rounded-full bg-bg-elevated text-text-muted">Hidden</span>}
          </div>
          {serviceSummary(s) && <p className="text-xs text-secondary/80 mt-0.5">{serviceSummary(s)}</p>}
          {s.description && <p className="text-sm text-text-muted mt-1 whitespace-pre-line">{s.description}</p>}
          {s.avatars?.length > 0 && (
            <p className="text-xs text-text-muted mt-1">Only takes: {s.avatars.join(', ')}</p>
          )}
          {s.questions?.length > 0 && (
            <p className="text-xs text-text-muted mt-1">Asks: {s.questions.join(' · ')}</p>
          )}
        </div>
        <div className="flex shrink-0 gap-2">
          <button type="button" className={btn} onClick={() => setEditing(true)}>Edit</button>
          <button
            type="button"
            className={btn}
            onClick={async () => {
              setError(null)
              try { await updateMyCoachService(s.id, { is_active: !s.is_active }); onChanged() } catch (e) { setError(e.message) }
            }}
          >
            {s.is_active ? 'Hide' : 'Show'}
          </button>
        </div>
      </div>
      {error && <p className="text-sm text-accent-red mt-1">{error}</p>}
    </li>
  )
}

function CoachProfile({ coach, suggested, onChanged }) {
  const [availability, setAvailability] = useState(coach.availability || '')
  const [timezone, setTimezone] = useState(coach.timezone || '')
  const [tags, setTags] = useState(coach.tags || [])
  const [custom, setCustom] = useState('')
  const [limit, setLimit] = useState(coach.max_open ?? '')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState(null)

  const allTags = [...suggested, ...tags.filter((t) => !suggested.includes(t))]
  const toggleTag = (t) => setTags((ts) => (ts.includes(t) ? ts.filter((x) => x !== t) : [...ts, t]))
  const addCustom = () => {
    const t = custom.trim()
    if (t && !tags.some((x) => x.toLowerCase() === t.toLowerCase())) setTags((ts) => [...ts, t])
    setCustom('')
  }

  const call = async (data) => {
    setBusy(true)
    setError(null)
    setSaved(false)
    try {
      await updateMyCoachProfile(data)
      setSaved(true)
      onChanged()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className={`${card} p-4 mb-8`}>
      <div className="flex flex-wrap items-center gap-3 mb-3">
        <h2 className="text-lg font-display text-secondary">Bookings</h2>
        {ratingLabel(coach.rating) && <span className="text-sm text-secondary">{ratingLabel(coach.rating)}</span>}
        <span className="flex-1" />
        <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${coach.bookings_paused ? 'bg-accent-red/20 text-accent-red' : 'bg-accent-green/20 text-accent-green'}`}>
          {coach.bookings_paused ? 'Paused' : 'Taking bookings'}
        </span>
        <button type="button" className={btn} disabled={busy} onClick={() => call({ bookings_paused: !coach.bookings_paused })}>
          {coach.bookings_paused ? 'Resume bookings' : 'Pause bookings'}
        </button>
      </div>
      <div className="grid gap-3 sm:grid-cols-[1fr_14rem]">
        <label className="text-xs text-text-muted">
          When you're usually free (shown under your name)
          <textarea className={`${input} mt-1 min-h-16`} maxLength={300} value={availability} onChange={(e) => setAvailability(e.target.value)} placeholder="Weeknights after 7 PM, weekends any time" aria-label="Availability" />
        </label>
        <div className="space-y-3">
          <label className="block text-xs text-text-muted">
            Time zone
            <input className={`${input} mt-1`} maxLength={60} value={timezone} onChange={(e) => setTimezone(e.target.value)} placeholder="Eastern (US)" aria-label="Time zone" />
          </label>
          <label className="block text-xs text-text-muted">
            Most open bookings at once
            <input className={`${input} mt-1`} inputMode="numeric" value={limit} onChange={(e) => setLimit(e.target.value.replace(/\D/g, ''))} placeholder="No limit" aria-label="Booking limit" />
          </label>
        </div>
      </div>
      <p className="text-xs text-text-muted mt-3 mb-1">What you coach (players can filter by these)</p>
      <div className="flex flex-wrap gap-2">
        {allTags.map((t) => (
          <button
            key={t}
            type="button"
            aria-pressed={tags.includes(t)}
            onClick={() => toggleTag(t)}
            className={`text-sm px-3 py-1 rounded-full border transition-colors ${tags.includes(t) ? 'border-secondary bg-secondary/15 text-secondary' : 'border-border text-text-muted hover:border-secondary/50'}`}
          >
            {t}
          </button>
        ))}
        <span className="flex gap-1">
          <input
            className="rounded-full border border-border bg-bg-surface px-3 py-1 text-sm w-40 focus:outline-none focus:border-primary"
            value={custom}
            maxLength={30}
            onChange={(e) => setCustom(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addCustom() } }}
            placeholder="Add an Avatar..."
            aria-label="Add a tag"
          />
          {custom.trim() && <button type="button" className="text-sm text-primary" onClick={addCustom}>Add</button>}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-3 mt-4">
        <button
          type="button"
          className="rounded-lg bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50"
          disabled={busy}
          onClick={() => call({ availability, timezone, tags, max_open: limit === '' ? null : Number(limit) })}
        >
          Save
        </button>
        {saved && <span className="text-sm text-accent-green">Saved</span>}
        {coach.max_open ? <span className="text-xs text-text-muted">{coach.open_count} of {coach.max_open} open right now</span> : null}
      </div>
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
    </section>
  )
}

function MyServices({ data, onChanged }) {
  const services = data.services || []
  const full = services.length >= (data.max_services || 12)
  return (
    <section className="mb-8">
      <h2 className="text-lg font-display text-secondary">My services</h2>
      <p className="text-xs text-text-muted mb-3">
        These show under your name when a player books coaching. They pick you first, then choose from
        your services. Hide a service to stop new bookings for it.
      </p>
      {data.store_open && data.store_live === false && (
        <p className="text-xs text-secondary mb-3">
          Coaching is still hidden from players. Add your services now; players can book once Summit opens it.
        </p>
      )}
      {services.length > 0 && (
        <ul className="space-y-2 mb-4">{services.map((s) => <ServiceRow key={s.id} s={s} onChanged={onChanged} avatarChoices={data.avatar_choices || []} />)}</ul>
      )}
      {data.store_open === false ? (
        <p className="text-sm text-text-muted">Coaching isn't open in the store yet. You can add services once it is.</p>
      ) : full ? (
        <p className="text-sm text-text-muted">You've reached the limit of {data.max_services} services. Edit or hide one instead.</p>
      ) : (
        <div className={`${card} p-4`}>
          <h3 className="text-sm font-semibold text-text-primary mb-2">Add a service</h3>
          <ServiceForm avatarChoices={data.avatar_choices || []} submitLabel="Add service" onSubmit={async (d) => { await addMyCoachService(d); onChanged() }} />
        </div>
      )}
    </section>
  )
}

function SessionCard({ s, onChanged }) {
  const [error, setError] = useState(null)
  const [link, setLink] = useState('')
  const status = STATUS[s.status] || { label: s.status, cls: 'bg-bg-elevated text-text-muted' }
  return (
    <li className={`${card} p-4`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${status.cls}`}>{status.label}</span>
        {s.paid_out_at && <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-accent-green/10 text-accent-green">Paid {fmtDate(s.paid_out_at)}</span>}
        <span className="text-xs text-text-muted ml-auto">{fmtDate(s.paid_at)} · {s.order_number}</span>
      </div>
      <p className="mt-2 font-medium text-text-primary">{s.buyer_username}</p>
      <p className="text-sm text-text-muted">{s.options.map((o) => o.name).join(', ')}</p>
      {s.buyer_note && <p className="text-sm mt-2 whitespace-pre-line border-l-2 border-secondary/40 pl-3 text-text-muted">{s.buyer_note}</p>}
      {s.answers?.length > 0 && (
        <dl className="mt-2 space-y-1 text-sm">
          {s.answers.map((a, i) => (
            <div key={i}>
              <dt className="text-xs text-text-muted">{a.question}</dt>
              <dd className="text-text-primary break-words">{a.answer}</dd>
            </div>
          ))}
        </dl>
      )}
      {s.delivery_url && (
        <p className="text-xs mt-2">Shared: <a href={s.delivery_url} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline break-all">{s.delivery_url}</a></p>
      )}
      {s.rating && (
        <p className="text-sm mt-2 text-secondary">{'★'.repeat(s.rating)}<span className="text-text-muted">{'★'.repeat(5 - s.rating)}</span>
          {s.rating_comment && <span className="text-text-muted"> · “{s.rating_comment}”</span>}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <span className="text-sm">You get <b className="text-secondary">{formatMoney(s.coach_cents)}</b></span>
        {s.status !== 'paid' && <span className="flex-1" />}
        {s.status === 'paid' && (
          <input
            className="flex-1 min-w-[12rem] rounded border border-border bg-bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary"
            value={link}
            onChange={(e) => setLink(e.target.value)}
            placeholder="Link to notes or video (optional)"
            aria-label="Delivery link"
          />
        )}
        {s.status === 'paid' && (
          <button
            type="button"
            className={btn}
            onClick={async () => {
              setError(null)
              try { await markCoachingSessionDone(s.id, link.trim()); onChanged() } catch (e) { setError(e.message) }
            }}
          >
            Mark session done
          </button>
        )}
      </div>
      {error && <p className="text-sm text-accent-red mt-1">{error}</p>}
    </li>
  )
}

export default function MyCoaching() {
  usePageTitle('My coaching')
  const { user, loading: authLoading } = useAuth()
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  const load = useCallback(() => {
    getMyCoaching().then(setData).catch((e) => setError(e.message))
  }, [])

  useEffect(() => {
    if (!user) return
    // Back from Stripe's sign-up page: ask Stripe how it went first
    if (params.get('stripe')) {
      refreshCoachPayouts().catch(() => null).finally(() => {
        setParams({}, { replace: true })
        load()
      })
    } else {
      load()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, load])

  // Count visits to the apply-to-coach page (admin only), not coaches' own dashboard
  useViewCount('coaching', !authLoading && (!user || (data && !data.coach)) ? 'apply' : null)

  // Not logged in, or not a coach: the application to become one
  if (!user) return <CoachApplication user={null} />
  if (error) return <p className="text-center text-accent-red py-8">{error}</p>
  if (!data) return <Spinner className="py-20" />

  if (!data.coach) return <CoachApplication user={user} />

  const { coach, totals } = data
  const open = data.sessions.filter((s) => s.status === 'paid')
  const past = data.sessions.filter((s) => s.status !== 'paid')

  return (
    <div className="max-w-4xl mx-auto">
      <h1 className="text-2xl font-display text-secondary">My coaching</h1>
      <p className="text-sm text-text-muted mb-5">
        {coach.display_name} · you get {coach.payout_percent}% of each session
        {!coach.is_active && ' · not taking new bookings'}
      </p>

      <PayoutSetup coach={coach} onChanged={load} />

      {coach.is_active && <CoachProfile coach={coach} suggested={data.suggested_tags || []} onChanged={load} />}
      {coach.is_active && <MyServices data={data} onChanged={load} />}

      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-8 text-center">
        {[
          ['Sessions', totals.sessions],
          ['Earned', formatMoney(totals.earned_cents)],
          ['Paid to you', formatMoney(totals.paid_cents)],
          ['In next payout', formatMoney(totals.ready_cents)],
        ].map(([k, v]) => (
          <div key={k} className={`${card} px-3 py-3`}>
            <dt className="text-[11px] uppercase tracking-wide text-text-muted">{k}</dt>
            <dd className="text-lg font-semibold text-text-primary">{v}</dd>
          </div>
        ))}
      </dl>

      <h2 className="text-lg font-display text-secondary mb-2">To do</h2>
      <p className="text-xs text-text-muted mb-3">
        Talk to each player in your private Discord coaching channel. Mark the session done when
        you've finished; if you forget, it's counted as done {data.hold_days} days after they paid.
      </p>
      {open.length === 0 ? <p className="text-sm text-text-muted mb-8">Nothing booked right now.</p> : (
        <ul className="grid gap-3 sm:grid-cols-2 mb-8">{open.map((s) => <SessionCard key={s.id} s={s} onChanged={load} />)}</ul>
      )}

      {past.length > 0 && (
        <>
          <h2 className="text-lg font-display text-secondary mb-3">Past sessions</h2>
          <ul className="grid gap-3 sm:grid-cols-2 mb-8">{past.map((s) => <SessionCard key={s.id} s={s} onChanged={load} />)}</ul>
        </>
      )}

      <h2 className="text-lg font-display text-secondary mb-3">Payouts</h2>
      {data.payouts.length === 0 ? <p className="text-sm text-text-muted">No payouts yet.</p> : (
        <ul className="space-y-2">
          {data.payouts.map((p) => (
            <li key={p.id} className={`${card} p-3 flex flex-wrap items-center gap-x-3 text-sm`}>
              <span>{fmtDate(p.created_at)}</span>
              <span className="text-text-muted">{p.sessions} session{p.sessions === 1 ? '' : 's'}</span>
              <span className="flex-1" />
              <span className="font-semibold text-secondary">{formatMoney(p.amount_cents)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
