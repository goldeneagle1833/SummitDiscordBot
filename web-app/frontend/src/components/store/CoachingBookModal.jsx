import { useEffect, useMemo, useState } from 'react'
import { getCoachingListing } from '@/api/coaching'
import { createCheckout, formatMoney } from '@/api/store'
import Avatar from '@/components/ui/Avatar'
import Spinner from '@/components/ui/Spinner'
import { ratingLabel, serviceSummary } from './coachingLabels'

const NOTE_MAX = 1500

// The option ids a coach offers (server sends `offers`; older replies used option_ids)
const offersOf = (coach, options) =>
  coach.offers || (coach.option_ids == null ? options.map((o) => o.id) : coach.option_ids)
const bookable = (coach) => !coach.state || coach.state === 'open'
const STATE_NOTE = { paused: 'Not taking bookings right now', full: 'Fully booked right now' }

/**
 * Book coaching: pick an approved coach, tick one or more of that coach's services, add a note,
 * then pay through the normal Summit Store checkout (Stripe).
 */
export default function CoachingBookModal({ product, initialCoachId = null, onClose = () => {}, inline = false }) {
  const [listing, setListing] = useState(null)
  const [error, setError] = useState(null)
  const [picked, setPicked] = useState([])
  const [coachId, setCoachId] = useState(null)
  const [note, setNote] = useState('')
  const [answers, setAnswers] = useState({}) // question text (lower case) -> answer
  const [tag, setTag] = useState(null)
  const [avatar, setAvatar] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    getCoachingListing(product.id)
      .then((l) => {
        setListing(l)
        // Opened from a coach's profile: start with that coach picked
        if (initialCoachId != null && (l.coaches || []).some((c) => c.id === initialCoachId && bookable(c))) {
          setCoachId(initialCoachId)
        }
      })
      .catch((e) => setError(e.message))
  }, [product.id, initialCoachId])

  useEffect(() => {
    if (inline) return undefined
    const handler = (e) => { if (e.key === 'Escape' && !submitting) onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose, submitting, inline])

  const options = listing?.options || []
  const coaches = listing?.coaches || []
  const coach = coaches.find((c) => c.id === coachId) || null
  const coachOptions = useMemo(() => {
    if (!coach) return []
    const ids = offersOf(coach, options)
    return options.filter((o) => ids.includes(o.id))
  }, [coach, options])
  const allTags = useMemo(() => [...new Set(coaches.flatMap((c) => c.tags || []))], [coaches])
  const shownCoaches = tag ? coaches.filter((c) => (c.tags || []).includes(tag)) : coaches
  // The picked services' questions, each needing an answer
  // (the same question on two picked services is asked once)
  const questions = coachOptions
    .filter((o) => picked.includes(o.id))
    .flatMap((o) => (o.questions || []).map((q, i) => ({ key: `${o.id}:${i}`, option: o.name, question: q, id: q.trim().toLowerCase() })))
  const asked = []
  for (const q of questions) {
    const seen = asked.find((a) => a.id === q.id)
    if (seen) seen.options.push(q.option)
    else asked.push({ id: q.id, question: q.question, options: [q.option] })
  }
  // Services limited to some Avatars: the buyer's Avatar must fit every one
  const limitedPicks = coachOptions.filter((o) => picked.includes(o.id) && o.avatars?.length)
  const allowedAvatars = limitedPicks.reduce(
    (acc, o) => (acc === null ? [...o.avatars] : acc.filter((a) => o.avatars.some((b) => b.toLowerCase() === a.toLowerCase()))),
    null,
  )
  const avatarOk = allowedAvatars === null || allowedAvatars.some((a) => a === avatar)
  const unanswered = asked.filter((q) => !(answers[q.id] || '').trim()).length + (avatarOk ? 0 : 1)
  const total = (listing?.product.base_price_cents || 0) +
    coachOptions.filter((o) => picked.includes(o.id)).reduce((n, o) => n + o.price_cents, 0)

  // Switching coach drops services the new coach doesn't offer
  const pickCoach = (id) => {
    setCoachId(id)
    const c = coaches.find((x) => x.id === id)
    const ids = c ? offersOf(c, options) : []
    setPicked((p) => p.filter((x) => ids.includes(x)))
  }

  const toggle = (id) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]))

  const book = async () => {
    setSubmitting(true)
    setError(null)
    try {
      const { checkout_url } = await createCheckout({
        items: [{
          product_id: product.id, quantity: 1, option_ids: picked, coach_id: coachId, note: note.trim(),
          answers: {
            ...Object.fromEntries(questions.map((q) => [q.key, (answers[q.id] || '').trim()])),
            ...(allowedAvatars !== null ? { avatar } : {}),
          },
        }],
      })
      window.location.assign(checkout_url)
    } catch (e) {
      setError(e.message)
      setSubmitting(false)
    }
  }

  const ready = coach != null && bookable(coach) && picked.length > 0 && unanswered === 0

  const content = (
    <>
          {!listing && !error && <Spinner className="py-10" />}
          {listing && (
            <>
              <section>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted mb-2">1. Pick your coach</h3>
                {coaches.length === 0 ? (
                  <p className="text-sm text-text-muted">No coaches are taking sessions right now.</p>
                ) : (
                  <>
                  {allTags.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 mb-3" aria-label="Filter coaches">
                      {[null, ...allTags].map((t) => (
                        <button
                          key={t || 'all'}
                          type="button"
                          aria-pressed={tag === t}
                          onClick={() => setTag(t)}
                          className={`text-xs px-2.5 py-1 rounded-full border transition-colors ${tag === t ? 'border-secondary bg-secondary/15 text-secondary' : 'border-border text-text-muted hover:border-secondary/50'}`}
                        >
                          {t || 'All'}
                        </button>
                      ))}
                    </div>
                  )}
                  <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Coach">
                    {shownCoaches.map((c) => {
                      const on = c.id === coachId
                      const open = bookable(c)
                      return (
                        <div
                          key={c.id}
                          className={`rounded-lg border transition-colors ${
                            on ? 'border-secondary bg-secondary/10' : open ? 'border-border hover:border-secondary/50' : 'border-border opacity-50'
                          }`}
                        >
                          <button
                            type="button"
                            role="radio"
                            aria-checked={on}
                            disabled={!open}
                            onClick={() => pickCoach(c.id)}
                            className="flex w-full items-start gap-3 p-3 pb-1 text-left disabled:cursor-not-allowed"
                          >
                            <Avatar src={c.picture} alt="" size="md" />
                            <span className="min-w-0 flex-1">
                              <span className="flex flex-wrap items-baseline gap-x-2">
                                <span className="font-medium text-text-primary">{c.display_name}</span>
                                {ratingLabel(c.rating) && <span className="text-xs text-secondary">{ratingLabel(c.rating)}</span>}
                              </span>
                              {c.bio && <span className="block text-xs text-text-muted mt-0.5 line-clamp-3">{c.bio}</span>}
                              {(c.availability || c.timezone) && (
                                <span className="block text-xs text-text-muted mt-1">
                                  <span className="text-text-primary/80">Free:</span> {c.availability}{c.availability && c.timezone ? ' · ' : ''}{c.timezone}
                                </span>
                              )}
                              {c.tags?.length > 0 && (
                                <span className="flex flex-wrap gap-1 mt-1">
                                  {c.tags.map((t) => <span key={t} className="text-[11px] px-1.5 py-0.5 rounded bg-bg-elevated text-text-muted">{t}</span>)}
                                </span>
                              )}
                              {!open && <span className="block text-xs text-accent-red mt-1">{STATE_NOTE[c.state] || 'Not taking bookings'}</span>}
                            </span>
                            <span className={`mt-1 h-4 w-4 shrink-0 rounded-full border-2 ${on ? 'border-secondary bg-secondary' : 'border-border'}`} aria-hidden="true" />
                          </button>
                          {c.user_id && (
                            <a
                              href={`/player/${c.user_id}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="ml-[3.75rem] mb-2 inline-block text-xs text-primary hover:underline"
                              aria-label={`View ${c.display_name}'s Summit profile`}
                            >
                              View Summit profile &#8599;
                            </a>
                          )}
                        </div>
                      )
                    })}
                  </div>
                  </>
                )}
              </section>

              <section>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted mb-2">2. {coach ? `${coach.display_name}'s services` : 'Services'}</h3>
                {!coach ? (
                  <p className="text-sm text-text-muted">Pick a coach to see what they offer.</p>
                ) : coachOptions.length === 0 ? (
                  <p className="text-sm text-text-muted">{coach.display_name} hasn't listed any services yet.</p>
                ) : (
                  <div className="grid gap-2 sm:grid-cols-2">
                    {coachOptions.map((o) => {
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
                            {serviceSummary(o) && <span className="block text-xs text-secondary/80 mt-0.5">{serviceSummary(o)}</span>}
                            {o.description && <span className="block text-xs text-text-muted mt-0.5">{o.description}</span>}
                            {o.avatars?.length > 0 && (
                              <span className="block text-xs text-text-muted mt-0.5">Only for: {o.avatars.join(', ')}</span>
                            )}
                          </span>
                        </label>
                      )
                    })}
                  </div>
                )}
              </section>

              <section>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-text-muted mb-2">3. What do you want help with?</h3>
                {allowedAvatars !== null && (
                  allowedAvatars.length === 0 ? (
                    <p className="text-sm text-accent-red mb-3">
                      {limitedPicks.map((o) => o.name).join(' and ')} take different Avatars. Book them separately.
                    </p>
                  ) : (
                    <label className="block text-sm mb-3">
                      <span className="text-text-primary">Your Avatar</span>
                      <span className="text-xs text-text-muted"> ({limitedPicks.map((o) => o.name).join(', ')} only takes these)</span>
                      <select
                        className="mt-1 w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary"
                        value={allowedAvatars.includes(avatar) ? avatar : ''}
                        onChange={(e) => setAvatar(e.target.value)}
                        aria-label="Your Avatar"
                      >
                        <option value="">Pick your Avatar</option>
                        {allowedAvatars.map((a) => <option key={a} value={a}>{a}</option>)}
                      </select>
                    </label>
                  )
                )}
                {asked.length > 0 && (
                  <div className="space-y-3 mb-3">
                    {asked.map((q) => (
                      <label key={q.id} className="block text-sm">
                        <span className="text-text-primary">{q.question}</span>
                        <span className="text-xs text-text-muted"> ({q.options.join(', ')})</span>
                        <input
                          className="mt-1 w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary"
                          value={answers[q.id] || ''}
                          maxLength={1000}
                          onChange={(e) => setAnswers((a) => ({ ...a, [q.id]: e.target.value }))}
                          aria-label={q.question}
                        />
                      </label>
                    ))}
                  </div>
                )}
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
    </>
  )
  const payBar = (
    <>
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
            {submitting ? 'Opening payment...' : !coach ? 'Pick a coach' : !picked.length ? 'Pick a service' : !avatarOk ? 'Pick your Avatar' : unanswered ? 'Answer the questions' : 'Continue to payment'}
          </button>
    </>
  )

  // On the store's Coaching tab: the same steps right on the page
  if (inline) {
    return (
      <section aria-label={`Book ${product.name}`} className="max-w-3xl">
        <div className="space-y-6">{content}</div>
        <div className="sticky bottom-0 z-10 mt-6 flex items-center justify-between gap-3 rounded-lg border border-border bg-bg-elevated/95 backdrop-blur px-5 py-4">
          {payBar}
        </div>
      </section>
    )
  }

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
            <p className="text-sm text-text-muted">Pick your coach, then what you want from them.</p>
          </div>
          <button type="button" onClick={onClose} disabled={submitting} aria-label="Close" className="text-text-muted hover:text-text p-1">
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M5 5l10 10M15 5L5 15" /></svg>
          </button>
        </div>

        <div className="overflow-y-auto px-5 py-4 space-y-6">
          {content}
        </div>

        <div className="flex items-center justify-between gap-3 px-5 py-4 border-t border-border bg-bg-elevated/60 rounded-b-lg">
          {payBar}
        </div>
      </div>
    </div>
  )
}
