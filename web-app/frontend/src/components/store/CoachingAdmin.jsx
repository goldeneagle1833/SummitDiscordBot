import { useCallback, useEffect, useState } from 'react'
import {
  adminGetCoaching, adminSetupCoaching, adminSetCoachingLive,
  adminCreateCoachingOption, adminUpdateCoachingOption, adminAddCoach,
  adminUpdateCoach, adminDeleteCoach, adminPayCoach, adminRefreshCoach, adminCoachingSessionAction,
  adminSetCoachingSettings, coachPayoutsCsvUrl, adminPartnerSetupLink, adminRefreshPartner,
  adminPayPartner, adminGetCoachApplications,
} from '@/api/coaching'
import { formatMoney } from '@/api/store'
import Avatar from '@/components/ui/Avatar'
import CoachApplicationsAdmin, { ApplicationCard, applicationForUser } from '@/components/store/CoachApplicationsAdmin'
import CoachingStats from '@/components/store/CoachingStats'
import Spinner from '@/components/ui/Spinner'
import PlayerPicker from '@/components/admin/PlayerPicker'

const inputCls =
  'rounded border border-border bg-bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary'
const btn = 'rounded border border-border bg-bg-elevated px-3 py-1.5 text-sm hover:border-primary transition-colors disabled:opacity-50'
const card = 'bg-bg-surface border border-border rounded-lg'

const SESSION_STATUS = {
  paid: { label: 'Booked', cls: 'bg-brand-blue/20 text-[#9fb4ff]' },
  done: { label: 'Done', cls: 'bg-accent-green/20 text-accent-green' },
  refunded: { label: 'Refunded', cls: 'bg-accent-red/20 text-accent-red' },
  cancelled: { label: 'Cancelled', cls: 'bg-bg-elevated text-text-muted' },
}

const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '')
const dollarsToCents = (text) => Math.round(parseFloat(String(text).replace(/[$,]/g, '')) * 100)

function Section({ title, children, right }) {
  return (
    <section className="mb-8">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <h2 className="text-lg font-display text-secondary">{title}</h2>
        {right}
      </div>
      {children}
    </section>
  )
}

function PayoutStatus({ coach }) {
  if (coach.payouts_enabled) {
    return <span className="text-xs font-medium bg-accent-green/20 text-accent-green px-2 py-0.5 rounded-full">Payouts ready</span>
  }
  if (coach.has_stripe) {
    return <span className="text-xs font-medium bg-secondary/20 text-secondary px-2 py-0.5 rounded-full">Stripe sign-up not finished</span>
  }
  return <span className="text-xs font-medium bg-accent-red/20 text-accent-red px-2 py-0.5 rounded-full">Payouts not set up</span>
}

// ------------------------------------------------------------ Settings

