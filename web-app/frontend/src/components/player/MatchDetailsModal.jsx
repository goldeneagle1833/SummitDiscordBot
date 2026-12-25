import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { HiddenChange } from '@/components/common/Provisional'
import { isHidden, isNum, signed } from '@/utils/provisional'
import { OpponentRating } from './RatingChangeExplainer'

const UNRATED = new Set(['unranked', 'dragonlord'])
const BUTTON = 'px-3 py-1.5 text-xs rounded border border-border text-secondary hover:border-secondary'

function Row({ label, children }) {
  return (
    <div className="flex justify-between gap-4 py-1.5 border-b border-border/50 last:border-0">
      <dt className="text-text-muted shrink-0">{label}</dt>
      <dd className="text-text-primary text-right min-w-0 break-words">{children}</dd>
    </div>
  )
}

/**
 * One game from Match History, opened by clicking its row. MatchHistoryTable
 * decides what this viewer may see: avatars, note, deckUrl and snapshot come
 * in as null when the row hides them too.
 */
export default function MatchDetailsModal({ match: m, onClose, badge, type, avatars, note, deckUrl, snapshot, replayUrl, onExplain }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const played = m.date ? new Date(m.date).toLocaleDateString(undefined, { month: 'long', day: 'numeric', year: 'numeric' }) : null
  const change = !UNRATED.has(m.match_type) && (
    isHidden(m, 'elo_change') ? <HiddenChange /> : isNum(m.elo_change) ? (
      <span className={`font-semibold ${m.result === 'Win' ? 'text-accent-green' : 'text-accent-red'}`}>{signed(m.elo_change)}</span>
    ) : null
  )

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose} data-track-label="Close match details (backdrop)">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Match details"
        className="bg-bg-surface border border-border rounded-lg shadow-xl max-w-md w-full mx-4 p-5 max-h-[90vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
        data-track-label="Match details"
      >
        <div className="flex items-center justify-between gap-3 mb-3">
          <h4 className="flex items-center gap-2 min-w-0 font-semibold text-text-primary">
            {badge}
            <span className="truncate">vs {m.opponent || 'Opponent'}</span>
          </h4>
          <button type="button" onClick={onClose} aria-label="Close" className="text-text-muted hover:text-text-primary text-lg leading-none">&times;</button>
        </div>
        <dl className="text-sm">
          <Row label="Type">{type}</Row>
          {avatars && <Row label="Your Avatar">{avatars.player}</Row>}
          {avatars && <Row label="Their Avatar">{avatars.opponent}</Row>}
          {change && <Row label="Rating change">{change}</Row>}
          {(isNum(m.opponent_rating) || m.opponent_rating_provisional) && (
            <Row label="Opponent"><OpponentRating match={m} className="" /></Row>
          )}
          {m.first_player && <Row label="Play/Draw">{m.first_player}</Row>}
          {m.match_time ? <Row label="Length">{m.match_time} min</Row> : null}
          {m.voice != null && <Row label="Voice">{m.voice ? 'Yes' : 'No'}</Row>}
          {played && <Row label="Date">{played}</Row>}
          <Row label="Match"><span className="break-all">#{m.match_id}</span></Row>
          {note && <Row label="Note"><span className="whitespace-pre-wrap">{note}</span></Row>}
        </dl>
        <div className="flex flex-wrap items-center gap-2 mt-4">
          {onExplain && <button type="button" onClick={onExplain} className={BUTTON}>Why this rating change?</button>}
          {m.opponent_id && <Link to={`/player/${m.opponent_id}`} className={BUTTON}>Opponent&apos;s profile</Link>}
          {replayUrl && <a href={replayUrl} target="_blank" rel="noopener noreferrer" className={BUTTON}>Watch replay</a>}
          {deckUrl && <a href={deckUrl} target="_blank" rel="noopener noreferrer" className={BUTTON}>Deck</a>}
          {snapshot}
        </div>
      </div>
    </div>
  )
}
