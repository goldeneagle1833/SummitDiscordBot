import { Link } from 'react-router-dom'
import { sizedImage } from '@/utils/sizedImage'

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
export default function Top8Grid({ decks, historyFor, avatarImage }) {
  if (!decks?.length) return null
  return (
    <ol className="grid grid-cols-2 gap-2" data-testid="top8-grid">
      {decks.map((deck, idx) => {
        const record = recordFor(historyFor?.(deck))
        const imgFile = avatarImage?.(deck.avatar)
        const imgSrc = imgFile ? sizedImage(`/avatar-images/${imgFile}`, 400) : null
        const tile = (
          <>
            {imgSrc && (
              <>
                <span
                  aria-hidden="true"
                  data-testid="top8-tile-art"
                  className="absolute inset-0 bg-cover"
                  style={{ backgroundImage: `url('${imgSrc}')`, backgroundPosition: '50% 25%', opacity: 0.5 }}
                />
                <span aria-hidden="true" className="absolute inset-0 bg-gradient-to-r from-black/60 to-black/10" />
              </>
            )}
            <span className="relative block" style={imgSrc ? { textShadow: '0 1px 4px rgba(0,0,0,0.8)' } : undefined}>
            <span className="flex items-center justify-between gap-2">
              <span className="font-bold text-secondary">#{idx + 1}</span>
              {record && <span className="text-[11px] text-text-secondary">{record}</span>}
            </span>
            <span className="block text-sm font-semibold text-text-primary truncate">{deck.avatar || '-'}</span>
            <span className="flex items-center gap-1 text-[11px] text-text-secondary min-w-0">
              {(deck.elements || []).map((el) => ELEMENT_FILE[el] && (
                <img key={el} src={`/static/images/elements/${ELEMENT_FILE[el]}`} alt={el} title={el} className="w-3.5 h-3.5 flex-shrink-0" />
              ))}
              <span className="truncate">{deck.player}</span>
            </span>
            </span>
          </>
        )
        const cls = `relative overflow-hidden block rounded-lg border bg-bg-surface px-2.5 py-2 min-h-[72px] ${idx === 0 ? 'border-secondary' : 'border-border'}`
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
