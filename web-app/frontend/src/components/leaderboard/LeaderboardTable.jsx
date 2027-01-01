import { useState } from 'react'
import { Link } from 'react-router-dom'
import NameBadges from '@/components/player/NameBadges'
import { guildBackdrop, useGuildTags } from '@/components/guilds/GuildBits'
import RingedPicture from '@/components/player/RingedPicture'
import { VoiceGamesCell } from '@/components/leaderboard/VoiceGames'
import { ProvisionalTag } from '@/components/common/Provisional'
import { provisionalOf } from '@/utils/provisional'
import { DecayTag } from '@/components/common/DecayTag'

const SHOW_OPTIONS = [
  { value: 16, label: 'Top 16' },
  { value: 32, label: 'Top 32' },
  { value: 50, label: 'Top 50' },
  { value: 100, label: 'Top 100' },
  { value: Infinity, label: 'All Players' },
]

const RANK_MEDALS = ['\u{1F947}', '\u{1F948}', '\u{1F949}']

export default function LeaderboardTable({
  data = [],
  columns = 'lifetime',
  voiceRequirement = null,
  eloLabel = 'Event Rating',
  // Glicko-2 seasons: ranked games an entry needs to count for top cut (0 = none)
  topCutMinGames = 0,
}) {
  const [showCount, setShowCount] = useState(16)
  const guildOf = useGuildTags()
  // Avatar-mode seasons rate each player/avatar pair: rows carry an avatar
  const showAvatar = columns === 'event' && data.some((entry) => entry.avatar)
  // Event rows carry a season record once the API has one (live events and
  // archived events with their matches on file)
  const showRecord = columns === 'event' && data.some((entry) => entry.wins != null || entry.losses != null)

  const visible = data.slice(0, showCount === Infinity ? data.length : showCount)
  // Provisional (Glicko-2, < 8 games) rows get no rank and do not take rank
  // positions from settled players: position counts settled rows only.
  let settled = 0
  const positions = visible.map((entry) => (provisionalOf(entry) ? null : settled++))

  if (!data.length) {
    return <p className="text-text-muted text-center py-8">No data available.</p>
  }

  return (
    <div>
      <div className="flex justify-center mb-4">
        <label className="text-sm text-text-muted mr-2 self-center">Show:</label>
        <select
          value={showCount}
          onChange={(e) => setShowCount(e.target.value === 'Infinity' ? Infinity : Number(e.target.value))}
          className="bg-bg-surface border border-border rounded px-2 py-1 text-sm"
        >
          {SHOW_OPTIONS.map(({ value, label }) => (
            <option key={label} value={value}>{label}</option>
          ))}
        </select>
      </div>

      {columns === 'event' && topCutMinGames > 0 && (
        <p className="text-xs text-text-muted mb-2 px-1" data-testid="top-cut-min-note">
          An entry needs {topCutMinGames} ranked games this season to count for top cut.
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="border-b border-border">
            <tr>
              <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider w-12">#</th>
              <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider">Player</th>
              {showAvatar && (
                <th className="px-3 py-2 text-left text-xs font-semibold text-text-muted uppercase tracking-wider">Avatar</th>
              )}
              {columns === 'lifetime' && (
                <>
                  <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider hidden sm:table-cell">Rating</th>
                  <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider hidden sm:table-cell">W/L</th>
                  <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider">Win %</th>
                </>
              )}
              {columns === 'event' && voiceRequirement && (
                <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider" title="Ranked voice games this season">Voice</th>
              )}
              {showRecord && (
                <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider">W/L</th>
              )}
              {columns === 'event' && (
                <th className="px-3 py-2 text-right text-xs font-semibold text-text-muted uppercase tracking-wider">{eloLabel}</th>
              )}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {visible.map((entry, index) => {
              const prov = provisionalOf(entry)
              const position = positions[index]
              const rankDisplay = position == null ? '' : position < 3 ? RANK_MEDALS[position] : `#${position + 1}`
              const totalGames = (entry.wins || 0) + (entry.losses || 0)
              const winPct = totalGames > 0 ? ((entry.wins / totalGames) * 100).toFixed(1) : '0.0'
              const playerId = entry.id || entry.user_id
              // Guild members: their main guild's banner behind the row
              const backdrop = guildBackdrop(guildOf(playerId), 'row')

              return (
                <tr key={entry.entry_id || playerId} className="hover:bg-bg-elevated transition-colors" style={backdrop || undefined}>
                  <td className="px-3 py-2 text-sm text-text-muted">{rankDisplay}</td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2.5">
                      <Link to={`/player/${playerId}`} tabIndex={-1} aria-hidden="true" className="shrink-0">
                        <RingedPicture playerId={playerId} name={entry.name || entry.display_name} avatar={entry.avatar} />
                      </Link>
                      <div className="min-w-0">
                        <Link
                          to={`/player/${playerId}`}
                          className="text-sm font-medium hover:text-primary transition-colors"
                        >
                          {entry.name || entry.display_name}
                        </Link>
                        <NameBadges playerId={playerId} className="ml-2" />
                      </div>
                    </div>
                  </td>
                  {showAvatar && (
                    <td className="px-3 py-2 text-sm text-text-muted">{entry.avatar}</td>
                  )}
                  {columns === 'lifetime' && (
                    <>
                      <td className="px-3 py-2 text-sm text-right hidden sm:table-cell">
                        {prov ? <ProvisionalTag games={prov.games} /> : entry.elo}
                      </td>
                      <td className="px-3 py-2 text-sm text-right hidden sm:table-cell">
                        <span className="text-accent-green">{entry.wins || 0}</span>
                        {'-'}
                        <span className="text-accent-red">{entry.losses || 0}</span>
                      </td>
                      <td className="px-3 py-2 text-sm text-right">{winPct}%</td>
                    </>
                  )}
                  {columns === 'event' && voiceRequirement && (
                    <td className="px-3 py-2 text-sm text-right">
                      <VoiceGamesCell count={entry.voice_games} requirement={voiceRequirement} />
                    </td>
                  )}
                  {showRecord && (
                    <td className="px-3 py-2 text-sm text-right whitespace-nowrap">
                      <span className="text-accent-green">{entry.wins || 0}</span>
                      {'-'}
                      <span className="text-accent-red">{entry.losses || 0}</span>
                    </td>
                  )}
                  {columns === 'event' && (
                    <td className="px-3 py-2 text-sm text-right whitespace-nowrap">
                      {topCutMinGames > 0 && entry.top_cut_eligible === false && !prov && (
                        <span
                          className="mr-2 text-xs text-text-muted"
                          title={`Needs ${topCutMinGames} ranked games to count for top cut`}
                        >
                          not yet eligible
                        </span>
                      )}
                      {prov ? <ProvisionalTag games={prov.games} /> : (
                        // Phones: the decay tag sits under the rating so the rating stays in view
                        <span className="inline-flex flex-col items-end sm:flex-row-reverse sm:items-center sm:gap-2 align-middle">
                          <span>{entry.event_elo}</span>
                          <DecayTag decay={entry.decay} inDays={entry.decay_in_days} paused={entry.decay_paused} className="text-xs" />
                        </span>
                      )}
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
