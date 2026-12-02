import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getEventLinkStatus } from '@/api/paperFinishes'

/**
 * On an event page: "Played in this event? Link it to your Summit profile."
 * The link opens the player's profile with the Sorcery TCG account modal
 * listing this event's players, so they can tap their own name (logged out,
 * they log in first and land there). A player already matched here sees a
 * short line saying so instead. Hidden for good once dismissed.
 */

const DISMISS_KEY = 'summit.hideEventLinkPrompt'

function dismissed() {
  try {
    return window.localStorage.getItem(DISMISS_KEY) === '1'
  } catch {
    return false
  }
}

export default function LinkEventBanner({ folder }) {
  const [status, setStatus] = useState(null)
  const [hidden, setHidden] = useState(dismissed)

  useEffect(() => {
    let active = true
    setStatus(null)
    getEventLinkStatus(folder)
      .then((res) => active && setStatus(res))
      .catch(() => {})
    return () => { active = false }
  }, [folder])

  if (!status?.available) return null

  if (status.you) {
    const e = status.you
    const record = e.wins != null ? `, ${e.wins}-${e.losses}${e.draws ? `-${e.draws}` : ''}` : ''
    return (
      <p className="text-sm text-text-muted">
        <span className="text-accent-green">✓</span> This event is on{' '}
        <Link to="/me" className="text-secondary hover:underline">your profile</Link>
        {' '}({e.label || `#${e.place} of ${e.players}`}{record}).
      </p>
    )
  }
  if (hidden) return null

  const to = `/me/link-sorcery?event=${encodeURIComponent(folder)}`
  const hide = () => {
    try { window.localStorage.setItem(DISMISS_KEY, '1') } catch { /* private mode */ }
    setHidden(true)
  }
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-secondary/40 bg-secondary/10 px-4 py-3">
      <p className="flex-1 min-w-[14rem] text-sm text-text-primary">
        <strong>Played in this event?</strong>{' '}
        <span className="text-text-muted">Link it to your Summit profile and your result shows there.</span>
      </p>
      <div className="flex items-center gap-3">
        <Link
          to={to}
          className="px-4 h-9 inline-flex items-center rounded-lg text-sm font-semibold bg-secondary text-black hover:opacity-90"
        >
          {status.logged_in ? 'Link this event' : 'Log in to link'}
        </Link>
        <button type="button" onClick={hide} aria-label="Hide this prompt" className="text-text-muted hover:text-text-primary text-lg leading-none">
          ×
        </button>
      </div>
    </div>
  )
}
