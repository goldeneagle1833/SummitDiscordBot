import { useSearchParams } from 'react-router-dom'
import Spinner from '@/components/ui/Spinner'
import usePilot from '@/hooks/usePilot'
import { useAuth } from '@/context/AuthContext'
import DeckStatsNew from './DeckStatsNew'
import DeckStatsClassic from './DeckStatsClassic'

/**
 * A player's own deck stats page (/deck-stats/<player>?url=<deck>), opened
 * from their profile.
 *
 * The new layout (avatar art hero, art matchup tiles, tabs) is behind the
 * "deck_stats_layout" pilot: Admin > Pilots turns it on for everyone. While it
 * is off everyone gets the classic page, and admins can preview either one
 * with &layout=new or &layout=classic.
 */
export default function DeckStats() {
  const pilotOn = usePilot('deck_stats_layout')
  const { user } = useAuth()
  const [params] = useSearchParams()
  const preview = user?.is_admin ? params.get('layout') : null

  if (preview === 'new') return <DeckStatsNew />
  if (preview === 'classic') return <DeckStatsClassic />
  if (pilotOn === null) return <Spinner className="py-20" />
  return pilotOn ? <DeckStatsNew /> : <DeckStatsClassic />
}
