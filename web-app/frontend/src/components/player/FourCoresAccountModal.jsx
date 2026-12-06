import { useEffect, useState } from 'react'
import { getFourCoresAccount, unlinkFourCores, fourCoresLinkHref } from '@/api/fourCores'

const RESULT_TEXT = {
  linked: { text: 'Four Cores is linked. Your decks now show in the Deck Visualizer.', tone: 'text-accent-green' },
  denied: { text: 'You chose Deny on Four Cores, so nothing was linked.', tone: 'text-text-muted' },
  error: { text: 'The link did not go through. Try again.', tone: 'text-accent-red' },
  off: { text: 'Four Cores linking is not switched on yet.', tone: 'text-text-muted' },
}

/**
 * Owner-only: link or unlink a Four Cores (fourcores.gg) account. Linking is a
 * full page trip to Four Cores' approve screen and back to this profile.
 * `result` is the ?fourcores= value the trip came back with, if any.
 */
export default function FourCoresAccountModal({ returnPath, result = null, onClose, onChanged }) {
  const [account, setAccount] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    getFourCoresAccount()
      .then(setAccount)
      .catch((err) => setError(err.message || 'Could not load your Four Cores link'))
  }, [])

  const unlink = async () => {
    if (!window.confirm('Unlink your Four Cores account? Summit will stop seeing your Four Cores decks.')) return
    setBusy(true)
    setError(null)
    try {
      await unlinkFourCores()
      setAccount((a) => ({ ...a, linked: false, username: null }))
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not unlink')
    } finally {
      setBusy(false)
    }
  }

  const note = result && RESULT_TEXT[result]

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-label="Four Cores account"
        className="bg-bg-surface border border-border rounded-lg w-full max-w-md p-5 space-y-4"
        onClick={(e) => e.stopPropagation()}
      >
        <div>
          <h3 className="text-lg font-semibold text-text-primary">Four Cores account</h3>
          <p className="text-xs text-text-muted mt-1">
            Link your fourcores.gg account to load your Four Cores decks in the Deck Visualizer.
            Summit only sees your decks. You can unlink here or in Four Cores under Profile Settings, Linked Apps.
          </p>
        </div>

        {note && <p className={`text-sm ${note.tone}`}>{note.text}</p>}
        {error && <p className="text-sm text-accent-red">{error}</p>}

        {account === null && !error ? (
          <p className="text-sm text-text-muted">Loading...</p>
        ) : account?.linked ? (
          <div className="flex items-center gap-3 p-3 rounded-lg border border-border bg-bg-raised">
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-text-primary truncate">{account.username || 'Four Cores account'}</span>
              <span className="block text-xs text-accent-green">Linked</span>
            </span>
            <button
              type="button"
              disabled={busy}
              onClick={unlink}
              className="px-2.5 py-1 rounded-lg border border-border text-sm hover:border-accent-red"
            >
              Unlink
            </button>
          </div>
        ) : account?.enabled ? (
          <a
            href={fourCoresLinkHref(returnPath)}
            className="block text-center px-4 py-2 rounded-lg bg-secondary text-black font-medium text-sm hover:bg-secondary/80"
          >
            Link Four Cores
          </a>
        ) : account ? (
          <p className="text-sm text-text-muted">Four Cores linking is not switched on yet.</p>
        ) : null}

        <div className="flex justify-end">
          <button type="button" onClick={onClose} className="px-3 py-1.5 text-sm text-text-muted hover:text-text-primary">
            Close
          </button>
        </div>
      </div>
    </div>
  )
}
