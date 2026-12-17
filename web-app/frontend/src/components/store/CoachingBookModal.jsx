import { useEffect, useMemo, useState } from 'react'
import { getCoachingListing } from '@/api/coaching'
import { createCheckout, formatMoney } from '@/api/store'
import Avatar from '@/components/ui/Avatar'
import Spinner from '@/components/ui/Spinner'

const NOTE_MAX = 1500

// A coach can be picked when they offer every option the buyer ticked
const coachOffers = (coach, optionIds) =>
  coach.option_ids == null || optionIds.every((id) => coach.option_ids.includes(id))

/**
 * Book coaching: tick one or more options, pick an approved coach, add a note,
 * then pay through the normal Summit Store checkout (Stripe).
 */
export default function CoachingBookModal({ product, onClose }) {
  const [listing, setListing] = useState(null)
  const [error, setError] = useState(null)
  const [picked, setPicked] = useState([])
  const [coachId, setCoachId] = useState(null)
  const [note, setNote] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    getCoachingListing(product.id).then(setListing).catch((e) => setError(e.message))
  }, [product.id])

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape' && !submitting) onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose, submitting])

  const options = listing?.options || []
  const coaches = listing?.coaches || []
  const available = useMemo(() => coaches.filter((c) => coachOffers(c, picked)), [coaches, picked])
  const coach = available.find((c) => c.id === coachId) || null
  const total = (listing?.product.base_price_cents || 0) +
    options.filter((o) => picked.includes(o.id)).reduce((n, o) => n + o.price_cents, 0)

  // Unticking or ticking options can rule out the coach picked earlier
  useEffect(() => {
    if (coachId != null && !available.some((c) => c.id === coachId)) setCoachId(null)
  }, [available, coachId])

  const toggle = (id) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]))

  const book = async () => {
    setSubmitting(true)
    setError(null)
    try {
      const { checkout_url } = await createCheckout({
        items: [{ product_id: product.id, quantity: 1, option_ids: picked, coach_id: coachId, note: note.trim() }],
      })
      window.location.assign(checkout_url)
    } catch (e) {
      setError(e.message)
      setSubmitting(false)
    }
  }

  const ready = picked.length > 0 && coach != null

  return (
    <div className="fixed inset-0 z-[1100] flex items-end sm:items-center justify-center bg-black/60" onClick={() => !submitting && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Book ${product.name}`}
        className="bg-bg-surface border border-border rounded-t-xl sm:rounded-lg w-full sm:max-w-2xl max-h-[92vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 px-5 pt-5 pb-3 border-b border-border">
          <div>
            <h2 className="text-xl font-display text-secondary">{product.name}</h2>
            <p className="text-sm text-text-muted">Pick what you want, then your coach.</p>
          </div>
          <button type="button" onClick={onClose} disabled={submitting} aria-label="Close" className="text-text-muted hover:text-text p-1">
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M5 5l10 10M15 5L5 15" /></svg>
          </button>
        </div>

        <div className="overflow-y-auto px-5 py-4 space-y-6">
          {!listing && !error && <Spinner className="py-10" />}
          {listing && (
            <>
              <section>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted mb-2">1. What's included</h3>
                {options.length === 0 ? (
                  <p className="text-sm text-text-muted">No coaching options are set up yet.</p>
                ) : (
                  <div className="grid gap-2 sm:grid-cols-2">
                    {options.map((o) => {
                      const on = picked.includes(o.id)
                      return (
                        <label
                          key={o.id}
                          className={`flex items-start gap-3 rounded-lg border p-3 cursor-pointer transition-colors ${
                            on ? 'border-secondary bg-secondary/10' : 'border-border hover:border-secondary/50'
                          }`}
                        >
                          <input type="checkbox" className="mt-1 h-4 w-4 accent-secondary" checked={on} onChange={() => toggle(o.id)} />
                          <span className="flex-1 min-w-0">
                            <span className="flex items-baseline justify-between gap-2">
                              <span className="font-medium text-text-primary">{o.name}</span>
                              <span className="text-secondary font-semibold whitespace-nowrap">{formatMoney(o.price_cents)}</span>
                            </span>
                            {o.description && <span className="block text-xs text-text-muted mt-0.5">{o.description}</span>}
                          </span>
                        </label>
                      )
                    })}
                  </div>
                )}
              </section>

              <section>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted mb-2">2. Your coach</h3>
                {coaches.length === 0 ? (
                  <p className="text-sm text-text-muted">No coaches are taking sessions right now.</p>
                ) : (
                  <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Coach">
                    {coaches.map((c) => {
                      const offers = coachOffers(c, picked)
                      const on = c.id === coachId
                      return (
                        <button
                          key={c.id}
                          type="button"
                          role="radio"
                          aria-checked={on}
                          disabled={!offers}
                          onClick={() => setCoachId(c.id)}
                          className={`flex items-start gap-3 rounded-lg border p-3 text-left transition-colors ${
                            on ? 'border-secondary bg-secondary/10'
                              : offers ? 'border-border hover:border-secondary/50' : 'border-border opacity-40 cursor-not-allowed'
                          }`}
                        >
                          <Avatar src={c.picture} alt="" size="md" />
                          <span className="min-w-0 flex-1">
                            <span className="block font-medium text-text-primary">{c.display_name}</span>
                            {c.bio && <span className="block text-xs text-text-muted mt-0.5 line-clamp-3">{c.bio}</span>}
                            {!offers && <span className="block text-xs text-text-muted mt-0.5">Doesn't offer everything you picked</span>}
                          </span>
                          <span className={`mt-1 h-4 w-4 shrink-0 rounded-full border-2 ${on ? 'border-secondary bg-secondary' : 'border-border'}`} aria-hidden="true" />
                        </button>
                      )
                    })}
                  </div>
                )}
              </section>

              <section>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted mb-2">3. What do you want help with?</h3>
                <textarea
                  value={note}
                  maxLength={NOTE_MAX}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="Your deck link, the matchups you struggle with, replays to look at, times that suit you..."
                  aria-label="What do you want help with"
                  className="w-full min-h-24 rounded border border-border bg-bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary"
                />
                <p className="text-xs text-text-muted mt-1">
                  After you pay, Summit Bot opens a private Discord channel for you and your coach to plan the session.
                </p>
              </section>
            </>
          )}
          {error && <p className="text-sm text-accent-red">{error}</p>}
        </div>

        <div className="flex items-center justify-between gap-3 px-5 py-4 border-t border-border bg-bg-elevated/60 rounded-b-lg">
          <div>
            <span className="block text-xs text-text-muted">Total</span>
            <span className="text-xl font-semibold text-secondary">{formatMoney(total)}</span>
          </div>
          <button
            type="button"
            onClick={book}
            disabled={!ready || submitting}
            className="bg-primary hover:bg-primary-dark text-white font-medium px-5 py-2.5 rounded-lg transition-colors disabled:opacity-50"
          >
            {submitting ? 'Opening payment...' : !picked.length ? 'Pick an option' : !coach ? 'Pick a coach' : 'Continue to payment'}
          </button>
        </div>
      </div>
    </div>
  )
}
