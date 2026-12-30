import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getGuildTags, getPlayerGuilds, setMainGuild } from '@/api/guilds'

// A guild's emblem, or its tag on a gold-ringed tile when it has none yet
export function GuildEmblem({ url, tag, size = 'h-12 w-12', className = '' }) {
  return (
    <div className={`${size} flex-shrink-0 rounded-xl overflow-hidden border-2 border-secondary/70 bg-brand-panel shadow-harsh flex items-center justify-center ${className}`}>
      {url ? (
        <img src={url} alt="" className="h-full w-full object-cover" />
      ) : (
        <span className="font-display text-secondary text-sm tracking-wider">{tag}</span>
      )}
    </div>
  )
}

// "12-7 Ranked this season (63%)"
export function SeasonRecord({ season, className = '' }) {
  if (!season || !season.games) return <span className={className}>No Ranked games this season yet</span>
  const rate = season.win_rate ?? Math.round((1000 * season.wins) / season.games) / 10
  return (
    <span className={className}>
      <span className="text-text font-semibold">{season.wins}-{season.losses}</span> Ranked this season
      <span className="text-text-muted"> ({rate}%)</span>
    </span>
  )
}

// Small row of unlocked achievement icons (title on hover)
export function AchievementIcons({ list, max = 8, className = '' }) {
  if (!list?.length) return null
  return (
    <div className={`flex flex-wrap items-center gap-1 ${className}`} aria-label="Achievements">
      {list.slice(0, max).map((a) => (
        <span key={a.key} title={a.title} className="h-7 w-7 rounded-full border border-secondary/60 bg-bg-elevated flex items-center justify-center text-sm">{a.icon}</span>
      ))}
      {list.length > max && <span className="text-xs text-text-muted ml-1">+{list.length - max}</span>}
    </div>
  )
}

export const ROLE_LABELS = { leader: 'Leader', officer: 'Officer', member: 'Member' }

// Guild chips on a player's profile (nothing when they're in no guild).
// The first is the main guild, whose tag shows beside their name; the owner can switch it.
export function ProfileGuilds({ playerId, isOwner = false }) {
  const [guilds, setGuilds] = useState([])
  const load = () => getPlayerGuilds(playerId).then((d) => setGuilds(d.guilds || [])).catch(() => {})
  useEffect(() => {
    let live = true
    getPlayerGuilds(playerId).then((d) => live && setGuilds(d.guilds || [])).catch(() => {})
    return () => { live = false }
  }, [playerId])
  if (!guilds.length) return null
  const makeMain = (g) => setMainGuild(g.id).then(() => { resetGuildTagsCache(); load() }).catch(() => {})
  return (
    <div className="flex flex-wrap items-center gap-1.5" aria-label="Guilds">
      {guilds.map((g) => (
        <Link
          key={g.id}
          to={`/guilds/${g.id}`}
          title={`${g.name} (${ROLE_LABELS[g.role] || g.role})`}
          className="inline-flex items-center gap-1.5 pl-0.5 pr-2.5 py-0.5 rounded-full border border-border bg-bg-elevated/70 hover:border-secondary text-xs"
        >
          <GuildEmblem url={g.emblem_url} tag={g.tag.slice(0, 2)} size="h-5 w-5" className="!rounded-full !border !shadow-none [&>span]:text-[8px]" />
          <span className="font-semibold text-text">{g.name}</span>
          {g.role === 'leader' && <span className="text-secondary" aria-label="Leader">★</span>}
          {guilds.length > 1 && g.is_main && <span className="text-[10px] text-text-muted">[{g.tag}] shown</span>}
        </Link>
      ))}
      {isOwner && guilds.length > 1 && (
        <select
          aria-label="Guild tag beside your name"
          value={guilds.find((g) => g.is_main)?.id || ''}
          onChange={(e) => makeMain(guilds.find((g) => String(g.id) === e.target.value))}
          className="text-[11px] bg-bg-elevated border border-border rounded px-1.5 py-0.5 text-text-muted"
        >
          {guilds.map((g) => <option key={g.id} value={g.id}>Show [{g.tag}] by my name</option>)}
        </select>
      )}
    </div>
  )
}

