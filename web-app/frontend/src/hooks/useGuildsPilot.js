import usePilot from '@/hooks/usePilot'
import { useOptionalAuth } from '@/context/AuthContext'

/** Guilds are behind the "guilds" pilot (Admin > Pilots: on for everyone, or for players
 *  added one by one). Admins always see them. Returns null while loading. */
export default function useGuildsPilot() {
  const on = usePilot('guilds')
  const auth = useOptionalAuth()
  if (auth?.user?.is_admin) return true
  if (on === null || auth?.loading) return null
  return Boolean(on)
}
