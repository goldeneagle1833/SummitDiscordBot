import { useEffect, useMemo, useState } from 'react'
import Button from '@/components/ui/Button'
import Spinner from '@/components/ui/Spinner'
import OverlayCardPanel from '@/components/streamOverlay/OverlayCardPanel'
import OverlayPlayersBar from '@/components/streamOverlay/OverlayPlayersBar'
import OverlayScene from '@/components/streamOverlay/OverlayScene'
import { useOverlayState, useCardVisible } from '@/components/streamOverlay/useOverlay'
import { getOverlayAdmin, updateOverlay, rotateOverlayKey } from '@/api/streamOverlay'
import { searchArticleCards } from '@/api/articles'
import { searchPlayers, getPlayer } from '@/api/players'
import { getEvents } from '@/api/leaderboard'
import { FEATURED_STREAM } from '@/utils/featuredStream'

const SCRIPT_PATH = '/summit-stream-overlay.user.js'

/**
 * Admin control page for the OBS stream overlay: OBS links, the PSO hover
 * script and its key, the card on screen, the two players and settings.
 * Works on a phone, so the overlay can be run from beside the PC.
 */
export default function StreamOverlayControl() {
  const [admin, setAdmin] = useState(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    getOverlayAdmin().then(setAdmin).catch((e) => setError(e.message || 'Could not load the overlay'))
  }, [])

  const save = async (changes) => {
    setSaving(true)
    setError('')
    try {
      const res = await updateOverlay(changes)
      setAdmin((a) => ({ ...a, version: res.version, state: res.state }))
      return true
    } catch (e) {
      setError(e.message || 'Could not save')
      return false
    } finally {
      setSaving(false)
    }
  }

  if (!admin) return error ? <p className="text-accent-red">{error}</p> : <Spinner className="py-20" />

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl text-secondary">Stream Overlay</h1>
        <p className="text-text-muted text-sm mt-1">
          Pops up the card under your mouse in Play Sorcery Online on your OBS stream, with Summit stats under it,
          plus a bar with both players.
        </p>
      </header>
      {error && <p className="rounded border border-accent-red px-3 py-2 text-sm text-accent-red">{error}</p>}

      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <div className="space-y-6 min-w-0">
          <NowShowing state={admin.state} onSave={save} saving={saving} />
          <SeriesScore state={admin.state} onSave={save} saving={saving} />
          <MatchSetup state={admin.state} onSave={save} saving={saving} />
          <Settings state={admin.state} onSave={save} />
          <Setup overlayKey={admin.key} onRotate={async () => {
            if (!window.confirm('Make a new key? The OBS links and the PSO script stop working until you paste the new key in.')) return
            try {
              const { key } = await rotateOverlayKey()
              setAdmin((a) => ({ ...a, key }))
            } catch (e) { setError(e.message || 'Could not make a new key') }
          }} />
        </div>
        <LivePreview overlayKey={admin.key} />
      </div>
    </div>
  )
}

function Section({ title, children, hint }) {
  return (
    <section className="rounded-xl border border-border bg-bg-surface p-4">
      <h2 className="font-display text-xl text-text-primary">{title}</h2>
      {hint && <p className="text-xs text-text-muted mt-0.5">{hint}</p>}
      <div className="mt-3">{children}</div>
    </section>
  )
}