// Pick the Avatar you stand for in a guild. Taken ones (by other members) are greyed out.
export function IdentityAvatarPicker({ avatars = [], taken = [], value, onChange, className = '', label = 'Your guild Avatar' }) {
  const takenSet = new Set((taken || []).map((a) => a.toLowerCase()))
  return (
    <label className={`block ${className}`}>
      <span className="text-xs text-text-muted">{label}</span>
      <select
        value={value || ''}
        onChange={(e) => onChange(e.target.value)}
        className="w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm"
      >
        <option value="">Pick an Avatar…</option>
        {avatars.map((a) => {
          const isTaken = takenSet.has(a.toLowerCase()) && a !== value
          return <option key={a} value={a} disabled={isTaken}>{a}{isTaken ? ' (taken)' : ''}</option>
        })}
      </select>
      <span className="block text-[11px] text-text-muted mt-1">
        The Avatar you stand for in this guild. You don't have to play it. One member per Avatar.
      </span>
    </label>
  )
}

// One war: both guilds and the score (live while it runs)
export function WarRow({ war }) {
  const c = war.challenger
  const d = war.defender
  const side = (g, alignRight) => (
    <Link to={`/guilds/${g.id}`} className={`flex items-center gap-2 min-w-0 flex-1 ${alignRight ? 'flex-row-reverse text-right' : ''}`}>
      <GuildEmblem url={g.emblem_url} tag={g.tag} size="h-9 w-9" />
      <span className="truncate font-semibold text-sm hover:text-secondary">{g.name}</span>
    </Link>
  )
  const lead = c.wins === d.wins ? null : c.wins > d.wins ? c.id : d.id
  return (
    <li className="bg-bg-surface border border-border rounded-lg px-3 py-2.5 flex items-center gap-2">
      {side(c, false)}
      <div className="text-center px-1 flex-shrink-0">
        <div className="font-display text-xl leading-none">
          <span className={lead === c.id ? 'text-secondary' : ''}>{c.wins}</span>
          <span className="text-text-muted mx-1">-</span>
          <span className={lead === d.id ? 'text-secondary' : ''}>{d.wins}</span>
        </div>
        <div className="text-[10px] text-text-muted uppercase tracking-wider mt-0.5">
          {war.status === 'active' ? `ends ${timeLeft(war.ends_at)}` : 'final'}
        </div>
      </div>
      {side(d, true)}
    </li>
  )
}

export function timeLeft(endsAt) {
  if (!endsAt) return ''
  const ms = new Date(endsAt.replace(' ', 'T') + 'Z') - Date.now()
  if (ms <= 0) return 'now'
  const h = Math.round(ms / 3600000)
  return h >= 48 ? `in ${Math.round(h / 24)} days` : h >= 1 ? `in ${h}h` : 'soon'
}

// ---------------------------------------------------------------------
// The guild tag beside a player's name ([CLIMB]), loaded once per page

let tagsCache = null
let tagsInflight = null
function loadTags() {
  if (tagsCache) return Promise.resolve(tagsCache)
  if (!tagsInflight) {
    tagsInflight = getGuildTags()
      .then((res) => { tagsCache = res?.tags || {}; return tagsCache })
      .catch(() => { tagsCache = {}; return tagsCache })
      .finally(() => { tagsInflight = null })
  }
  return tagsInflight
}

/** Drop the cached tags (after switching main guild, and in tests). */
export function resetGuildTagsCache(preload = null) {
  tagsCache = preload
  tagsInflight = null
}

const lookup = (all, id) => {
  if (!all || id == null) return null
  const raw = String(id)
  const bare = raw.startsWith('google_') ? raw.slice(7) : raw
  return all[raw] || all[bare] || all[`google_${bare}`] || null
}

export function useGuildTag(playerId) {
  const [tag, setTag] = useState(() => lookup(tagsCache, playerId))
  useEffect(() => {
    if (playerId == null) return undefined
    let live = true
    loadTags().then((all) => { if (live) setTag(lookup(all, playerId)) })
    return () => { live = false }
  }, [playerId])
  return tag
}

export function GuildTag({ playerId, className = '' }) {
  const g = useGuildTag(playerId)
  if (!g) return null
  return (
    <Link
      to={`/guilds/${g.id}`}
      title={`Guild: ${g.name}`}
      aria-label={`Guild: ${g.name}`}
      className={`text-[11px] font-bold tracking-wider text-secondary/80 hover:text-secondary align-middle ${className}`}
    >
      [{g.tag}]
    </Link>
  )
}
