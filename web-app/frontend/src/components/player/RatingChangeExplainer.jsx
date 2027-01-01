import { isNum, signed } from '@/utils/provisional'
import useLifetimeAvatarPilot from '@/hooks/useLifetimeAvatarPilot'

/** Chance to win going in from two ratings (the plain Elo curve; Glicko-2 also weighs rating certainty). */
export function winChance(rating, opponentRating) {
  if (!isNum(rating) || !isNum(opponentRating)) return null
  return 1 / (1 + 10 ** ((opponentRating - rating) / 400))
}

/** Short row tag from the win chance going in, or null (no ratings, or a provisional opponent). */
export function odds(match) {
  if (match.opponent_rating_provisional) return null
  const chance = winChance(match.rating_before, match.opponent_rating)
  if (chance === null) return null
  if (chance >= 0.55) return 'You were favored'
  if (chance <= 0.45) return 'You were the underdog'
  return 'Even match'
}

/** One sentence on why this game moved the rating by about this much. */
export function changeReason(match) {
  const win = match.result === 'Win'
  if (match.opponent_rating_provisional) {
    return win
      ? 'Your opponent was still in their first 8 games on that Avatar, so their rating was not settled yet and this win counted for less.'
      : 'Your opponent was still in their first 8 games on that Avatar, so their rating was not settled yet and this loss counted for less.'
  }
  const chance = winChance(match.rating_before, match.opponent_rating)
  if (chance === null) return null
  if (chance < 0.4) {
    return win
      ? 'You beat a higher-rated opponent. Upsets earn the most.'
      : 'You lost to a higher-rated opponent. That was the expected result, so it cost less.'
  }
  if (chance > 0.6) {
    return win
      ? 'You beat a lower-rated opponent. That was the expected result, so it earned less.'
      : 'You lost to a lower-rated opponent. Upsets cost the most.'
  }
  return 'You and your opponent were close in rating, so this was close to an even swing.'
}

/** True when a match has enough to explain beyond the general rules. */
export function hasRatingDetail(m) {
  return isNum(m.rating_before) || isNum(m.opponent_rating) || Boolean(m.opponent_rating_provisional)
}

/** Opponent's rating going into the game: "1712", "Provisional" or null. */
export function OpponentRating({ match, className = 'text-xs text-text-muted' }) {
  if (match.opponent_rating_provisional) {
    return (
      <span className={className} title="Opponent was in their first 8 games on that Avatar" data-testid="opponent-rating">
        Rating: Provisional
      </span>
    )
  }
  if (!isNum(match.opponent_rating)) return null
  return (
    <span className={className} title="Opponent's Avatar rating going into this game" data-testid="opponent-rating">
      Rating {Math.round(match.opponent_rating)}
    </span>
  )
}

const RULES = [
  ['Each Avatar has its own rating.', 'The number is how much the rating on the Avatar you played went up or down in that game.'],
  ['The rating gap matters most.', 'Beat someone rated above you and you gain a lot. Lose to someone rated below you and you lose a lot. The expected result only moves it a little.'],
  ['New Avatars swing more.', 'While an Avatar has few games its rating is still settling, so each game moves it further. After about 20 games the swings get smaller.'],
  ['Big upsets are cushioned.', "If you lose to a player whose lifetime rating is well below yours, part of the loss is taken off: nothing up to a 150-point lifetime gap, rising to half off at a 300-point gap or more. Sorcery is swingy, and one bad game shouldn't cost too much."],
  ["Your opponent's games count too.", 'Against an opponent whose Avatar is still new (provisional), the result counts for less either way.'],
  ['Inactivity decay comes off first.', 'If an Avatar sat idle long enough to decay, that comes off before your next game, so "before" can be lower than where you left it.'],
  ['First 8 games are provisional.', 'Changes show as a dash until an Avatar has 8 games.'],
]
const LIFETIME_RULE = ['Lifetime Avatar rating never resets.', 'Every Ranked game also moves a second rating on that Avatar that carries across seasons (Season 9 on) and never decays.']

