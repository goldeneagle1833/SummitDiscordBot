import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { listGuilds, createGuild } from '@/api/guilds'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'
import { AchievementIcons, GuildEmblem, IdentityAvatarPicker } from '@/components/guilds/GuildBits'
import { useAvatarImage } from '@/components/player/EventAvatarBadges'

// /guilds: every guild, most Ranked wins this season first, plus "Start a guild".
export default function Guilds() {
  usePageTitle('Community Groups')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [creating, setCreating] = useState(false)
  const [query, setQuery] = useState('')

  useEffect(() => {
    listGuilds().then(setData).catch((e) => setError(e.message))
  }, [])

  if (error) return <p className="text-red-400 text-sm">{error}</p>
  if (!data) return <Spinner className="py-16" />

  const q = query.trim().toLowerCase()
  const shown = q
    ? data.guilds.filter((g) => g.name.toLowerCase().includes(q) || g.tag.toLowerCase().includes(q))
    : data.guilds

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <header className="bg-gradient-to-br from-brand-panel to-bg-surface border border-brand-line rounded-lg p-5 sm:p-6 flex flex-col sm:flex-row sm:items-end gap-4">
        <div className="flex-1 min-w-0">
          <h1 className="font-display text-3xl text-secondary">Community Groups</h1>
          <p className="text-sm text-text-muted mt-1 max-w-xl">
            Your local playgroup or team, on the Summit. Every group has a leader who invites members with a link.
            You can be in up to {data.limits.max_guilds} groups.
          </p>
          {data.mine.length > 0 && (
            <p className="text-sm mt-3">
              <span className="text-text-muted">Your groups: </span>
              {data.mine.map((g, i) => (
                <span key={g.id}>
                  {i > 0 && ', '}
                  <Link to={`/groups/${g.id}`} className="text-secondary hover:underline">{g.name}</Link>
                  {g.role !== 'member' && <span className="text-text-muted text-xs"> ({g.role})</span>}
                </span>
              ))}
            </p>
          )}
        </div>
        {data.logged_in ? (
          data.can_create ? (
            <button
              type="button"
              onClick={() => setCreating(true)}
              className="px-4 py-2 rounded-soft bg-brand-blue text-white font-medium hover:bg-brand-blue-light self-start sm:self-auto"
            >
              + Start a group
            </button>
          ) : (
            <p className="text-xs text-text-muted sm:max-w-[14rem]">You're in {data.limits.max_guilds} groups, the most you can be in.</p>
          )
        ) : (
          <Link to={`/login?next=${encodeURIComponent('/groups')}`} className="px-4 py-2 rounded-soft bg-brand-blue text-white font-medium hover:bg-brand-blue-light self-start sm:self-auto">
            Log in to start a group
          </Link>
        )}
      </header>


      {creating && <CreateGuildForm limits={data.limits} avatars={data.avatars} onCancel={() => setCreating(false)} />}

      {data.guilds.length > 6 && (
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Find a group by name or tag"
          className="w-full sm:w-72 bg-bg-elevated border border-border rounded px-3 py-2 text-sm"
        />
      )}

      {data.guilds.length === 0 ? (
        <div className="text-center py-16 bg-bg-surface border border-dashed border-border rounded-lg px-4">
          <p className="text-text">No groups yet. Start the first one!</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {shown.map((g, i) => <GuildCard key={g.id} guild={g} rank={q ? null : i + 1} />)}
        </div>
      )}
    </div>
  )
}

function since(at) {
  if (!at) return ''
  const t = new Date(String(at).replace(' ', 'T') + (/[zZ]|[+-]\d\d:?\d\d$/.test(at) ? '' : 'Z')).getTime()
  const mins = Math.max(0, Math.round((Date.now() - t) / 60000))
  if (Number.isNaN(mins)) return ''
  if (mins < 60) return `${mins || 1}m ago`
  if (mins < 1440) return `${Math.round(mins / 60)}h ago`
  if (mins < 2880) return 'yesterday'
  return `${Math.round(mins / 1440)}d ago`
}

function TileStat({ value, label, gold = false }) {
  return (
    <div className="bg-bg-base/70 rounded-md py-2 px-1 text-center">
      <div className={`text-lg font-bold tabular-nums ${gold ? 'text-secondary' : 'text-text'}`}>{value}</div>
      <div className="text-[10px] text-text-muted leading-tight">{label}</div>
    </div>
  )
}

