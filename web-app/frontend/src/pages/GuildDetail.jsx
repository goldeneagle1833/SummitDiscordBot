import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  getGuild, editGuild, disbandGuild, leaveGuild, setMemberRole, kickMember, transferLeader,
  createInvite, revokeInvite, submitVideo, removeMedia, uploadGuildPicture,
  setIdentityAvatar, addRival, removeRival, declareWar, answerWar, listGuilds,
} from '@/api/guilds'
import Spinner from '@/components/ui/Spinner'
import { HpBar } from '@/components/guilds/BountyBoss'
import Avatar from '@/components/ui/Avatar'
import usePageTitle from '@/hooks/usePageTitle'
import { AchievementIcons, GuildEmblem, IdentityAvatarPicker, ROLE_LABELS, WarRow, timeLeft } from '@/components/guilds/GuildBits'

const btn = 'px-3 py-1.5 rounded-soft text-sm font-medium border border-border hover:border-secondary disabled:opacity-40 transition-colors'
const btnPrimary = 'px-3 py-1.5 rounded-soft text-sm font-medium bg-brand-blue text-white hover:bg-brand-blue-light disabled:opacity-40'
const field = 'w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm'

function fmtDate(s) {
  if (!s) return ''
  const d = new Date(s.replace(' ', 'T') + 'Z')
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

export default function GuildDetail() {
  const { id } = useParams()
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const tab = params.get('tab') || 'overview'
  usePageTitle(data ? `${data.name} [${data.tag}]` : 'Guild')

  const load = useCallback(() => {
    getGuild(id).then(setData).catch((e) => setError(e.message))
  }, [id])
  useEffect(() => { load() }, [load])

  if (error) return <p className="text-red-400 text-sm max-w-5xl mx-auto">{error}</p>
  if (!data) return <Spinner className="py-16" />

  const canManage = data.my_role === 'leader' || data.my_role === 'officer' || data.is_moderator
  const setTab = (key) => {
    const next = new URLSearchParams(params)
    next.delete('new')
    if (key === 'overview') next.delete('tab')
    else next.set('tab', key)
    setParams(next, { replace: true })
  }
  const pendingWars = (data.wars || []).filter((w) => w.status === 'pending' && !w.we_challenged).length
  const tabs = [
    { key: 'overview', label: 'Overview' },
    { key: 'members', label: `Members (${data.member_count})` },
    { key: 'wars', label: 'Wars' },
    { key: 'achievements', label: `Achievements (${(data.achievements || []).filter((a) => a.earned_at).length}/${(data.achievements || []).length})` },
    ...(data.video_embed || data.description ? [{ key: 'about', label: 'About' }] : []),
    ...(canManage ? [{ key: 'manage', label: 'Manage' }] : []),
  ]
  const pendingCount = data.media_review
    ? Object.values(data.media_review).filter((m) => m.pending).length : 0

  return (
    <div className="max-w-5xl mx-auto space-y-5">
      <Hero data={data} />

      {params.get('new') && (
        <div className="bg-brand-panel border border-brand-line rounded-lg p-4 text-sm">
          <p className="font-semibold text-secondary">Your guild is ready.</p>
          <p className="text-text-muted mt-1">
            Next: add an emblem and banner, then make an invite link for your friends. Both are under{' '}
            <button type="button" onClick={() => setTab('manage')} className="text-secondary underline">Manage</button>.
          </p>
        </div>
      )}

      <div role="tablist" aria-label="Guild" className="flex flex-wrap gap-1 bg-bg-surface border border-border rounded-full p-1 w-fit max-w-full">
        {tabs.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            onClick={() => setTab(t.key)}
            className={`px-3 sm:px-4 py-1.5 rounded-full text-sm font-semibold transition-colors ${
              tab === t.key ? 'bg-bg-elevated text-secondary' : 'text-text-muted hover:text-text'}`}
          >
            {t.label}
            {t.key === 'wars' && pendingWars > 0 && (
              <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded-full bg-red-500/20 text-red-300">{pendingWars} challenge{pendingWars === 1 ? '' : 's'}</span>
            )}
            {t.key === 'manage' && pendingCount > 0 && (
              <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded-full bg-secondary/20 text-secondary">{pendingCount} in review</span>
            )}
          </button>
        ))}
      </div>

      {tab === 'overview' && <Overview data={data} canManage={canManage} onChange={load} setTab={setTab} />}
      {tab === 'members' && <Members data={data} onChange={load} />}
      {tab === 'wars' && <Wars data={data} canManage={canManage} onChange={load} />}
      {tab === 'about' && <About data={data} />}
      {tab === 'achievements' && <Achievements list={data.achievements || []} />}
      {tab === 'manage' && canManage && <Manage data={data} onChange={load} />}
    </div>
  )
}

