import { useCallback, useState } from 'react'
import { cardmarketDeckList, copyText } from '@/components/deck/CardmarketButton'

// Decks from an event's frozen list have no sorcerytcg.com (Curiosa) deck
// page to link to, so this copies the list in Curiosa's bulk format
// ("2 Card Name", one per line, Avatar first) and opens the deck builder,
// where the visitor pastes it into a new deck's import box.
export const CURIOSA_DECK_BUILDER_URL = 'https://sorcerytcg.com/decks'

export function curiosaDeckList(avatarName, cards) {
  const list = cardmarketDeckList(cards)
  const avatar = avatarName && avatarName !== 'Unknown' ? `1 ${avatarName}` : ''
  return [avatar, list].filter(Boolean).join('\n')
}

export default function CuriosaCopyButton({ avatarName, cards, eventUrl }) {
  const [copied, setCopied] = useState(null)
  const deckList = curiosaDeckList(avatarName, cards)

  const handleClick = useCallback(async () => {
    // Open the tab synchronously so popup blockers allow it
    window.open(CURIOSA_DECK_BUILDER_URL, '_blank', 'noopener,noreferrer')
    navigator.sendBeacon?.('/api/analytics/banner-click',
      new Blob([JSON.stringify({ banner_type: 'curiosa_copy' })], { type: 'application/json' }))
    setCopied(await copyText(deckList))
  }, [deckList])

  if (!deckList) return null

  return (
    <div className="relative inline-flex flex-wrap items-center gap-x-3 gap-y-1">
      <button
        type="button"
        onClick={handleClick}
        className="text-sm text-secondary hover:underline"
      >
        Open in Curiosa deck builder ↗
      </button>
      {eventUrl && (
        <a
          href={eventUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="text-sm text-text-muted hover:text-secondary hover:underline"
        >
          Event on Curiosa ↗
        </a>
      )}
      {copied !== null && (
        <div className="absolute left-0 top-full mt-2 z-20 w-72 max-w-[calc(100vw-2rem)] rounded-lg border border-border bg-bg-raised p-3 text-xs text-text-muted shadow-lg">
          <p className="text-text-primary font-medium mb-1">
            {copied ? 'Deck list copied.' : 'Copy this deck list:'}
          </p>
          {!copied && (
            <textarea
              readOnly
              value={deckList}
              onFocus={(e) => e.target.select()}
              className="w-full h-24 mb-2 bg-bg-base border border-border rounded p-1 font-mono text-[11px] text-text-primary"
            />
          )}
          <p>
            This deck came from the event&apos;s locked-in list, so it has no
            Curiosa page of its own. In the Curiosa deck builder, start a new
            deck, choose <span className="text-text-primary">Import</span> and
            paste the list.
          </p>
          <button
            type="button"
            onClick={() => setCopied(null)}
            className="mt-2 text-secondary hover:underline"
          >
            Got it
          </button>
        </div>
      )}
    </div>
  )
}
