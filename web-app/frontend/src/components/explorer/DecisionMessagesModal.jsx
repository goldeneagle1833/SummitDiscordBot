import { useEffect, useState } from 'react'
import { getDecisionMessages, saveDecisionMessages } from '@/api/explorerApplications'

const MAX_BODY = 1900

const TABS = [
  { value: 'approved', label: 'Approved' },
  { value: 'rejected', label: 'Rejected' },
]

const SAMPLE = {
  first_name: 'Ruben',
  store: 'Waterloo Games',
  at_store: ' at Waterloo Games',
  link: 'https://sorcererssummit.com/explorer-series/host',
}

// Same swap the server does, for the preview.
export function fillPlaceholders(text) {
  return (text || '').replace(/\{(\w+)\}/g, (match, key) => SAMPLE[key] ?? match)
}

const inputClass =
  'w-full bg-bg-surface border border-border rounded px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-secondary'

/**
 * Explorer admins edit what applicants get when decisions are published.
 * One message per decision; it goes out as a Discord DM and an email.
 */
export default function DecisionMessagesModal({ onClose }) {
  const [messages, setMessages] = useState(null)
  const [defaults, setDefaults] = useState(null)
  const [tab, setTab] = useState('approved')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    getDecisionMessages()
      .then((data) => {
        setMessages(data.messages)
        setDefaults(data.defaults)
      })
      .catch((err) => setError(err.message || 'Could not load the messages'))
  }, [])

  const current = messages?.[tab]

  const update = (field, value) => {
    setSaved(false)
    setMessages((m) => ({ ...m, [tab]: { ...m[tab], [field]: value } }))
  }

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const data = await saveDecisionMessages(messages)
      setMessages(data.messages)
      setSaved(true)
    } catch (err) {
      setError(err.message || 'Saving failed')
    }
    setBusy(false)
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4">
      <form
        role="dialog"
        aria-label="Decision messages"
        onSubmit={save}
        className="bg-bg-base border border-border rounded-lg w-full max-w-2xl max-h-[90vh] overflow-y-auto p-5 space-y-4"
      >
        <div>
          <h2 className="text-lg font-display text-secondary">Decision messages</h2>
          <p className="text-sm text-text-muted">
            When you press Publish, each applicant gets this message as a Discord DM and an email
            to the address on their application.
          </p>
        </div>

        <div className="flex gap-2" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.value}
              type="button"
              role="tab"
              aria-selected={tab === t.value}
              onClick={() => setTab(t.value)}
              className={`px-3 py-1.5 text-sm rounded border ${
                tab === t.value
                  ? 'bg-secondary text-black border-secondary font-medium'
                  : 'bg-bg-elevated border-border text-text-primary hover:border-secondary'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {!messages && !error && <p className="text-sm text-text-muted">Loading…</p>}

        {current && (
          <div className="space-y-3">
            <label className="block space-y-1">
              <span className="block text-sm text-text-primary">Subject (email subject line)</span>
              <input
                value={current.subject}
                onChange={(e) => update('subject', e.target.value)}
                maxLength={200}
                aria-label="Subject"
                className={inputClass}
              />
            </label>
            <label className="block space-y-1">
              <span className="block text-sm text-text-primary">Message</span>
              <textarea
                value={current.body}
                onChange={(e) => update('body', e.target.value)}
                rows={9}
                aria-label="Message"
                className={inputClass}
              />
              <span
                className={`block text-xs text-right ${
                  current.body.length > MAX_BODY ? 'text-accent-red' : 'text-text-muted'
                }`}
              >
                {current.body.length}/{MAX_BODY}
              </span>
            </label>
            <p className="text-xs text-text-muted">
              You can use <code className="text-secondary">{'{first_name}'}</code>,{' '}
              <code className="text-secondary">{'{store}'}</code> and{' '}
              <code className="text-secondary">{'{link}'}</code> (their application page). They are
              filled in for each applicant.
            </p>
            <div className="space-y-1">
              <span className="block text-xs uppercase tracking-wide text-text-muted">Preview</span>
              <div className="rounded border border-border bg-bg-surface p-3 text-sm space-y-2">
                <p className="font-medium text-text-primary break-words">
                  {fillPlaceholders(current.subject)}
                </p>
                <p className="whitespace-pre-wrap break-words text-text-muted">
                  {fillPlaceholders(current.body)}
                </p>
              </div>
            </div>
            {defaults?.[tab] && (
              <button
                type="button"
                onClick={() => {
                  setSaved(false)
                  setMessages((m) => ({ ...m, [tab]: { ...defaults[tab] } }))
                }}
                className="text-xs text-text-muted underline hover:text-secondary"
              >
                Reset this message to the default
              </button>
            )}
          </div>
        )}

        {error && <p className="text-xs text-accent-red">{error}</p>}
        {saved && <p role="status" className="text-xs text-accent-green">Saved.</p>}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="px-4 py-2 text-sm bg-bg-elevated border border-border rounded hover:border-secondary disabled:opacity-40"
          >
            Close
          </button>
          <button
            type="submit"
            disabled={!messages || busy}
            className="px-4 py-2 text-sm bg-secondary text-black font-medium rounded hover:opacity-90 disabled:opacity-40"
          >
            {busy ? 'Saving…' : 'Save messages'}
          </button>
        </div>
      </form>
    </div>
  )
}
