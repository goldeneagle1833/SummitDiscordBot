import usePilot from '@/hooks/usePilot'
import { useOptionalAuth } from '@/context/AuthContext'

/** The new deck builder (Copy to deck builder, /deck-builder/build) is behind
 *  the deck_builder_layout pilot. Admins always see it so they can try it. */
export default function useDeckBuilderPilot() {
  const on = usePilot('deck_builder_layout')
  const auth = useOptionalAuth()
  return Boolean(on || auth?.user?.is_admin)
}
