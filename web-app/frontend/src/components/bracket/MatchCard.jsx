import { useState } from 'react'
import { Link } from 'react-router-dom'
import { HiddenChange } from '@/components/common/Provisional'
import { isHidden } from '@/utils/provisional'

function Side({
  seed,
  name,
  userId,
  avatar,
  isWinner,
  isLoser,
  reported,
  fromBye,
  eloChange,
  eloHidden = false,
  linkTo = true,
  dragHandlers,
  highlighted = false,
  followHandlers,
}) {
  if (!name) {
    return (
      <div
        className="flex items-center gap-2 pr-2.5 py-2 text-sm text-text-muted border-l-2 border-transparent"
        {...(dragHandlers?.dropOnly || {})}
      >
        <span className="w-7 shrink-0 text-right text-[11px] font-mono text-text-muted/50">–</span>
        <span className="w-5 h-5 shrink-0 rounded-sm border border-dashed border-border" />
        <span className="text-xs uppercase tracking-wider">TBD</span>
      </div>
    )
  }

  return (
    <div
      className={`flex items-center gap-2 pr-2.5 py-2 text-sm border-l-2 transition-colors ${
        isWinner ? 'border-secondary bg-secondary/[0.04] font-semibold text-text-primary' : 'border-transparent'
      } ${isLoser ? 'text-text-muted' : ''} ${
        dragHandlers ? 'cursor-grab active:cursor-grabbing hover:bg-bg-elevated' : ''
      } ${highlighted ? '!bg-primary/15 !text-primary' : ''} ${followHandlers ? 'cursor-pointer' : ''}`}
      data-highlighted={highlighted || undefined}
      {...(dragHandlers?.props || {})}
      {...(followHandlers || {})}
    >
      <span
        className={`w-7 shrink-0 text-right text-[11px] font-mono tabular-nums ${
          isWinner ? 'text-secondary' : 'text-text-muted'
        }`}
      >
        {seed}
      </span>

      {avatar ? (
        <img
          src={avatar}
          alt=""
          loading="lazy"
          className={`w-5 h-5 shrink-0 rounded-sm object-cover ${isLoser ? 'grayscale opacity-60' : ''}`}
          onError={(e) => {
            e.target.style.visibility = 'hidden'
          }}
        />
      ) : (
        <span className="w-5 h-5 shrink-0 rounded-sm bg-bg-elevated" />
      )}

      {userId && linkTo ? (
        <Link
          to={`/player/${userId}`}
          className={`truncate hover:text-primary transition-colors ${isLoser ? 'line-through decoration-1' : ''}`}
        >
          {name}
        </Link>
      ) : (
        <span className={`truncate ${isLoser ? 'line-through decoration-1' : ''}`}>{name}</span>
      )}

      {fromBye && (
        <span
          className="text-[10px] uppercase tracking-wide text-text-muted"
          title="Advanced on a first-round bye"
        >
          bye
        </span>
      )}
      {reported && <span className="ml-auto text-xs text-amber-400">reported</span>}
      {eloChange != null && !reported && (
        <span
          className={`ml-auto text-[11px] ${eloChange > 0 ? 'text-accent-green' : 'text-accent-red'}`}
          title="Lifetime Rating from this match"
        >
          {eloChange > 0 ? `+${eloChange}` : eloChange}
        </span>
      )}
      {eloHidden && !reported && <HiddenChange className="ml-auto text-[11px]" />}
      {isWinner && !reported && eloChange == null && !eloHidden && (
        <span className="ml-auto text-[11px] font-bold tracking-wider text-secondary">W</span>
      )}
    </div>
  )
}

/**
 * One slot in the tree. Shows both seats, who won, and - for the two players
 * involved - the buttons to settle it.
 *
 * With `onSwap` the two names become draggable: dropping one on another swaps
 * their seeds, which is how the admin arranges a draft before publishing - or,
 * on a live bracket, trades two players' seats before either has played.
 */
