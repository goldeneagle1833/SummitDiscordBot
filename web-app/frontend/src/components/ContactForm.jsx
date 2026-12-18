import { useState } from 'react'
import { sendContactMessage } from '@/api/contact'

const TOPICS = ['Store order', 'Website', 'Ranked games', 'Events / partnerships', 'Other']

const inputCls =
  'w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm text-text-primary placeholder:text-text-muted/50 focus:outline-none focus:border-secondary'

export default function ContactForm() {
  const [topic, setTopic] = useState('Store order')
  const [email, setEmail] = useState('')
  const [orderNumber, setOrderNumber] = useState('')
  const [subject, setSubject] = useState('')
  const [message, setMessage] = useState('')
  const [website, setWebsite] = useState('') // hidden; only bots fill it in
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [sent, setSent] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const order = topic === 'Store order' && orderNumber.trim() ? `Order: ${orderNumber.trim()}\n\n` : ''
      await sendContactMessage({
        email: email.trim(),
        title: `${topic}: ${subject.trim()}`.slice(0, 200),
        description: `${order}${message.trim()}`.slice(0, 2000),
        website,
      })
      setSent(true)
    } catch (err) {
      setError(err.message || 'Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  if (sent) {
    return (
      <section className="bg-bg-surface border border-border rounded-soft p-6 text-center space-y-2">
        <h2 className="text-lg font-semibold text-text">Thanks, your message is in</h2>
        <p className="text-sm text-text-muted">We&apos;ll write back to {email.trim()}.</p>
        <button
          onClick={() => { setSent(false); setSubject(''); setMessage(''); setOrderNumber('') }}
          className="text-sm text-primary hover:underline"
        >
          Send another message
        </button>
      </section>
    )
  }

  return (
    <form onSubmit={submit} className="bg-bg-surface border border-border rounded-soft p-5 space-y-4" aria-label="Contact form">
      <div>
        <h2 className="text-base font-semibold text-text">Send us a message</h2>
        <p className="text-sm text-text-muted">Not on Discord? Write to us here and we&apos;ll answer by email.</p>
      </div>

      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Topic">
        {TOPICS.map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTopic(t)}
            aria-pressed={topic === t}
            className={`rounded-full border px-3 py-1 text-xs transition-colors ${
              topic === t ? 'border-secondary bg-secondary text-black' : 'border-border text-text-muted hover:text-text'}`}
          >
            {t}
          </button>
        ))}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block">
          <span className="block text-xs font-medium text-text-muted mb-1">Your email <span className="text-red-400">*</span></span>
          <input type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com" className={inputCls} autoComplete="email" />
        </label>
        {topic === 'Store order' && (
          <label className="block">
            <span className="block text-xs font-medium text-text-muted mb-1">Order number</span>
            <input maxLength={40} value={orderNumber} onChange={(e) => setOrderNumber(e.target.value)}
              placeholder="SUM-..." className={inputCls} />
          </label>
        )}
      </div>

      <label className="block">
        <span className="block text-xs font-medium text-text-muted mb-1">Subject <span className="text-red-400">*</span></span>
        <input required maxLength={150} value={subject} onChange={(e) => setSubject(e.target.value)} className={inputCls} />
      </label>
      <label className="block">
        <span className="block text-xs font-medium text-text-muted mb-1">Message <span className="text-red-400">*</span></span>
        <textarea required maxLength={1900} rows={5} value={message} onChange={(e) => setMessage(e.target.value)}
          className={`${inputCls} resize-y`} />
      </label>

      {/* Spam trap: hidden from people, filled in by bots */}
      <div className="hidden" aria-hidden="true">
        <label>Website<input tabIndex={-1} autoComplete="off" value={website} onChange={(e) => setWebsite(e.target.value)} /></label>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy}
          className="rounded bg-secondary px-4 py-2 text-sm font-medium text-black hover:bg-secondary/80 disabled:opacity-50">
          {busy ? 'Sending…' : 'Send message'}
        </button>
        {error && <span className="text-sm text-accent-red">{error}</span>}
      </div>
    </form>
  )
}