/** Popup explaining a match's rating change, or (with no match) how the number works in general. */
export default function RatingChangeExplainer({ match, onClose }) {
  const lifetimeOn = useLifetimeAvatarPilot()
  const rules = lifetimeOn ? [...RULES, LIFETIME_RULE] : RULES
  const chance = match && !match.opponent_rating_provisional ? winChance(match.rating_before, match.opponent_rating) : null
  const reason = match ? changeReason(match) : null
  const changed = match && isNum(match.elo_change)
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div
        role="dialog"
        aria-label="Rating change explained"
        className="bg-bg-surface border border-border rounded-lg shadow-xl max-w-md w-full mx-4 p-5 max-h-[90vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-3">
          <h4 className="text-sm font-semibold text-text-primary">
            {changed ? `Why ${signed(match.elo_change)}?` : 'How the rating number works'}
          </h4>
          <button onClick={onClose} aria-label="Close" className="text-text-muted hover:text-text-primary text-lg leading-none">&times;</button>
        </div>

        {match && (hasRatingDetail(match) || (lifetimeOn && isNum(match.lifetime_avatar_change))) && (
          <div className="rounded border border-border bg-bg-raised/50 p-3 mb-3 text-sm space-y-1.5" data-testid="rating-detail">
            {isNum(match.rating_before) && (
              <div className="flex justify-between gap-3">
                <span className="text-text-muted">You{match.player_avatar ? ` (${match.player_avatar})` : ''}</span>
                <span className="font-medium whitespace-nowrap">
                  {Math.round(match.rating_before)} &rarr; {Math.round(match.rating_after)}{' '}
                  <span className={match.result === 'Win' ? 'text-accent-green' : 'text-accent-red'}>({signed(match.elo_change)})</span>
                </span>
              </div>
            )}
            <div className="flex justify-between gap-3">
              <span className="text-text-muted">{match.opponent || 'Opponent'}{match.opponent_avatar ? ` (${match.opponent_avatar})` : ''}</span>
              <span className="font-medium whitespace-nowrap">
                {match.opponent_rating_provisional ? 'Provisional' : isNum(match.opponent_rating) ? Math.round(match.opponent_rating) : '-'}
              </span>
            </div>
            {lifetimeOn && isNum(match.lifetime_avatar_change) && (
              <div className="flex justify-between gap-3" data-testid="lifetime-avatar-change">
                <span className="text-text-muted">Lifetime{match.player_avatar ? ` ${match.player_avatar}` : ' Avatar'} rating</span>
                <span className="font-medium whitespace-nowrap">
                  {isNum(match.lifetime_avatar_before) && isNum(match.lifetime_avatar_after)
                    ? <>{Math.round(match.lifetime_avatar_before)} &rarr; {Math.round(match.lifetime_avatar_after)}{' '}</>
                    : null}
                  <span className={match.lifetime_avatar_change >= 0 ? 'text-accent-green' : 'text-accent-red'}>({signed(match.lifetime_avatar_change)})</span>
                </span>
              </div>
            )}
            {chance !== null && (
              <div className="flex justify-between gap-3">
                <span className="text-text-muted">Your win chance going in</span>
                <span className="font-medium">about {Math.round(chance * 100)}%</span>
              </div>
            )}
            {reason && <p className="text-xs text-text-secondary pt-1">{reason}</p>}
          </div>
        )}

        <ul className="space-y-2 text-xs text-text-secondary">
          {rules.map(([head, body]) => (
            <li key={head}><span className="font-semibold text-text-primary">{head}</span> {body}</li>
          ))}
        </ul>
        <p className="text-[11px] text-text-muted mt-3">
          Ratings use Glicko-2. Win chance is a rough guide from the two ratings.
        </p>
      </div>
    </div>
  )
}
