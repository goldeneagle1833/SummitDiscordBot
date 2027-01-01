import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { PROVISIONAL_GAMES } from '@/utils/provisional'

// Players listed when one avatar is picked
const LADDER_SHOWN = 25

function avatarArt(avatar, files) {
  const file = avatar ? getAvatarImagePath(avatar, files) : null
  return file ? sizedImage(`/avatar-images/${file}`, 96) : null
}

function ladderLink(avatar) {
  return `/avatars/top-players?avatar=${encodeURIComponent(avatar)}&ladder=lifetime&sort=elo`
}

/**
 * The Rating Leaderboards page's Lifetime Avatar board: each player's rating on each avatar across
 * every season (Season 9 on), never reset. With no avatar picked it lists
 * every avatar with its #1; picking one shows that avatar's ladder. Settled
 * entries only (8+ games), like the season board's ranks.
 */
export default function LifetimeAvatarLeaderboard({ data, avatarImageFiles = [], userId = null }) {
  const [picked, setPicked] = useState('')
  const avatars = useMemo(() => (data?.avatars || [])
    .map((a) => ({ ...a, settled: (a.entries || []).filter((e) => !e.provisional && e.elo != null) }))
    .filter((a) => a.settled.length > 0), [data])
  const byTop = useMemo(
    () => [...avatars].sort((a, b) => b.settled[0].elo - a.settled[0].elo || a.avatar.localeCompare(b.avatar)),
    [avatars],
  )
  const isMine = (e) => userId != null && String(e.user_id) === String(userId)

  if (!avatars.length) {
    return (
      <p className="text-center text-text-muted py-8">
        No lifetime avatar ratings yet. An entry shows after {PROVISIONAL_GAMES} Ranked games on one avatar.
      </p>
    )
  }

  const selected = avatars.find((a) => a.avatar === picked)

  return (
    <div className="space-y-4">
      <div className="flex flex-col md:flex-row md:items-end md:justify-between gap-3">
        <label className="flex items-center gap-2 text-sm text-text-muted">
          Avatar
          <select
            value={picked}
            onChange={(e) => setPicked(e.target.value)}
            className="h-11 rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
            aria-label="Pick an avatar"
          >
            <option value="">Every avatar's #1</option>
            {avatars.map((a) => <option key={a.avatar} value={a.avatar}>{a.avatar}</option>)}
          </select>
        </label>
        <p className="max-w-lg text-[13px] leading-relaxed text-text-muted md:text-right">
          Each player's rating on each avatar across every season since Season 9. It never resets and never decays.
          An entry shows after {PROVISIONAL_GAMES} Ranked games.
        </p>
      </div>

      <div className="overflow-x-auto bg-bg-surface border border-border rounded-[10px]">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs uppercase tracking-wider">
              <th className="hidden sm:table-cell py-3 px-2 sm:px-4 w-12 text-text-muted font-semibold">#</th>
              {selected
                ? <th className="py-3 px-2 sm:px-4 text-text-muted font-semibold">Player</th>
                : (
                  <>
                    <th className="py-3 px-2 sm:px-4 text-text-muted font-semibold">Avatar</th>
                    <th className="py-3 px-2 sm:px-4 text-text-muted font-semibold">Top player</th>
                  </>
                )}
              <th className="py-3 px-2 sm:px-4 text-right text-text-muted font-semibold">Rating</th>
              <th className="hidden sm:table-cell py-3 px-2 sm:px-4 text-right text-text-muted font-semibold">Games</th>
            </tr>
          </thead>
          <tbody>
            {selected
              ? selected.settled.slice(0, LADDER_SHOWN).map((e) => (
                <tr key={e.user_id} className={`border-b border-border last:border-0 ${isMine(e) ? 'bg-secondary/10' : ''}`}>
                  <td className="py-2.5 px-2 sm:px-4 tabular-nums text-text-muted">{e.rank}</td>
                  <td className="py-2.5 px-2 sm:px-4">
                    <Link to={`/player/${e.user_id}/avatar/${encodeURIComponent(selected.avatar)}`} className="font-semibold text-text-primary hover:text-secondary">
                      {e.display_name}
                    </Link>
                  </td>
                  <td className="py-2.5 px-2 sm:px-4 text-right font-bold text-secondary tabular-nums">{e.elo}</td>
                  <td className="hidden sm:table-cell py-2.5 px-2 sm:px-4 text-right tabular-nums text-text-muted">{e.games}</td>
                </tr>
              ))
              : byTop.map((a, i) => {
                const top = a.settled[0]
                const art = avatarArt(a.avatar, avatarImageFiles)
                return (
                  <tr key={a.avatar} className={`border-b border-border last:border-0 ${isMine(top) ? 'bg-secondary/10' : ''}`}>
                    <td className="hidden sm:table-cell py-2.5 px-2 sm:px-4 tabular-nums text-text-muted">{i + 1}</td>
                    <td className="py-2.5 px-2 sm:px-4">
                      <button
                        type="button"
                        onClick={() => setPicked(a.avatar)}
                        className="flex items-center gap-2 text-left hover:text-secondary"
                        title={`See the ${a.avatar} lifetime ladder`}
                      >
                        {art && <img src={art} alt="" loading="lazy" className="w-7 h-7 sm:w-8 sm:h-8 rounded-full object-cover object-top shrink-0" />}
                        <span className="font-semibold text-text-primary text-[13px] sm:text-sm">{a.avatar}</span>
                      </button>
                    </td>
                    <td className="py-2.5 px-2 sm:px-4">
                      <Link to={`/player/${top.user_id}/avatar/${encodeURIComponent(a.avatar)}`} className="text-text-primary hover:text-secondary">
                        {top.display_name}
                      </Link>
                      <span className="block text-xs text-text-muted">{a.settled.length} rated</span>
                    </td>
                    <td className="py-2.5 px-2 sm:px-4 text-right font-bold text-secondary tabular-nums">{top.elo}</td>
                    <td className="hidden sm:table-cell py-2.5 px-2 sm:px-4 text-right tabular-nums text-text-muted">{top.games}</td>
                  </tr>
                )
              })}
          </tbody>
        </table>
      </div>
      {selected && (
        <p className="text-sm">
          <Link to={ladderLink(selected.avatar)} className="text-secondary hover:underline">
            Full {selected.avatar} lifetime ladder &rarr;
          </Link>
        </p>
      )}
    </div>
  )
}
