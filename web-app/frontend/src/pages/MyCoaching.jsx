import { useCallback, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  getMyCoaching, startCoachPayoutSetup, refreshCoachPayouts, openCoachStripeDashboard,
  markCoachingSessionDone,
} from '@/api/coaching'
import { formatMoney } from '@/api/store'
import { useAuth } from '@/context/AuthContext'
import Spinner from '@/components/ui/Spinner'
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

function SessionCard({ s, onChanged }) {
  const [error, setError] = useState(null)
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
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <span className="text-sm">You get <b className="text-secondary">{formatMoney(s.coach_cents)}</b></span>
        <span className="flex-1" />
        {s.status === 'paid' && (
          <button
            type="button"
            className={btn}
            onClick={async () => {
              setError(null)
              try { await markCoachingSessionDone(s.id); onChanged() } catch (e) { setError(e.message) }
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
  const { user } = useAuth()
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

  if (!user) {
    return (
      <p className="text-center text-text-muted py-12">
        <a href={`/auth/discord?next=${encodeURIComponent('/coaching')}`} className="text-primary hover:underline">Log in with Discord</a> to see your coaching.
      </p>
    )
  }
  if (error) return <p className="text-center text-accent-red py-8">{error}</p>
  if (!data) return <Spinner className="py-20" />

  if (!data.coach) {
    return (
      <div className="max-w-lg mx-auto text-center py-12">
        <h1 className="text-2xl font-display text-secondary mb-2">Coaching</h1>
        <p className="text-text-muted">
          This page is for Summit coaches. To book a session with one, head to the{' '}
          <Link to="/store" className="text-primary hover:underline">Summit Store</Link>.
        </p>
      </div>
    )
  }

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