function Hero({ data }) {
  return (
    <section className="relative rounded-lg overflow-hidden border border-border bg-bg-surface">
      <div className="relative h-36 sm:h-56 bg-gradient-to-br from-brand-panel via-bg-elevated to-bg-surface">
        {data.banner_url && <img src={data.banner_url} alt="" className="absolute inset-0 w-full h-full object-cover" />}
        <div className="absolute inset-0 bg-gradient-to-t from-bg-surface via-bg-surface/30 to-transparent" />
      </div>
      <div className="relative px-4 sm:px-6 pb-5 -mt-14 sm:-mt-16 flex flex-col sm:flex-row sm:items-end gap-3 sm:gap-5">
        <GuildEmblem url={data.emblem_url} tag={data.tag} size="h-24 w-24 sm:h-32 sm:w-32" className="[&>span]:text-2xl" />
        <div className="flex-1 min-w-0">
          <p className="text-xs font-bold tracking-[0.2em] text-secondary/80">[{data.tag}]</p>
          <h1 className="font-display text-3xl sm:text-4xl text-text leading-tight break-words">{data.name}</h1>
          <p className="text-sm text-text-muted mt-1">
            {data.member_count} member{data.member_count === 1 ? '' : 's'} · Founded {fmtDate(data.created_at)}
            {data.war_record && (data.war_record.won + data.war_record.lost + data.war_record.drawn) > 0 && (
              <> · Wars {data.war_record.won}-{data.war_record.lost}{data.war_record.drawn ? `-${data.war_record.drawn}` : ''}</>
            )}
          </p>
          <AchievementIcons list={(data.achievements || []).filter((a) => a.earned_at)} className="mt-2" />
        </div>
        <div className="grid grid-cols-3 gap-2 text-center sm:min-w-[16rem]">
          <Stat label="Wins" value={data.season.wins} />
          <Stat label="Losses" value={data.season.losses} />
          <Stat label="Win rate" value={data.season.win_rate != null ? `${data.season.win_rate}%` : '-'} />
          <p className="col-span-3 text-[11px] text-text-muted">Members' Ranked games this season</p>
        </div>
      </div>
    </section>
  )
}

function Stat({ label, value }) {
  return (
    <div className="bg-bg-elevated/80 border border-border rounded-lg py-2">
      <div className="text-lg font-bold text-text">{value}</div>
      <div className="text-[11px] uppercase tracking-wider text-text-muted">{label}</div>
    </div>
  )
}

