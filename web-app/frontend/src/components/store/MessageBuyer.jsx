import { useEffect, useState } from 'react'
import { adminGetOrderMessages, adminMessageBuyer } from '@/api/store'
import Spinner from '@/components/ui/Spinner'

const inputCls =
  'w-full rounded border border-border bg-bg-surface px-3 py-2 text-sm focus:outline-none focus:border-primary'

function firstName(order) {
  const name = (order.ship_name || order.username || '').trim()
  return name ? name.split(/\s+/)[0].replace(/^./, (c) => c.toUpperCase()) : 'there'
}

// Ready-made order updates. Each fills the subject and message, which can
// then be edited before sending.
export const MESSAGE_TEMPLATES = [
  {
    id: 'update',
    label: 'Order update',
    subject: (o) => `Update on order ${o.order_number}`,
    body: (o) => `Hi ${firstName(o)},\n\nQuick update on your order ${o.order_number}: \n\nThanks for your order!`,
  },
  {
    id: 'delay',
    label: 'Running late',
    subject: (o) => `Order ${o.order_number} is running a little late`,
    body: (o) => `Hi ${firstName(o)},\n\nYour order ${o.order_number} is taking a little longer than expected to ship. We expect it to go out by ___.\n\nSorry for the wait, and thanks for your patience!`,
  },
  {
    id: 'shipped',
    label: 'Shipped',
    subject: (o) => `Order ${o.order_number} is on the way`,
    body: (o) => `Hi ${firstName(o)},\n\nYour order ${o.order_number} has shipped.`
      + (o.tracking_number ? `\n\n${o.tracking_carrier || 'Tracking'}: ${o.tracking_number}` : '')
      + '\n\nThanks for your order!',
  },
  {
    id: 'arrived',
    label: 'Did it arrive?',
    subject: (o) => `Did order ${o.order_number} arrive OK?`,
    body: (o) => `Hi ${firstName(o)},\n\nJust checking that your order ${o.order_number} arrived OK. If anything is wrong or missing, let us know and we'll make it right.\n\nThanks again!`,
  },
  {
    id: 'address',
    label: 'Check address',
    subject: (o) => `Please check the address for order ${o.order_number}`,
    body: (o) => `Hi ${firstName(o)},\n\nBefore we ship order ${o.order_number}, can you confirm your address?\n\n${[
      o.ship_name, o.ship_line1, o.ship_line2,
      [o.ship_city, o.ship_state, o.ship_postal].filter(Boolean).join(' '),
    ].filter(Boolean).join('\n')}\n\nThanks!`,
  },
  { id: 'custom', label: 'Blank', subject: () => '', body: () => '' },
]

const CHANNEL_LABEL = { email: 'Email', discord_dm: 'Discord' }

