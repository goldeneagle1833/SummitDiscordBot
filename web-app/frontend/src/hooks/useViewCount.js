import { useEffect, useState } from 'react'
import { recordView } from '@/api/views'

/** Count a visit to this page and return its view count (null until loaded). */
export default function useViewCount(kind, id) {
  const [views, setViews] = useState(null)
  useEffect(() => {
    setViews(null)
    if (!id) return undefined
    let active = true
    Promise.resolve()
      .then(() => recordView(kind, id))
      .then((r) => { if (active && typeof r?.views === 'number') setViews(r.views) })
      .catch(() => {})
    return () => { active = false }
  }, [kind, id])
  return views
}
