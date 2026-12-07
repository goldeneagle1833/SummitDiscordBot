import { useEffect, useState } from 'react'
import { getPilots } from '@/api/pilots'

// One fetch per page load, shared by every component that asks
let cache = null

export function resetPilotCache() {
  cache = null
}

function loadPilots() {
  if (!cache) cache = getPilots().then((r) => r?.pilots || {}).catch(() => ({}))
  return cache
}

/** Whether a front-end pilot is on: null while loading, then true/false.
 *  If the request fails the pilot reads as off. */
export default function usePilot(name) {
  const [on, setOn] = useState(null)
  useEffect(() => {
    let alive = true
    loadPilots().then((p) => { if (alive) setOn(Boolean(p[name])) })
    return () => { alive = false }
  }, [name])
  return on
}
