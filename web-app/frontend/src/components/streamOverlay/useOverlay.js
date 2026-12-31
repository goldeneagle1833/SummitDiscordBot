import { useEffect, useRef, useState } from 'react'
import { getOverlayState } from '@/api/streamOverlay'
import { getCard } from '@/api/cards'
import { getPlayer, getPlayerAvatarStats } from '@/api/players'

export const POLL_MS = 700

/**
 * Poll the overlay state for an OBS page. Returns { state, clockOffset, error }:
 * clockOffset (seconds) turns this PC's clock into the server's, so the card
 * hold time counts from when the server saw the hover.
 */
export function useOverlayState(key) {
  const [state, setState] = useState(null)
  const [error, setError] = useState(null)
  const [clockOffset, setClockOffset] = useState(0)
  const version = useRef(null)

  useEffect(() => {
    if (!key) return undefined
    let stopped = false
    let timer
    const tick = async () => {
      try {
        const res = await getOverlayState(key, version.current)
        if (stopped) return
        setClockOffset(res.server_time - Date.now() / 1000)
        if (!res.unchanged && res.state) {
          version.current = res.version
          setState(res.state)
        }
        setError(null)
      } catch (e) {
        if (!stopped) setError(e.status === 401 ? 'bad-key' : 'offline')
      }
      if (!stopped) timer = setTimeout(tick, POLL_MS)
    }
    tick()
    return () => { stopped = true; clearTimeout(timer) }
  }, [key])

  return { state, clockOffset, error }
}

/** Whether the overlay card should be up right now (re-checked every 250 ms). */
export function useCardVisible(state, clockOffset) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(t)
  }, [])
  return cardVisible(state, now / 1000 + clockOffset)
}

export function cardVisible(state, serverNow) {
  if (!state?.card || state.hidden) return false
  const hold = state.settings?.hold_seconds ?? 8
  if (!hold) return true
  return serverNow - (state.card.at || 0) < hold
}

// Card details are cached for the whole stream: each card is fetched once.
const cardCache = new Map()

export function useCardDetails(name) {
  const [card, setCard] = useState(() => (name ? cardCache.get(name) || null : null))
  useEffect(() => {
    if (!name) { setCard(null); return undefined }
    if (cardCache.has(name)) { setCard(cardCache.get(name)); return undefined }
    let live = true
    getCard(name)
      .then((c) => { cardCache.set(name, c); if (live) setCard(c) })
      .catch(() => { const c = { name }; cardCache.set(name, c); if (live) setCard(c) })
    return () => { live = false }
  }, [name])
  return card
}

/**
 * Stats for one side of the player bar: the player's rating/record for the
 * chosen period, and their record on the chosen Avatar (with matchups).
 */
export function usePlayerStats(player, period) {
  const [stats, setStats] = useState(null)
  const id = player?.id
  const avatar = player?.avatar
  useEffect(() => {
    if (!id) { setStats(null); return undefined }
    let live = true
    const event = period && period !== 'lifetime' ? period : undefined
    Promise.allSettled([
      getPlayer(id, { event, perPage: 1 }),
      avatar ? getPlayerAvatarStats(id, avatar, { event }) : Promise.resolve(null),
    ]).then(([p, a]) => {
      if (!live) return
      setStats({
        profile: p.status === 'fulfilled' ? p.value : null,
        avatar: a.status === 'fulfilled' ? a.value : null,
      })
    })
    return () => { live = false }
  }, [id, avatar, period])
  return stats
}

/** Make the page see-through for an OBS Browser Source. */
export function useTransparentPage() {
  useEffect(() => {
    const els = [document.documentElement, document.body]
    const before = els.map((el) => el.style.background)
    els.forEach((el) => { el.style.background = 'transparent' })
    return () => els.forEach((el, i) => { el.style.background = before[i] })
  }, [])
}

export function pct(n) {
  return n == null ? '–' : `${Number(n).toFixed(1).replace(/\.0$/, '')}%`
}
