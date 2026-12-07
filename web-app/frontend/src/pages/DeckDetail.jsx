import { useSearchParams } from 'react-router-dom'
import Spinner from '@/components/ui/Spinner'
import usePilot from '@/hooks/usePilot'
import { useAuth } from '@/context/AuthContext'
import DeckDetailNew from './DeckDetailNew'
import DeckDetailClassic from './DeckDetailClassic'

/**
 * Deck page (/deck-rec/<deck> and profile Four Cores decks).
 *
 * The new layout (art banner, List tab, stats beside the avatar) is behind the
 * "deck_page_layout" pilot: Admin > Pilots turns it on for everyone. While it
 * is off everyone gets the classic page, and admins can preview either one
 * with ?layout=new or ?layout=classic.
 */
export default function DeckDetail() {
  const pilotOn = usePilot('deck_page_layout')
  const { user } = useAuth()
  const [params] = useSearchParams()
  const preview = user?.is_admin ? params.get('layout') : null

  if (preview === 'new') return <DeckDetailNew />
  if (preview === 'classic') return <DeckDetailClassic />
  if (pilotOn === null) return <Spinner className="py-20" />
  return pilotOn ? <DeckDetailNew /> : <DeckDetailClassic />
}
