import usePilot from '@/hooks/usePilot'
import { useOptionalAuth } from '@/context/AuthContext'

/** Lifetime Avatar ratings views (home Lifetime tab, profile switch, Avatar
 *  page pilots, match popup row) are behind the lifetime_avatar_ratings pilot.
 *  Admins always see them. False while the pilot list is loading. */
export default function useLifetimeAvatarPilot() {
  const on = usePilot('lifetime_avatar_ratings')
  const auth = useOptionalAuth()
  if (auth?.user?.is_admin) return true
  return Boolean(on)
}
