import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { listGuilds, createGuild, listWars } from '@/api/guilds'
import Spinner from '@/components/ui/Spinner'
import usePageTitle from '@/hooks/usePageTitle'
import BountyBoss from '@/components/guilds/BountyBoss'
import { AchievementIcons, GuildEmblem, IdentityAvatarPicker, SeasonRecord, WarRow } from '@/components/guilds/GuildBits'

// /guilds: every guild, most Ranked wins this season first, plus "Start a guild".
export default function Guilds() {
  usePageTitle('Guilds')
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
          <h1 className="font-display text-3xl text-secondary">Guilds</h1>
          <p className="text-sm text-text-muted mt-1 max-w-xl">
            Team up with your playgroup. Every guild has a leader who invites members with a link.
            You can be in up to {data.limits.max_guilds} guilds.
          </p>
          {data.mine.length > 0 && (
            <p className="text-sm mt-3">
              <span className="text-text-muted">Your guilds: </span>
              {data.mine.map((g, i) => (
                <span key={g.id}>
                  {i > 0 && ', '}
                  <Link to={`/guilds/${g.id}`} className="text-secondary hover:underline">{g.name}</Link>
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
              + Start a guild
            </button>
          ) : (
            <p className="text-xs text-text-muted sm:max-w-[14rem]">You're in {data.limits.max_guilds} guilds, the most you can be in.</p>
          )
        ) : (
          <Link to={`/login?next=${encodeURIComponent('/guilds')}`} className="px-4 py-2 rounded-soft bg-brand-blue text-white font-medium hover:bg-brand-blue-light self-start sm:self-auto">
            Log in to start a guild
          </Link>
        )}
      </header>

      <BountyBoss />

      <WarFront />

      {creating && <CreateGuildForm limits={data.limits} avatars={data.avatars} onCancel={() => setCreating(false)} />}

      {data.guilds.length > 6 && (
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Find a guild by name or tag"
          className="w-full sm:w-72 bg-bg-elevated border border-border rounded px-3 py-2 text-sm"
        />
      )}

      {data.guilds.length === 0 ? (
        <div className="text-center py-16 bg-bg-surface border border-dashed border-border rounded-lg px-4">
          <p className="text-text">No guilds yet. Start the first one!</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {shown.map((g, i) => <GuildCard key={g.id} guild={g} rank={q ? null : i + 1} />)}
        </div>
      )}
    </div>
  )
}

function GuildCard({ guild, rank }) {
  return (
    <Link
      to={`/guilds/${guild.id}`}
      className="group block bg-bg-surface border border-border rounded-lg overflow-hidden hover:border-secondary transition-colors"
    >
      <div className="relative h-24 bg-gradient-to-r from-brand-panel to-bg-elevated">
        {guild.banner_url && <img src={guild.banner_url} alt="" className="absolute inset-0 w-full h-full object-cover" loading="lazy" />}
        <div className="absolute inset-0 bg-gradient-to-t from-bg-surface/90 to-transparent" />
        {rank && rank <= 3 && guild.season.wins > 0 && (
          <span className="absolute top-2 right-2 text-xs font-bold px-2 py-0.5 rounded-full bg-black/60 text-secondary">#{rank}</span>
        )}
      </div>
      <div className="px-4 pb-4 -mt-8 relative flex gap-3">
        <GuildEmblem url={guild.emblem_url} tag={guild.tag} size="h-16 w-16" />
        <div className="min-w-0 pt-8">
          <h2 className="font-display text-lg text-text group-hover:text-secondary truncate">{guild.name}</h2>
          <p className="text-xs text-text-muted">
            [{guild.tag}] · {guild.member_count} member{guild.member_count === 1 ? '' : 's'}
          </p>
        </div>
      </div>
      <div className="px-4 pb-4 text-xs text-text-muted space-y-2">
        <SeasonRecord season={guild.season} />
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
      .then((d) => navigate(`/guilds/${d.guild.id}?new=1`))
      .catch((err) => { setError(err.message); setSaving(false) })
  }

  const field = 'w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm'
  return (
    <form onSubmit={submit} className="bg-bg-surface border border-border rounded-lg p-5 space-y-4">
      <h2 className="font-display text-xl text-secondary">Start a guild</h2>
      <div className="grid grid-cols-1 sm:grid-cols-[1fr_9rem] gap-3">
        <label className="block">
          <span className="text-xs text-text-muted">Guild name</span>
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
        <span className="text-xs text-text-muted">About the guild (optional)</span>
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={limits.description_max} rows={3} className={field} placeholder="Who you are, when you play, what you're about." />
      </label>
      {avatars.length > 0 && <IdentityAvatarPicker avatars={avatars} value={avatar} onChange={setAvatar} />}
      <p className="text-xs text-text-muted">
        After you create it you can add an emblem, a banner and a YouTube video. A Summit moderator checks every picture and video before anyone else can see it.
      </p>
      {error && <p className="text-sm text-red-400">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={saving} className="px-4 py-2 rounded-soft bg-brand-blue text-white font-medium hover:bg-brand-blue-light disabled:opacity-50">
          {saving ? 'Creating…' : 'Create guild'}
        </button>
        <button type="button" onClick={onCancel} className="px-4 py-2 rounded-soft text-text-muted hover:text-text">Cancel</button>
      </div>
    </form>
  )
}

// Running guild wars, live score
function WarFront() {
  const [wars, setWars] = useState(null)
  useEffect(() => { listWars().then(setWars).catch(() => setWars(null)) }, [])
  if (!wars || (!wars.active.length && !wars.finished.length)) return null
  const show = wars.active.length ? wars.active : wars.finished.slice(0, 3)
  return (
    <section className="space-y-2">
      <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider">
        {wars.active.length ? `⚔️ Wars going on now (${wars.active.length})` : 'Recent wars'}
      </h2>
      <ul className="grid gap-2 sm:grid-cols-2">
        {show.map((w) => <WarRow key={w.id} war={w} />)}
      </ul>
    </section>
  )
}

