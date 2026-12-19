/**
 * Inactivity decay on a Glicko-2 avatar rating: an avatar (8+ games, the top cut minimum) not
 * played for 10 days loses 10 points a day until it is played again.
 *
 * `decay` (points lost since the last game) shows "-30 idle" in amber;
 * otherwise `inDays` (1 or 2) shows a muted "decays in 2d" warning.
 * `paused` (an admin stopped this player's decay clock) shows "decay paused",
 * after any points already lost.
 * Renders nothing when none applies.
 */
export const DECAY_RULE = 'Avatars with 8+ games not played for 10 days lose 10 points a day until played again (never below 1500).'

export function DecayTag({ decay, inDays, paused = false, className = 'text-xs' }) {
  if (paused) {
    return (
      <span
        className={`text-sky-400 whitespace-nowrap ${className}`}
        title={`Rating decay is paused by an admin${decay > 0 ? ` (${decay} points were lost before the pause)` : ''}. ${DECAY_RULE}`}
        data-testid="decay-paused-tag"
      >
        {decay > 0 ? `-${decay} idle · paused` : 'decay paused'}
      </span>
    )
  }
  if (decay > 0) {
    return (
      <span
        className={`text-amber-400 whitespace-nowrap ${className}`}
        title={`Lost ${decay} points to inactivity. ${DECAY_RULE}`}
        data-testid="decay-tag"
      >
        {`-${decay} idle`}
      </span>
    )
  }
  if (inDays > 0) {
    return (
      <span
        className={`text-text-muted whitespace-nowrap ${className}`}
        title={`Starts losing points in ${inDays} day${inDays === 1 ? '' : 's'}. ${DECAY_RULE}`}
        data-testid="decay-soon-tag"
      >
        {`decays in ${inDays}d`}
      </span>
    )
  }
  return null
}

export default DecayTag
