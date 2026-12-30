import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getGuildBounty, setGuildBounty } from '@/api/guilds'
import { useAuth } from '@/context/AuthContext'
import { useAvatarImage } from '@/components/player/EventAvatarBadges'
import { timeLeft } from '@/components/guilds/GuildBits'

export function HpBar({ hp, left, className = '' }) {
  const pct = hp ? Math.max(0, Math.min(100, (100 * left) / hp)) : 0
  return (
    <div className={`h-3 rounded-full bg-bg-elevated border border-border overflow-hidden ${className}`}
      role="meter" aria-valuemin={0} aria-valuemax={hp} aria-valuenow={left} aria-label="Boss hit points">
      <div className="h-full bg-gradient-to-r from-red-700 via-red-500 to-orange-400 transition-all" style={{ width: `${pct}%` }} />
    </div>
  )
}

// The weekly bounty boss every guild fights together (top of /guilds)
export default function BountyBoss() {
  const [data, setData] = useState(null)
  const { user } = useAuth()
  const load = () => getGuildBounty().then(setData).catch(() => setData(null))
  useEffect(() => { load() }, [])
  const art = useAvatarImage(data?.boss?.avatar, 400)
  if (!data?.boss) return null
  const { boss } = data
  const slain = Boolean(boss.slain_at)
  return (
    <section className="relative overflow-hidden rounded-lg border border-red-500/40 bg-gradient-to-br from-[#2a0f12] via-bg-surface to-bg-surface">
      {art && <img src={art} alt="" className="absolute right-0 top-0 h-full w-1/2 sm:w-2/5 object-cover object-top opacity-20 [mask-image:linear-gradient(to_left,black,transparent)]" />}
      <div className="relative p-4 sm:p-5 space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <p className="text-[11px] font-bold tracking-[0.2em] text-red-300/90">WEEKLY BOUNTY</p>
            <h2 className="font-display text-2xl sm:text-3xl text-text leading-tight">
              {slain ? '💀 ' : ''}The {boss.avatar}
            </h2>
            <p className="text-xs text-text-muted mt-0.5">
              {slain ? 'Slain! New bounty Monday.' : `Escapes ${timeLeft(boss.ends_at)}`} · Every game against a {boss.avatar} chips away at it
            </p>
          </div>
          <div className="text-right">
            <div className="font-display text-2xl text-red-300 tabular-nums">{data.hp_left.toLocaleString()}<span className="text-text-muted text-base"> / {boss.hp.toLocaleString()} HP</span></div>
            <div className="text-[11px] text-text-muted">{data.hits} hit{data.hits === 1 ? '' : 's'} so far</div>
          </div>
        </div>
        <HpBar hp={boss.hp} left={data.hp_left} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Board title="Top guilds" rows={data.guilds.slice(0, 5)} empty="No guild has landed a hit yet."
            render={(g) => <Link to={`/guilds/${g.id}`} className="hover:text-secondary truncate"><b>[{g.tag}]</b> {g.name}</Link>} />
          <Board title="Top hunters" rows={data.hunters.slice(0, 5)} empty="Be the first to hit it."
            render={(h) => (
              <Link to={`/player/${h.user_id}`} className="hover:text-secondary truncate">
                {h.name}{h.guild && <span className="text-secondary/80 text-[11px] font-bold"> [{h.guild.tag}]</span>}
              </Link>
            )} />
        </div>
        <p className="text-[11px] text-text-muted">
          Beating a {boss.avatar} deals 20 damage. Games played on Play Sorcery Online count the exact life their Avatar lost. Damage goes to your main guild.
          {data.previous && <> Last week: the {data.previous.avatar} {data.previous.slain_at ? 'was slain' : 'escaped'} ({data.previous.damage.toLocaleString()}/{data.previous.hp.toLocaleString()}){data.previous.top_guild ? `, top guild [${data.previous.top_guild.tag}]` : ''}.</>}
        </p>
        {user?.is_admin && <AdminBoss boss={boss} onSaved={load} />}
      </div>
    </section>
  )
}

// Admins: swap this week's boss Avatar or hit points (it's picked automatically each Monday)
function AdminBoss({ boss, onSaved }) {
  const [open, setOpen] = useState(false)
  const [avatar, setAvatar] = useState(boss.avatar)
  const [hp, setHp] = useState(boss.hp)
  const [error, setError] = useState(null)
  if (!open) {
    return <button type="button" className="text-[11px] text-text-muted hover:text-secondary underline" onClick={() => setOpen(true)}>Admin: change this week's boss</button>
  }
  return (
    <div className="flex flex-wrap items-end gap-2 text-xs">
      <label>Avatar<input value={avatar} onChange={(e) => setAvatar(e.target.value)} className="block bg-bg-elevated border border-border rounded px-2 py-1" /></label>
      <label>HP<input type="number" min={100} value={hp} onChange={(e) => setHp(e.target.value)} className="block w-24 bg-bg-elevated border border-border rounded px-2 py-1" /></label>
      <button type="button" className="px-2 py-1 rounded bg-brand-blue text-white"
        onClick={() => setGuildBounty(avatar, Number(hp)).then(() => { setOpen(false); onSaved() }).catch((e) => setError(e.message))}>Save</button>
      <button type="button" className="px-2 py-1 text-text-muted" onClick={() => setOpen(false)}>Cancel</button>
      {error && <span className="text-red-400">{error}</span>}
    </div>
  )
}

function Board({ title, rows, render, empty }) {
  return (
    <div className="bg-bg-surface/70 border border-border rounded-lg p-3">
      <h3 className="text-[11px] font-bold text-text-muted uppercase tracking-wider mb-1.5">{title}</h3>
      {rows.length === 0 ? <p className="text-xs text-text-muted">{empty}</p> : (
        <ol className="space-y-1 text-sm">
          {rows.map((r, i) => (
            <li key={r.id || r.user_id} className="flex items-center gap-2">
              <span className="w-4 text-text-muted text-xs">{i + 1}</span>
              <span className="flex-1 min-w-0 flex">{render(r)}</span>
              <span className="text-red-300 font-semibold tabular-nums text-xs">{r.damage.toLocaleString()} dmg</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
