import usePilot from '@/hooks/usePilot'
import { useOptionalAuth } from '@/context/AuthContext'

/** Summit Token Creator (/token-creator) is behind the token_creator pilot.
 *  Admins always see it. Returns null while the pilot list is loading. */
export default function useTokenCreatorPilot() {
  const on = usePilot('token_creator')
  const auth = useOptionalAuth()
  if (auth?.user?.is_admin) return true
  if (on === null || auth?.loading) return null
  return Boolean(on)
}
