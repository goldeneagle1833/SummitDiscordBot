import { Link } from 'react-router-dom'
import { StatBox } from '@/components/leaderboard/LimitedLeaderboardContent'

const RANK_MEDALS = ['\u{1F947}', '\u{1F948}', '\u{1F949}']

function Record({ wins, losses }) {
  return (
    <span>
      <span className="text-accent-green">{wins}</span>-<span className="text-accent-red">{losses}</span>
    </span>
  )
}

/** The champion dragon as the row's name, the player as a tag under it. */
export function ChampionName({ row }) {
  return (
    <div className="min-w-0">
      <div className="font-display text-lg leading-tight text-white truncate" data-testid="champion-name">
        {row.champion}
      </div>
      <Link
        to={`/player/${row.player_id}`}
        className="inline-flex items-center mt-1 text-[11px] font-semibold px-2 py-0.5 rounded-full bg-red-500/15 border border-red-400/30 text-red-300 hover:text-white hover:border-red-300"
        data-testid="champion-player-tag"
      >
        {row.player_name}
      </Link>
    </div>
  )
}

function LadderTable({ rows, unranked = false }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-border">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider w-12">#</th>
            <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider">Champion</th>
            <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider">Rating</th>
            <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider">W-L</th>
            <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider hidden sm:table-cell">Win %</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((row) => (
            <tr key={`${row.player_id}-${row.champion}`} className="hover:bg-bg-elevated/50">
              <td className="px-3 py-3 text-sm text-text-muted">
                {unranked ? '–' : row.rank <= 3 ? RANK_MEDALS[row.rank - 1] : `#${row.rank}`}
              </td>
              <td className="px-3 py-3">
                <ChampionName row={row} />
              </td>
              <td className={`px-3 py-3 text-sm text-right font-semibold ${unranked ? 'text-text-muted' : 'text-white'}`}>
                {row.rating}
              </td>
              <td className="px-3 py-3 text-sm text-right">
                <Record wins={row.wins} losses={row.losses} />
              </td>
              <td className="px-3 py-3 text-sm text-right text-text-muted hidden sm:table-cell">{row.win_rate}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Dragonlord ladder: stats, ranked champions, then champions still under the game minimum. */
export function DragonlordLadder({ data }) {
  const standings = data?.standings || []
  const stats = data?.stats || {}
  const ranked = standings.filter((r) => r.ranked)
  const unranked = standings.filter((r) => !r.ranked)
  if (!standings.length) {
    return (
      <div className="rounded-soft border border-border bg-bg-surface p-8 text-center text-text-muted">
        No Dragonlord games yet. Join the Dragonlord Only queue with a Dragonlord deck and one
        Unique Dragon in its collection to put your champion on the board.
      </div>
    )
  }
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <StatBox label="Games" value={stats.games || 0} />
        <StatBox label="Players" value={stats.players || 0} />
        <StatBox label="Champions on the board" value={stats.entries || 0} />
        <StatBox label="Different dragons" value={stats.champions || 0} />
      </div>
      {ranked.length > 0 && (
        <div className="rounded-soft border border-border bg-bg-surface">
          <LadderTable rows={ranked} />
        </div>
      )}
      {unranked.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold text-text-muted mb-2">
            Under {data.min_ranked_games} games (not ranked yet)
          </h3>
          <div className="rounded-soft border border-border bg-bg-surface">
            <LadderTable rows={unranked} unranked />
          </div>
        </div>
      )}
    </div>
  )
}