// One guild tile: its most played Avatar's art up top (like the Avatars page), then stats and the latest news
export function GuildCard({ guild, rank }) {
  const art = useAvatarImage(guild.top_avatar, 500)
  const rate = guild.season?.win_rate
  return (
    <Link
      to={`/groups/${guild.id}`}
      className="group flex flex-col bg-bg-surface border border-border rounded-xl overflow-hidden hover:border-secondary transition-colors"
    >
      <div className="relative aspect-[4/3] bg-gradient-to-br from-brand-panel to-bg-elevated overflow-hidden">
        {art ? (
          <img src={art} alt="" className="absolute inset-0 w-full h-full object-cover object-center scale-110 group-hover:scale-[1.17] transition-transform duration-500" loading="lazy" />
        ) : guild.banner_url ? (
          <img src={guild.banner_url} alt="" className="absolute inset-0 w-full h-full object-cover" loading="lazy" />
        ) : null}
        <div className="absolute inset-0 bg-gradient-to-t from-bg-surface via-bg-surface/30 to-transparent" />
        {guild.hot && (
          <span className="absolute top-2 left-2 max-w-[75%] truncate text-[11px] font-bold px-2 py-0.5 rounded bg-secondary text-bg-base">{guild.hot}</span>
        )}
        {rank && rank <= 3 && guild.season?.wins > 0 && (
          <span className="absolute top-2 right-2 text-xs font-bold px-2 py-0.5 rounded-full bg-black/60 text-secondary">#{rank}</span>
        )}
        {guild.top_avatar && (
          <div className="absolute left-3 right-3 bottom-2">
            <p className="text-[11px] text-text-muted">Most played Avatar</p>
            <p className="font-display text-xl text-text leading-tight">
              {guild.top_avatar} <span className="font-sans text-xs text-text-muted">{guild.top_avatar_games} games</span>
            </p>
          </div>
        )}
      </div>
      <div className="p-4 flex flex-col gap-3 flex-1">
        <div className="flex items-center gap-3 min-w-0">
          <GuildEmblem url={guild.emblem_url} tag={guild.tag} size="h-11 w-11" />
          <div className="min-w-0">
            <h2 className="font-display text-lg text-text group-hover:text-secondary truncate leading-tight">{guild.name}</h2>
            <p className="text-xs text-text-muted">[{guild.tag}]</p>
          </div>
        </div>
        <div className="grid grid-cols-3 gap-1.5">
          <TileStat value={rate == null ? '–' : `${Math.round(rate)}%`} label="Win rate" gold />
          <TileStat value={guild.member_count ?? 0} label="Members" />
          <TileStat value={guild.week_wins ?? 0} label="Wins this week" />
        </div>
        {guild.news && (
          <p className="text-xs text-text-muted border-t border-border pt-2.5 flex gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400 mt-1 flex-shrink-0" aria-hidden="true" />
            <span className="min-w-0">
              <b className="text-text">{guild.news.name}</b> {guild.news.text}
              <span className="text-text-muted"> · {since(guild.news.at)}</span>
            </span>
          </p>
        )}
        <AchievementIcons list={guild.achievements} max={6} />
      </div>
    </Link>
  )
}

function CreateGuildForm({ limits, avatars = [], onCancel }) {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [tag, setTag] = useState('')
  const [description, setDescription] = useState('')
  const [avatar, setAvatar] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)

  const submit = (e) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    createGuild({ name, tag, description, identity_avatar: avatar || null })
      .then((d) => navigate(`/groups/${d.guild.id}?new=1`))
      .catch((err) => { setError(err.message); setSaving(false) })
  }

  const field = 'w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm'
  return (
    <form onSubmit={submit} className="bg-bg-surface border border-border rounded-lg p-5 space-y-4">
      <h2 className="font-display text-xl text-secondary">Start a group</h2>
      <div className="grid grid-cols-1 sm:grid-cols-[1fr_9rem] gap-3">
        <label className="block">
          <span className="text-xs text-text-muted">Group name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={limits.name_max} required className={field} placeholder="The Frog Squad" />
        </label>
        <label className="block">
          <span className="text-xs text-text-muted">Tag ({limits.tag_min}-{limits.tag_max} letters)</span>
          <input
            value={tag}
            onChange={(e) => setTag(e.target.value.replace(/[^A-Za-z0-9]/g, '').toUpperCase())}
            maxLength={limits.tag_max}
            required
            className={`${field} uppercase tracking-wider`}
            placeholder="FROG"
          />
        </label>
      </div>
      <label className="block">
        <span className="text-xs text-text-muted">About the group (optional)</span>
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={limits.description_max} rows={3} className={field} placeholder="Who you are, when you play, what you're about." />
      </label>
      {avatars.length > 0 && <IdentityAvatarPicker avatars={avatars} value={avatar} onChange={setAvatar} />}
      <p className="text-xs text-text-muted">
        After you create it you can add an emblem, a banner and a YouTube video. A Summit moderator checks every picture and video before anyone else can see it.
      </p>
      {error && <p className="text-sm text-red-400">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={saving} className="px-4 py-2 rounded-soft bg-brand-blue text-white font-medium hover:bg-brand-blue-light disabled:opacity-50">
          {saving ? 'Creating…' : 'Create group'}
        </button>
        <button type="button" onClick={onCancel} className="px-4 py-2 rounded-soft text-text-muted hover:text-text">Cancel</button>
      </div>
    </form>
  )
}