function SettingsCard({ settings, stripeConfigured, onSaved }) {
  const [hold, setHold] = useState(String(settings.hold_days))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const year = new Date().getFullYear()

  const save = async (data) => {
    setBusy(true)
    setError(null)
    try {
      await adminSetCoachingSettings(data)
      onSaved()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={`${card} p-4 mb-8`}>
      {!stripeConfigured && (
        <p className="text-sm text-accent-red mb-3">Stripe isn't set up on this server, so coaches can't be paid yet.</p>
      )}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            className="mt-1 h-4 w-4 accent-secondary"
            checked={settings.auto_payouts}
            disabled={busy}
            onChange={(e) => {
              if (e.target.checked && !window.confirm(
                'Turn on monthly auto pay? On the 1st of each month, every coach (and PSO) with payouts set up is paid for last month\'s finished sessions through Stripe.',
              )) return
              save({ auto_payouts: e.target.checked })
            }}
          />
          <span>
            <span className="font-medium">Pay coaches and PSO automatically each month</span>
            <span className="block text-xs text-text-muted mt-0.5 max-w-md">
              On the 1st, each coach and PSO are paid for sessions bought the month before that are marked done,
              or are older than the hold below. {settings.auto_payouts
                ? (settings.last_auto_period ? `Last run: ${settings.last_auto_period}.` : 'First run: the 1st of next month.')
                : 'Off: coaches are only paid when you press Pay now.'}
            </span>
          </span>
        </label>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs text-text-muted">
            Hold days
            <span className="flex gap-2 mt-1">
              <input
                className={`${inputCls} w-20`}
                inputMode="numeric"
                aria-label="Hold days"
                value={hold}
                onChange={(e) => setHold(e.target.value)}
              />
              <button type="button" className={btn} disabled={busy || hold === String(settings.hold_days)} onClick={() => save({ hold_days: Number(hold) })}>
                Save
              </button>
            </span>
          </label>
          <a className={btn} href={coachPayoutsCsvUrl(year)} download>{year} payouts CSV</a>
          <a className={btn} href={coachPayoutsCsvUrl()} download>All payouts CSV</a>
        </div>
      </div>
      <p className="text-xs text-text-muted mt-3">
        A session not marked done is still paid {settings.hold_days} days after purchase, so a coach isn't stuck if nobody presses the button.
      </p>
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
    </div>
  )
}

// ------------------------------------------------------------ Split + PSO

function SplitCard({ split, partner, coaches }) {
  const coachPercents = [...new Set(coaches.filter((c) => c.is_active).map((c) => c.payout_percent))]
  const coachLabel = coachPercents.length === 1 ? `${coachPercents[0]}%` : 'per coach'
  const summitLabel = coachPercents.length === 1 ? `${100 - coachPercents[0] - partner.percent}%` : 'the rest'
  const tiles = [
    ['Coaching sales', split.sales_cents, `${split.sessions} session${split.sessions === 1 ? '' : 's'}`],
    ['Coaches', split.coach_cents, coachLabel],
    [partner.name, split.partner_cents, `${partner.percent}% replay service`],
    ['Summit keeps', split.summit_cents, summitLabel],
  ]
  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-6">
      {tiles.map(([label, cents, sub]) => (
        <div key={label} className={`${card} p-3`}>
          <p className="text-xs text-text-muted">{label}</p>
          <p className="text-xl font-semibold text-text-primary">{formatMoney(cents)}</p>
          <p className="text-xs text-text-muted">{sub}</p>
        </div>
      ))}
    </div>
  )
}

