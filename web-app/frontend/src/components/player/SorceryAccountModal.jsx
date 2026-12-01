import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  getEventLinkStatus,
  getMySorceryAccount,
  linkSorceryName,
  previewSorceryName,
  unlinkSorceryName,
} from '@/api/paperFinishes'

/**
 * Owner setting: link the name a player's Sorcery TCG (sorcerytcg.com)
 * account goes by. Their results at every imported event under that name,
 * past and future, then count as theirs on the profile.
 *
 * Opened from an event page (eventFolder set), it lists that event's players
 * so the player can tap their own name instead of typing it.
 */

function eventLine(e) {
  const finish = e.label || `#${e.place} of ${e.players}`
  const record = e.wins != null ? ` · ${e.wins}-${e.losses}${e.draws ? `-${e.draws}` : ''}` : ''
  return `${finish}${record}`
}

function FoundEvents({ events }) {
  if (!events) return null
  if (events.length === 0) {
    return <p className="text-xs text-text-muted">No imported events under this name yet. New events will match it once they are added.</p>
  }
  return (
    <div>
      <p className="text-xs text-text-muted mb-1.5">
        Found at {events.length} event{events.length === 1 ? '' : 's'}:
      </p>
      <ul className="space-y-1 max-h-40 overflow-y-auto">
        {events.map((e) => (
          <li key={e.folder} className="flex items-baseline justify-between gap-3 text-sm">
            <span className="min-w-0 truncate text-text-primary">{e.event}</span>
            <span className="shrink-0 text-xs text-text-muted">{eventLine(e)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export default function SorceryAccountModal({ eventFolder = null, onClose, onChanged }) {
  const [links, setLinks] = useState(null)
  const [maxNames, setMaxNames] = useState(3)
  const [name, setName] = useState('')
  const [found, setFound] = useState(null)
  const [eventStatus, setEventStatus] = useState(null)
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose])

  const loadLinks = () =>
    getMySorceryAccount()
      .then((res) => {
        setLinks(res.links || [])
        setMaxNames(res.max_names || 3)
      })
      .catch((err) => {
        setLinks([])
        setError(err.message)
      })

  useEffect(() => { loadLinks() }, [])

  useEffect(() => {
    if (!eventFolder) return
    getEventLinkStatus(eventFolder).then(setEventStatus).catch(() => setEventStatus(null))
  }, [eventFolder])

  // Show what a typed name finds, a moment after typing stops
  useEffect(() => {
    setFound(null)
    const typed = name.trim()
    if (!typed) return undefined
    const t = setTimeout(() => {
      previewSorceryName(typed).then((res) => setFound(res.events || [])).catch(() => setFound(null))
    }, 350)
    return () => clearTimeout(t)
  }, [name])

  const link = async (value) => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await linkSorceryName(value)
      setName('')
      setNotice(res.status === 'approved'
        ? `"${res.sorcery_name}" is already linked to your profile.`
        : `Sent "${res.sorcery_name}" to an admin for approval. Your results show on your profile once it is approved.${res.conflict ? ' This name is already tied to another Summit profile, so the admin will take a closer look.' : ''}`)
      await loadLinks()
      if (eventFolder) getEventLinkStatus(eventFolder).then(setEventStatus).catch(() => {})
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not link that name')
    } finally {
      setBusy(false)
    }
  }

  const unlink = async (row) => {
    if (row.status === 'approved' && !window.confirm(`Unlink "${row.sorcery_name}"? Its event results come off your profile.`)) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await unlinkSorceryName(row.name_key)
      await loadLinks()
      onChanged?.()
    } catch (err) {
      setError(err.message || 'Could not unlink')
    } finally {
      setBusy(false)
    }
  }

  const waitingHere = Boolean(eventStatus?.names?.some((n) => n.waiting))
  const full = links && links.filter((l) => l.status !== 'rejected').length >= maxNames
  const eventNames = useMemo(() => {
    const q = filter.trim().toLowerCase()
    const rows = eventStatus?.names || []
    return q ? rows.filter((r) => `${r.display_name} ${r.name}`.toLowerCase().includes(q)) : rows
  }, [eventStatus, filter])

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-label="Sorcery TCG account"
        className="bg-bg-surface border border-border rounded-lg w-full max-w-md max-h-[90vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-5 pb-3">
          <h3 className="text-lg font-semibold text-text-primary">Sorcery TCG account</h3>
          <p className="text-xs text-text-muted mt-1">
            Link the name you play under on sorcerytcg.com. Your results at events we import under that name, old and new,
            show on your Summit profile once an admin approves the link. Each name can belong to one Summit player.
          </p>
        </div>

        <div className="px-5 overflow-y-auto flex-1 space-y-4 pb-2">
          {links === null ? (
            <p className="text-sm text-text-muted">Loading...</p>
          ) : links.length > 0 && (
            <div>
              <div className="text-[11px] font-bold uppercase tracking-wider text-text-muted mb-1.5">Your names</div>
              <ul className="space-y-1.5">
                {links.map((row) => (
                  <li key={row.name_key} className="flex items-center gap-3 p-2.5 rounded-lg border border-border bg-bg-raised">
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-semibold text-text-primary truncate">{row.sorcery_name}</span>
                      {row.status === 'approved' && (
                        <span className="block text-xs text-accent-green">
                          Linked · {row.events} event{row.events === 1 ? '' : 's'}
                        </span>
                      )}
                      {row.status === 'pending' && (
                        <span className="block text-xs text-secondary">
                          Waiting for admin approval · {row.events} event{row.events === 1 ? '' : 's'} found
                        </span>
                      )}
                      {row.status === 'rejected' && (
                        <span className="block text-xs text-accent-red">
                          Not approved{row.note ? `: ${row.note}` : ''}
                        </span>
                      )}
                    </span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => unlink(row)}
                      className="px-2.5 py-1 rounded-lg border border-border text-sm hover:border-accent-red"
                    >
                      {row.status === 'approved' ? 'Unlink' : row.status === 'pending' ? 'Withdraw' : 'Remove'}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {eventStatus?.available && !full && (
            <div>
              <div className="text-[11px] font-bold uppercase tracking-wider text-text-muted mb-1.5">
                {eventStatus.you || waitingHere ? 'You are in this event' : 'Which one is you?'}
              </div>
              {eventStatus.you ? (
                <p className="text-sm text-text-primary">
                  This event is on your profile ({eventLine(eventStatus.you)}).
                </p>
              ) : waitingHere ? (
                <p className="text-sm text-text-primary">
                  Your name from this event is waiting for admin approval. It shows on your profile once approved.
                </p>
              ) : (
                <>
                  {eventStatus.names.length > 8 && (
                    <input
                      type="search"
                      value={filter}
                      onChange={(e) => setFilter(e.target.value)}
                      placeholder="Find your name..."
                      aria-label="Find your name"
                      className="w-full h-9 mb-2 rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
                    />
                  )}
                  <ul className="space-y-1 max-h-56 overflow-y-auto">
                    {eventNames.map((r) => (
                      <li key={`${r.place}-${r.name}`}>
                        <button
                          type="button"
                          disabled={busy || r.taken || r.waiting}
                          onClick={() => link(r.name)}
                          className="w-full flex items-center gap-3 px-2.5 py-2 rounded-lg border border-border bg-bg-raised text-left hover:border-secondary disabled:opacity-50 disabled:hover:border-border"
                        >
                          <span className="w-12 shrink-0 text-xs text-text-muted">{r.label || `#${r.place}`}</span>
                          <span className="min-w-0 flex-1">
                            <span className="block text-sm font-semibold text-text-primary truncate">{r.display_name}</span>
                            {r.name.toLowerCase() !== r.display_name.toLowerCase() && <span className="block text-xs text-text-muted truncate">{r.name}</span>}
                          </span>
                          <span className="shrink-0 text-xs text-text-muted">{r.waiting ? 'Waiting for approval' : r.taken ? 'Linked' : r.avatar}</span>
                        </button>
                      </li>
                    ))}
                    {eventNames.length === 0 && <li className="text-sm text-text-muted">No one by that name.</li>}
                  </ul>
                </>
              )}
            </div>
          )}

          {full ? (
            <p className="text-xs text-text-muted">You have linked {maxNames} names, the most allowed. Unlink one to add another.</p>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (name.trim()) link(name.trim())
              }}
              className="space-y-2"
            >
              <label className="block">
                <span className="block text-[11px] font-bold uppercase tracking-wider text-text-muted mb-1.5">
                  {eventStatus?.available && !eventStatus.you ? 'Or type your name' : 'Your Sorcery TCG name'}
                </span>
                <div className="flex gap-2">
                  <input
                    value={name}
                    maxLength={60}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="e.g. PeterTheGreat"
                    aria-label="Sorcery TCG name"
                    className="flex-1 min-w-0 h-10 rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
                  />
                  <button
                    type="submit"
                    disabled={busy || !name.trim()}
                    className="px-4 h-10 rounded-lg text-sm font-semibold bg-secondary text-black disabled:opacity-60"
                  >
                    Link
                  </button>
                </div>
              </label>
              <FoundEvents events={name.trim() ? found : null} />
            </form>
          )}

          {error && (
            <p className="text-xs text-accent-red" role="alert">
              {error}{' '}
              {/feedback/i.test(error) && <Link to="/feedback" className="underline">Send feedback</Link>}
            </p>
          )}
          {notice && <p className="text-xs text-secondary" role="status">{notice}</p>}
        </div>

        <div className="p-5 pt-3 flex justify-end">
          <button type="button" onClick={onClose} className="px-4 h-10 rounded-lg text-sm border border-border hover:border-text-muted">
            Done
          </button>
        </div>
      </div>
    </div>
  )
}
