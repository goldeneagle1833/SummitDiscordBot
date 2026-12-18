import { useEffect, useState } from 'react'
import { getBroadcastGroups, sendBroadcast } from '@/api/explorerApplications'
import { fillPlaceholders } from './DecisionMessagesModal'

const MAX_BODY = 1900
const CONFIRM_WORD = 'send'

const inputClass =
  'w-full bg-bg-surface border border-border rounded px-3 py-2 text-sm text-text-primary focus:outline-none focus:border-secondary'

const plural = (n, word) => (word === 'person'
  ? `${n} ${n === 1 ? 'person' : 'people'}`
  : `${n} ${word}${n === 1 ? '' : 's'}`)

/**
 * Send one message (timelines, reminders) to a group of applicants by
 * Discord DM, email and site notification.
 */
export default function MessageApplicantsModal({ onClose }) {
  const [groups, setGroups] = useState(null)
  const [sentLog, setSentLog] = useState([])
  const [audience, setAudience] = useState('approved')
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)

  const load = () =>
    getBroadcastGroups()
      .then((data) => { setGroups(data.groups || []); setSentLog(data.sent || []) })
      .catch((err) => setError(err.message || 'Could not load the groups'))

  useEffect(() => { load() }, [])

  const group = groups?.find((g) => g.value === audience)
  const ready = subject.trim() && body.trim() && body.length <= MAX_BODY && group?.people > 0
  const confirmed = typed.trim().toLowerCase() === CONFIRM_WORD

  const submit = async (e) => {
    e.preventDefault()
    if (!ready || !confirmed) return
    setBusy(true)
    setError(null)
    try {
      const data = await sendBroadcast({ audience, subject: subject.trim(), body: body.trim(), confirm: typed.trim() })
      setResult(data.sent)
      setSubject('')
      setBody('')
      setTyped('')
      load()
    } catch (err) {
      setError(err.message || 'Sending failed')
    }
    setBusy(false)
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4">
      <form
        role="dialog"
        aria-label="Message applicants"
        onSubmit={submit}
        className="bg-bg-base border border-border rounded-lg w-full max-w-2xl max-h-[90vh] overflow-y-auto p-5 space-y-4"
      >
        <div>
          <h2 className="text-lg font-display text-secondary">Message applicants</h2>
          <p className="text-sm text-text-muted">
            Send timelines or reminders. Each person gets it once as a Discord DM, an email and a
            site notification. Groups go by what applicants have been told, so unpublished
            decisions stay private.
          </p>
        </div>

        {result && (
          <div role="status" className="text-sm rounded p-3 border bg-accent-green/10 border-accent-green/30 text-accent-green">
            Sent to {plural(result.people, 'person')}: {plural(result.dms, 'Discord DM')} queued,{' '}
            {plural(result.emails, 'email')}, {plural(result.site, 'site notification')}.
          </div>
        )}

        <label className="block space-y-1">
          <span className="block text-sm text-text-primary">Send to</span>
          <select
            value={audience}
            onChange={(e) => setAudience(e.target.value)}
            aria-label="Send to"
            className={inputClass}
          >
            {(groups || []).map((g) => (
              <option key={g.value} value={g.value}>{g.label} ({g.people})</option>
            ))}
          </select>
          {group && (
            <span className="block text-xs text-text-muted">
              {plural(group.people, 'person')}: {plural(group.dms, 'Discord DM')}, {plural(group.emails, 'email')}
            </span>
          )}
        </label>

        <label className="block space-y-1">
          <span className="block text-sm text-text-primary">Subject (email subject line)</span>
          <input value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={200} aria-label="Subject" className={inputClass} />
        </label>
        <label className="block space-y-1">
          <span className="block text-sm text-text-primary">Message</span>
          <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={8} aria-label="Message" className={inputClass} />
          <span className={`block text-xs text-right ${body.length > MAX_BODY ? 'text-accent-red' : 'text-text-muted'}`}>
            {body.length}/{MAX_BODY}
          </span>
        </label>
        <p className="text-xs text-text-muted">
          You can use <code className="text-secondary">{'{first_name}'}</code>,{' '}
          <code className="text-secondary">{'{store}'}</code> and{' '}
          <code className="text-secondary">{'{link}'}</code> (their application page).
        </p>
        {(subject || body) && (
          <div className="space-y-1">
            <span className="block text-xs uppercase tracking-wide text-text-muted">Preview</span>
            <div className="rounded border border-border bg-bg-surface p-3 text-sm space-y-2">
              <p className="font-medium text-text-primary break-words">{fillPlaceholders(subject)}</p>
              <p className="whitespace-pre-wrap break-words text-text-muted">{fillPlaceholders(body)}</p>
            </div>
          </div>
        )}

        <label className="block space-y-1">
          <span className="block text-sm text-text-primary">
            Type <span className="font-mono text-secondary">{CONFIRM_WORD}</span> to confirm. This can&apos;t be undone.
          </span>
          <input value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Type send to confirm" className={inputClass} />
        </label>

        {error && <p className="text-xs text-accent-red">{error}</p>}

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
            disabled={!ready || !confirmed || busy}
            className="px-4 py-2 text-sm bg-secondary text-black font-medium rounded hover:opacity-90 disabled:opacity-40"
          >
            {busy ? 'Sending…' : group ? `Send to ${plural(group.people, 'person')}` : 'Send'}
          </button>
        </div>

        {sentLog.length > 0 && (
          <div className="pt-3 border-t border-border space-y-2">
            <h3 className="text-sm font-medium text-text-primary">Sent messages</h3>
            <ul className="space-y-2">
              {sentLog.map((m, i) => (
                <li key={`${m.sent_at}-${i}`} className="text-xs text-text-muted">
                  <details>
                    <summary className="cursor-pointer">
                      <span className="text-text-primary">{m.subject}</span>{' '}
                      · {groups?.find((g) => g.value === m.audience)?.label || m.audience} · {plural(m.people, 'person')}
                      {' '}· {new Date(m.sent_at).toLocaleString()} · {m.sent_by}
                    </summary>
                    <p className="whitespace-pre-wrap mt-1">{m.body}</p>
                  </details>
                </li>
              ))}
            </ul>
          </div>
        )}
      </form>
    </div>
  )
}
