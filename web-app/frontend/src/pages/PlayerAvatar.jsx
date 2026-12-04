import { useState, useEffect, useMemo } from 'react'
import { useParams, Link, useNavigate, useSearchParams } from 'react-router-dom'
import { getPlayer, getPlayerAvatarStats } from '@/api/players'
import { get } from '@/api/client'
import Spinner from '@/components/ui/Spinner'
import StatCard from '@/components/player/StatCard'
import { BigStat, ProfilePicture } from '@/components/player/PlayerHeader'
import { useAvatarArt } from '@/components/player/AvatarArtCard'
import AvatarMatchups from '@/components/player/AvatarMatchups'
import MatchFilters from '@/components/player/MatchFilters'
import MatchHistoryTable from '@/components/player/MatchHistoryTable'
import ExternalMatches from '@/components/player/ExternalMatches'
import EditDeckModal from '@/components/player/EditDeckModal'
import { PreconMatchHistory, usePreconPlayer, withPreconFilters } from '@/components/player/PlayerPrecon'
import { useShowcase } from '@/components/player/ProfileShowcase'
import { ProvisionalTag } from '@/components/common/Provisional'
import { DecayTag } from '@/components/common/DecayTag'
import { provisionalOf } from '@/utils/provisional'
import { getAvatarImagePath } from '@/utils/avatarBadges'
import { sizedImage } from '@/utils/sizedImage'
import { getWinRateColor } from '@/utils/winRateColor'
import usePageTitle from '@/hooks/usePageTitle'

const PER_PAGE_OPTIONS = [15, 25, 50]

