import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import { ES_PATHS } from '@/utils/explorerSite'
import { confirmFee, getFees, setFeeCheckers, undoConfirmFee } from '@/api/explorerApplications'
import { money, shortDate } from '@/components/explorer/NavigatorFee'

const STATUS = {
  unpaid: { label: 'Not paid', cls: 'text-red-400' },
  processing: { label: 'Bank payment on its way', cls: 'text-amber-400' },
  paid: { label: 'Paid on Stripe, check it', cls: 'text-orange-400' },
  confirmed: { label: 'Confirmed', cls: 'text-accent-green' },
}

const FILTERS = [
  ['open', 'Needs action'],
  ['all', 'All'],
  ['confirmed', 'Confirmed'],
]

function FeeCard({ fee, onChanged }) {
  const [note, setNote] = useState('')
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const status = STATUS[fee.status] || STATUS.unpaid

  const run = async (fn) => {
    setBusy(true)
    setError(null)
    try {
      const d = await fn()
      onChanged(d.fee)
      setAsking(false)
    } catch (e) {
      setError(e?.message || 'That didn’t work. Reload and try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="es-card p-4 space-y-2" data-testid="fee-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="es-heading text-lg font-bold">{fee.store}</p>
          <p className="text-sm es-muted">
            {fee.navigator}{fee.discord_handle ? ` (@${fee.discord_handle.replace(/^@/, '')})` : ''} · {[fee.city, fee.state].filter(Boolean).join(', ')}
          </p>
        </div>
        <p className="text-xl font-bold text-text-primary">{money(fee.amount_cents)}</p>
      </div>
      <p className="text-sm text-text-muted">
        {shortDate(fee.event_date)} · {fee.player_count} players × $10
        {fee.event_url && (
          <> · <a href={fee.event_url} target="_blank" rel="noopener noreferrer" className="es-link">Event page</a></>
        )}
      </p>
      <p className={`text-sm font-medium ${status.cls}`}>
        {status.label}
        {fee.status === 'unpaid' && fee.reminders_sent > 0 &&
          <span className="es-muted font-normal"> · {fee.reminders_sent} reminder{fee.reminders_sent === 1 ? '' : 's'} sent, last {shortDate(fee.last_reminder_on)}</span>}
        {fee.status === 'confirmed' &&
          <span className="es-muted font-normal"> · by {fee.confirmed_by}{fee.note ? ` (${fee.note})` : ''}</span>}
      </p>

      {fee.status !== 'confirmed' && !asking && (
        <button type="button" className="es-btn" onClick={() => setAsking(true)}>
          Confirm payment received
        </button>
      )}
      {asking && (
        <div className="space-y-2 border-t es-rule pt-2">
          <p className="text-sm text-text-primary">
            {fee.status === 'paid'
              ? `Did ${money(fee.amount_cents)} from ${fee.navigator} arrive in the Explorer Series Stripe account?`
              : `Stripe hasn’t seen this payment. Confirm only if ${fee.navigator} paid ${money(fee.amount_cents)} some other way.`}
          </p>
          <input
            type="text"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={300}
            placeholder={fee.status === 'paid' ? 'Note (optional)' : 'How they paid, e.g. Venmo, check #'}
            aria-label="Note"
            className="w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm"
          />
          <div className="flex flex-wrap gap-2">
            <button type="button" className="es-btn" disabled={busy} onClick={() => run(() => confirmFee(fee.application_id, note))}>
              Yes, confirm {money(fee.amount_cents)}
            </button>
            <button type="button" className="es-btn-ghost" onClick={() => setAsking(false)}>Cancel</button>
          </div>
        </div>
      )}
      {fee.status === 'confirmed' && (
        <button type="button" className="text-xs es-link" disabled={busy}
          onClick={() => run(() => undoConfirmFee(fee.application_id))}>
          Undo confirm
        </button>
      )}
      {error && <p className="text-sm text-red-400" role="alert">{error}</p>}
    </li>
  )
}

function Checkers({ admins, checkers, onSaved }) {
  const [picked, setPicked] = useState(checkers)
  const [saved, setSaved] = useState(false)
  useEffect(() => setPicked(checkers), [checkers])

  const toggle = (id) => {
    setSaved(false)
    setPicked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]))
  }
  const save = async () => {
    const d = await setFeeCheckers(picked)
    onSaved(d.checkers)
    setSaved(true)
  }

  return (
    <section className="es-card p-4 sm:p-5">
      <h2 className="es-heading text-lg font-bold">Payment checkers</h2>
      <p className="text-sm es-muted mb-3">
        When Stripe says a fee came in, the bot DMs these admins to sign in to Stripe, check the money
        arrived, and press Confirm here. With nobody ticked, every Explorer admin is DMed.
      </p>
      {admins.length === 0 ? (
        <p className="text-sm es-muted">Add Explorer admins on the Admin page first.</p>
      ) : (
        <div className="flex flex-wrap gap-x-5 gap-y-2 mb-3">
          {admins.map((a) => (
            <label key={a.discord_user_id} className="flex items-center gap-2 text-sm text-text-primary">
              <input type="checkbox" checked={picked.includes(a.discord_user_id)} onChange={() => toggle(a.discord_user_id)} />
              {a.display_name || a.discord_user_id}
            </label>
          ))}
        </div>
      )}
      <button type="button" className="es-btn-ghost" onClick={save} disabled={!admins.length}>Save checkers</button>
      {saved && <span className="text-sm text-accent-green ml-3" role="status">Saved</span>}
    </section>
  )
}

