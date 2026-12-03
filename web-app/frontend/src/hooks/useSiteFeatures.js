import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  loadLocalFeatureSeen, saveLocalFeatureSeen, unseenFeatures,
} from '@/utils/siteFeatures'

const REFRESH_MS = 15 * 60 * 1000

// The newest feature announcements this person hasn't dismissed yet.
export default function useSiteFeatures(user) {
  const [features, setFeatures] = useState([])
  const [seenId, setSeenId] = useState(() => loadLocalFeatureSeen())
  const userId = user?.user_id || null

  const load = useCallback(() => {
    fetch('/api/features/bar', { credentials: 'include' })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!data) return
        setFeatures(data.features || [])
        if (data.seen_id) {
          setSeenId((prev) => {
            const next = Math.max(prev, data.seen_id)
            saveLocalFeatureSeen(next)
            return next
          })
        }
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, REFRESH_MS)
    return () => clearInterval(timer)
  }, [load, userId])

  const unseen = useMemo(() => unseenFeatures(features, seenId), [features, seenId])

  // Mark everything shown so far as seen (dismiss, or opened the feature)
  const dismiss = useCallback(() => {
    const top = features.reduce((m, f) => Math.max(m, f.id), 0)
    if (!top || top <= seenId) return
    setSeenId(top)
    saveLocalFeatureSeen(top)
    if (userId) {
      fetch('/api/features/seen', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: top }),
      }).catch(() => {})
    }
  }, [features, seenId, userId])

  return { unseen, dismiss }
}
