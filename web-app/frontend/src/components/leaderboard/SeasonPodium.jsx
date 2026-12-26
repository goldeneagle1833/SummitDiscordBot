import { Link } from 'react-router-dom'
import RingedPicture from '@/components/player/RingedPicture'
import NameBadges from '@/components/player/NameBadges'

const PODIUM = [
  { label: '1st', text: 'text-secondary', border: 'border-t-secondary', ring: 'w-20 h-20 sm:w-24 sm:h-24', rating: 'text-4xl' },
  { label: '2nd', text: 'text-gray-300', border: 'border-t-gray-300', ring: 'w-16 h-16 sm:w-20 sm:h-20', rating: 'text-3xl' },
  { label: '3rd', text: 'text-amber-600', border: 'border-t-amber-600', ring: 'w-16 h-16 sm:w-20 sm:h-20', rating: 'text-3xl' },
]

export const winPct = (w = 0, l = 0) => (w + l > 0 ? (w / (w + l)) * 100 : 0)

export function Record({ wins = 0, losses = 0 }) {
  return (
    <span className="whitespace-nowrap">
      <span className="text-accent-green">{wins || 0}</span>
      <span className="text-text-muted">-</span>
      <span className={losses ? 'text-accent-red' : 'text-text-muted'}>{losses || 0}</span>
    </span>
  )
}

/** Win share bar plus the W-L record (table rows, md and up). */
export function RecordBar({ wins = 0, losses = 0 }) {
  return (
    <div className="flex items-center gap-3">
      <div className="flex-1 min-w-[60px] h-1.5 rounded-full bg-red-900/50 overflow-hidden" aria-hidden="true">
        <div className="h-full bg-accent-green" style={{ width: `${winPct(wins, losses)}%` }} />
      </div>
      <span className="text-sm min-w-[56px]"><Record wins={wins} losses={losses} /></span>
    </div>
  )
}

function PodiumCard({ entry, place, eloKey, artSrc, avatarMode, onAvatar }) {
  const style = PODIUM[place]
  return (
    <Link
      to={`/player/${entry.id}`}
      data-testid={`season-podium-${place + 1}`}
      className={`relative overflow-hidden rounded-xl border border-border border-t-4 ${style.border} bg-bg-surface hover:border-secondary/60 transition-colors ${place === 0 ? 'sm:order-2 sm:pt-6' : place === 1 ? 'sm:order-1' : 'sm:order-3'}`}
    >
      {artSrc && (
        <img
          src={artSrc}
          alt=""
          title={entry.avatar || undefined}
          data-testid="season-podium-art"
          className="absolute inset-0 w-full h-full object-cover object-[50%_25%] opacity-45"
        />
      )}
      <span aria-hidden="true" className="absolute inset-0 bg-gradient-to-t from-bg-base via-bg-base/80 to-bg-base/30" />
      <span className="relative flex flex-col items-center gap-2 px-4 pt-5 pb-5 text-center">
        <span className={`text-xs font-bold uppercase tracking-[0.14em] ${style.text}`}>{style.label}</span>
        <RingedPicture
          playerId={entry.id}
          name={entry.name}
          avatar={avatarMode ? entry.avatar : null}
          className={style.ring}
          large
          eager
        />
        <span className="flex flex-wrap justify-center items-center gap-x-1.5 gap-y-1">
          <span className="text-base sm:text-lg font-bold text-white break-all">{entry.name}</span>
          <NameBadges playerId={entry.id} />
        </span>
        {avatarMode && entry.avatar && (
          <span className="text-sm text-text-muted" data-testid="season-podium-avatar">
            {onAvatar ? onAvatar(entry) : entry.avatar}
          </span>
        )}
        <span className={`font-display leading-none ${style.rating} ${style.text}`}>{entry[eloKey]}</span>
        <span className="flex flex-wrap justify-center items-center gap-x-4 gap-y-1 text-sm text-text-muted">
          <Record wins={entry.wins} losses={entry.losses} />
          <span>{winPct(entry.wins, entry.losses).toFixed(1)}%</span>
        </span>
      </span>
    </Link>
  )
}

/**
 * Top three of a season ladder: profile picture, rating, record, and (Avatar
 * seasons) the entry's Avatar art behind the card.
 */
export default function SeasonPodium({ entries, eloKey = 'event_elo', artFor = () => null, avatarMode = false, onAvatar }) {
  if (!entries.length) return null
  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 sm:items-end mb-6" data-testid="season-podium">
      {entries.slice(0, 3).map((entry, i) => (
        <PodiumCard
          key={entry.entry_id || entry.id}
          entry={entry}
          place={i}
          eloKey={eloKey}
          artSrc={artFor(entry)}
          avatarMode={avatarMode}
          onAvatar={onAvatar}
        />
      ))}
    </div>
  )
}
