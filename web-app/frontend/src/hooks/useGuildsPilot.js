import usePilot from '@/hooks/usePilot'
import { useOptionalAuth } from '@/context/AuthContext'

/** Guilds are behind the "community_groups" pilot (Admin > Pilots: on for everyone, or for players
 *  added one by one). Admins always see them. Returns null while loading. */
export default function useGuildsPilot() {
  const on = usePilot('community_groups')
  const auth = useOptionalAuth()
  if (auth?.user?.is_admin) return true
  if (on === null || auth?.loading) return null
  return Boolean(on)
}
