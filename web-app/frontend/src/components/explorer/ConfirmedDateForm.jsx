import { useState } from 'react'
import { setConfirmedDate } from '@/api/explorerApplications'

/** Same rules the server checks: a real YYYY-MM-DD day from 2026 to two years ahead. */
export function confirmedDateError(value, now = new Date()) {
  if (!value) return null
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return 'Pick a date (YYYY-MM-DD).'
  const [y, m, d] = value.split('-').map(Number)
  const day = new Date(y, m - 1, d)
  if (day.getFullYear() !== y || day.getMonth() !== m - 1 || day.getDate() !== d) return "That day doesn't exist."
  const last = now.getFullYear() + 2
  if (y < 2026 || y > last) return `The confirmed date must be between 2026 and ${last}.`
  return null
}

/**
 * The event's Confirmed Date, set by Explorer admins only (the Navigator sees
 * it read-only). Kept apart from the dates the applicant proposed.
 */
export default function ConfirmedDateForm({ application, onSaved, inputClass }) {
  const [value, setValue] = useState(application.confirmed_date || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(false)

  const save = async (next) => {
    setError(null)
    setSaved(false)
    const problem = confirmedDateError(next)
    if (problem) { setError(problem); return }
    setBusy(true)
    try {
      const data = await setConfirmedDate(application.id, next)
      setValue(data.confirmed_date || '')
      setSaved(true)
      onSaved?.(data)
    } catch (err) {
      setError(err.message || 'Could not save the confirmed date')
    }
    setBusy(false)
  }

  return (
    <section className="rounded border border-border p-3 space-y-2" aria-label="Confirmed date section">
      <h3 className="text-sm font-medium text-text-primary">Confirmed date</h3>
      <p className="text-xs text-text-muted">
        The event&apos;s final date. Only Explorer admins can set it; the Navigator sees it on their page.
        It drives the public calendar, map and Upcoming Events.
      </p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => { e.preventDefault(); save(value) }}
      >
        <input
          type="date"
          min="2026-01-01"
          value={value}
          onChange={(e) => { setValue(e.target.value); setSaved(false); setError(null) }}
          aria-label="Confirmed date"
          className={`${inputClass} max-w-[11rem]`}
        />
        <button
          type="submit"
          disabled={busy || !value || value === (application.confirmed_date || '')}
          className="px-3 py-1.5 text-sm bg-secondary text-black font-medium rounded hover:opacity-90 disabled:opacity-40"
        >
          {busy ? 'Saving…' : 'Save date'}
        </button>
        {application.confirmed_date && (
          <button
            type="button"
            disabled={busy}
            onClick={() => { if (window.confirm('Clear the confirmed date?')) save('') }}
            className="text-xs text-text-muted underline hover:text-accent-red"
          >
            Clear
          </button>
        )}
        {saved && <span role="status" className="text-xs text-accent-green">Saved.</span>}
      </form>
      {error && <p className="text-xs text-accent-red">{error}</p>}
      {application.confirmed_date_set_by && (
        <p className="text-[11px] text-text-muted">Last set by {application.confirmed_date_set_by}</p>
      )}
    </section>
  )
}
