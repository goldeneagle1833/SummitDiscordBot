import { useState } from 'react'

export const EVENT_URL_RE = /^https?:\/\/(play\.)?sorcerytcg\.com\/events\/[A-Za-z0-9_-]+/i

/**
 * Event page link + date for an approved application. Used by the Navigator
 * on their application page and by Explorer admins on the review board.
 * `save(url, date)` resolves to { event } from the API.
 */
export default function EventLinkForm({ application, save, onSaved, inputClass, buttonClass, compact = false }) {
  const firstChoice = (application.proposed_date_list || []).find(Boolean) || ''
  const [url, setUrl] = useState(application.event_url || '')
  const [date, setDate] = useState(application.event_date || firstChoice)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(false)

  const submit = async (e, clear = false) => {
    e.preventDefault()
    setError(null)
    setSaved(false)
    if (!clear) {
      if (!EVENT_URL_RE.test(url.trim())) {
        setError('Paste the event page link from sorcerytcg.com (https://sorcerytcg.com/events/...).')
        return
      }
      if (!date) {
        setError('Add the event date.')
        return
      }
    }
    setBusy(true)
    try {
      const data = await save(clear ? '' : url.trim(), clear ? '' : date)
      setUrl(data.event?.event_url || '')
      if (clear) setDate(firstChoice)
      setSaved(true)
      onSaved?.(data.event)
    } catch (err) {
      setError(err.message || 'Could not save the event link')
    }
    setBusy(false)
  }

  return (
    <form onSubmit={submit} className="space-y-2" aria-label="Event link">
      <div className={`grid grid-cols-1 gap-2 [&>*]:min-w-0 ${compact ? '' : 'sm:grid-cols-[1fr_11rem]'}`}>
        <label className="block space-y-1">
          <span className="block text-xs text-text-muted">sorcerytcg.com event page</span>
          <input
            value={url}
            onChange={(e) => { setUrl(e.target.value); setSaved(false) }}
            placeholder="https://sorcerytcg.com/events/..."
            aria-label="Event page link"
            inputMode="url"
            className={inputClass}
          />
        </label>
        <label className="block space-y-1">
          <span className="block text-xs text-text-muted">Event date</span>
          <input
            type="date"
            value={date}
            onChange={(e) => { setDate(e.target.value); setSaved(false) }}
            aria-label="Event date"
            className={inputClass}
          />
        </label>
      </div>
      {error && <p className="text-xs text-accent-red">{error}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy} className={buttonClass}>
          {busy ? 'Saving…' : application.event_url ? 'Update event link' : 'Add event link'}
        </button>
        {application.event_url && (
          <>
            <a href={application.event_url} target="_blank" rel="noopener noreferrer" className="text-sm text-primary hover:underline">
              Open event page ↗
            </a>
            <button
              type="button"
              disabled={busy}
              onClick={(e) => submit(e, true)}
              className="text-xs text-text-muted underline hover:text-accent-red"
            >
              Remove
            </button>
          </>
        )}
        {saved && <span role="status" className="text-xs text-accent-green">Saved.</span>}
      </div>
    </form>
  )
}
