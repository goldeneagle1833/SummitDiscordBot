import { useEffect, useState } from 'react'
import { get } from '@/api/client'
import { ELEMENT_FOIL_CLASS, pictureRingStyle } from '@/components/player/elementTheme'

/**
 * Small profile pictures for the leaderboards, ringed in the player's
 * favorite elements like the profile page (with no pick: their featured deck,
 * else what they played most in their last 5 games; no ring when neither).
 * ``avatar`` (avatar leaderboard rows) uses what they played most in their
 * last 5 games with that avatar, when any of those had a deck.
 * Every player's picture and elements come in one request, shared by all rows.
 */
let looksCache = null
let looksInflight = null

// Waits before trying again when the looks request fails (a deploy, a network
// blip). A failure used to be cached as "nobody has a picture" until the page
// was reloaded, so every leaderboard showed initials.
export const LOOKS_RETRY_DELAYS_MS = [1500, 5000, 15000]

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

async function fetchLooks(delays) {
  for (let attempt = 0; ; attempt += 1) {
    try {
      const res = await get('/api/profile-looks')
      if (res?.looks && Object.keys(res.looks).length) return res.looks
      if (attempt >= delays.length) return res?.looks || null
    } catch {
      if (attempt >= delays.length) return null
    }
    await wait(delays[attempt])
  }
}

function loadLooks() {
  if (looksCache) return Promise.resolve(looksCache)
  if (!looksInflight) {
    looksInflight = fetchLooks(LOOKS_RETRY_DELAYS_MS)
      .then((looks) => {
        // Only a real answer is kept; after a failure the next picture asks again
        if (looks && Object.keys(looks).length) looksCache = looks
        return looks || {}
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

/** ``large`` asks Discord for a bigger copy (podium-size pictures); ``eager``
 *  loads it at once instead of lazily (pictures at the top of a page). */
export default function RingedPicture({ playerId, name, avatar = null, className = 'w-9 h-9', large = false, eager = false }) {
  const look = useProfileLook(playerId)
  const [failed, setFailed] = useState(false)
  const src = large && look?.picture ? look.picture.replace(/([?&])size=64\b/, '$1size=256') : look?.picture
  useEffect(() => setFailed(false), [src])
  // A ring only for players with elements; others just get their picture
  const elements = (avatar && look?.avatars?.[String(avatar).trim().toLowerCase()]) || look?.elements
  const ring = pictureRingStyle(elements)
  return (
    <span
      data-testid="ringed-picture"
      data-elements={(elements || []).join(' ') || undefined}
      className={`${className} shrink-0 inline-flex rounded-full ${ring ? `p-[3px] ${ELEMENT_FOIL_CLASS}` : ''}`}
      style={ring}
    >
      {src && !failed ? (
        <img
          src={src}
          alt=""
          loading={eager ? 'eager' : 'lazy'}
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