export default function MatchCard({
  match,
  onReport,
  onConfirm,
  onOpenTable,
  onAdminAction,
  isAdmin,
  canSettleOwn = true,
  onSwap,
  avatars = {},
  followSeed = null,
  onFollow,
}) {
  const [replayInput, setReplayInput] = useState(null)
  const complete = match.state === 'complete' || match.state === 'bye'
  const reportedWinner = match.state === 'reported' ? match.reported_winner_id : null
  const needsViewer = match.viewer_can_report || match.viewer_can_confirm

  const p1Wins = complete && String(match.winner_seed) === String(match.p1_seed)
  const p2Wins = complete && String(match.winner_seed) === String(match.p2_seed)

  // Ranked lifetime ELO, shown on the seat it moved.
  const rated = match.elo_applied_at != null
  const p1Elo = rated ? (p1Wins ? match.winner_elo_change : match.loser_elo_change) : null
  const p2Elo = rated ? (p2Wins ? match.winner_elo_change : match.loser_elo_change) : null
  // Provisional (first 8 games) changes come back null with a _hidden flag
  const p1EloHidden = rated && isHidden(match, p1Wins ? 'winner_elo_change' : 'loser_elo_change')
  const p2EloHidden = rated && isHidden(match, p2Wins ? 'winner_elo_change' : 'loser_elo_change')

  // A seat that has already been played, reported or given a table is a
  // result rather than a pairing, so it cannot be dragged or dropped on.
  const dragFor = (seed, slot) => {
    if (!onSwap || !seed || match[`p${slot}_movable`] === false) return null
    return {
      props: {
        draggable: true,
        onDragStart: (e) => {
          e.dataTransfer.setData('text/plain', String(seed))
          e.dataTransfer.effectAllowed = 'move'
        },
        onDragOver: (e) => {
          e.preventDefault()
          e.dataTransfer.dropEffect = 'move'
        },
        onDrop: (e) => {
          e.preventDefault()
          e.stopPropagation()
          const from = Number(e.dataTransfer.getData('text/plain'))
          if (from && from !== seed) onSwap(from, seed)
        },
      },
    }
  }

  // Following a player: their seats light up and every match they are not in
  // fades back, which leaves their path through the bracket standing out.
  const following = followSeed != null
  const isFollowed = (seed) => following && seed != null && String(seed) === String(followSeed)
  const onPath = isFollowed(match.p1_seed) || isFollowed(match.p2_seed)
  const followFor = (seed) => {
    if (!onFollow || !seed || onSwap) return undefined
    return {
      onMouseEnter: () => onFollow('hover', seed),
      onMouseLeave: () => onFollow('hover', null),
      // A tap pins the path (and a second tap lets it go). Taps on the name
      // itself still open the player's profile.
      onClick: (e) => {
        if (e.target.closest('a')) return
        onFollow('pin', seed)
      },
    }
  }

  return (
    <div
      className={`bg-bg-surface border rounded-sm overflow-hidden w-full md:w-60 transition-[opacity,border-color] ${
        following && !onPath ? 'opacity-35' : ''
      } ${onPath ? '!border-primary' : ''} ${
        needsViewer
          ? 'border-secondary'
          : match.playable && !complete
            ? 'border-border hover:border-text-muted'
            : 'border-border'
      }`}
    >
      <Side
        seed={match.p1_seed}
        name={match.p1_name}
        userId={match.p1_user_id}
        avatar={avatars[String(match.p1_user_id)]}
        isWinner={p1Wins}
        isLoser={complete && !p1Wins && !!match.p2_name}
        reported={reportedWinner && String(reportedWinner) === String(match.p1_user_id)}
        fromBye={match.p1_from_bye}
        eloChange={p1Elo}
        eloHidden={p1EloHidden}
        linkTo={!onSwap}
        dragHandlers={dragFor(match.p1_seed, 1)}
        highlighted={isFollowed(match.p1_seed)}
        followHandlers={followFor(match.p1_seed)}
      />
      <div className="border-t border-border" />
      <Side
        seed={match.p2_seed}
        name={match.p2_name}
        userId={match.p2_user_id}
        avatar={avatars[String(match.p2_user_id)]}
        isWinner={p2Wins}
        isLoser={complete && !p2Wins && !!match.p1_name}
        reported={reportedWinner && String(reportedWinner) === String(match.p2_user_id)}
        fromBye={match.p2_from_bye}
        eloChange={p2Elo}
        eloHidden={p2EloHidden}
        linkTo={!onSwap}
        dragHandlers={dragFor(match.p2_seed, 2)}
        highlighted={isFollowed(match.p2_seed)}
        followHandlers={followFor(match.p2_seed)}
      />

      {match.viewer_can_report && (
        <button
          onClick={() => onReport(match)}
          className="w-full px-3 py-1.5 text-xs font-medium bg-secondary text-black hover:bg-secondary-dark transition-colors"
        >
          Report result
        </button>
      )}

      {match.viewer_can_confirm && (
        <div className="flex border-t border-border">
          <button
            onClick={() => onConfirm(match, true)}
            className="flex-1 px-2 py-1.5 text-xs font-medium text-accent-green hover:bg-accent-green/10 transition-colors"
          >
            Confirm
          </button>
          <button
            onClick={() => onConfirm(match, false)}
            className="flex-1 px-2 py-1.5 text-xs font-medium text-accent-red hover:bg-accent-red/10 transition-colors border-l border-border"
          >
            Dispute
          </button>
        </div>
      )}

      {match.state === 'reported' && !match.viewer_can_confirm && (
        <p className="px-3 py-1 text-xs text-amber-400 bg-bg-raised">
          Awaiting confirmation
        </p>
      )}

      {/* Play Sorcery Online table — only ever shown to the two players */}
      {match.viewer_table_url && (
        <a
          href={match.viewer_table_url}
          target="_blank"
          rel="noopener noreferrer"
          className="block px-3 py-1.5 text-xs font-medium text-center bg-primary/15 text-primary hover:bg-primary/25 transition-colors border-t border-border"
        >
          Join your table
        </a>
      )}

      {!match.viewer_table_url && match.viewer_can_open_table && (
        <button
          onClick={() => onOpenTable?.(match)}
          className="w-full px-3 py-1.5 text-xs font-medium text-primary hover:bg-primary/10 transition-colors border-t border-border"
        >
          Open table on Play Sorcery Online
        </button>
      )}

      {match.viewer_is_player && !match.viewer_table_url && match.decks_missing?.length > 0 && (
        <p className="px-3 py-1 text-[11px] text-text-muted bg-bg-raised border-t border-border">
          Table opens once {match.decks_missing.join(' and ')} submit a decklist
        </p>
      )}

      {match.replay_url && (
        <a
          href={match.replay_url}
          target="_blank"
          rel="noopener noreferrer"
          className="block px-3 py-1.5 text-xs text-center text-secondary hover:underline border-t border-border"
        >
          Watch replay
          {!match.replay_public && (
            <span className="text-text-muted"> · hidden until the bracket ends</span>
          )}
        </a>
      )}

      {isAdmin && onAdminAction && match.playable && (
        <div className="flex border-t border-border text-xs">
          {!complete && (canSettleOwn || !match.viewer_is_player) && (
            <>
              <button
                onClick={() => onAdminAction('result', match, match.p1_user_id)}
                className="flex-1 px-1 py-1 text-text-muted hover:text-text-primary"
                title={`Give the win to ${match.p1_name}`}
              >
                ▲ win
              </button>
              <button
                onClick={() => onAdminAction('result', match, match.p2_user_id)}
                className="flex-1 px-1 py-1 text-text-muted hover:text-text-primary border-l border-border"
                title={`Give the win to ${match.p2_name}`}
              >
                ▼ win
              </button>
            </>
          )}
          {complete && (canSettleOwn || !match.viewer_is_player) && (
            <button
              onClick={() => onAdminAction('reset', match)}
              className="flex-1 px-1 py-1 text-accent-red hover:bg-accent-red/10"
            >
              Reset
            </button>
          )}
          <button
            onClick={() => setReplayInput(replayInput === null ? (match.replay_url || '') : null)}
            className="flex-1 px-1 py-1 text-text-muted hover:text-text-primary border-l border-border"
          >
            {match.replay_url ? 'Edit replay' : 'Replay'}
          </button>
        </div>
      )}

      {isAdmin && replayInput !== null && (
        <form
          className="px-2 py-2 border-t border-border space-y-1"
          onSubmit={(e) => {
            e.preventDefault()
            onAdminAction('replay', match, replayInput.trim())
            setReplayInput(null)
          }}
        >
          <input
            value={replayInput}
            onChange={(e) => setReplayInput(e.target.value)}
            placeholder="Play Sorcery Online replay link"
            aria-label={`Replay link for match ${match.match_no}`}
            className="w-full bg-bg-raised border border-border rounded-sm px-2 py-1 text-xs"
          />
          <div className="flex gap-1">
            <button
              type="submit"
              className="flex-1 px-1 py-1 text-xs rounded-sm bg-secondary text-black font-medium"
            >
              Save
            </button>
            {match.replay_url && (
              <button
                type="button"
                onClick={() => {
                  onAdminAction('clear-replay', match)
                  setReplayInput(null)
                }}
                className="px-2 py-1 text-xs text-accent-red"
              >
                Remove
              </button>
            )}
          </div>
        </form>
      )}
    </div>
  )
}
