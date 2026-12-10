/*
 * "Copy to deck builder": hands this deck to the deck builder (same browser
 * tab, nothing saved anywhere) and opens it there, ready to edit.
 */
import { trackBuilder, pageKind } from '@/api/deckBuilder'

export const BUILDER_PATH = '/deck-builder/build'
export const BUILDER_DECK_KEY = 'summit:builder-deck'

export function sendToBuilder(deck) {
  trackBuilder('copy_to_builder', pageKind())
  try {
    sessionStorage.setItem(BUILDER_DECK_KEY, JSON.stringify(deck))
  } catch { /* storage full or blocked: builder starts empty */ }
  window.location.assign(BUILDER_PATH)
}

export default function CopyToBuilderButton({ name, avatarName, cards, sideboard, className = '' }) {
  return (
    <button
      type="button"
      onClick={() => sendToBuilder({ name: name ? `${name} (copy)` : 'New deck', avatarName, cards, sideboard })}
      className={`inline-flex items-center gap-1.5 rounded-lg border border-secondary/60 bg-secondary/10 px-3 py-1.5 text-sm font-medium text-secondary hover:bg-secondary/20 whitespace-nowrap ${className}`}
    >
      ✎ Copy to deck builder
    </button>
  )
}