function shortDate(value) {
  if (!value) return null
  const d = new Date(String(value).replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

/** Last games on this avatar, newest first (same squares as the Avatars tab). */
function Form({ results = [] }) {
  if (!results.length) return null
  return (
    <div className="flex items-center gap-1" aria-label={`Last ${results.length} games, newest first: ${results.join(' ')}`}>
      {results.map((r, i) => (
        <span
          key={i}
          aria-hidden="true"
          className={`w-5 h-5 rounded text-[10px] font-bold flex items-center justify-center ${
            r === 'W' ? 'bg-secondary text-black' : 'bg-white/15 text-text-muted'
          }`}
        >
          {r}
        </span>
      ))}
    </div>
  )
}

/** A rating figure for the hero card: the number (and rank), or the provisional tag. */
function RatingStat({ entry, elo, rank, label, decay = null, decayIn = null, decayPaused = false }) {
  const prov = provisionalOf(entry)
  if (prov) {
    return (
      <div>
        <div className="h-10 flex items-end">
          <ProvisionalTag games={prov.games} className="px-2.5 py-1 rounded-full bg-bg-raised border border-border text-sm" />
        </div>
        <div className="text-sm text-text-muted mt-1.5">{label}</div>
      </div>
    )
  }
  if (elo == null) return null
  return (
    <div>
      <BigStat value={elo} label={`${label}${rank != null ? ` · #${rank}` : ''}`} gold />
      <DecayTag decay={decay} inDays={decayIn} paused={decayPaused} className="text-xs block mt-1" />
    </div>
  )
}

/**
 * One player's games on one avatar, laid out like their profile: a hero card
 * (their picture and the avatar's art), then Overview / Matchups / Matches tabs.
 * The Matches tab is the profile's match history with its filters, locked to
 * this avatar, so both pages always offer the same tools.
 */
export default function PlayerAvatar() {
  const { playerId, avatarName } = useParams()
  const navigate = useNavigate()
  const routeAvatar = decodeURIComponent(avatarName).replace(/-/g, ' ')

  // Period and tab live in the URL so a view can be linked to
  const [searchParams, setSearchParams] = useSearchParams()
  const period = searchParams.get('event') || 'lifetime'
  const tab = searchParams.get('tab') || 'matches'
  const setParam = (key, value, fallback) => {
    const next = new URLSearchParams(searchParams)
    if (value === fallback) next.delete(key)
    else next.set(key, value)
    setSearchParams(next, { replace: true })
  }
  const setPeriod = (value) => setParam('event', value, 'lifetime')
  const setTab = (id) => setParam('tab', id, 'matches')

  const [events, setEvents] = useState(null)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  // The profile's match data (history, filters, picture), always filtered to this avatar
  const [profile, setProfile] = useState(null)
  const [profileLoading, setProfileLoading] = useState(true)
  const [matchFilters, setMatchFilters] = useState({})
  const [page, setPage] = useState(1)
  const [perPage, setPerPage] = useState(15)
  const [externalPage, setExternalPage] = useState(1)
  const [reloadKey, setReloadKey] = useState(0)
  const [editDeck, setEditDeck] = useState(null)

  const showcase = useShowcase(playerId)
  const precon = usePreconPlayer(playerId)

  usePageTitle(data ? `${data.avatar} - ${data.player_name}` : 'Avatar Stats')

  useEffect(() => {
    get('/api/events').then(setEvents).catch(() => {})
  }, [])

  // A different avatar or period starts the filters and paging over
  const viewKey = `${playerId}|${routeAvatar}|${period}`
  const [lastViewKey, setLastViewKey] = useState(viewKey)
  if (lastViewKey !== viewKey) {
    setLastViewKey(viewKey)
    setMatchFilters({})
    setPage(1)
    setExternalPage(1)
  }

  useEffect(() => {
    let active = true
    setLoading(true)
    getPlayerAvatarStats(playerId, decodeURIComponent(avatarName), { event: period })
      .then((d) => {
        if (!active) return
        setData(d)
        setError(null)
      })
      .catch((err) => active && setError(err.message))
      .finally(() => active && setLoading(false))
    return () => { active = false }
  }, [playerId, avatarName, period])

  const lockedAvatar = data?.avatar || routeAvatar
  const filters = useMemo(() => ({ ...matchFilters, avatar: lockedAvatar }), [matchFilters, lockedAvatar])

  useEffect(() => {
    let active = true
    setProfileLoading(true)
    getPlayer(playerId, { event: period, source: 'bot', page, perPage, casualPage: 1, externalPage, filters })
      .then((d) => active && setProfile(d))
      .catch(() => {})
      .finally(() => active && setProfileLoading(false))
    return () => { active = false }
  }, [playerId, period, page, perPage, externalPage, filters, reloadKey])

  // "Everyone" compares like the Avatars tab: the running event's avatar stats
  // are admin-only, so everyone else sees all events there
  const isAdmin = Boolean(profile?.is_admin)
  const communityPeriod = period === 'current' && !isAdmin ? 'lifetime' : period
  const { imageFiles, community } = useAvatarArt(communityPeriod)

  if (loading && !data) return <Spinner className="py-20" />
  if (error && !data) return <p className="text-center text-accent-red py-8">{error}</p>
  if (!data) return null

  const onPlay = data.on_play || {}
  const onDraw = data.on_draw || {}
  const knownMatchups = (data.matchups || [])
    .filter((m) => m.opponent_avatar !== 'Unknown')
    .map((m) => ({ ...m, total_games: m.total }))
  const pastEvents = events?.events?.filter((e) => !e.is_active) || []
  // Lifetime avatar ELO on this avatar (Glicko-2, Season 9 on); null before then
  const lifetime = data.lifetime_avatar_elo
  const sameAvatar = (name) => String(name || '').toLowerCase() === String(data.avatar).toLowerCase()
  // This avatar's rating in the selected event (avatar-rated seasons only)
  const eventEntry = (profile?.avatar_event_elo?.entries || []).find((e) => sameAvatar(e.avatar))
  const perf = (profile?.avatar_performance || []).find((a) => sameAvatar(a.name))
  const otherAvatars = (profile?.avatar_performance || []).filter((a) => !a.hidden || sameAvatar(a.name))
  const everyone = community[data.avatar]
  const everyoneLabel = communityPeriod === period ? 'Everyone' : 'Everyone (all events)'
  const diff = everyone?.win_rate != null && data.total > 0 ? Math.round((data.win_rate - everyone.win_rate) * 10) / 10 : null
  const artFile = getAvatarImagePath(data.avatar, imageFiles)
  const pickedElements = showcase?.elements || []
  const elements = pickedElements.length ? pickedElements : (showcase?.ring_elements || [])
  const playerName = profile?.name || data.player_name
  const vis = profile?.profile_visibility || {}
  const lastPlayed = shortDate(perf?.last_played)

  const switchAvatar = (name) => {
    const qs = searchParams.toString()
    navigate(`/player/${playerId}/avatar/${encodeURIComponent(name)}${qs ? `?${qs}` : ''}`)
  }

  const tabs = [
    { id: 'overview', label: 'Overview' },
    knownMatchups.length > 0 && { id: 'matchups', label: 'Matchups' },
    { id: 'matches', label: 'Matches' },
  ].filter(Boolean)
  const activeTab = tabs.some((t) => t.id === tab) ? tab : 'matches'
  const filtersActive = Object.keys(profile?.match_filters?.active || {}).some((k) => k !== 'avatar')

  return (
    <div className="space-y-6">
      <Link to={`/player/${playerId}`} className="text-sm text-secondary hover:underline">
        &larr; Back to Profile
      </Link>

      {/* Hero card: the profile's layout with the avatar's art behind it */}
      <section aria-label="Player avatar" className="relative overflow-hidden rounded-2xl border border-border bg-bg-surface">
        {artFile && (
          <>
            {/* Phones: a banner of art behind the name; wider screens: the right side */}
            <div
              aria-hidden="true"
              data-testid="avatar-hero-art"
              className="absolute inset-x-0 top-0 h-60 md:inset-x-auto md:right-0 md:inset-y-0 md:h-auto md:w-3/5 bg-cover opacity-60 md:opacity-70"
              style={{ backgroundImage: `url('${sizedImage(`/avatar-images/${artFile}`, 800)}')`, backgroundPosition: '50% 30%' }}
            />
            <div aria-hidden="true" className="absolute inset-x-0 top-0 h-60 md:hidden bg-gradient-to-t from-bg-surface via-bg-surface/70 to-bg-surface/40" />
            <div aria-hidden="true" className="absolute inset-0 hidden md:block bg-gradient-to-r from-bg-surface via-bg-surface/85 to-bg-surface/25" />
          </>
        )}
        <div className="relative p-5 sm:p-7 flex flex-wrap gap-6 sm:gap-8 items-center" style={artFile ? { textShadow: '0 1px 4px rgba(0,0,0,0.85)' } : undefined}>
          <div className="flex items-center gap-5 flex-[1_1_380px] min-w-0">
            <Link to={`/player/${playerId}`} aria-label={`${playerName}'s profile`} className="shrink-0">
              <ProfilePicture
                name={playerName}
                src={profile?.avatar_url}
                card={profile?.picture_kind === 'card' ? profile?.picture_card : null}
                elements={elements}
              />
            </Link>
            <div className="min-w-0 flex flex-col gap-2">
              <Link to={`/player/${playerId}`} className="text-sm font-semibold text-secondary hover:underline self-start">
                {playerName}
              </Link>
              <h1 className="text-3xl sm:text-4xl font-display text-text-primary leading-tight break-words">{data.avatar}</h1>
              <p className="text-sm text-text-muted">
                {data.total} {data.total === 1 ? 'game' : 'games'}
                {lastPlayed && ` · last ${lastPlayed}`}
              </p>
              <Form results={perf?.form} />
            </div>
          </div>

          <div className="flex flex-wrap gap-8">
            {data.total > 0 && (
              <div>
                <div className="text-4xl font-extrabold leading-none tabular-nums" style={{ color: getWinRateColor(data.win_rate) }}>
                  {data.win_rate}%
                </div>
                <div className="text-sm text-text-muted mt-1.5">{data.wins} W · {data.losses} L</div>
              </div>
            )}
            {eventEntry && (
              <RatingStat
                entry={eventEntry}
                elo={eventEntry.event_elo}
                rank={eventEntry.rank}
                label="Event Rating"
                decay={eventEntry.decay}
                decayIn={eventEntry.decay_in_days}
                decayPaused={eventEntry.decay_paused}
              />
            )}
            {lifetime && (
              <RatingStat entry={lifetime} elo={lifetime.elo} rank={lifetime.rank} label="Lifetime avatar rating" />
            )}
          </div>

          <div className="flex flex-col gap-2.5 w-full sm:w-auto">
            {otherAvatars.length > 1 && (
              <label className="flex flex-col gap-1 text-xs text-text-muted">
                Avatar
                <select
                  value={otherAvatars.find((a) => sameAvatar(a.name))?.name || ''}
                  onChange={(e) => switchAvatar(e.target.value)}
                  className="h-11 min-w-[180px] rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
                >
                  {!perf && <option value="">{data.avatar}</option>}
                  {otherAvatars.map((a) => (
                    <option key={a.name} value={a.name}>{a.name} ({a.wins + a.losses})</option>
                  ))}
                </select>
              </label>
            )}
            <label className="flex flex-col gap-1 text-xs text-text-muted">
              Period
              <select
                value={period}
                onChange={(e) => setPeriod(e.target.value)}
                className="h-11 min-w-[180px] rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
              >
                <option value="lifetime">Lifetime</option>
                <option value="current">Current Event</option>
                {pastEvents.map((ev) => (
                  <option key={ev.event_id} value={String(ev.event_id)}>{ev.event_name}</option>
                ))}
              </select>
            </label>
          </div>
        </div>
      </section>

      {loading && <Spinner className="py-4" />}
      {error && <p className="text-center text-accent-red">{error}</p>}

      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-border">
        <nav aria-label="Avatar sections" className="flex flex-wrap gap-x-6" role="tablist">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={activeTab === t.id}
              onClick={() => setTab(t.id)}
              className={`min-h-11 px-1 text-[15px] font-semibold border-b-[3px] -mb-px transition-colors ${
                activeTab === t.id
                  ? 'text-text-primary border-secondary'
                  : 'text-text-muted border-transparent hover:text-text-primary'
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </div>

      {data.total === 0 && (
        <p className="text-center text-text-muted py-8">
          {period === 'lifetime' ? 'No matches found with this avatar.' : 'No matches with this avatar in this period.'}
        </p>
      )}

      {activeTab === 'overview' && data.total > 0 && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <StatCard label="Wins" value={<span className="text-accent-green">{data.wins}</span>} />
            <StatCard label="Losses" value={<span className="text-accent-red">{data.losses}</span>} />
            <StatCard label="Win Rate" value={`${data.win_rate}%`} />
            <StatCard label="Total Games" value={data.total} />
            {lifetime && (
              <StatCard
                label="Lifetime avatar rating"
                value={provisionalOf(lifetime)
                  ? <ProvisionalTag games={provisionalOf(lifetime).games} className="text-sm" />
                  : <>{lifetime.elo}{lifetime.rank != null && <span className="text-sm text-text-muted"> · #{lifetime.rank}</span>}</>}
              />
            )}
            {onPlay.total > 0 && (
              <StatCard label="On the Play" value={`${onPlay.win_rate}% (${onPlay.wins}/${onPlay.total})`} />
            )}
            {onDraw.total > 0 && (
              <StatCard label="On the Draw" value={`${onDraw.win_rate}% (${onDraw.wins}/${onDraw.total})`} />
            )}
            {diff != null && (
              <StatCard
                label={`${everyoneLabel} on ${data.avatar}`}
                value={(
                  <>
                    {everyone.win_rate}%{' '}
                    <span className={`text-sm ${diff > 0 ? 'text-secondary' : 'text-text-muted'}`}>
                      (you {diff > 0 ? '+' : ''}{diff})
                    </span>
                  </>
                )}
              />
            )}
          </div>
          {knownMatchups.length > 0 && (
            <div className="flex justify-end gap-6">
              <button type="button" onClick={() => setTab('matchups')} className="text-sm font-semibold text-secondary hover:underline">
                Matchups &rarr;
              </button>
              <button type="button" onClick={() => setTab('matches')} className="text-sm font-semibold text-secondary hover:underline">
                See all matches &rarr;
              </button>
            </div>
          )}
        </div>
      )}

      {activeTab === 'matchups' && (
        <AvatarMatchups matchups={knownMatchups} />
      )}

      {activeTab === 'matches' && (
        <div className="space-y-6">
          {!profile && profileLoading && <Spinner className="py-8" />}
          {!profile && !profileLoading && (
            <p className="text-center text-text-muted py-8">Could not load the match history.</p>
          )}
          {profile && (
            <>
              <MatchFilters
                filters={filters}
                locked={{ avatar: lockedAvatar }}
                data={withPreconFilters(profile.match_filters, precon, filters)}
                onChange={(next) => {
                  const { avatar: _locked, ...rest } = next
                  setMatchFilters(rest)
                  setPage(1)
                  setExternalPage(1)
                }}
              />

              <div className={profileLoading ? 'opacity-60 transition-opacity' : undefined}>
                <MatchHistoryTable
                  title={`Match History on ${data.avatar}`}
                  subtitle={profile.match_filters?.casual?.wins + profile.match_filters?.casual?.losses > 0 ? 'Casual games do not affect ratings.' : undefined}
                  matches={profile.matches}
                  emptyText={filtersActive ? 'No matches fit these filters.' : `No ${data.avatar} matches in this period.`}
                  pagination={profile.pagination}
                  playerId={playerId}
                  isOwner={profile.is_owner}
                  profileVisibility={vis}
                  perPage={perPage}
                  perPageOptions={PER_PAGE_OPTIONS}
                  onPageChange={setPage}
                  onPerPageChange={(pp) => { setPerPage(pp); setPage(1) }}
                  onEditDeck={profile.is_owner ? (matchId, url) => setEditDeck({ matchId, url }) : undefined}
                  onMatchUpdate={() => setReloadKey((k) => k + 1)}
                />
              </div>

              <PreconMatchHistory data={precon} filters={filters} hideWhenEmpty />

              {profile.external_matches?.length > 0 && (
                <ExternalMatches
                  matches={profile.external_matches}
                  stats={profile.external_stats}
                  pagination={profile.external_pagination}
                  playerId={playerId}
                  onPageChange={setExternalPage}
                />
              )}
            </>
          )}
        </div>
      )}

      {editDeck && (
        <EditDeckModal
          matchId={editDeck.matchId}
          currentUrl={editDeck.url}
          eloSource="bot"
          onClose={() => setEditDeck(null)}
          onSaved={() => setReloadKey((k) => k + 1)}
        />
      )}
    </div>
  )
}
