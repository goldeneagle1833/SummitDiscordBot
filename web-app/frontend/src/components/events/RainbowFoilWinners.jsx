import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { getRainbowFoils } from '@/api/paperFinishes'
import { FoilAvatar } from '@/components/player/EventAvatarBadges'
import Spinner from '@/components/ui/Spinner'

/**
 * Rainbow Foil Winners tab on the Top 8 page: every rainbow foil prize given
 * at the big paper events and who won it, linked to their Summit profile when
 * we know it. The list is static on the server (data/rainbow_foil_winners.json).
 */

const norm = (s) => (s || '').toLowerCase()

function PlayerName({ row }) {
  if (!row.player) return <span className="text-text-muted/60 italic">Winner not recorded</span>
  if (!row.user_id) return <span className="text-text">{row.player}</span>
  return (
    <Link
      to={`/player/${row.user_id}`}
      className="text-primary hover:underline"
      title={row.profile_name && norm(row.profile_name) !== norm(row.player) ? `Summit profile: ${row.profile_name}` : 'Summit profile'}
    >
      {row.player}
    </Link>
  )
}

function EventLink({ event, className = '' }) {
  if (!event.folder) return <span className={className}>{event.name}</span>
  return (
    <Link to={`/top-8/${encodeURIComponent(event.folder)}`} className={`${className} hover:underline`}>
      {event.name}
    </Link>
  )
}

function matchesQuery(q, ...texts) {
  if (!q) return true
  return texts.some((t) => norm(t).includes(q))
}

