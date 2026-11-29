import { useEffect, useState } from 'react'
import { get } from '@/api/client'
import { ELEMENT_FOIL_CLASS, pictureRingStyle } from '@/components/player/elementTheme'

/**
 * Small profile pictures for the leaderboards, ringed in the player's
 * favorite elements like the profile page (no ring when they picked none).
 * Every player's picture and elements come in one request, shared by all rows.
 */
let looksCache = null
let looksInflight = null

function loadLooks() {
  if (looksCache) return Promise.resolve(looksCache)
  if (!looksInflight) {
    looksInflight = get('/api/profile-looks')
      .then((res) => {
        looksCache = res?.looks || {}
        return looksCache
      })
      .catch(() => {
        looksCache = {}
        return looksCache
      })
      .finally(() => {
        looksInflight = null
      })
  }
  return looksInflight
}

/** Drop the cached looks (after the player changes theirs; also a test hook). */
export function resetProfileLooks(preload = null) {
  looksCache = preload
  looksInflight = null
}

const bareId = (id) => (String(id).startsWith('google_') ? String(id).slice(7) : String(id))

export function useProfileLook(playerId) {
  const key = playerId == null ? '' : bareId(playerId)
  const [look, setLook] = useState(() => (looksCache && key ? looksCache[key] || null : null))
  useEffect(() => {
    if (!key) return undefined
    let active = true
    loadLooks().then((all) => active && setLook(all[key] || null))
    return () => {
      active = false
    }
  }, [key])
  return look
}

function initials(name) {
  const parts = String(name || '?').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/)
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : (parts[0] || '?').slice(0, 2)).toUpperCase()
}

export default function RingedPicture({ playerId, name, className = 'w-9 h-9' }) {
  const look = useProfileLook(playerId)
  const [failed, setFailed] = useState(false)
  const src = look?.picture
  useEffect(() => setFailed(false), [src])
  // A ring only for players who picked elements; others just get their picture
  const ring = pictureRingStyle(look?.elements)
  return (
    <span
      data-testid="ringed-picture"
      data-elements={(look?.elements || []).join(' ') || undefined}
      className={`${className} shrink-0 inline-flex rounded-full ${ring ? `p-[3px] ${ELEMENT_FOIL_CLASS}` : ''}`}
      style={ring}
    >
      {src && !failed ? (
        <img
          src={src}
          alt=""
          loading="lazy"
          onError={() => setFailed(true)}
          className="w-full h-full rounded-full object-cover bg-bg-raised border border-bg-surface"
        />
      ) : (
        <span
          aria-hidden="true"
          className="w-full h-full rounded-full bg-bg-raised border border-bg-surface flex items-center justify-center font-display text-[11px] text-secondary"
        >
          {initials(name)}
        </span>
      )}
    </span>
  )
}
