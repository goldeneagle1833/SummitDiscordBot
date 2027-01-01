import { Navigate, useLocation } from 'react-router-dom'
import useGuildsPilot from '@/hooks/useGuildsPilot'
import NotFound from '@/pages/NotFound'
import Spinner from '@/components/ui/Spinner'

/** Guild pages: "page not found" for anyone the guilds pilot isn't on for. */
export default function GuildsGate({ children }) {
  const on = useGuildsPilot()
  if (on === null) return <div className="py-16 flex justify-center"><Spinner /></div>
  return on ? children : <NotFound />
}

/** Old /guilds/... links (invites sent before the rename) go to the same /groups/... page. */
export function OldGuildsLink() {
  const { pathname, search } = useLocation()
  return <Navigate to={pathname.replace(/^\/guilds/, '/groups') + search} replace />
}
