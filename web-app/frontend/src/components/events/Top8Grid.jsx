import { Link } from 'react-router-dom'

const ELEMENT_FILE = { Earth: 'earth.png', Fire: 'fire.png', Water: 'water.png', Air: 'wind.png' }

/** Record from the saved match history, e.g. "7-1-1", or null. */
export function recordFor(entry) {
  if (!entry) return null
  return `${entry.wins}-${entry.losses}${entry.draws ? `-${entry.draws}` : ''}`
}

/**
 * The whole Top 8 on one phone screen: a 2-column grid of small tiles
 * (place, record, Avatar, elements, player). Each tile opens the deck.
 */
export default function Top8Grid({ decks, historyFor }) {
  if (!decks?.length) return null
  return (
    <ol className="grid grid-cols-2 gap-2" data-testid="top8-grid">
      {decks.map((deck, idx) => {
        const record = recordFor(historyFor?.(deck))
        const tile = (
          <>
            <span className="flex items-center justify-between gap-2">
              <span className="font-bold text-secondary">#{idx + 1}</span>
              {record && <span className="text-[11px] text-text-muted">{record}</span>}
            </span>
            <span className="block text-sm font-semibold text-text-primary truncate">{deck.avatar || '-'}</span>
            <span className="flex items-center gap-1 text-[11px] text-text-muted min-w-0">
              {(deck.elements || []).map((el) => ELEMENT_FILE[el] && (
                <img key={el} src={`/static/images/elements/${ELEMENT_FILE[el]}`} alt={el} title={el} className="w-3.5 h-3.5 flex-shrink-0" />
              ))}
              <span className="truncate">{deck.player}</span>
            </span>
          </>
        )
        const cls = `block rounded-lg border bg-bg-surface px-2.5 py-2 min-h-[64px] ${idx === 0 ? 'border-secondary' : 'border-border'}`
        return (
          <li key={deck.deck_id || idx}>
            {deck.deck_id ? (
              <Link
                to={`/deck-rec/${deck.deck_id}`}
                className={`${cls} hover:border-secondary`}
                aria-label={`#${idx + 1} ${deck.avatar || ''} deck by ${deck.player}${deck.deck_name ? `: ${deck.deck_name}` : ''}`}
                data-track-label={`Top 8 grid: #${idx + 1}`}
              >
                {tile}
              </Link>
            ) : (
              <div className={cls}>{tile}</div>
            )}
          </li>
        )
      })}
    </ol>
  )
}
