import { Link, useNavigate } from 'react-router-dom'
import { rowLink } from '@/utils/rowClick'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { topPlayersLink } from '@/components/leaderboard/AvatarBadges'

// Avatars waiting just outside the 8, listed under the table
const NEXT_UP_SHOWN = 3

function avatarArt(avatar, files) {
  const file = avatar ? getAvatarImagePath(avatar, files) : null
  return file ? sizedImage(`/avatar-images/${file}`, 96) : null
}

const record = (p) => `${p.wins}-${p.losses}`

/**
 * The home page's Underdog board: the running season's weakest avatars by
 * Avatar Score, weakest first, and the player each one sends to the
 * underdog bracket right now (best Avatar Score with enough games on it).
 */
export default function UnderdogLeaderboard({ data, avatarImageFiles = [], userId = null }) {
  const navigate = useNavigate()
  const avatars = data?.avatars || []
  const minGames = data?.min_games || 10
  const field = avatars.filter((a) => a.player)
  if (!field.length) {
    return (
      <p className="text-center text-text-muted py-8">
        No avatar has a player with {minGames} games yet.
      </p>
    )
  }

  const lastIn = avatars.reduce((last, a, i) => (a.player ? i : last), -1)
  const open = avatars.slice(0, lastIn).filter((a) => !a.player && !a.excluded).map((a) => a.avatar)
  const nextUp = avatars
    .slice(lastIn + 1)
    .filter((a) => !a.excluded)
    .slice(0, NEXT_UP_SHOWN)
  const leftOut = data?.left_out || []
  const isMine = (p) => userId != null && String(p.user_id) === String(userId)

  return (
    <div className="space-y-4">
      <div className="overflow-x-auto bg-bg-surface border border-border rounded-[10px]">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs uppercase tracking-wider">
              <th className="hidden sm:table-cell py-3 px-3 sm:px-4 w-12 text-text-muted font-semibold">#</th>
              <th className="py-3 px-3 sm:px-4 text-text-muted font-semibold">Avatar</th>
              <th className="py-3 px-3 sm:px-4 text-right text-text-muted font-semibold" title="Avatar Score this season, as on the Avatars page">Score</th>
              <th className="py-3 px-3 sm:px-4 text-text-muted font-semibold">Sends</th>
            </tr>
          </thead>
          <tbody>
            {field.map((a, i) => {
              const p = a.player
              const art = avatarArt(a.avatar, avatarImageFiles)
              return (
                <tr
                  key={a.avatar}
                  onClick={rowLink(navigate, `/player/${p.user_id}`)}
                  data-track-label="Leaderboard row"
                  className={`cursor-pointer border-b border-border/50 ${isMine(p) ? 'bg-brand-panel/50 font-semibold' : 'hover:bg-bg-elevated/40'}`}
                >
                  <td className="hidden sm:table-cell py-2.5 px-3 sm:px-4 text-text-muted">{i + 1}</td>
                  <td className="py-2.5 px-3 sm:px-4">
                    <Link to={topPlayersLink(a.avatar)} className="group inline-flex items-center gap-2 sm:gap-3">
                      {art && (
                        <img
                          src={art}
                          alt=""
                          width={32}
                          height={32}
                          loading="lazy"
                          className="w-7 h-7 sm:w-8 sm:h-8 shrink-0 rounded-full object-cover object-top ring-1 ring-secondary/60"
                        />
                      )}
                      <span>
                        <span className="block text-text group-hover:text-secondary transition-colors">{a.avatar}</span>
                        <span className="block text-xs text-text-muted">{a.games} games</span>
                      </span>
                    </Link>
                  </td>
                  <td className="py-2.5 px-3 sm:px-4 text-right font-semibold whitespace-nowrap">{a.avatar_score}</td>
                  <td className="py-2.5 px-3 sm:px-4">
                    <Link to={`/player/${p.user_id}`} className="block hover:text-secondary transition-colors">
                      {p.display_name}
                      {isMine(p) && (
                        <span className="ml-2 text-[10px] font-bold tracking-wider px-2 py-0.5 rounded-full bg-secondary text-bg-dark">YOU</span>
                      )}
                    </Link>
                    <span className="block text-xs text-text-muted">
                      {record(p)} · score {p.avatar_score}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="text-[13px] leading-relaxed text-text-muted space-y-1">
        {open.length > 0 && (
          <p>
            <span className="text-text font-semibold">Open:</span> {open.join(', ')} (nobody with {minGames} games, or its players took another avatar)
          </p>
        )}
        {nextUp.length > 0 && (
          <p>
            <span className="text-text font-semibold">Next up:</span>{' '}
            {nextUp.map((a) => `${a.avatar} (${a.avatar_score})`).join(', ')}
          </p>
        )}
        {leftOut.length > 0 && (
          <p>
            <span className="text-text font-semibold">Left out this season:</span> {leftOut.join(', ')}
          </p>
        )}
      </div>
    </div>
  )
}
