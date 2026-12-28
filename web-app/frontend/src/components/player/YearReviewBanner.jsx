import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { dismissYearReviewNotice, getYearReviewStatus, trackYearReview } from '@/api/yearReview'

/**
 * "Your Year in Review is ready" notice on the player's own profile, in
 * December and January only, until they close it (saved on their account).
 */
export default function YearReviewBanner() {
  const [status, setStatus] = useState(null)
  useEffect(() => {
    let active = true
    getYearReviewStatus().then((s) => active && setStatus(s)).catch(() => {})
    return () => { active = false }
  }, [])
  if (!status?.live || status.dismissed) return null

  const dismiss = () => {
    setStatus({ ...status, dismissed: true })
    dismissYearReviewNotice().catch(() => {})
  }
  return (
    <div
      className="flex items-center gap-3 p-3 rounded-lg border"
      style={{ background: 'linear-gradient(135deg, rgba(255,215,0,0.16), rgba(54,83,160,0.18))', borderColor: 'rgba(255,215,0,0.35)' }}
    >
      <span className="hidden sm:inline font-display text-2xl text-secondary leading-none" aria-hidden="true">{status.year}</span>
      <p className="text-sm text-text-primary flex-1">
        Your {status.year} Year in Review is ready: your Avatars, pet card, best streak and more.
      </p>
      <Link
        to="/year-in-review"
        onClick={() => trackYearReview('notice_click', status.year)}
        className="px-3 py-1.5 text-xs font-medium bg-secondary text-black rounded hover:opacity-90 transition-opacity whitespace-nowrap"
      >
        See it
      </Link>
      <button type="button" onClick={dismiss} aria-label="Dismiss" className="text-text-muted hover:text-text-primary text-lg leading-none">&times;</button>
    </div>
  )
}