function formatWhen(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso
    : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

function resultText(r) {
  const parts = []
  if (r.email === 'sent') parts.push('Email sent')
  if (r.email === 'failed') parts.push('Email failed, it will retry')
  if (r.email === 'no_email') parts.push('No email on this order')
  if (r.email === 'not_configured') parts.push('Email is not set up on the server')
  if (r.site === 'sent') parts.push('posted to their website notifications')
  if (r.discord === 'queued') parts.push('Discord DM on its way')
  const text = parts.join(', ')
  return text ? text.charAt(0).toUpperCase() + text.slice(1) + '.' : 'Nothing was sent.'
}

export default function MessageBuyer({ order, onClose }) {
  const [info, setInfo] = useState(null)
  const [template, setTemplate] = useState('update')
  const [subject, setSubject] = useState(() => MESSAGE_TEMPLATES[0].subject(order))
  const [body, setBody] = useState(() => MESSAGE_TEMPLATES[0].body(order))
  const [sendEmail, setSendEmail] = useState(true)
  const [sendInApp, setSendInApp] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [done, setDone] = useState(null)
  const [openMsg, setOpenMsg] = useState(null)

  useEffect(() => {
    let live = true
    adminGetOrderMessages(order.id)
      .then((d) => {
        if (!live) return
        setInfo(d)
        if (!d.email || !d.email_configured) setSendEmail(false)
      })
      .catch((e) => live && setError(e.message))
    return () => { live = false }
  }, [order.id])

  const pickTemplate = (id) => {
    const t = MESSAGE_TEMPLATES.find((x) => x.id === id)
    setTemplate(id)
    setSubject(t.subject(order))
    setBody(t.body(order))
    setDone(null)
  }

  const canEmail = !!(info?.email && info?.email_configured)
  const nothingPicked = !sendEmail && !sendInApp

  const send = async () => {
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      const r = await adminMessageBuyer(order.id, { subject, body, email: sendEmail, in_app: sendInApp })
      setDone(resultText(r.result))
      setInfo((i) => ({ ...i, messages: r.messages }))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-lg border border-border bg-bg-base p-3 space-y-3" aria-label="Message buyer">
      <div className="flex items-center justify-between gap-2">
        <h4 className="font-semibold text-text">Message buyer</h4>
        <button onClick={onClose} className="text-xs text-text-muted hover:text-text">Close</button>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {MESSAGE_TEMPLATES.map((t) => (
          <button
            key={t.id}
            onClick={() => pickTemplate(t.id)}
            className={`rounded-full border px-3 py-1 text-xs transition-colors ${
              template === t.id ? 'border-primary bg-primary/15 text-primary' : 'border-border text-text-muted hover:text-text'}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <label className="block">
        <span className="block text-xs text-text-muted mb-1">Subject</span>
        <input className={inputCls} value={subject} maxLength={150} onChange={(e) => setSubject(e.target.value)} />
      </label>
      <label className="block">
        <span className="block text-xs text-text-muted mb-1">Message</span>
        <textarea className={`${inputCls} min-h-[160px]`} value={body} maxLength={5000} onChange={(e) => setBody(e.target.value)} />
      </label>

      <div className="space-y-1.5">
        <label className={`flex items-start gap-2 ${canEmail ? 'cursor-pointer' : 'opacity-60'}`}>
          <input type="checkbox" className="mt-0.5 h-4 w-4 accent-primary" checked={sendEmail} disabled={!canEmail}
            onChange={(e) => setSendEmail(e.target.checked)} />
          <span>
            Email from the store
            <span className="block text-xs text-text-muted">
              {!info ? 'Checking…'
                : !info.email ? 'No email on this order'
                  : !info.email_configured ? 'Email is not set up on the server'
                    : `To ${info.email}`}
            </span>
          </span>
        </label>
        <label className="flex items-start gap-2 cursor-pointer">
          <input type="checkbox" className="mt-0.5 h-4 w-4 accent-primary" checked={sendInApp}
            onChange={(e) => setSendInApp(e.target.checked)} />
          <span>
            Website message
            <span className="block text-xs text-text-muted">
              Shows in their notifications on the site{info?.discord_buyer ? ', plus a Discord DM from Summit Bot' : ''}
            </span>
          </span>
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button
          onClick={send}
          disabled={busy || nothingPicked || !subject.trim() || !body.trim()}
          className="rounded bg-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          {busy ? 'Sending…' : 'Send'}
        </button>
        {done && <span className="text-sm text-accent-green">{done}</span>}
        {error && <span className="text-sm text-accent-red">{error}</span>}
      </div>

      <div className="border-t border-border pt-2">
        <div className="text-xs font-semibold text-text-muted mb-1">Sent to this buyer</div>
        {!info ? <Spinner className="py-1" /> : info.messages?.length ? (
          <ul className="space-y-1">
            {info.messages.map((m) => (
              <li key={m.id} className="text-xs">
                <button onClick={() => setOpenMsg(openMsg === m.id ? null : m.id)} className="w-full text-left flex flex-wrap gap-x-2 hover:text-text">
                  <span className="text-text-muted">{formatWhen(m.created_at)}</span>
                  <span className="text-brand-sky">{CHANNEL_LABEL[m.channel] || m.channel}</span>
                  <span className="text-text">{m.subject}</span>
                  {m.status !== 'sent' && (
                    <span className={m.status === 'failed' ? 'text-accent-red' : 'text-text-muted'}>
                      ({m.status === 'pending' ? 'sending' : m.status})
                    </span>
                  )}
                </button>
                {openMsg === m.id && (
                  <pre className="mt-1 whitespace-pre-wrap font-sans text-text-muted bg-bg-raised rounded p-2">{m.body}</pre>
                )}
              </li>
            ))}
          </ul>
        ) : <p className="text-xs text-text-muted">Nothing yet.</p>}
      </div>
    </div>
  )
}