function Members({ data, onChange }) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const isLeader = data.my_role === 'leader' || data.is_moderator
  const isOfficer = data.my_role === 'officer'

  const run = (key, fn, confirmText) => {
    if (confirmText && !window.confirm(confirmText)) return
    setBusy(key)
    setError(null)
    fn().then(onChange).catch((e) => setError(e.message)).finally(() => setBusy(null))
  }
  const leave = () => {
    if (!window.confirm(`Leave ${data.name}?`)) return
    leaveGuild(data.id).then(() => navigate('/guilds')).catch((e) => setError(e.message))
  }

  return (
    <section className="space-y-3">
      {error && <p className="text-sm text-red-400">{error}</p>}
      <ul className="bg-bg-surface border border-border rounded-lg divide-y divide-border">
        {data.members.map((m) => {
          const canKick = (isLeader && m.role !== 'leader') || (isOfficer && m.role === 'member')
          return (
            <li key={m.user_id} className="flex flex-wrap items-center gap-3 px-3 sm:px-4 py-3">
              <Avatar src={m.picture} alt="" size="md" />
              <div className="flex-1 min-w-[10rem]">
                <Link to={`/player/${m.user_id}`} className="font-semibold text-text hover:text-secondary">{m.name}</Link>
                <div className="text-xs text-text-muted flex flex-wrap gap-x-3">
                  <span className={m.role === 'leader' ? 'text-secondary font-semibold' : m.role === 'officer' ? 'text-primary' : ''}>
                    {m.role === 'leader' ? '★ ' : ''}{ROLE_LABELS[m.role]}
                  </span>
                  <span>Joined {fmtDate(m.joined_at)}</span>
                  {m.identity_avatar && <span className="text-secondary/90">⟡ {m.identity_avatar}</span>}
                </div>
              </div>
              <div className="text-xs text-right text-text-muted w-28 sm:w-40">
                {m.season?.games ? <><span className="text-text font-semibold">{m.season.wins}-{m.season.losses}</span> this season</> : 'No Ranked games'}
              </div>
              {(isLeader || canKick) && m.role !== 'leader' && (
                <div className="flex gap-1.5 w-full sm:w-auto justify-end">
                  {isLeader && (
                    <button type="button" className={btn} disabled={busy}
                      onClick={() => run(`r${m.user_id}`, () => setMemberRole(data.id, m.user_id, m.role === 'officer' ? 'member' : 'officer'))}>
                      {m.role === 'officer' ? 'Make member' : 'Make officer'}
                    </button>
                  )}
                  {isLeader && (
                    <button type="button" className={btn} disabled={busy}
                      onClick={() => run(`t${m.user_id}`, () => transferLeader(data.id, m.user_id),
                        `Make ${m.name} the leader of ${data.name}? You'll become an officer.`)}>
                      Make leader
                    </button>
                  )}
                  {canKick && (
                    <button type="button" className={`${btn} hover:!border-red-400 text-red-300`} disabled={busy}
                      onClick={() => run(`k${m.user_id}`, () => kickMember(data.id, m.user_id), `Remove ${m.name} from the guild?`)}>
                      Remove
                    </button>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {data.my_role && <MyAvatar data={data} onChange={onChange} />}
      {data.my_role && data.my_role !== 'leader' && (
        <button type="button" onClick={leave} className="text-sm text-text-muted hover:text-red-300">Leave guild</button>
      )}
      {!data.my_role && (
        <p className="text-sm text-text-muted">Want in? Ask the guild leader for an invite link.</p>
      )}
    </section>
  )
}

function Achievements({ list }) {
  const earned = list.filter((a) => a.earned_at)
  const locked = list.filter((a) => !a.earned_at)
  const Tile = ({ a }) => (
    <li className={`flex gap-3 items-center rounded-lg border p-3 ${a.earned_at
      ? 'border-secondary/50 bg-gradient-to-br from-brand-panel to-bg-surface'
      : 'border-border bg-bg-surface'}`}>
      <span className={`h-12 w-12 flex-shrink-0 rounded-full flex items-center justify-center text-2xl border-2 ${a.earned_at
        ? 'border-secondary bg-bg-elevated' : 'border-border bg-bg-elevated grayscale opacity-40'}`} aria-hidden="true">{a.icon}</span>
      <div className="min-w-0 flex-1">
        <p className={`font-semibold ${a.earned_at ? 'text-secondary' : 'text-text'}`}>{a.title}</p>
        <p className="text-xs text-text-muted">{a.description}</p>
        {a.earned_at ? (
          <p className="text-[11px] text-text-muted mt-0.5">Unlocked {fmtDate(a.earned_at)}</p>
        ) : a.target > 1 && (
          <div className="mt-1.5 flex items-center gap-2">
            <div className="h-1.5 flex-1 rounded-full bg-bg-elevated overflow-hidden">
              <div className="h-full bg-secondary/70" style={{ width: `${Math.round((100 * a.progress) / a.target)}%` }} />
            </div>
            <span className="text-[11px] text-text-muted">{a.progress}/{a.target}</span>
          </div>
        )}
      </div>
    </li>
  )
  return (
    <section className="space-y-4">
      <p className="text-sm text-text-muted">Achievements stay once unlocked, even when a new season starts. Wins count the members' Ranked games this season.</p>
      {earned.length > 0 && <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{earned.map((a) => <Tile key={a.key} a={a} />)}</ul>}
      {locked.length > 0 && (
        <>
          <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider">Still to unlock</h2>
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{locked.map((a) => <Tile key={a.key} a={a} />)}</ul>
        </>
      )}
    </section>
  )
}

function About({ data }) {
  return (
    <section className="grid gap-4 md:grid-cols-[1fr_1.4fr] items-start">
      {data.description && (
        <div className="bg-bg-surface border border-border rounded-lg p-4">
          <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-2">About</h2>
          <p className="text-sm whitespace-pre-line">{data.description}</p>
        </div>
      )}
      {data.video_embed && (
        <div className="bg-bg-surface border border-border rounded-lg overflow-hidden">
          <div className="aspect-video">
            <iframe
              src={data.video_embed}
              title={`${data.name} video`}
              className="w-full h-full"
              allow="accelerometer; encrypted-media; gyroscope; picture-in-picture"
              allowFullScreen
              loading="lazy"
              referrerPolicy="strict-origin-when-cross-origin"
            />
          </div>
        </div>
      )}
    </section>
  )
}

// ----------------------------------------------------------------------
// Manage: details, pictures + video (reviewed), invite links, disband

function Manage({ data, onChange }) {
  const isLeader = data.my_role === 'leader' || data.is_moderator
  return (
    <div className="grid gap-4 lg:grid-cols-2 items-start">
      <div className="space-y-4">
        <Invites data={data} onChange={onChange} />
        {isLeader && <Details data={data} onChange={onChange} />}
      </div>
      <div className="space-y-4">
        <MediaPanel data={data} onChange={onChange} />
        {isLeader && <Danger data={data} />}
        {data.log && data.log.length > 0 && <Log entries={data.log} />}
      </div>
    </div>
  )
}

function Card({ title, children, note }) {
  return (
    <section className="bg-bg-surface border border-border rounded-lg p-4 space-y-3">
      <div>
        <h2 className="font-display text-lg text-secondary">{title}</h2>
        {note && <p className="text-xs text-text-muted mt-0.5">{note}</p>}
      </div>
      {children}
    </section>
  )
}

function Invites({ data, onChange }) {
  const [days, setDays] = useState(7)
  const [maxUses, setMaxUses] = useState('')
  const [fresh, setFresh] = useState(null)
  const [copied, setCopied] = useState(null)
  const [error, setError] = useState(null)
  const urlFor = (code) => `${window.location.origin}/guilds/join/${code}`

  const make = () => {
    setError(null)
    createInvite(data.id, Number(days), maxUses ? Number(maxUses) : null)
      .then((d) => { setFresh(d.invite.code); copy(d.invite.code); onChange() })
      .catch((e) => setError(e.message))
  }
  const copy = (code) => {
    navigator.clipboard?.writeText(urlFor(code)).then(() => {
      setCopied(code)
      setTimeout(() => setCopied(null), 2000)
    }).catch(() => {})
  }

  return (
    <Card title="Invite links" note="Anyone with a link can join until it expires or is used up.">
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-text-muted">
          Works for
          <select value={days} onChange={(e) => setDays(e.target.value)} className={`${field} mt-0.5 w-auto`}>
            {data.limits.invite_days.map((d) => (
              <option key={d} value={d}>{d === 0 ? 'Never expires' : d === 1 ? '1 day' : `${d} days`}</option>
            ))}
          </select>
        </label>
        <label className="text-xs text-text-muted">
          Uses
          <input type="number" min="1" max={data.limits.max_members} value={maxUses} onChange={(e) => setMaxUses(e.target.value)} placeholder="No limit" className={`${field} mt-0.5 w-28`} />
        </label>
        <button type="button" onClick={make} className={btnPrimary}>Make link</button>
      </div>
      {error && <p className="text-sm text-red-400">{error}</p>}
      {data.invites?.length > 0 ? (
        <ul className="space-y-2">
          {data.invites.map((i) => (
            <li key={i.code} className={`rounded border px-3 py-2 text-xs ${fresh === i.code ? 'border-secondary' : 'border-border'} ${i.problem ? 'opacity-60' : ''}`}>
              <div className="flex items-center gap-2">
                <code className="flex-1 min-w-0 truncate text-text">{urlFor(i.code)}</code>
                {!i.problem && <button type="button" onClick={() => copy(i.code)} className="text-secondary hover:underline">{copied === i.code ? 'Copied!' : 'Copy'}</button>}
                <button type="button" onClick={() => revokeInvite(data.id, i.code).then(onChange)} className="text-text-muted hover:text-red-300">Turn off</button>
              </div>
              <div className="text-text-muted mt-0.5">
                {i.problem || <>
                  {i.expires_at ? `Expires ${fmtDate(i.expires_at)}` : 'Never expires'} · {i.uses}{i.max_uses ? `/${i.max_uses}` : ''} used · by {i.created_by_name}
                </>}
              </div>
            </li>
          ))}
        </ul>
      ) : <p className="text-xs text-text-muted">No links yet.</p>}
    </Card>
  )
}

function Details({ data, onChange }) {
  const [name, setName] = useState(data.name)
  const [tag, setTag] = useState(data.tag)
  const [description, setDescription] = useState(data.description || '')
  const [msg, setMsg] = useState(null)
  const dirty = name !== data.name || tag !== data.tag || description !== (data.description || '')
  const save = () => {
    setMsg(null)
    editGuild(data.id, { name, tag, description })
      .then(() => { setMsg('Saved'); onChange() })
      .catch((e) => setMsg(e.message))
  }
  return (
    <Card title="Guild details" note={data.discord_role
      ? `Members get the Discord role "${data.discord_role}" automatically.`
      : 'The Discord role for members will be made the next time someone joins.'}>
      <div className="grid grid-cols-[1fr_7rem] gap-2">
        <label className="text-xs text-text-muted">Name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={data.limits.name_max} className={`${field} mt-0.5`} />
        </label>
        <label className="text-xs text-text-muted">Tag
          <input value={tag} onChange={(e) => setTag(e.target.value.replace(/[^A-Za-z0-9]/g, '').toUpperCase())} maxLength={data.limits.tag_max} className={`${field} mt-0.5 uppercase`} />
        </label>
      </div>
      <label className="block text-xs text-text-muted">About
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={4} maxLength={data.limits.description_max} className={`${field} mt-0.5`} />
      </label>
      <div className="flex items-center gap-3">
        <button type="button" disabled={!dirty} onClick={save} className={btnPrimary}>Save</button>
        {msg && <span className={`text-sm ${msg === 'Saved' ? 'text-accent-green' : 'text-red-400'}`}>{msg}</span>}
      </div>
    </Card>
  )
}

const MEDIA = [
  { kind: 'emblem', label: 'Emblem', hint: 'Square picture, shown on the guild and next to members\' names.', aspect: 'aspect-square w-24' },
  { kind: 'banner', label: 'Banner', hint: 'Wide picture (3:1) across the top of the guild page.', aspect: 'aspect-[3/1] w-full' },
]

function MediaPanel({ data, onChange }) {
  const review = data.media_review || {}
  const isLeader = data.my_role === 'leader' || data.is_moderator
  return (
    <Card title="Pictures and video" note="A Summit moderator checks every picture and video before anyone else can see it. No nudity, gore or hateful content.">
      {MEDIA.map((m) => (
        <PictureSlot key={m.kind} {...m} data={data} state={review[m.kind] || {}} live={data[`${m.kind}_url`]} canRemove={isLeader} onChange={onChange} />
      ))}
      <VideoSlot data={data} state={review.video || {}} canRemove={isLeader} onChange={onChange} />
    </Card>
  )
}

function ReviewNote({ state }) {
  if (state.pending) {
    return <p className="text-xs text-secondary">Waiting for a moderator (sent {fmtDate(state.pending_submitted_at)}).</p>
  }
  if (state.rejected_reason) {
    return <p className="text-xs text-red-300">Your last one wasn't approved: {state.rejected_reason}</p>
  }
  return null
}

function PictureSlot({ kind, label, hint, aspect, data, state, live, canRemove, onChange }) {
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file])
  useEffect(() => () => preview && URL.revokeObjectURL(preview), [preview])

  const send = () => {
    setBusy(true)
    setError(null)
    uploadGuildPicture(data.id, kind, file, null)
      .then(() => { setFile(null); onChange() })
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false))
  }
  const remove = () => {
    if (!window.confirm(`Remove the ${label.toLowerCase()}?`)) return
    const reason = data.is_moderator && data.my_role !== 'leader' ? window.prompt('Reason (sent to the leader)') || '' : ''
    removeMedia(data.id, kind, reason).then(onChange).catch((e) => setError(e.message))
  }

  return (
    <div className="border-t border-border pt-3 space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-semibold text-sm">{label}</h3>
        {live && canRemove && <button type="button" onClick={remove} className="text-xs text-text-muted hover:text-red-300">Remove</button>}
      </div>
      <p className="text-xs text-text-muted">{hint}</p>
      <div className="flex flex-wrap gap-3 items-start">
        {[{ src: live, cap: 'Live' }, { src: state.pending_preview, cap: 'In review' }, { src: preview, cap: 'New (not sent)' }]
          .filter((p) => p.src)
          .map((p) => (
            <figure key={p.cap} className={kind === 'banner' ? 'w-full sm:w-[48%]' : ''}>
              <img src={p.src} alt="" className={`${aspect} object-cover rounded border border-border bg-bg-elevated`} />
              <figcaption className="text-[11px] text-text-muted mt-0.5">{p.cap}</figcaption>
            </figure>
          ))}
      </div>
      <ReviewNote state={state} />
      <div className="flex flex-wrap items-center gap-2">
        <label className={`${btn} cursor-pointer`}>
          {live || state.pending ? 'Choose a different picture' : 'Choose a picture'}
          <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" className="sr-only"
            onChange={(e) => setFile(e.target.files?.[0] || null)} />
        </label>
        {file && <button type="button" onClick={send} disabled={busy} className={btnPrimary}>{busy ? 'Sending…' : 'Send for review'}</button>}
      </div>
      {file && <p className="text-[11px] text-text-muted">The preview shows how it will be cropped. JPG, PNG, WEBP or GIF, up to {data.limits.upload_max_mb} MB.</p>}
      {error && <p className="text-sm text-red-400">{error}</p>}
    </div>
  )
}

function VideoSlot({ data, state, canRemove, onChange }) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState(null)
  const send = () => {
    setError(null)
    submitVideo(data.id, url).then(() => { setUrl(''); onChange() }).catch((e) => setError(e.message))
  }
  const remove = () => {
    if (!window.confirm('Remove the video?')) return
    const reason = data.is_moderator && data.my_role !== 'leader' ? window.prompt('Reason (sent to the leader)') || '' : ''
    removeMedia(data.id, 'video', reason).then(onChange).catch((e) => setError(e.message))
  }
  return (
    <div className="border-t border-border pt-3 space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-semibold text-sm">Video</h3>
        {data.video_id && canRemove && <button type="button" onClick={remove} className="text-xs text-text-muted hover:text-red-300">Remove</button>}
      </div>
      <p className="text-xs text-text-muted">A YouTube video about your guild, shown on the About tab. Paste its link.</p>
      {data.video_id && <p className="text-xs">Live: <a className="text-secondary hover:underline" href={`https://youtu.be/${data.video_id}`} target="_blank" rel="noreferrer">youtu.be/{data.video_id}</a></p>}
      {state.pending_video_id && <p className="text-xs">In review: <a className="text-secondary hover:underline" href={`https://youtu.be/${state.pending_video_id}`} target="_blank" rel="noreferrer">youtu.be/{state.pending_video_id}</a></p>}
      <ReviewNote state={state} />
      <div className="flex gap-2">
        <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://youtu.be/..." className={field} />
        <button type="button" onClick={send} disabled={!url.trim()} className={`${btnPrimary} whitespace-nowrap`}>Send for review</button>
      </div>
      {error && <p className="text-sm text-red-400">{error}</p>}
    </div>
  )
}

function Danger({ data }) {
  const navigate = useNavigate()
  const [error, setError] = useState(null)
  const disband = () => {
    if (!window.confirm(`Disband ${data.name}? Every member is removed and this can't be undone.`)) return
    const reason = data.is_moderator && data.my_role !== 'leader' ? window.prompt('Reason (sent to the members)') || '' : ''
    disbandGuild(data.id, reason).then(() => navigate('/guilds')).catch((e) => setError(e.message))
  }
  return (
    <Card title="Disband guild" note="Removes every member and takes the guild page down.">
      <button type="button" onClick={disband} className="px-3 py-1.5 rounded-soft text-sm font-medium bg-accent-red text-white hover:opacity-90">Disband {data.name}</button>
      {error && <p className="text-sm text-red-400">{error}</p>}
    </Card>
  )
}

const LOG_LABELS = {
  create: 'created the guild', edit: 'edited', join: 'joined', leave: 'left', kick: 'removed a member',
  promote: 'made an officer', demote: 'made a member', transfer_leader: 'handed over leadership',
  invite_create: 'made an invite link', invite_revoke: 'turned off an invite link',
  emblem_submit: 'sent an emblem', banner_submit: 'sent a banner', video_submit: 'sent a video',
  emblem_approve: 'approved the emblem', banner_approve: 'approved the banner', video_approve: 'approved the video',
  emblem_reject: "didn't approve the emblem", banner_reject: "didn't approve the banner", video_reject: "didn't approve the video",
  emblem_remove: 'removed the emblem', banner_remove: 'removed the banner', video_remove: 'removed the video',
}

function Log({ entries }) {
  return (
    <Card title="Activity">
      <ul className="text-xs space-y-1 max-h-64 overflow-y-auto">
        {entries.map((e) => (
          <li key={e.id} className="flex gap-2">
            <span className="text-text-muted w-20 flex-shrink-0">{fmtDate(e.created_at)}</span>
            {e.action === 'achievement'
              ? <span>Unlocked an achievement: <span className="text-secondary">{e.details}</span></span>
              : <span><span className="text-text">{e.actor_name}</span> {LOG_LABELS[e.action] || e.action}</span>}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function MyAvatar({ data, onChange }) {
  const me = data.members.find((m) => m.user_id === data.my_id)
  const [value, setValue] = useState(me?.identity_avatar || '')
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(false)
  const taken = data.members.filter((m) => m.identity_avatar && m.user_id !== data.my_id).map((m) => m.identity_avatar)
  const save = (v) => {
    setValue(v)
    setError(null)
    setSaved(false)
    setIdentityAvatar(data.id, v).then(() => { setSaved(true); onChange() }).catch((e) => setError(e.message))
  }
  return (
    <div className="bg-bg-surface border border-border rounded-lg p-3 sm:max-w-sm">
      <IdentityAvatarPicker avatars={data.avatars || []} taken={taken} value={value} onChange={save} />
      {saved && <p className="text-xs text-green-400 mt-1">Saved.</p>}
      {error && <p className="text-xs text-red-400 mt-1">{error}</p>}
    </div>
  )
}

function Panel({ title, children, right, className = '' }) {
  return (
    <section className={`bg-bg-surface border border-border rounded-lg p-4 ${className}`}>
      <div className="flex items-center justify-between gap-2 mb-3">
        <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider">{title}</h2>
        {right}
      </div>
      {children}
    </section>
  )
}

function ago(s) {
  if (!s) return ''
  const t = new Date(String(s).replace(' ', 'T') + (/Z|[+-]\d\d:?\d\d$/.test(s) ? '' : 'Z'))
  const mins = Math.round((Date.now() - t) / 60000)
  if (Number.isNaN(mins)) return ''
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins}m ago`
  if (mins < 48 * 60) return `${Math.round(mins / 60)}h ago`
  return `${Math.round(mins / 1440)}d ago`
}

// The guild's front page: live war, top player, rivals, Avatar roster, what's been happening
function Overview({ data, canManage, onChange, setTab }) {
  const active = (data.wars || []).find((w) => w.status === 'active')
  const challenge = (data.wars || []).find((w) => w.status === 'pending' && !w.we_challenged)
  return (
    <div className="grid gap-4 lg:grid-cols-[1.35fr_1fr] items-start">
      <div className="space-y-4">
        {challenge && (
          <button type="button" onClick={() => setTab('wars')}
            className="w-full text-left bg-red-500/10 border border-red-400/40 rounded-lg p-3 text-sm hover:border-red-300">
            ⚔️ <b>{challenge.challenger.name}</b> declared a {challenge.days}-day war on you.{' '}
            <span className="text-secondary underline">{canManage ? 'Answer it' : 'See it'}</span>
          </button>
        )}
        {active && (
          <Panel title={`War · ends ${timeLeft(active.ends_at)}`} className="border-secondary/50 bg-gradient-to-br from-brand-panel to-bg-surface">
            <ul><WarRow war={active} /></ul>
            <p className="text-[11px] text-text-muted mt-2">Every Ranked game between the two guilds' members scores a point.</p>
          </Panel>
        )}
        {data.bounty && (
          <Panel title="Weekly bounty" right={<Link to="/guilds" className="text-xs text-secondary hover:underline">See the boards</Link>}>
            <div className="flex items-end justify-between gap-2 mb-2">
              <p className="text-sm">
                <b>The {data.bounty.avatar}</b>{' '}
                <span className="text-text-muted text-xs">{data.bounty.slain_at ? 'slain!' : `escapes ${timeLeft(data.bounty.ends_at)}`}</span>
              </p>
              <span className="text-xs text-text-muted tabular-nums">{data.bounty.hp_left.toLocaleString()} / {data.bounty.hp.toLocaleString()} HP</span>
            </div>
            <HpBar hp={data.bounty.hp} left={data.bounty.hp_left} />
            <p className="text-xs text-text-muted mt-2">
              {data.bounty.damage
                ? <>Your guild has dealt <b className="text-red-300">{data.bounty.damage.toLocaleString()}</b> damage this week{data.bounty.rank ? ` (#${data.bounty.rank} of ${data.bounty.guilds} guilds)` : ''}.</>
                : <>No hits from your guild yet. Beat a {data.bounty.avatar} to deal damage.</>}
              {data.bounty.kills > 0 && <> Bosses slain: {data.bounty.kills}.</>}
            </p>
          </Panel>
        )}
        <Activity items={data.activity || []} />
      </div>
      <div className="space-y-4">
        {data.mvp && (
          <Panel title="Top player this season">
            <Link to={`/player/${data.mvp.user_id}`} className="flex items-center gap-3 group">
              <Avatar src={data.mvp.picture} alt="" size="lg" />
              <div>
                <p className="font-semibold text-text group-hover:text-secondary">👑 {data.mvp.name}</p>
                <p className="text-xs text-text-muted">{data.mvp.season.wins}-{data.mvp.season.losses} in Ranked
                  {data.mvp.season.games ? ` · ${Math.round((100 * data.mvp.season.wins) / data.mvp.season.games)}%` : ''}</p>
              </div>
            </Link>
          </Panel>
        )}
        <Rivals data={data} canManage={canManage} onChange={onChange} />
        <AvatarRoster data={data} />
      </div>
    </div>
  )
}

function Activity({ items }) {
  if (!items.length) {
    return <Panel title="Recent activity"><p className="text-sm text-text-muted">Nothing yet. Play some Ranked games!</p></Panel>
  }
  return (
    <Panel title="Recent activity">
      <ul className="space-y-2">
        {items.map((i, n) => (
          <li key={n} className="flex items-start gap-2 text-sm">
            <span className="w-5 text-center flex-shrink-0" aria-hidden="true">
              {i.kind === 'game' ? (i.won ? '🟢' : '🔴') : i.action === 'boss_slain' ? '💀' : i.action === 'achievement' ? '🏅' : i.action?.startsWith('war') ? '⚔️' : i.action === 'join' ? '➕' : '•'}
            </span>
            <span className="flex-1 min-w-0">
              {i.kind === 'game' ? (
                <>
                  <Link to={`/player/${i.user_id}`} className="font-semibold hover:text-secondary">{i.name}</Link>
                  {i.won ? ' beat ' : ' lost to '}
                  <Link to={`/player/${i.opponent_id}`} className="hover:text-secondary">{i.opponent}</Link>
                  {i.internal && <span className="text-text-muted"> (guild practice)</span>}
                </>
              ) : i.action === 'achievement' ? (
                <>Guild unlocked <b className="text-secondary">{i.detail}</b></>
              ) : i.action === 'boss_slain' ? (
                <>Guild helped slay the <b className="text-red-300">bounty boss</b></>
              ) : i.action === 'war_end' ? (
                <>War ended: {i.detail}</>
              ) : (
                <>
                  {i.user_id ? <Link to={`/player/${i.user_id}`} className="font-semibold hover:text-secondary">{i.name}</Link> : <b>{i.name}</b>}
                  {' '}{i.text}{i.detail ? <> <b>{i.detail}</b></> : ''}
                </>
              )}
            </span>
            <span className="text-[11px] text-text-muted flex-shrink-0">{ago(i.at)}</span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Rivals({ data, canManage, onChange }) {
  const [adding, setAdding] = useState(false)
  const [options, setOptions] = useState([])
  const [pick, setPick] = useState('')
  const [error, setError] = useState(null)
  const max = data.limits?.max_rivals || 3
  const rivals = data.rivals || []
  const open = () => {
    setAdding(true)
    listGuilds().then((d) => setOptions(d.guilds.filter((g) => g.id !== data.id && !rivals.some((r) => r.id === g.id))))
  }
  const add = () => {
    setError(null)
    addRival(data.id, Number(pick)).then(() => { setAdding(false); setPick(''); onChange() }).catch((e) => setError(e.message))
  }
  return (
    <Panel title="Rivals" right={canManage && rivals.length < max && !adding && (
      <button type="button" className="text-xs text-secondary hover:underline" onClick={open}>+ Pick a rival</button>
    )}>
      {rivals.length === 0 && !adding && <p className="text-sm text-text-muted">No rivals picked yet.</p>}
      <ul className="space-y-2">
        {rivals.map((r) => (
          <li key={r.id} className="flex items-center gap-2">
            <GuildEmblem url={r.emblem_url} tag={r.tag} size="h-9 w-9" />
            <Link to={`/guilds/${r.id}`} className="flex-1 min-w-0 truncate font-semibold text-sm hover:text-secondary">{r.name}</Link>
            <span className="text-xs text-text-muted text-right">
              <b className={r.season_wins > r.season_losses ? 'text-green-400' : r.season_wins < r.season_losses ? 'text-red-300' : 'text-text'}>
                {r.season_wins}-{r.season_losses}</b> vs them
            </span>
            {canManage && (
              <button type="button" aria-label={`Drop ${r.name}`} className="text-text-muted hover:text-red-300 text-sm px-1"
                onClick={() => removeRival(data.id, r.id).then(onChange).catch((e) => setError(e.message))}>×</button>
            )}
          </li>
        ))}
      </ul>
      {adding && (
        <div className="flex gap-2 mt-3">
          <select value={pick} onChange={(e) => setPick(e.target.value)} className={field}>
            <option value="">Pick a guild…</option>
            {options.map((g) => <option key={g.id} value={g.id}>{g.name} [{g.tag}]</option>)}
          </select>
          <button type="button" className={btnPrimary} disabled={!pick} onClick={add}>Add</button>
          <button type="button" className={btn} onClick={() => setAdding(false)}>Cancel</button>
        </div>
      )}
      {data.rivaled_by?.length > 0 && (
        <p className="text-[11px] text-text-muted mt-3">
          Rival of: {data.rivaled_by.map((g, i) => <span key={g.id}>{i > 0 && ', '}<Link to={`/guilds/${g.id}`} className="hover:text-secondary">{g.name}</Link></span>)}
        </p>
      )}
      {rivals.length > 0 && <p className="text-[11px] text-text-muted mt-2">Ranked games between members this season.</p>}
      {error && <p className="text-xs text-red-400 mt-2">{error}</p>}
    </Panel>
  )
}

// Every Avatar: who stands for it, and the guild's Ranked wins with it this season
function AvatarRoster({ data }) {
  const avatars = data.avatars || []
  if (!avatars.length) return null
  const holder = {}
  data.members.forEach((m) => { if (m.identity_avatar) holder[m.identity_avatar] = m })
  const wins = data.avatar_wins || {}
  const picked = avatars.filter((a) => holder[a]).length
  return (
    <Panel title={`Avatar roster · ${picked}/${avatars.length}`}>
      <ul className="grid grid-cols-2 gap-1.5">
        {avatars.map((a) => {
          const m = holder[a]
          return (
            <li key={a} className={`rounded border px-2 py-1.5 text-xs ${m ? 'border-secondary/40 bg-brand-panel/50' : 'border-border border-dashed'}`}>
              <div className="flex justify-between gap-1">
                <span className={`truncate ${m ? 'text-text font-semibold' : 'text-text-muted'}`}>{a}</span>
                <span className="text-text-muted flex-shrink-0" title="Ranked wins this season">{wins[a] || 0}W</span>
              </div>
              <div className="truncate text-[11px] text-text-muted">{m ? m.name : 'Open'}</div>
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}

function Wars({ data, canManage, onChange }) {
  const wars = data.wars || []
  const [opponents, setOpponents] = useState(null)
  const [pick, setPick] = useState('')
  const [days, setDays] = useState(7)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (canManage) listGuilds().then((d) => setOpponents(d.guilds.filter((g) => g.id !== data.id))).catch(() => setOpponents([]))
  }, [canManage, data.id])
  const act = (fn) => {
    setBusy(true)
    setError(null)
    fn().then(onChange).catch((e) => setError(e.message)).finally(() => setBusy(false))
  }
  const rivalIds = new Set((data.rivals || []).map((r) => r.id))
  const sorted = opponents ? [...opponents].sort((a, b) => (rivalIds.has(b.id) - rivalIds.has(a.id)) || a.name.localeCompare(b.name)) : []
  return (
    <div className="space-y-4">
      <p className="text-sm text-text-muted max-w-2xl">
        Challenge another guild to a 3, 7 or 14 day war. Once they accept, every Ranked game between your members and theirs scores a point for the winner's guild. Players in both guilds sit it out. One war at a time.
      </p>
      {error && <p className="text-sm text-red-400">{error}</p>}
      {wars.length === 0 && <p className="text-sm text-text-muted">No wars yet.</p>}
      <ul className="space-y-2">
        {wars.map((w) => (
          <li key={w.id} className="space-y-1.5">
            <ul><WarRow war={w} /></ul>
            <div className="flex flex-wrap items-center gap-2 text-xs text-text-muted px-1">
              <span>
                {w.status === 'pending' ? (w.we_challenged ? `Waiting for them to accept · ${w.days} days` : `They challenged you · ${w.days} days`)
                  : w.status === 'active' ? `Started ${fmtDate(w.starts_at)} · ${w.days} days`
                    : `${fmtDate(w.starts_at)} to ${fmtDate(w.ends_at)}`}
              </span>
              {w.result && (
                <span className={`font-bold uppercase ${w.result === 'won' ? 'text-green-400' : w.result === 'lost' ? 'text-red-300' : 'text-text'}`}>{w.result === 'draw' ? 'Draw' : w.result}</span>
              )}
              {canManage && w.status === 'pending' && !w.we_challenged && (
                <>
                  <button type="button" className={btnPrimary} disabled={busy} onClick={() => act(() => answerWar(data.id, w.id, 'accept'))}>Accept war</button>
                  <button type="button" className={btn} disabled={busy} onClick={() => act(() => answerWar(data.id, w.id, 'decline'))}>Decline</button>
                </>
              )}
              {canManage && w.status === 'pending' && w.we_challenged && (
                <button type="button" className={btn} disabled={busy} onClick={() => act(() => answerWar(data.id, w.id, 'cancel'))}>Call it off</button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {canManage && (
        <Panel title="Declare war">
          <div className="flex flex-col sm:flex-row gap-2">
            <select value={pick} onChange={(e) => setPick(e.target.value)} className={field}>
              <option value="">Pick a guild…</option>
              {sorted.map((g) => <option key={g.id} value={g.id}>{rivalIds.has(g.id) ? '★ ' : ''}{g.name} [{g.tag}]</option>)}
            </select>
            <select value={days} onChange={(e) => setDays(Number(e.target.value))} className={`${field} sm:w-36`}>
              {(data.limits?.war_days || [3, 7, 14]).map((d) => <option key={d} value={d}>{d} days</option>)}
            </select>
            <button type="button" className={btnPrimary} disabled={!pick || busy}
              onClick={() => act(() => declareWar(data.id, Number(pick), days).then(() => setPick('')))}>
              Declare war
            </button>
          </div>
          <p className="text-[11px] text-text-muted mt-2">Their leader gets a Discord DM to accept. Rivals are marked ★.</p>
        </Panel>
      )}
    </div>
  )
}
