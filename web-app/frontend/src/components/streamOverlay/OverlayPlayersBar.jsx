import { useEffect, useState } from 'react'
import { getAvatarImageFiles } from '@/api/cards'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { usePlayerStats, pct } from './useOverlay'

/**
 * The match bar: both players side by side with their rating and record for
 * the chosen period, their record on the Avatar they play and that Avatar's
 * record against the opponent's. Aggregate numbers only, never deck lists.
 */
export default function OverlayPlayersBar({ state }) {
  const [files, setFiles] = useState([])
  useEffect(() => { getAvatarImageFiles().then((f) => setFiles(f || [])).catch(() => {}) }, [])
  if (!state) return null
  const [a, b] = state.players || []
  const shown = !state.players_hidden && (a || b)

  return (
    <div className={`transition-opacity duration-300 ${shown ? 'opacity-100' : 'opacity-0'}`} data-testid="overlay-players">
      {state.title && (
        <div className="mx-auto mb-2 w-fit rounded-full border border-secondary/70 bg-[#0d1117]/90 px-5 py-1 font-display text-[1.4em] text-secondary">
          {state.title}
        </div>
      )}
      <div className="grid grid-cols-[1fr_auto_1fr] items-stretch gap-3">
        <PlayerSide player={a} opponent={b} period={state.period} periodLabel={state.period_label} files={files} />
        <div className="flex items-center font-display text-[2em] text-secondary drop-shadow">vs</div>
        <PlayerSide player={b} opponent={a} period={state.period} periodLabel={state.period_label} files={files} flip />
      </div>
    </div>
  )
}

function PlayerSide({ player, opponent, period, periodLabel, files, flip = false }) {
  const stats = usePlayerStats(player, period)
  if (!player) return <div />
  const profile = stats?.profile
  const av = stats?.avatar
  const art = player.avatar ? getAvatarImagePath(player.avatar, files) : null
  const label = periodLabel || (period === 'lifetime' ? 'Lifetime' : 'Season')
  const rating = profile?.displayed_elo
  const rank = profile?.displayed_rank
  const vs = opponent?.avatar && av?.matchups?.find((m) => m.opponent_avatar === opponent.avatar)

  return (
    <div className={`relative overflow-hidden rounded-2xl border-2 border-secondary/80 bg-[#0d1117]/90 shadow-[0_8px_30px_rgba(0,0,0,0.6)] ${flip ? 'text-right' : ''}`}>
      {art && (
        <img
          src={sizedImage(`/avatar-images/${art}`, 800)}
          alt=""
          className={`absolute inset-y-0 ${flip ? 'left-0' : 'right-0'} h-full w-1/2 object-cover opacity-40`}
          style={{ maskImage: `linear-gradient(to ${flip ? 'right' : 'left'}, black, transparent)`, WebkitMaskImage: `linear-gradient(to ${flip ? 'right' : 'left'}, black, transparent)` }}
        />
      )}
      <div className={`relative flex items-center gap-3 p-3 ${flip ? 'flex-row-reverse' : ''}`}>
        {profile?.avatar_url && (
          <img src={profile.avatar_url} alt="" className="h-[3.6em] w-[3.6em] rounded-full border-2 border-secondary object-cover" />
        )}
        <div className="min-w-0">
          <div className="font-display text-[1.7em] leading-tight text-text-primary truncate">{player.name}</div>
          {player.avatar && <div className="text-[0.95em] text-secondary">{player.avatar}</div>}
        </div>
      </div>
      <div className={`relative flex flex-wrap gap-x-4 gap-y-1 px-3 pb-3 text-[0.95em] ${flip ? 'justify-end' : ''}`}>
        {rating != null && (
          <Fact label={`${label} rating`} value={`${Math.round(rating)}${rank ? ` · #${rank}` : ''}`} />
        )}
        {profile && profile.wins + profile.losses > 0 && (
          <Fact label={`${label} record`} value={`${profile.wins}-${profile.losses} (${pct(profile.win_rate)})`} />
        )}
        {av && av.total > 0 && (
          <Fact label={`On ${player.avatar}`} value={`${av.wins}-${av.losses} (${pct(av.win_rate)})`} />
        )}
        {vs && vs.total > 0 && (
          <Fact label={`vs ${opponent.avatar}`} value={`${vs.wins}-${vs.losses}`} />
        )}
      </div>
    </div>
  )
}

function Fact({ label, value }) {
  return (
    <div>
      <div className="text-[0.7em] uppercase tracking-wider text-brand-sky">{label}</div>
      <div className="font-bold text-text-primary">{value}</div>
    </div>
  )
}