function ByEvent({ events, q }) {
  const shown = events
    .map((ev) => ({
      ...ev,
      winners: ev.winners.filter((w) => matchesQuery(q, w.avatar, w.player, w.profile_name, ev.name)),
      extra_players: ev.extra_players.filter((p) => matchesQuery(q, p.player, p.profile_name, ev.name)),
    }))
    .filter((ev) => ev.winners.length || ev.extra_players.length)
  if (!shown.length) return <p className="text-center text-text-muted text-sm py-8">No foils match that search.</p>
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {shown.map((ev) => (
        <section key={ev.key} className="bg-bg-surface border border-border rounded-lg overflow-hidden">
          <header className="flex items-start justify-between gap-3 px-4 py-3 border-b border-border">
            <div className="min-w-0">
              <h2 className="font-display text-secondary text-base leading-tight">
                <EventLink event={ev} />
              </h2>
              {ev.folder && (
                <Link to={`/top-8/${encodeURIComponent(ev.folder)}`} className="text-[11px] text-text-muted hover:text-primary">
                  See the Top 8 decks →
                </Link>
              )}
            </div>
            <span className="foil-chip shrink-0 px-2.5 py-0.5 rounded-full text-xs">
              <strong className="foil-text">{ev.foils} foil{ev.foils !== 1 ? 's' : ''}</strong>
            </span>
          </header>
          {ev.winners.length > 0 && (
            <ul className="divide-y divide-border/60">
              {ev.winners.map((w, i) => (
                <li key={`${w.avatar}-${i}`} className="flex items-center gap-3 px-4 py-2 text-sm">
                  <FoilAvatar avatar={w.avatar} size={28} id={`rf-${ev.key}-${i}`} />
                  <span className="w-28 sm:w-36 shrink-0 text-text-muted truncate">{w.avatar}</span>
                  <span className="min-w-0 truncate"><PlayerName row={w} /></span>
                </li>
              ))}
            </ul>
          )}
          {ev.extra_players.length > 0 && (
            <div className="px-4 py-3 border-t border-border bg-bg-raised/40">
              <p className="text-[11px] text-text-muted mb-1.5">Also won a foil here (avatar not recorded):</p>
              <ul className="flex flex-wrap gap-1.5">
                {ev.extra_players.map((p, i) => (
                  <li key={`${p.player}-${i}`} className="text-xs border border-border rounded-full px-2.5 py-0.5">
                    <PlayerName row={p} />
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      ))}
    </div>
  )
}

function ByAvatar({ events, q }) {
  const avatars = useMemo(() => {
    const map = new Map()
    for (const ev of events) {
      for (const w of ev.winners) {
        if (!map.has(w.avatar)) map.set(w.avatar, [])
        map.get(w.avatar).push({ ...w, event: ev })
      }
    }
    return [...map.entries()]
      .map(([avatar, rows]) => ({ avatar, rows }))
      .sort((a, b) => b.rows.length - a.rows.length || a.avatar.localeCompare(b.avatar))
  }, [events])

  const shown = avatars
    .map((a) => ({ ...a, rows: a.rows.filter((r) => matchesQuery(q, a.avatar, r.player, r.profile_name, r.event.name)) }))
    .filter((a) => a.rows.length)
  if (!shown.length) return <p className="text-center text-text-muted text-sm py-8">No foils match that search.</p>
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {shown.map((a) => (
        <section key={a.avatar} className="bg-bg-surface border border-border rounded-lg">
          <header className="flex items-center gap-3 px-4 py-2.5 border-b border-border">
            <FoilAvatar avatar={a.avatar} size={32} id={`rfa-${a.avatar}`} />
            <h2 className="font-display text-secondary">{a.avatar}</h2>
            <span className="ml-auto text-xs text-text-muted tabular-nums">{a.rows.length}</span>
          </header>
          <ul className="px-4 py-2 space-y-1">
            {a.rows.map((r, i) => (
              <li key={i} className="text-sm flex flex-wrap gap-x-2">
                <PlayerName row={r} />
                <span className="text-text-muted text-xs self-center">· <EventLink event={r.event} /></span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

export default function RainbowFoilWinners() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [view, setView] = useState('event')
  const [query, setQuery] = useState('')

  useEffect(() => {
    let cancelled = false
    getRainbowFoils()
      .then((res) => { if (!cancelled) setData(res) })
      .catch(() => { if (!cancelled) setError('Could not load the rainbow foil winners.') })
    return () => { cancelled = true }
  }, [])

  if (error) return <p className="text-center text-accent-red py-8">{error}</p>
  if (!data) return <Spinner className="py-20" />

  // Newest event first
  const events = [...(data.events || [])].reverse()
  const linked = events.reduce(
    (n, ev) => n + ev.winners.filter((w) => w.user_id).length + ev.extra_players.filter((p) => p.user_id).length, 0)
  const q = norm(query.trim())

  return (
    <div>
      <div className="grid grid-cols-3 gap-2 sm:gap-3 mb-4 max-w-xl mx-auto">
        <div className="bg-bg-surface border border-border rounded-lg px-3 py-2 text-center">
          <div className="text-xl font-bold foil-text tabular-nums">{data.total_foils}</div>
          <div className="text-[11px] text-text-muted">Rainbow foils</div>
        </div>
        <div className="bg-bg-surface border border-border rounded-lg px-3 py-2 text-center">
          <div className="text-xl font-bold text-secondary tabular-nums">{events.length}</div>
          <div className="text-[11px] text-text-muted">Events</div>
        </div>
        <div className="bg-bg-surface border border-border rounded-lg px-3 py-2 text-center">
          <div className="text-xl font-bold text-primary tabular-nums">{linked}</div>
          <div className="text-[11px] text-text-muted">On Summit</div>
        </div>
      </div>

      <div className="flex flex-col sm:flex-row gap-2 sm:items-center mb-4">
        <div className="flex gap-1 bg-bg-raised rounded p-0.5 self-start" role="group" aria-label="Group foils by">
          {[['event', 'By event'], ['avatar', 'By avatar']].map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={view === key}
              onClick={() => setView(key)}
              className={`text-xs px-3 py-1.5 rounded font-semibold transition-colors ${view === key ? 'bg-primary text-black' : 'text-text-muted hover:text-text'}`}
            >
              {label}
            </button>
          ))}
        </div>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search player, avatar or event"
          aria-label="Search rainbow foil winners"
          className="sm:ml-auto w-full sm:w-72 bg-bg-raised border border-border rounded px-3 py-1.5 text-sm"
        />
      </div>

      {view === 'event' ? <ByEvent events={events} q={q} /> : <ByAvatar events={events} q={q} />}

      <p className="text-[11px] text-text-muted/60 text-center mt-6">
        Names in blue link to the player&apos;s Summit profile. Won a foil and not linked?
        Link your Sorcery TCG name from your profile, or let us know.
      </p>
    </div>
  )
}

/**
 * Rainbow foil winners for one Avatar, on its Avatar page (/avatar/:name).
 * Same data as the Top 8 page tab, newest event first.
 */
export function AvatarFoilWinners({ avatarName }) {
  const [rows, setRows] = useState(null)

  useEffect(() => {
    let cancelled = false
    getRainbowFoils()
      .then((res) => {
        if (cancelled) return
        const key = norm(avatarName)
        const out = []
        for (const ev of [...(res?.events || [])].reverse()) {
          for (const w of ev.winners || []) {
            if (norm(w.avatar) === key) out.push({ ...w, event: ev })
          }
        }
        setRows(out)
      })
      .catch(() => { if (!cancelled) setRows([]) })
    return () => { cancelled = true }
  }, [avatarName])

  if (rows === null) return <Spinner className="py-4" />
  if (!rows.length) {
    return (
      <p className="text-sm text-text-muted">
        No rainbow foils won with {avatarName} yet.{' '}
        <Link to="/top-8?tab=foils" className="text-primary hover:underline">See every foil winner</Link>
      </p>
    )
  }
  return (
    <div>
      <ul className="grid gap-2 sm:grid-cols-2">
        {rows.map((r, i) => (
          <li key={`${r.event.key}-${i}`} className="flex items-center gap-3 bg-bg-raised/50 border border-border rounded-lg px-3 py-2">
            <FoilAvatar avatar={r.avatar} size={28} id={`afw-${r.event.key}-${i}`} />
            <div className="min-w-0">
              <div className="text-sm truncate"><PlayerName row={r} /></div>
              <div className="text-xs text-text-muted truncate"><EventLink event={r.event} /></div>
            </div>
          </li>
        ))}
      </ul>
      <Link to="/top-8?tab=foils" className="inline-block mt-3 text-xs text-primary hover:underline">
        See every Rainbow Foil winner →
      </Link>
    </div>
  )
}