/** Explorer admins: Navigator event fees, who has paid, and confirming them. */
export default function ExplorerFees() {
  usePageTitle('Navigator fees')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [filter, setFilter] = useState('open')

  useEffect(() => {
    getFees().then(setData).catch((e) => setError(e?.message || 'Could not load fees'))
  }, [])

  const fees = useMemo(() => {
    const all = data?.fees || []
    if (filter === 'open') return all.filter((f) => f.status !== 'confirmed')
    if (filter === 'confirmed') return all.filter((f) => f.status === 'confirmed')
    return all
  }, [data, filter])

  const totals = useMemo(() => {
    const all = data?.fees || []
    const sum = (list) => list.reduce((n, f) => n + (f.amount_cents || 0), 0)
    return {
      owed: sum(all.filter((f) => f.status === 'unpaid')),
      toCheck: all.filter((f) => f.status === 'paid').length,
      confirmed: sum(all.filter((f) => f.status === 'confirmed')),
    }
  }, [data])

  const replace = (fee) => setData((d) => ({
    ...d,
    fees: d.fees.map((f) => (f.application_id === fee.application_id ? fee : f)),
  }))

  return (
    <div className="space-y-5">
      <div>
        <p className="es-kicker"><Link to={ES_PATHS.admin} className="es-link">Explorer admins</Link></p>
        <h1 className="es-heading text-3xl sm:text-4xl font-bold mt-1">Navigator fees</h1>
        <p className="es-muted text-sm mt-1">
          $10 per player for every event, worked out from its imported results. Navigators pay on
          their Navigator page; the bot reminds them the morning after, on day 3, day 7 and every day
          after until you confirm the payment.
        </p>
      </div>

      {error && <p className="text-sm text-red-400" role="alert">{error}</p>}
      {data && !data.stripe_ready && (
        <p className="es-card p-3 text-sm text-amber-400">
          Online payment is off: the Explorer Series Stripe key isn’t set on the server. You can still confirm payments made another way.
        </p>
      )}

      {data && (
        <>
          <div className="grid grid-cols-1 [&>*]:min-w-0 sm:grid-cols-3 gap-3">
            <div className="es-card p-4"><p className="text-sm es-muted">Still owed</p><p className="text-2xl font-bold text-text-primary">{money(totals.owed)}</p></div>
            <div className="es-card p-4"><p className="text-sm es-muted">Paid, waiting for a check</p><p className="text-2xl font-bold text-text-primary">{totals.toCheck}</p></div>
            <div className="es-card p-4"><p className="text-sm es-muted">Confirmed</p><p className="text-2xl font-bold text-text-primary">{money(totals.confirmed)}</p></div>
          </div>

          <div className="flex flex-wrap gap-2" role="group" aria-label="Show">
            {FILTERS.map(([key, label]) => (
              <button key={key} type="button" aria-pressed={filter === key}
                className={filter === key ? 'es-btn' : 'es-btn-ghost'} onClick={() => setFilter(key)}>
                {label}
              </button>
            ))}
          </div>

          {fees.length === 0 ? (
            <p className="es-card p-4 text-sm es-muted">
              {data.fees.length === 0
                ? 'No fees yet. A fee shows here once an approved event’s results are imported.'
                : 'Nothing here.'}
            </p>
          ) : (
            <ul className="grid grid-cols-1 [&>*]:min-w-0 lg:grid-cols-2 gap-3">
              {fees.map((fee) => <FeeCard key={fee.application_id} fee={fee} onChanged={replace} />)}
            </ul>
          )}

          <Checkers
            admins={data.admins || []}
            checkers={data.checkers || []}
            onSaved={(checkers) => setData((d) => ({ ...d, checkers }))}
          />
        </>
      )}
    </div>
  )
}
