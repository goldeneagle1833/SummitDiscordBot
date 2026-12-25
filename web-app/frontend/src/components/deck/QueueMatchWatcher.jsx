import { useCallback, useEffect, useState } from 'react'
import { getQueueStatus } from '@/api/queue'
import { useOptionalAuth } from '@/context/AuthContext'
import {
  QUEUE_WATCH_EVENT, alertMatch, alreadyAlerted, isPsoGameUrl, queueTabName, queueWatch, startTicker, stopQueueWatch,
} from '@/utils/queueWatch'

const POLL_MS = 5000

/**
 * Mounted once in the site layout. While the player is in a queue they joined
 * from the website, checks for a match on every page (the "Play this deck" box
 * can be closed) and alerts them when paired: opens the game tab, plays a
 * sound, sends a browser notification and flashes the tab title. If the page
 * couldn't send a tab to the game (blocked, or reloaded so it lost the tab), a
 * banner with the game link stays on screen; it opens in the Join tab.
 */
export default function QueueMatchWatcher() {
  const auth = useOptionalAuth()
  const user = auth?.user
  const [watching, setWatching] = useState(() => Boolean(queueWatch()))
  const [blockedMatch, setBlockedMatch] = useState(null)

  useEffect(() => {
    const sync = () => setWatching(Boolean(queueWatch()))
    window.addEventListener(QUEUE_WATCH_EVENT, sync)
    window.addEventListener('storage', sync)
    return () => {
      window.removeEventListener(QUEUE_WATCH_EVENT, sync)
      window.removeEventListener('storage', sync)
    }
  }, [])

  const check = useCallback(async () => {
    if (!queueWatch()) {
      if (localStorage.getItem('summit_queue_watch')) {
        stopQueueWatch()
      }
      setWatching(false)
      return
    }
    let status
    try {
      status = await getQueueStatus()
    } catch {
      return // try again next time
    }
    const result = status?.result
    if (result?.game_url && isPsoGameUrl(result.game_url)) {
      if (!alreadyAlerted(result.id || result.game_url)) {
        const opened = alertMatch(result)
        if (!opened) setBlockedMatch(result)
      }
      setWatching(false)
      return
    }
    const stillQueued = (status?.queues || []).some((q) => q.joined)
    if (status?.membership === 'member' && !stillQueued) {
      // Left from Discord, or the queue time ran out
      stopQueueWatch()
      setWatching(false)
    }
  }, [])

  useEffect(() => {
    if (!watching || !user) return undefined
    check()
    // Keeps full speed in a background tab (the Join tab puts this page there)
    return startTicker(check, POLL_MS)
  }, [watching, user, check])

  if (!blockedMatch) return null
  return (
    <div
      role="alert"
      className="fixed bottom-4 left-4 right-4 sm:left-auto sm:right-6 sm:w-[380px] z-[1150] rounded-lg border border-accent-green/40 bg-bg-base shadow-harsh p-4 space-y-2"
    >
      <p className="font-semibold text-accent-green">
        Match found{blockedMatch.opponent_name ? ` vs ${blockedMatch.opponent_name}` : ''}!
      </p>
      <p className="text-sm text-text-muted">Tap to open your Play Sorcery Online game.</p>
      <div className="flex gap-2">
        <a
          href={blockedMatch.game_url}
          target={queueTabName()}
          rel="noopener noreferrer"
          onClick={() => setBlockedMatch(null)}
          className="inline-flex items-center gap-1 rounded text-sm px-4 py-2 bg-secondary hover:bg-secondary/80 text-black font-medium"
        >
          Open your game ↗
        </a>
        <button
          type="button"
          onClick={() => setBlockedMatch(null)}
          className="text-sm px-3 py-2 rounded border border-border text-text-muted"
        >
          Dismiss
        </button>
      </div>
    </div>
  )
}