function NowShowing({ state, onSave, saving }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState([])
  useEffect(() => {
    if (q.trim().length < 2) { setResults([]); return undefined }
    const t = setTimeout(() => {
      searchArticleCards(q.trim()).then((r) => setResults(r.cards || [])).catch(() => setResults([]))
    }, 200)
    return () => clearTimeout(t)
  }, [q])

  const card = state.card
  return (
    <Section title="Card on screen" hint="Cards pop up on their own from PSO (hover or click, see Settings). Search here to show one by hand.">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-text-muted">Last card:</span>
        <span className="font-semibold">{card ? card.name : 'none yet'}</span>
        {card && <span className="text-xs text-text-muted">({{ hover: 'from PSO hover', click: 'from PSO click' }[card.source] || 'picked by hand'})</span>}
        <div className="ml-auto flex gap-2">
          <Button variant={state.hidden ? 'secondary' : 'ghost'} disabled={saving} onClick={() => onSave({ hidden: !state.hidden })}>
            {state.hidden ? 'Show card again' : 'Hide card'}
          </Button>
        </div>
      </div>
      <input
        type="search"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search a card to show…"
        className="mt-3 w-full rounded-lg border border-border bg-bg-dark px-3 py-2"
        aria-label="Search a card to show"
      />
      {results.length > 0 && (
        <ul className="mt-2 grid grid-cols-3 sm:grid-cols-5 gap-2">
          {results.slice(0, 10).map((c) => (
            <li key={c.name}>
              <button
                type="button"
                className="w-full rounded-lg border border-border hover:border-secondary p-1 text-xs"
                onClick={async () => { if (await onSave({ card: c.name })) { setQ(''); setResults([]) } }}
              >
                <img src={`/card-images/${c.image}`} alt="" className="w-full rounded" loading="lazy" />
                <span className="block truncate mt-1">{c.name}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

function SeriesScore({ state, onSave, saving }) {
  const m = state.match || { game: 1, best_of: 3, score: [0, 0] }
  const [a, b] = state.players || []
  const win = (i) => {
    const score = [...m.score]
    score[i] += 1
    const done = score[0] + score[1]
    onSave({ match: { score, game: Math.min(m.best_of, done + 1) } })
  }
  const Btn = ({ children, ...p }) => (
    <button type="button" disabled={saving} className="rounded-lg border border-border px-3 py-2 text-sm hover:border-secondary disabled:opacity-50" {...p}>{children}</button>
  )
  return (
    <Section title="Series score" hint="Shown in the match box of the full scene. Tap who won after each game.">
      <div className="flex flex-wrap items-center gap-3">
        <div className="rounded-lg bg-bg-dark px-4 py-2 text-2xl font-bold text-secondary tabular-nums">
          {m.score[0]} – {m.score[1]}
        </div>
        <div className="text-sm text-text-muted">Game {m.game} of best of {m.best_of}</div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Btn onClick={() => win(0)}>{a?.name || 'Left player'} won</Btn>
        <Btn onClick={() => win(1)}>{b?.name || 'Right player'} won</Btn>
        <Btn onClick={() => onSave({ match: { game: Math.max(1, m.game - 1) } })}>Game −</Btn>
        <Btn onClick={() => onSave({ match: { game: Math.min(m.best_of, m.game + 1) } })}>Game +</Btn>
        <select value={m.best_of} disabled={saving} aria-label="Best of"
          onChange={(e) => onSave({ match: { best_of: Number(e.target.value) } })}
          className="rounded-lg border border-border bg-bg-dark px-3 py-2 text-sm">
          {[1, 3, 5, 7].map((n) => <option key={n} value={n}>Best of {n}</option>)}
        </select>
        <Btn onClick={() => onSave({ match: { game: 1, score: [0, 0] } })}>Reset</Btn>
      </div>
    </Section>
  )
}

function MatchSetup({ state, onSave, saving }) {
  const [events, setEvents] = useState([])
  const [title, setTitle] = useState(state.title || '')
  const [filling, setFilling] = useState(false)

  useEffect(() => {
    getEvents().then((d) => setEvents(d.events || [])).catch(() => {})
  }, [])

  const periods = useMemo(() => {
    const ended = events.filter((e) => typeof e.event_id === 'number')
      .sort((x, y) => y.event_id - x.event_id)
    return [{ id: 'lifetime', name: 'Lifetime' }, { id: 'current', name: 'Current season' },
      ...ended.map((e) => ({ id: String(e.event_id), name: e.event_name }))]
  }, [events])

  const setPlayer = (i, p) => {
    const players = [...(state.players || [null, null])]
    players[i] = p
    onSave({ players })
  }

  const fillFeatured = async () => {
    if (!FEATURED_STREAM) return
    setFilling(true)
    const find = async (side) => {
      const r = await searchPlayers(side.name).catch(() => ({ players: [] }))
      const hit = (r.players || []).find((p) => p.display_name?.toLowerCase() === side.name.toLowerCase()) || r.players?.[0]
      return hit ? { id: hit.user_id, name: hit.display_name, avatar: side.avatar } : null
    }
    const [left, right] = await Promise.all([find(FEATURED_STREAM.left), find(FEATURED_STREAM.right)])
    const s8 = periods.find((p) => /season 8\b/i.test(p.name))
    const changes = { players: [left, right], title: FEATURED_STREAM.title }
    if (s8) Object.assign(changes, { period: s8.id, period_label: s8.name.replace(/^Gothic\s+/i, '') })
    setTitle(FEATURED_STREAM.title)
    await onSave(changes)
    setFilling(false)
  }

  return (
    <Section title="Match" hint="The player bar shows each player's rating and record for the period you pick, and how they do on their Avatar.">
      {FEATURED_STREAM && (
        <Button variant="secondary" className="mb-3" disabled={filling || saving} onClick={fillFeatured}>
          {filling ? 'Filling in…' : `Fill in ${FEATURED_STREAM.title}`}
        </Button>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-sm">
          <span className="text-text-muted">Title over the bar</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} onBlur={() => title !== state.title && onSave({ title })}
            placeholder="Season 8 Finals" className="mt-1 w-full rounded-lg border border-border bg-bg-dark px-3 py-2" />
        </label>
        <label className="text-sm">
          <span className="text-text-muted">Stats from</span>
          <select value={state.period} className="mt-1 w-full rounded-lg border border-border bg-bg-dark px-3 py-2"
            onChange={(e) => {
              const p = periods.find((x) => x.id === e.target.value)
              onSave({ period: e.target.value, period_label: p ? p.name.replace(/^Gothic\s+/i, '') : '' })
            }}>
            {periods.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {[0, 1].map((i) => (
          <PlayerPicker key={i} label={i === 0 ? 'Left player' : 'Right player'} player={state.players?.[i]}
            onChange={(p) => setPlayer(i, p)} />
        ))}
      </div>
      <div className="mt-3">
        <Button variant="ghost" disabled={saving} onClick={() => onSave({ players_hidden: !state.players_hidden })}>
          {state.players_hidden ? 'Show player bar' : 'Hide player bar'}
        </Button>
      </div>
    </Section>
  )
}

function PlayerPicker({ label, player, onChange }) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState([])
  const [avatar, setAvatar] = useState(player?.avatar || '')
  const [played, setPlayed] = useState([])
  useEffect(() => { setAvatar(player?.avatar || '') }, [player?.avatar])
  // The player's most played Avatars, to pick with one tap
  useEffect(() => {
    if (!player?.id) { setPlayed([]); return undefined }
    let live = true
    getPlayer(player.id, { perPage: 1 }).then((p) => {
      if (!live) return
      setPlayed((p.avatar_performance || []).slice()
        .sort((x, y) => (y.wins + y.losses) - (x.wins + x.losses)).slice(0, 5).map((a) => a.name))
    }).catch(() => {})
    return () => { live = false }
  }, [player?.id])
  useEffect(() => {
    if (q.trim().length < 2) { setResults([]); return undefined }
    const t = setTimeout(() => searchPlayers(q.trim()).then((r) => setResults(r.players || [])).catch(() => {}), 200)
    return () => clearTimeout(t)
  }, [q])

  return (
    <div className="rounded-lg border border-border p-3">
      <div className="text-xs uppercase tracking-wider text-text-muted">{label}</div>
      {player ? (
        <div className="mt-1 flex items-center gap-2">
          <span className="font-semibold">{player.name}</span>
          <button type="button" className="ml-auto text-xs text-text-muted hover:text-text-primary" onClick={() => onChange(null)}>Clear</button>
        </div>
      ) : (
        <>
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search a player…"
            aria-label={`${label} search`} className="mt-1 w-full rounded-lg border border-border bg-bg-dark px-3 py-2" />
          {results.length > 0 && (
            <ul className="mt-1 rounded-lg border border-border divide-y divide-border">
              {results.slice(0, 6).map((p) => (
                <li key={p.user_id}>
                  <button type="button" className="w-full px-3 py-1.5 text-left text-sm hover:bg-bg-elevated"
                    onClick={() => { onChange({ id: p.user_id, name: p.display_name, avatar: avatar || null }); setQ(''); setResults([]) }}>
                    {p.display_name}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <label className="mt-2 block text-sm">
        <span className="text-text-muted">Avatar they play</span>
        <input value={avatar} onChange={(e) => setAvatar(e.target.value)}
          onBlur={() => player && avatar !== (player.avatar || '') && onChange({ ...player, avatar: avatar || null })}
          placeholder="Pathfinder" className="mt-1 w-full rounded-lg border border-border bg-bg-dark px-3 py-2" />
      </label>
      {player && played.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {played.map((name) => (
            <button key={name} type="button"
              className={`rounded-full border px-2 py-0.5 text-xs ${name === player.avatar ? 'border-secondary text-secondary' : 'border-border text-text-muted hover:text-text-primary'}`}
              onClick={() => { setAvatar(name); onChange({ ...player, avatar: name }) }}>
              {name}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function Settings({ state, onSave }) {
  const s = state.settings || {}
  const [hold, setHold] = useState(String(s.hold_seconds ?? 8))
  return (
    <Section title="Settings">
      <div className="mb-4 text-sm">
        <span className="text-text-muted block">Show a card when</span>
        <div className="mt-1 inline-flex rounded-lg border border-border overflow-hidden" role="group" aria-label="Show a card when">
          {[['hover', 'Mouse rests on it'], ['click', 'I click it']].map(([v, label]) => (
            <button key={v} type="button" aria-pressed={(s.trigger || 'hover') === v}
              className={`px-3 py-2 ${(s.trigger || 'hover') === v ? 'bg-secondary text-black' : 'text-text-muted hover:text-text-primary'}`}
              onClick={() => onSave({ settings: { trigger: v } })}>{label}</button>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-4 text-sm">
        <label>
          <span className="text-text-muted block">Seconds a card stays up (0 = until the next card)</span>
          <input type="number" min="0" max="120" value={hold} onChange={(e) => setHold(e.target.value)}
            onBlur={() => onSave({ settings: { hold_seconds: Number(hold) || 0 } })}
            className="mt-1 w-28 rounded-lg border border-border bg-bg-dark px-3 py-2" />
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={s.show_stats !== false} onChange={(e) => onSave({ settings: { show_stats: e.target.checked } })} />
          Summit stats under the card
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={!!s.show_text} onChange={(e) => onSave({ settings: { show_text: e.target.checked } })} />
          Card rules text
        </label>
      </div>
    </Section>
  )
}

function CopyRow({ label, value, hint }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="text-sm">
      <div className="text-text-muted">{label}</div>
      <div className="mt-1 flex gap-2">
        <input readOnly value={value} onFocus={(e) => e.target.select()} aria-label={label}
          className="min-w-0 flex-1 rounded-lg border border-border bg-bg-dark px-3 py-2 font-mono text-xs" />
        <Button variant="ghost" className="shrink-0" onClick={() => {
          navigator.clipboard?.writeText(value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) })
        }}>{copied ? 'Copied' : 'Copy'}</Button>
      </div>
      {hint && <div className="text-xs text-text-muted mt-1">{hint}</div>}
    </div>
  )
}

function Setup({ overlayKey, onRotate }) {
  const origin = window.location.origin
  const k = encodeURIComponent(overlayKey)
  return (
    <Section title="Set up (once)">
      <ol className="list-decimal pl-5 space-y-4 text-sm">
        <li>
          In OBS add a <b>Browser</b> source. Use the full scene on its own, or the card pop-up and player bar as separate pieces you drag anywhere.
          <div className="mt-2 space-y-3">
            <CopyRow label="Full scene (easiest)" value={`${origin}/stream-overlay/scene?key=${k}`} hint="Width 1920, height 1080, on top. Put your PSO Window Capture under it, cropped to the table (hold Alt while dragging an edge) and fitted into the board frame on the right. Close PSO's TV chat panel first." />
            <CopyRow label="Card pop-up" value={`${origin}/stream-overlay/card?key=${k}`} hint="Width 400, height 900 works well. Add &size=20 to the link for bigger text." />
            <CopyRow label="Player bar" value={`${origin}/stream-overlay/players?key=${k}`} hint="Width 1600, height 220." />
          </div>
        </li>
        <li>
          In Chrome install the free <a className="text-primary underline" href="https://www.tampermonkey.net/" target="_blank" rel="noreferrer">Tampermonkey</a> extension,
          then open <a className="text-primary underline" href={SCRIPT_PATH}>the Summit hover script</a> and click Install.
        </li>
        <li>
          Open Play Sorcery Online. The script asks for your overlay key once: paste this.
          <div className="mt-2"><CopyRow label="Overlay key" value={overlayKey} /></div>
          <div className="text-xs text-text-muted mt-1">In PSO, Alt+O pauses or resumes the pop-ups.</div>
        </li>
      </ol>
      <Button variant="ghost" className="mt-4" onClick={onRotate}>Make a new key</Button>
    </Section>
  )
}

function LivePreview({ overlayKey }) {
  const { state, clockOffset } = useOverlayState(overlayKey)
  const visible = useCardVisible(state, clockOffset)
  return (
    <aside className="order-first lg:order-none space-y-3 lg:sticky lg:top-4 self-start">
      <div className="text-xs uppercase tracking-wider text-text-muted">Live preview (what OBS shows)</div>
      <div className="rounded-xl border border-dashed border-border p-2 bg-[repeating-conic-gradient(#1b2230_0_25%,#141a24_0_50%)] bg-[length:20px_20px]">
        <div className="w-[260px] mx-auto text-[11px]">
          <OverlayCardPanel name={state?.card?.name} visible={visible} settings={state?.settings} />
          {!visible && <div className="py-10 text-center text-text-muted">No card up right now</div>}
        </div>
      </div>
      <div className="rounded-xl border border-dashed border-border p-2 text-[8px] bg-[repeating-conic-gradient(#1b2230_0_25%,#141a24_0_50%)] bg-[length:20px_20px]">
        <OverlayPlayersBar state={state} />
      </div>
      <div className="text-xs uppercase tracking-wider text-text-muted">Full scene</div>
      <div className="rounded-xl border border-dashed border-border overflow-hidden bg-[repeating-conic-gradient(#1b2230_0_25%,#141a24_0_50%)] bg-[length:20px_20px]">
        <OverlayScene state={state} cardVisible={visible} fixedScale={300 / 1920} />
      </div>
    </aside>
  )
}
