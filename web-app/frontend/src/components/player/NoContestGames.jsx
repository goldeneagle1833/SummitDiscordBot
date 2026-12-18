import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getNoContests } from '@/api/players'
import { parseServerTime } from '@/components/admin/DataExportsSection'

const PER_PAGE = 10

export const noContestBadge = (
  <span className="text-xs font-bold px-1.5 py-0.5 rounded bg-text-muted/20 text-text-muted whitespace-nowrap">No Contest</span>
)

function when(value) {
  const d = parseServerTime(value)
  if (isNaN(d.getTime())) return value || '-'
  return d.toLocaleString(undefined, { month: 'numeric', day: 'numeric', year: '2-digit', hour: 'numeric', minute: '2-digit' })
}

const REPORTED_BY = { you: 'Reported by you', opponent: 'Reported by opponent' }

/**
 * Profile Matches tab: Play Sorcery Online tables reported as a no contest.
 * Never rated and never counted in records or stats. Hidden when there are none.
 */
export default function NoContestGames({ playerId }) {
  const [data, setData] = useState(null)
  const [page, setPage] = useState(1)

  useEffect(() => {
    let live = true
    getNoContests(playerId, page, PER_PAGE)
      .then((d) => { if (live) setData(d) })
      .catch(() => { if (live) setData(null) })
    return () => { live = false }
  }, [playerId, page])

  useEffect(() => { setPage(1) }, [playerId])

  const games = data?.games || []
  const pg = data?.pagination
  if (!games.length) return null

  return (
    <section data-testid="no-contest-games">
      <h3 className="text-lg font-semibold text-text-primary mb-1">No Contest Games</h3>
      <p className="text-xs text-text-muted mb-3">
        Games reported as a no contest on Play Sorcery Online. They don't change ratings or records unless a moderator picked the winner, which makes them a normal match.
      </p>
      <ul className="divide-y divide-border/50 border-y border-border/50">
        {games.map((g) => (
          <li key={g.id} className="py-2.5 text-sm flex flex-wrap items-center gap-x-3 gap-y-1">
            {noContestBadge}
            <span className="text-text-muted">vs</span>
            <Link to={`/player/${g.opponent_id}`} className="text-secondary hover:underline font-medium break-words">
              {g.opponent_name}
            </Link>
            <span className="text-xs text-text-muted">{g.queue_label}</span>
            {(g.avatar || g.opponent_avatar) && (
              <span className="text-xs text-text-muted">{g.avatar || '?'} vs {g.opponent_avatar || '?'}</span>
            )}
            {g.winner_picked && (
              <span className="text-xs font-semibold text-secondary">
                Moderator picked {g.winner_picked.won ? 'a win' : 'a loss'}
                {g.winner_picked.match_id ? ` · Match #${g.winner_picked.match_id}` : ''}
              </span>
            )}
            {g.reported_by && (
              <span className={`text-xs ${g.reported_by === 'you' ? 'text-secondary' : 'text-text-muted'}`}>{REPORTED_BY[g.reported_by]}</span>
            )}
            <span className="text-xs text-text-muted sm:ml-auto whitespace-nowrap">{when(g.reported_at)}</span>
          </li>
        ))}
      </ul>
      {pg && pg.total_pages > 1 && (
        <div className="flex items-center justify-center gap-3 mt-3 text-sm">
          <button
            type="button"
            disabled={!pg.has_previous}
            onClick={() => setPage(pg.current_page - 1)}
            className="px-3 py-1.5 bg-bg-raised border border-border rounded hover:border-secondary disabled:opacity-40 disabled:cursor-not-allowed"
          >
            &larr; Prev
          </button>
          <span>Page {pg.current_page} of {pg.total_pages}</span>
          <button
            type="button"
            disabled={!pg.has_next}
            onClick={() => setPage(pg.current_page + 1)}
            className="px-3 py-1.5 bg-bg-raised border border-border rounded hover:border-secondary disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Next &rarr;
          </button>
        </div>
      )}
    </section>
  )
}