function PartnerCard({ partner, stripeConfigured, onChanged }) {
  const [percent, setPercent] = useState(String(partner.percent))
  const [link, setLink] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)
  const [error, setError] = useState(null)

  const run = async (fn, done) => {
    setBusy(true)
    setError(null)
    setMessage(null)
    try {
      const result = await fn()
      if (done) setMessage(done(result))
      onChanged()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const getLink = async (fresh) => {
    if (fresh && !window.confirm(`Make a new setup link? The old link stops working.`)) return
    setError(null)
    try {
      const { url } = await adminPartnerSetupLink(fresh)
      setLink(url)
      try { await navigator.clipboard.writeText(url) } catch { /* shown below to copy by hand */ }
      onChanged()
    } catch (e) {
      setError(e.message)
    }
  }
  const owed = formatMoney(partner.ready_cents)

  return (
    <div className={`${card} p-4 mb-8`}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold text-text-primary">{partner.name} (replay service)</h3>
        <PayoutStatus coach={partner} />
      </div>
      <p className="text-xs text-text-muted mt-1 max-w-2xl">
        {partner.name} gets {partner.percent}% of every coaching sale for the replay service, paid on the same
        schedule as coaches. The percent is saved with each sale, so a change only affects new sales.
      </p>
      <div className="flex flex-wrap items-end gap-3 mt-3">
        <label className="text-xs text-text-muted">
          {partner.name}'s cut (%)
          <span className="flex gap-2 mt-1">
            <input className={`${inputCls} w-20`} inputMode="numeric" aria-label={`${partner.name}'s cut`}
              value={percent} onChange={(e) => setPercent(e.target.value)} />
            <button type="button" className={btn} disabled={busy || percent === String(partner.percent)}
              onClick={() => run(() => adminSetCoachingSettings({ partner_percent: Number(percent) }))}>
              Save
            </button>
          </span>
        </label>
        <div className="text-sm">
          Ready to pay: <b className="text-secondary">{owed}</b>
          <span className="text-text-muted"> ({partner.ready_sessions} session{partner.ready_sessions === 1 ? '' : 's'})</span>
        </div>
        <span className="flex-1" />
        {!partner.payouts_enabled && (
          <button type="button" className={btn} onClick={() => getLink(false)}>
            {partner.has_setup_link ? 'Copy setup link' : 'Get setup link'}
          </button>
        )}
        {partner.has_stripe && (
          <button type="button" className={btn} disabled={busy}
            onClick={() => run(adminRefreshPartner, (r) => (r.payouts_enabled ? 'Payouts are ready.' : 'Stripe sign-up still isn\'t finished.'))}>
            Check Stripe
          </button>
        )}
        <button type="button" className={btn} disabled={busy || !partner.ready_sessions || !partner.payouts_enabled || !stripeConfigured}
          onClick={() => {
            if (!window.confirm(`Send ${owed} to ${partner.name} through Stripe now?`)) return
            run(() => adminPayPartner(false), (r) => `Sent ${formatMoney(r.amount_cents)} for ${r.sessions} session${r.sessions === 1 ? '' : 's'}.`)
          }}>
          Pay now
        </button>
        <button type="button" className={btn} disabled={busy || !partner.ready_sessions}
          onClick={() => {
            if (!window.confirm(`Mark ${owed} as paid to ${partner.name} outside Stripe (bank transfer, invoice)? No money moves from here.`)) return
            run(() => adminPayPartner(true), (r) => `Recorded ${formatMoney(r.amount_cents)} as paid.`)
          }}>
          Paid outside Stripe
        </button>
      </div>
      {link && (
        <div className="mt-3 text-xs">
          <p className="text-text-muted">Send this private link to {partner.name}. It opens Stripe sign-up for their company payout account (copied):</p>
          <div className="flex flex-wrap gap-2 mt-1">
            <input readOnly className={`${inputCls} flex-1 min-w-0 text-xs`} value={link} onFocus={(e) => e.target.select()} aria-label="Setup link" />
            <button type="button" className={btn} onClick={() => getLink(true)}>New link</button>
          </div>
        </div>
      )}
      {message && <p className="text-sm text-accent-green mt-2">{message}</p>}
      {error && <p className="text-sm text-accent-red mt-2">{error}</p>}
    </div>
  )
}

// ------------------------------------------------------------ Coaches

function CoachEditor({ coach, options, onDone, onCancel, defaultPercent }) {
  const [form, setForm] = useState({
    display_name: coach.display_name || '',
    bio: coach.bio || '',
    payout_percent: String(coach.payout_percent ?? defaultPercent ?? 65),
    all_options: coach.option_ids == null,
    option_ids: coach.option_ids || [],
  })
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const save = async () => {
    setBusy(true)
    setError(null)
    const data = {
      display_name: form.display_name,
      bio: form.bio,
      payout_percent: Number(form.payout_percent),
      option_ids: form.all_options ? null : form.option_ids,
    }
    try {
      if (coach.id) await adminUpdateCoach(coach.id, data)
      else await adminAddCoach({ ...data, user_id: coach.user_id, username: coach.username })
      onDone()
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-3 sm:grid-cols-2 mt-3">
      <label className="text-xs text-text-muted flex flex-col gap-1">
        Name buyers see
        <input className={inputCls} value={form.display_name} onChange={set('display_name')} aria-label="Coach name" />
      </label>
      <label className="text-xs text-text-muted flex flex-col gap-1">
        Coach's cut (% of each sale)
        <input className={inputCls} inputMode="numeric" value={form.payout_percent} onChange={set('payout_percent')} aria-label="Coach's cut" />
      </label>
      <label className="text-xs text-text-muted flex flex-col gap-1 sm:col-span-2">
        Short bio (shown in the booking window)
        <textarea className={`${inputCls} min-h-16`} maxLength={500} value={form.bio} onChange={set('bio')} aria-label="Coach bio" />
      </label>
      {options.length > 0 && (
        <fieldset className="sm:col-span-2 text-sm">
          <legend className="text-xs text-text-muted mb-1">Which Summit options they offer (they add their own services on their coach page)</legend>
          <label className="flex items-center gap-2 mb-1">
            <input type="checkbox" className="accent-secondary" checked={form.all_options}
              onChange={(e) => setForm((f) => ({ ...f, all_options: e.target.checked }))} />
            Every Summit option
          </label>
          {!form.all_options && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 pl-6">
              {options.map((o) => (
                <label key={o.id} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    className="accent-secondary"
                    checked={form.option_ids.includes(o.id)}
                    onChange={(e) => setForm((f) => ({
                      ...f,
                      option_ids: e.target.checked ? [...f.option_ids, o.id] : f.option_ids.filter((i) => i !== o.id),
                    }))}
                  />
                  {o.name}
                </label>
              ))}
            </div>
          )}
        </fieldset>
      )}
      <div className="sm:col-span-2 flex flex-wrap items-center gap-2">
        <button type="button" className="rounded bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50" disabled={busy} onClick={save}>
          {coach.id ? 'Save coach' : 'Add coach'}
        </button>
        <button type="button" className={btn} onClick={onCancel}>Cancel</button>
        {error && <span className="text-sm text-accent-red">{error}</span>}
      </div>
    </div>
  )
}

/** The application this coach sent on /coaching (kept after approval). */
function CoachApplicationPanel({ coach }) {
  const [state, setState] = useState(null)
  useEffect(() => {
    adminGetCoachApplications()
      .then((d) => setState({ app: applicationForUser(d.applications, coach.user_id), questions: d.questions }))
      .catch((e) => setState({ error: e.message }))
  }, [coach.user_id])
  if (!state) return <Spinner className="py-4" />
  if (state.error) return <p className="text-sm text-accent-red mt-3">{state.error}</p>
  if (!state.app) {
    return (
      <p className="text-sm text-text-muted mt-3">
        No application on file. {coach.display_name} was added by hand, not through the /coaching form.
      </p>
    )
  }
  return (
    <div className="mt-3 pt-3 border-t border-border">
      <ApplicationCard app={state.app} questions={state.questions} defaultOpen bare />
    </div>
  )
}

function CoachCard({ coach, options, onChanged }) {
  const [editing, setEditing] = useState(false)
  const [showApp, setShowApp] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)

  const run = async (fn, okText) => {
    setBusy(true)
    setMessage(null)
    try {
      const r = await fn()
      setMessage({ ok: true, text: typeof okText === 'function' ? okText(r) : okText })
      onChanged()
    } catch (e) {
      setMessage({ ok: false, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  const payNow = () => {
    if (!window.confirm(
      `Send ${coach.display_name} ${formatMoney(coach.ready_cents)} now for ${coach.ready_sessions} session${coach.ready_sessions === 1 ? '' : 's'}? This moves real money through Stripe.`,
    )) return
    run(() => adminPayCoach(coach.id), (r) => `Paid ${formatMoney(r.amount_cents)} for ${r.sessions} session${r.sessions === 1 ? '' : 's'}.`)
  }

  return (
    <div className={`${card} p-4 ${coach.is_active ? '' : 'opacity-60'}`}>
      <div className="flex items-start gap-3">
        <Avatar src={coach.picture} alt="" size="md" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-text-primary">{coach.display_name}</span>
            {!coach.is_active && <span className="text-xs bg-bg-elevated text-text-muted px-2 py-0.5 rounded-full">Removed</span>}
            {coach.is_active && coach.bookings_paused && <span className="text-xs bg-accent-red/20 text-accent-red px-2 py-0.5 rounded-full">Bookings paused</span>}
            <PayoutStatus coach={coach} />
          </div>
          <p className="text-xs text-text-muted mt-0.5">
            @{coach.username} · gets {coach.payout_percent}% ·{' '}
            {coach.option_ids == null ? 'every Summit option' : `${coach.option_ids.length} Summit option${coach.option_ids.length === 1 ? '' : 's'}`}
          </p>
          {coach.bio && <p className="text-sm text-text-muted mt-1 line-clamp-2">{coach.bio}</p>}
          {(coach.tags?.length > 0 || coach.max_open) && (
            <p className="text-xs text-text-muted mt-1">
              {coach.tags?.join(' · ')}{coach.tags?.length > 0 && coach.max_open ? ' · ' : ''}
              {coach.max_open ? `max ${coach.max_open} open bookings` : ''}
            </p>
          )}
        </div>
      </div>
      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-3 text-center">
        {[
          ['Sessions', coach.sessions],
          ['Earned', formatMoney(coach.earned_cents)],
          ['Paid out', formatMoney(coach.paid_cents)],
          ['Ready to pay', formatMoney(coach.ready_cents)],
        ].map(([k, v]) => (
          <div key={k} className="rounded bg-bg-elevated px-2 py-1.5">
            <dt className="text-[11px] uppercase tracking-wide text-text-muted">{k}</dt>
            <dd className="font-semibold text-text-primary">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-wrap gap-2 mt-3">
        <button type="button" className={btn} onClick={() => setEditing((x) => !x)}>Edit</button>
        <button type="button" className={btn} aria-expanded={showApp} onClick={() => setShowApp((x) => !x)}>
          {showApp ? 'Hide application' : 'Application'}
        </button>
        <button
          type="button"
          className={`${btn} ${coach.ready_cents > 0 && coach.payouts_enabled ? 'border-secondary text-secondary' : ''}`}
          disabled={busy || coach.ready_cents <= 0 || !coach.payouts_enabled}
          onClick={payNow}
        >
          Pay now
        </button>
        {coach.has_stripe && (
          <button type="button" className={btn} disabled={busy} onClick={() => run(() => adminRefreshCoach(coach.id), (r) => (r.payouts_enabled ? 'Payouts are ready.' : 'Stripe still needs details from them.'))}>
            Check Stripe
          </button>
        )}
        <button
          type="button"
          className={btn}
          disabled={busy}
          onClick={() => {
            if (coach.is_active && !window.confirm(`Remove ${coach.display_name}? Buyers can't pick them any more. Sessions they already sold are still paid.`)) return
            run(() => adminUpdateCoach(coach.id, { is_active: !coach.is_active }), coach.is_active ? 'Removed.' : 'Added back.')
          }}
        >
          {coach.is_active ? 'Remove' : 'Add back'}
        </button>
        {!coach.is_active && (
          <button
            type="button"
            className={`${btn} border-accent-red/60 text-accent-red`}
            disabled={busy}
            onClick={() => {
              if (!window.confirm(
                `Delete ${coach.display_name}'s coach account? They come off this list and their coaching page, their own services are taken down and their Stripe payout account is unlinked. Past sessions and payouts stay in the records. They can apply again later.`,
              )) return
              run(() => adminDeleteCoach(coach.id), 'Deleted.')
            }}
          >
            Delete account
          </button>
        )}
      </div>
      {!coach.payouts_enabled && coach.is_active && (
        <p className="text-xs text-text-muted mt-2">
          They set up payouts themselves at sorcererssummit.com/coaching (the bot DMed them the link when they were added).
        </p>
      )}
      {message && <p className={`text-sm mt-2 ${message.ok ? 'text-accent-green' : 'text-accent-red'}`}>{message.text}</p>}
      {showApp && <CoachApplicationPanel coach={coach} />}
      {editing && (
        <CoachEditor coach={coach} options={options} onCancel={() => setEditing(false)} onDone={() => { setEditing(false); onChanged() }} />
      )}
    </div>
  )
}

// ------------------------------------------------------------ Options

function OpenCoachingButton({ onDone }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  return (
    <>
      <button
        type="button"
        className="rounded-lg bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium disabled:opacity-50"
        disabled={busy}
        onClick={async () => {
          setBusy(true)
          setError(null)
          try { await adminSetupCoaching(); onDone() } catch (e) { setError(e.message) } finally { setBusy(false) }
        }}
      >
        Set up coaching (hidden)
      </button>
      {error && <p className="text-accent-red">{error}</p>}
    </>
  )
}

function OptionRow({ option, onChanged }) {
  const [form, setForm] = useState(null)
  const [error, setError] = useState(null)

  const save = async (data) => {
    setError(null)
    try {
      await adminUpdateCoachingOption(option.id, data)
      setForm(null)
      onChanged()
    } catch (e) {
      setError(e.message)
    }
  }

  if (form) {
    return (
      <li className="py-3 grid gap-2 sm:grid-cols-[1fr_8rem_auto]">
        <input className={inputCls} aria-label="Option name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <input className={inputCls} aria-label="Option price" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} />
        <div className="flex gap-2">
          <button type="button" className={btn} onClick={() => save({ name: form.name, description: form.description, price_cents: dollarsToCents(form.price) })}>Save</button>
          <button type="button" className={btn} onClick={() => setForm(null)}>Cancel</button>
        </div>
        <input className={`${inputCls} sm:col-span-3`} aria-label="Option description" placeholder="Short description (optional)" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        {error && <p className="text-sm text-accent-red sm:col-span-3">{error}</p>}
      </li>
    )
  }
  return (
    <li className={`py-3 flex flex-wrap items-center gap-3 ${option.is_active ? '' : 'opacity-50'}`}>
      <div className="min-w-0 flex-1">
        <span className="font-medium">{option.name}</span>
        {option.coach_id != null && (
          <span className="ml-2 text-xs px-2 py-0.5 rounded-full bg-secondary/15 text-secondary">by {option.coach_name || 'a coach'}</span>
        )}
        {!option.is_active && <span className="ml-2 text-xs text-text-muted">(hidden)</span>}
        {option.description && <span className="block text-xs text-text-muted">{option.description}</span>}
      </div>
      <span className="font-semibold text-secondary">{formatMoney(option.price_cents)}</span>
      <button type="button" className={btn} onClick={() => setForm({ name: option.name, description: option.description || '', price: (option.price_cents / 100).toFixed(2) })}>Edit</button>
      <button type="button" className={btn} onClick={() => save({ is_active: !option.is_active })}>{option.is_active ? 'Hide' : 'Show'}</button>
      {error && <p className="text-sm text-accent-red w-full">{error}</p>}
    </li>
  )
}

function LiveSwitch({ product, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const live = product.is_active && !product.is_private
  const flip = async () => {
    setBusy(true)
    setError(null)
    try { await adminSetCoachingLive(!live); onChanged() } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  return (
    <div className="flex items-center gap-2 text-xs">
      <span className={`px-2 py-0.5 rounded-full border ${live ? 'border-accent-green text-accent-green' : 'border-secondary text-secondary'}`}>
        {live ? 'Live: players can book' : 'Hidden from players'}
      </span>
      <button
        type="button"
        disabled={busy}
        onClick={flip}
        className={`rounded-lg px-3 py-1 font-medium disabled:opacity-50 ${live ? 'border border-border text-text-muted hover:text-text-primary' : 'bg-primary hover:bg-primary-dark text-white'}`}
      >
        {live ? 'Hide coaching' : 'Go live'}
      </button>
      {error && <span className="text-accent-red">{error}</span>}
    </div>
  )
}

function OptionsCard({ product, onChanged }) {
  const [form, setForm] = useState({ name: '', price: '', description: '' })
  const [error, setError] = useState(null)

  const add = async (e) => {
    e.preventDefault()
    setError(null)
    const price_cents = dollarsToCents(form.price)
    if (!form.name.trim() || !Number.isFinite(price_cents)) {
      setError('Give the option a name and a price')
      return
    }
    try {
      await adminCreateCoachingOption({ product_id: product.id, name: form.name, description: form.description, price_cents })
      setForm({ name: '', price: '', description: '' })
      onChanged()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className={`${card} p-4 mb-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold text-text-primary">
          {product.name}
          {!product.is_active && <span className="ml-2 text-xs text-text-muted">(listing hidden)</span>}
        </p>
        <LiveSwitch product={product} onChanged={onChanged} />
      </div>
      <p className="text-xs text-text-muted">
        Base price {formatMoney(product.price_cents)} plus each option the buyer ticks.
      </p>
      <ul className="divide-y divide-border mt-2">
        {product.options.map((o) => <OptionRow key={o.id} option={o} onChanged={onChanged} />)}
        {product.options.length === 0 && <li className="py-3 text-sm text-text-muted">No options yet. Add the first one below.</li>}
      </ul>
      <form onSubmit={add} className="grid gap-2 sm:grid-cols-[1fr_8rem_auto] mt-3 pt-3 border-t border-border">
        <input className={inputCls} placeholder="e.g. Deck review" aria-label="New option name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <input className={inputCls} placeholder="Price, e.g. 15" aria-label="New option price" inputMode="decimal" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} />
        <button type="submit" className="rounded bg-primary hover:bg-primary-dark text-white px-4 py-2 text-sm font-medium">Add option</button>
        <input className={`${inputCls} sm:col-span-3`} placeholder="Short description (optional)" aria-label="New option description" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        {error && <p className="text-sm text-accent-red sm:col-span-3">{error}</p>}
      </form>
    </div>
  )
}

// ------------------------------------------------------------ Sessions + payouts

function SessionRow({ s, onChanged }) {
  const [error, setError] = useState(null)
  const act = async (action, confirmText) => {
    if (confirmText && !window.confirm(confirmText)) return
    setError(null)
    try {
      await adminCoachingSessionAction(s.id, action)
      onChanged()
    } catch (e) {
      setError(e.message)
    }
  }
  const status = SESSION_STATUS[s.status] || { label: s.status, cls: 'bg-bg-elevated text-text-muted' }
  return (
    <li className={`${card} p-3`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${status.cls}`}>{status.label}</span>
        {s.paid_out_at && <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-accent-green/10 text-accent-green">Paid out {fmtDate(s.paid_out_at)}</span>}
        {s.reversal_needed && <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-accent-red/20 text-accent-red">Refunded after payout</span>}
        <span className="text-xs text-text-muted ml-auto">{fmtDate(s.paid_at || s.created_at)} · {s.order_number}</span>
      </div>
      <p className="mt-2 text-sm">
        <span className="font-medium text-text-primary">{s.buyer_username}</span>
        <span className="text-text-muted"> with </span>
        <span className="font-medium text-text-primary">{s.coach_name}</span>
      </p>
      <p className="text-sm text-text-muted">{s.options.map((o) => o.name).join(', ')}</p>
      {s.buyer_note && <p className="text-xs text-text-muted mt-1 italic line-clamp-2">“{s.buyer_note}”</p>}
      <div className="flex flex-wrap items-center gap-2 mt-2">
        <span className="text-sm">
          Sale <b>{formatMoney(s.amount_cents)}</b> · coach <b>{formatMoney(s.coach_cents)}</b> ({s.payout_percent}%)
          {s.partner_cents > 0 && <> · PSO <b>{formatMoney(s.partner_cents)}</b> ({s.partner_percent}%)</>}
          {' '}· Summit <b>{formatMoney(s.amount_cents - s.coach_cents - (s.partner_cents || 0))}</b>
        </span>
        <span className="flex-1" />
        {s.status === 'paid' && <button type="button" className={btn} onClick={() => act('done')}>Mark done</button>}
        {s.status === 'done' && !s.paid_out_at && <button type="button" className={btn} onClick={() => act('reopen')}>Not done</button>}
        {s.reversal_needed && (
          <>
            <button type="button" className={`${btn} border-accent-red/50 text-accent-red`} onClick={() => act('reverse', `Take ${formatMoney(s.coach_cents)} back from ${s.coach_name}${
              s.partner_transfer_id?.startsWith('tr_') ? ` and ${formatMoney(s.partner_cents)} back from PSO` : ''}? ${
              s.partner_transfer_id?.startsWith('manual-') ? 'PSO was paid outside Stripe, so settle their share with them.' : ''}`)}>
              Reverse payout
            </button>
            <button type="button" className={btn} onClick={() => act('reversal-handled', 'Mark this as sorted out without a Stripe reversal?')}>Handled another way</button>
          </>
        )}
      </div>
      {s.transfer_error && !s.paid_out_at && <p className="text-xs text-accent-red mt-1">Last payout try failed: {s.transfer_error}</p>}
      {error && <p className="text-sm text-accent-red mt-1">{error}</p>}
    </li>
  )
}

function PayoutsList({ payouts }) {
  if (!payouts.length) return <p className="text-sm text-text-muted">No payouts yet.</p>
  return (
    <ul className="space-y-2">
      {payouts.map((p) => (
        <li key={p.id} className={`${card} p-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm`}>
          <span className="font-medium text-text-primary">{p.coach_name}</span>
          <span className="text-text-muted">{p.kind === 'monthly' ? `Monthly (${p.period})` : p.kind === 'outside' ? 'Paid outside Stripe' : 'Pay now'} · {fmtDate(p.created_at)}</span>
          <span className="flex-1" />
          <span>{p.sessions} session{p.sessions === 1 ? '' : 's'}</span>
          <span className="font-semibold text-secondary">{formatMoney(p.amount_cents)}</span>
          <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${
            p.status === 'paid' ? 'bg-accent-green/20 text-accent-green'
              : p.status === 'partial' ? 'bg-secondary/20 text-secondary' : 'bg-accent-red/20 text-accent-red'
          }`}>
            {p.status === 'paid' ? 'Sent' : p.status === 'partial' ? 'Partly sent' : p.status === 'failed' ? 'Failed' : 'Sending'}
          </span>
          {p.error && <p className="w-full text-xs text-accent-red">{p.error}</p>}
        </li>
      ))}
    </ul>
  )
}

// ------------------------------------------------------------ Panel

export default function CoachingAdmin() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [newCoach, setNewCoach] = useState(null)
  const [sessionFilter, setSessionFilter] = useState('open')

  const load = useCallback(() => {
    adminGetCoaching().then(setData).catch((e) => setError(e.message))
  }, [])
  useEffect(load, [load])

  if (error) return <p className="text-accent-red">{error}</p>
  if (!data) return <Spinner className="py-12" />

  // Coaches' own services belong to that coach only; the coach picker lists shared options
  const allOptions = data.products.flatMap((p) => p.options).filter((o) => o.coach_id == null)
  const sessions = data.sessions.filter((s) => {
    if (sessionFilter === 'open') return s.status === 'paid' || s.reversal_needed
    if (sessionFilter === 'unpaid') return (s.status === 'paid' || s.status === 'done') && !s.paid_out_at
    return true
  })

  return (
    <div>
      <CoachApplicationsAdmin onChanged={load} />
      <SplitCard split={data.split} partner={data.partner} coaches={data.coaches} />
      <CoachingStats />
      <SettingsCard settings={data.settings} stripeConfigured={data.stripe_configured} onSaved={load} />
      <PartnerCard key={data.partner.percent} partner={data.partner} stripeConfigured={data.stripe_configured} onChanged={load} />

      <Section
        title="Coaches"
        right={<PlayerPicker label="+ Add coach" onPick={(p) => setNewCoach({ user_id: p.user_id, username: p.display_name, display_name: p.display_name })} />}
      >
        {newCoach && (
          <div className={`${card} p-4 mb-4 border-secondary/50`}>
            <p className="text-sm">Adding <b>{newCoach.display_name}</b> as a coach. The bot DMs them a link to set up payouts.</p>
            <CoachEditor coach={newCoach} options={allOptions} defaultPercent={data.default_coach_percent} onCancel={() => setNewCoach(null)} onDone={() => { setNewCoach(null); load() }} />
          </div>
        )}
        {data.coaches.length === 0 && !newCoach ? (
          <p className="text-sm text-text-muted">No coaches yet. Use Add coach to pick a Summit player.</p>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {data.coaches.map((c) => <CoachCard key={c.id} coach={c} options={allOptions} onChanged={load} />)}
          </div>
        )}
      </Section>

      <Section title="Options and prices">
        {data.products.length === 0 ? (
          <div className="text-sm text-text-muted space-y-2">
            <p>
              Coaching isn't set up yet. Setting it up keeps it hidden from players (no Coaching tab, no
              "new in the store" dot) so coaches can add their services first. Press Go live when you're ready.
            </p>
            <OpenCoachingButton onDone={load} />
          </div>
        ) : data.products.map((p) => <OptionsCard key={p.id} product={p} onChanged={load} />)}
      </Section>

      <Section
        title="Sessions"
        right={(
          <div className="flex gap-1" role="group" aria-label="Which sessions">
            {[['open', 'Not done'], ['unpaid', 'Coach not paid'], ['all', 'All']].map(([k, label]) => (
              <button key={k} type="button" aria-pressed={sessionFilter === k} onClick={() => setSessionFilter(k)}
                className={`px-3 py-1 rounded-full text-xs font-medium border ${sessionFilter === k ? 'bg-brand-blue border-brand-blue-light text-white' : 'border-border text-text-muted'}`}>
                {label}
              </button>
            ))}
          </div>
        )}
      >
        {sessions.length === 0 ? <p className="text-sm text-text-muted">Nothing here.</p> : (
          <ul className="grid gap-3 lg:grid-cols-2">{sessions.map((s) => <SessionRow key={s.id} s={s} onChanged={load} />)}</ul>
        )}
      </Section>

      <Section title="Payout history">
        <PayoutsList payouts={data.payouts} />
      </Section>
    </div>
  )
}
