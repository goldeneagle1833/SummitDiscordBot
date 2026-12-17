import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { startPartnerSetup } from '@/api/coaching'
import usePageTitle from '@/hooks/usePageTitle'

// The private link Store Admin gives PSO: opens Stripe sign-up for the
// company account that receives PSO's share of coaching sales.
export default function CoachingPartnerSetup() {
  usePageTitle('Coaching payout setup')
  const [params] = useSearchParams()
  const key = params.get('key') || ''
  const finished = params.get('stripe') === 'done'
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const go = async () => {
    setBusy(true)
    setError(null)
    try {
      const { url } = await startPartnerSetup(key)
      window.location.assign(url)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="max-w-xl mx-auto px-4 py-10">
      <div className="bg-bg-surface border border-border rounded-lg p-6">
        <h1 className="text-2xl font-display text-secondary mb-2">Coaching payout setup</h1>
        {finished ? (
          <p className="text-text-secondary">
            Thanks. Stripe has your details. Once Stripe finishes checking them, your share of
            Sorcerers Summit coaching sales is paid to this account. If Stripe asked for anything
            you didn't finish, open this link again to pick up where you left off.
          </p>
        ) : (
          <>
            <p className="text-text-secondary mb-4">
              Sorcerers Summit pays a share of each coaching session sold in its store for the
              replay service. This link opens Stripe, where you set up the company account those
              payments go to. Your bank details stay with Stripe; Summit only sees whether the
              account is ready.
            </p>
            <button
              type="button"
              disabled={busy || !key}
              onClick={go}
              className="rounded-lg bg-brand-blue border border-brand-blue-light px-4 py-2 text-white font-medium disabled:opacity-50"
            >
              {busy ? 'Opening Stripe…' : 'Continue to Stripe'}
            </button>
          </>
        )}
        {!key && <p className="text-sm text-accent-red mt-3">This link is missing its key. Ask Sorcerers Summit for a new one.</p>}
        {error && <p className="text-sm text-accent-red mt-3">{error}</p>}
      </div>
    </div>
  )
}
