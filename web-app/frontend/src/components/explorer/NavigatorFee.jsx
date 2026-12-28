import { useEffect, useState } from 'react'
import { getMyFee, payMyFee } from '@/api/explorerApplications'

export function money(cents) {
  const value = (cents || 0) / 100
  return value.toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
  })
}

export function shortDate(iso) {
  if (!iso) return ''
  return new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString('en-US', {
    month: 'long', day: 'numeric', year: 'numeric',
  })
}

const STATUS_TEXT = {
  processing: 'Your bank payment is on its way. Bank transfers take a few business days to arrive.',
  paid: 'Paid, thank you! The Explorer Series will confirm it shortly.',
  confirmed: 'Paid and confirmed. Thank you!',
}

/**
 * "Pay per-player fees" on the Navigator page: $10 for every player at the
 * Navigator's event, worked out from the imported results. Paid through
 * Stripe Checkout; the amount is set on the server, never here.
 *
 * returnSessionId: Stripe's session id when the Navigator has just come back
 * from Checkout, so the server checks with Stripe straight away.
 */
export default function NavigatorFee({ applicationId, returnSessionId }) {
  const [fee, setFee] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    let live = true
    getMyFee(applicationId, returnSessionId)
      .then((d) => { if (live) setFee(d?.fee || { due: false }) })
      .catch(() => { if (live) setFee({ due: false }) })
    return () => { live = false }
  }, [applicationId, returnSessionId])

  if (!fee) return null

  const pay = async () => {
    setBusy(true)
    setError(null)
    try {
      const d = await payMyFee(applicationId)
      window.location.assign(d.url)
    } catch (e) {
      setError(e?.message || 'Could not start the payment. Try again.')
      setBusy(false)
    }
  }

  return (
    <div className="mt-3 pt-3 border-t border-border space-y-2" data-testid="navigator-fee">
      <p className="text-sm text-text-primary font-medium">Event fee</p>
      {!fee.due ? (
        <p className="text-xs text-text-muted">
          After your event, the Explorer Series imports its results and your fee shows here:
          $10 for every player.
        </p>
      ) : (
        <>
          <p className="text-sm text-text-muted">
            {fee.event_name ? `${fee.event_name}, ` : ''}{shortDate(fee.event_date)}:{' '}
            <span className="text-text-primary font-medium">
              {fee.player_count} players × {money(fee.per_player_cents)} = {money(fee.amount_cents)}
            </span>
          </p>
          {fee.status === 'unpaid' ? (
            <>
              <button
                type="button"
                onClick={pay}
                disabled={busy || !fee.can_pay}
                className="px-4 py-2 text-sm bg-secondary text-black font-medium rounded hover:bg-secondary/80 disabled:opacity-40"
              >
                {busy ? 'Opening Stripe…' : `Pay ${money(fee.amount_cents)}`}
              </button>
              <p className="text-xs text-text-muted">
                {fee.can_pay
                  ? 'Pay by card or bank transfer on Stripe. The bot reminds you by Discord DM until it’s paid.'
                  : 'Online payment isn’t open yet. Message an Explorer admin to pay.'}
              </p>
            </>
          ) : (
            <p className={`text-sm ${fee.status === 'processing' ? 'text-amber-400' : 'text-accent-green'}`} role="status">
              {STATUS_TEXT[fee.status]}
            </p>
          )}
          {error && <p className="text-sm text-red-400" role="alert">{error}</p>}
        </>
      )}
    </div>
  )
}
