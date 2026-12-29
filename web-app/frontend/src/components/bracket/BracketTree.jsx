import { useEffect, useRef, useState } from 'react'
import MatchCard from './MatchCard'
import useMediaQuery from '@/hooks/useMediaQuery'

/**
 * The rounds laid out left to right. Each round has half the matches of the
 * one before, so spacing doubles to keep every match beside its feeders.
 */
export default function BracketTree({
  rounds,
  onReport,
  onConfirm,
  onOpenTable,
  onAdminAction,
  isAdmin,
  canSettleOwn = true,
  onSwap,
  avatars = {},
}) {
  const [hoverSeed, setHoverSeed] = useState(null)
  const [pinnedSeed, setPinnedSeed] = useState(null)
  const followSeed = pinnedSeed ?? hoverSeed
  // Phones show one round at a time, picked from pills, opening on the round
  // being played (else the last one). Desktop and pairing edits keep the tree.
  const isWide = useMediaQuery('(min-width: 768px)')
  const [pickedRound, setPickedRound] = useState(null)
  const pillsRef = useRef(null)
  // Keep the round on screen in view in the pill row (sideways only)
  useEffect(() => {
    const nav = pillsRef.current
    const pill = nav?.querySelector('[aria-current="true"]')
    if (!nav || !pill) return
    nav.scrollLeft = Math.max(0, pill.offsetLeft - (nav.clientWidth - pill.offsetWidth) / 2)
  }, [pickedRound, isWide, rounds])

  const follow = (kind, seed) => {
    if (kind === 'hover') setHoverSeed(seed)
    else setPinnedSeed((current) => (String(current) === String(seed) ? null : seed))
  }

  if (!rounds?.length) {
    return <p className="text-text-muted text-center py-8">This bracket has no matches yet.</p>
  }

  const pinnedName = pinnedSeed == null
    ? null
    : rounds
        .flatMap((r) => r.matches)
        .flatMap((m) => [
          [m.p1_seed, m.p1_name],
          [m.p2_seed, m.p2_name],
        ])
        .find(([seed, name]) => name && String(seed) === String(pinnedSeed))?.[1]

  const oneRound = !isWide && !onSwap
  const doneIn = (round) => round.matches.filter((m) => m.state === 'complete' || m.state === 'bye').length
  const currentRound =
    rounds.find((r) => r.matches.some((m) => m.playable && m.state !== 'complete' && m.state !== 'bye')) ||
    rounds.find((r) => doneIn(r) < r.matches.length) ||
    rounds[rounds.length - 1]
  const shownRound = rounds.find((r) => r.round === pickedRound) || currentRound
  const followedPath = oneRound && pinnedSeed != null
    ? rounds.map((r) => ({ round: r, match: r.matches.find((m) => String(m.p1_seed) === String(pinnedSeed) || String(m.p2_seed) === String(pinnedSeed)) })).filter((x) => x.match)
    : []

  if (oneRound) {
    return (
      <div className="pb-4">
        <nav ref={pillsRef} aria-label="Rounds" className="sticky top-16 z-[890] -mx-4 px-4 py-2 mb-3 bg-bg-base/95 backdrop-blur border-b border-border flex gap-1.5 overflow-x-auto [scrollbar-width:none]">
          {rounds.map((round) => {
            const on = round.round === shownRound.round
            const done = doneIn(round)
            const live = round === currentRound && done < round.matches.length
            return (
              <button
                key={round.round}
                type="button"
                onClick={() => setPickedRound(round.round)}
                aria-current={on ? 'true' : undefined}
                data-track-label={`Bracket round pill: ${round.title}`}
                className={`flex-shrink-0 rounded-full border px-3 py-1.5 min-h-[36px] text-[13px] whitespace-nowrap ${
                  on ? 'bg-brand-blue border-brand-blue text-white' : 'bg-bg-surface border-border text-text-secondary'
                }`}
              >
                {round.title}
                <span className="ml-1.5 text-[11px] opacity-70 tabular-nums">{done}/{round.matches.length}</span>
                {live && <span className="ml-1.5 inline-block w-1.5 h-1.5 rounded-full bg-accent-green align-middle" aria-label="being played" />}
              </button>
            )
          })}
        </nav>
        <p className="mb-3 text-xs text-text-muted">
          {pinnedName ? (
            <>
              Following <span className="text-primary font-semibold">{pinnedName}</span>
              {' · '}
              <button type="button" onClick={() => setPinnedSeed(null)} className="underline hover:text-text-primary py-2 -my-2">clear</button>
            </>
          ) : (
            'Tap a player to follow them through every round.'
          )}
        </p>
        {followedPath.length > 0 && (
          <ol className="mb-3 flex flex-wrap gap-1.5 text-xs" aria-label={`${pinnedName}'s path`}>
            {followedPath.map(({ round, match }) => {
              const mine = String(match.p1_seed) === String(pinnedSeed) ? 'p1' : 'p2'
              const won = match.state === 'complete' && match.winner_seed != null ? String(match.winner_seed) === String(pinnedSeed) : null
              const opp = mine === 'p1' ? match.p2_name : match.p1_name
              return (
                <li key={round.round}>
                  <button
                    type="button"
                    onClick={() => setPickedRound(round.round)}
                    className={`rounded border px-2 py-1.5 ${round.round === shownRound.round ? 'border-secondary' : 'border-border'} ${won === true ? 'text-accent-green' : won === false ? 'text-red-400' : 'text-text-secondary'}`}
                  >
                    {round.title}: {won === true ? 'beat' : won === false ? 'lost to' : 'vs'} {opp || 'TBD'}
                  </button>
                </li>
              )
            })}
          </ol>
        )}
        <h3 className="mb-2 text-sm font-semibold text-text-primary">
          {shownRound.title}
          <span className="ml-2 font-normal text-text-muted">
            {doneIn(shownRound)} of {shownRound.matches.length} played
          </span>
        </h3>
        <div className="flex flex-col gap-3" data-testid="bracket-one-round">
          {shownRound.matches.map((match) => (
            <MatchCard
              key={match.match_no}
              match={match}
              onReport={onReport}
              onConfirm={onConfirm}
              onOpenTable={onOpenTable}
              onAdminAction={onAdminAction}
              isAdmin={isAdmin}
              canSettleOwn={canSettleOwn}
              avatars={avatars}
              followSeed={followSeed}
              onFollow={follow}
            />
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="overflow-x-auto pb-4">
      {!onSwap && (
        <p className="mb-3 text-[11px] text-text-muted">
          {pinnedName ? (
            <>
              Following <span className="text-primary font-semibold">{pinnedName}</span>
              {' · '}
              <button
                type="button"
                onClick={() => setPinnedSeed(null)}
                className="underline hover:text-text-primary"
              >
                clear
              </button>
            </>
          ) : (
            'Hover or tap a player to follow their path.'
          )}
        </p>
      )}
      <div className="flex gap-6 min-w-max">
        {rounds.map((round, roundIndex) => {
          const played = round.matches.filter(
            (m) => m.state === 'complete' || m.state === 'bye',
          ).length

          return (
            <div key={round.round} className="flex flex-col">
              <div className="mb-3 flex items-baseline justify-between gap-2 border-b border-border pb-1.5">
                <h3 className="text-[11px] font-semibold uppercase tracking-[0.16em] text-text-primary">
                  {round.title}
                </h3>
                <p className="text-[10px] font-mono tabular-nums text-text-muted">
                  {played}/{round.matches.length} done
                </p>
              </div>
              <div
                className="flex flex-col justify-around flex-1"
                style={{ gap: `${roundIndex * 1.5 + 0.75}rem` }}
              >
                {round.matches.map((match) => (
                  <MatchCard
                    key={match.match_no}
                    match={match}
                    onReport={onReport}
                    onConfirm={onConfirm}
                    onOpenTable={onOpenTable}
                    onAdminAction={onAdminAction}
                    isAdmin={isAdmin}
                    canSettleOwn={canSettleOwn}
                    onSwap={onSwap}
                    avatars={avatars}
                    followSeed={onSwap ? null : followSeed}
                    onFollow={follow}
                  />
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
