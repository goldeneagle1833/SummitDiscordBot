import { useCallback, useEffect, useMemo, useState } from 'react'
import useViewCount from '@/hooks/useViewCount'
import ViewCount from '@/components/ui/ViewCount'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { getLimitedStats, getMetaMapHistory, getMetaReport, getMetaReportDm, listMetaReports, setMetaReportDm } from '@/api/metaReports'
import { useAuth } from '@/context/AuthContext'
import Spinner from '@/components/ui/Spinner'
import ShareLinkButton from '@/components/ui/ShareLinkButton'
import TryDeckButton from '@/components/deck/TryDeckButton'
import usePageTitle from '@/hooks/usePageTitle'
import MetaMap, { ELEMENT_COLORS, ElementPair, TIER_COLORS } from '@/components/meta/MetaMap'
import DeckTypeMatchups, { cellStyle } from '@/components/meta/DeckTypeMatchups'

/**
 * Meta Report: what the Summit plays and wins with, one report per half-month.
 *
 * Every number is built on the server (services/meta_report.py) from Summit
 * ranked games (totals only), PSO's ranked card data and the Top 8 page. This
 * page only lays it out; the report picker switches between published reports.
 *
 * "Games from: All players | Top players" (?view=top) swaps the ranked sections
 * for the same numbers worked out from each Avatar's top 10 players (report.top).
 * "Evenly matched" (?view=even) does the same from games where both players'
 * ratings were within 100 points before the game (report.even).
 * Card data and the tournament sections are the same in every view.
 *
 * The Format tabs (Constructed | Limited, ?format=limited) swap the whole page
 * for the Limited tab (report.limited): Limited games only, grouped by deck
 * colours, from our own Limited match records. Totals only, like ranked.
 */

const UP = '#3fb950'
const DOWN = '#f47067'

function Move({ move }) {
  if (move === 'new') return <span className="text-[11px] font-mono text-secondary">NEW</span>
  if (typeof move !== 'number' || move === 0) return null
  return (
    <span className="text-[11px] font-mono" style={{ color: move > 0 ? UP : DOWN }}>
      {move > 0 ? `▲${move}` : `▼${-move}`}
    </span>
  )
}

function Section({ title, sub, children, className = '' }) {
  return (
    <section className={`min-w-0 ${className}`}>
      <h2 className="font-display text-2xl text-text-primary mb-1">{title}</h2>
      {sub && <p className="text-sm text-text-muted mb-3 max-w-prose">{sub}</p>}
      {children}
    </section>
  )
}

const panel = 'bg-bg-surface border border-border rounded-lg p-4'

// Limited rows are named after their colours ("Mono Fire", "Air / Water"); don't repeat them.
const pairFor = (a) => (a.elements && a.avatar?.replace(/^Mono /, '') !== a.elements ? a.elements : '')

// A row's name: the Avatar, or for a Limited colour row the colours in their own colours.
function RowName({ row }) {
  if (!row.elements || pairFor(row)) return row.avatar
  const parts = row.elements.split(' / ')
  return (
    <span>
      {parts.length === 1 && 'Mono '}
      {parts.map((e, i) => (
        <span key={e}>
          {i > 0 && <span className="text-text-muted"> / </span>}
          <span style={{ color: ELEMENT_COLORS[e] || 'inherit' }}>{e}</span>
        </span>
      ))}
    </span>
  )
}

function Story({ story }) {
  if (!story?.length) return <p className="text-text-muted text-sm">No takeaways for this report.</p>
  return (
    <ol className="grid gap-3">
      {story.map((s, i) => (
        <li key={i} className="grid grid-cols-[28px_1fr] gap-2">
          <span className="font-display text-secondary text-2xl leading-none">{i + 1}</span>
          <p>
            <span className="font-semibold">{s.headline}</span>{' '}
            <span className="text-text-muted">{s.detail}</span>
          </p>
        </li>
      ))}
    </ol>
  )
}

const VIEW_LABELS = { all: 'All players', top: 'Top players', even: 'Evenly matched' }

function TopTag({ view }) {
  if (!view || view === 'all') return null
  return (
    <span className="ml-2 align-middle inline-block font-sans text-[11px] uppercase tracking-wider text-secondary border border-secondary/50 rounded px-1.5">
      {VIEW_LABELS[view]}
    </span>
  )
}

function ViewToggle({ view, views, onChange }) {
  return (
    <div>
      <span className="block text-[11px] uppercase tracking-wider text-text-muted mb-0.5" id="meta-view-label">Games from</span>
      <div className="inline-flex border border-border rounded-md overflow-hidden" role="group" aria-labelledby="meta-view-label">
        {views.map((key) => [key, VIEW_LABELS[key]]).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={view === key}
            onClick={() => onChange(key)}
            className={`px-3 sm:px-3.5 py-2 text-sm whitespace-nowrap ${view === key ? 'bg-secondary text-black font-semibold' : 'bg-bg-surface text-text-muted hover:text-text-primary'}`}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  )
}

function Tiers({ archetypes }) {
  const groups = { S: [], A: [], B: [], C: [] }
  archetypes.forEach((a) => groups[a.tier]?.push(a))
  return (
    <div className={`${panel} grid gap-2`}>
      {Object.entries(groups).map(([tier, list]) => (
        <div key={tier} className="grid grid-cols-[44px_1fr] gap-2.5">
          <div
            className="grid place-items-center font-display font-bold text-2xl rounded text-bg-dark"
            style={{ background: TIER_COLORS[tier] }}
          >
            {tier}
          </div>
          <div className="flex flex-wrap gap-1.5 items-center min-h-10">
            {list.length ? list.map((a) => (
              <span
                key={`${a.avatar}|${a.elements}`}
                className="bg-bg-raised border border-border rounded px-2 py-1 text-sm flex gap-1.5 items-center"
                title={`${a.share}% of decks · ${a.winRate}% win rate · ${a.games} games${a.players ? ` · ${a.players} top players` : ''}`}
              >
                <RowName row={a} /> <ElementPair pair={pairFor(a)} /> <Move move={a.move} />
                {a.players ? <span className="text-[11px] text-text-muted">{a.players} players</span> : null}
              </span>
            )) : <span className="text-text-muted text-sm">None this period</span>}
          </div>
        </div>
      ))}
    </div>
  )
}

function Spark({ points }) {
  const vals = (points || []).filter((v) => typeof v === 'number')
  if (vals.length < 2) return null
  const w = 70, h = 20
  const min = Math.min(...vals) - 1, max = Math.max(...vals) + 1
  const pts = vals.map((v, i) => [i * (w - 4) / (vals.length - 1) + 2, h - 2 - (v - min) / (max - min) * (h - 4)])
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join('')
  const color = vals[vals.length - 1] >= vals[0] ? UP : DOWN
  const last = pts[pts.length - 1]
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-[70px] h-5" aria-hidden="true">
      <path d={d} fill="none" stroke={color} strokeWidth="1.5" />
      <circle cx={last[0]} cy={last[1]} r="2.2" fill={color} />
    </svg>
  )
}

function cardDetail(c) {
  return `in ${c.share}% of decks${c.winRate != null ? ` · wins ${c.winRate}% when played` : ''}`
}

function CardList({ title, cards }) {
  return (
    <div className={panel}>
      <p className="text-xs uppercase tracking-wider text-text-muted mb-2.5">{title}</p>
      {cards?.length ? (
        <ul className="grid gap-2">
          {cards.map((c) => (
            <li key={c.name} className="grid grid-cols-[1fr_auto] gap-2 items-center text-sm">
              <div className="min-w-0">
                <Link to={`/card/${encodeURIComponent(c.name)}`} className="hover:text-secondary">{c.name}</Link>
                <div className="text-xs text-text-muted">{cardDetail(c)}</div>
              </div>
              <div className="flex gap-2.5 items-center">
                <Spark points={c.trend} />
                {c.change != null && (
                  <span className="font-mono text-sm tabular-nums" style={{ color: c.change > 0 ? UP : DOWN }}>
                    {c.change > 0 ? '+' : ''}{c.change}
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-text-muted">Nothing moved much.</p>}
    </div>
  )
}

function Cards({ cards }) {
  if (!cards?.available) {
    return (
      <div className={`${panel} text-sm text-text-muted`}>
        {cards?.empty
          ? 'Play Sorcery Online has no ranked card data for this period.'
          : "Play Sorcery Online hadn't released card data for this period when the report was built."}
      </div>
    )
  }
  const s = cards.sleeper
  const top = cards.mode === 'top'
  const minGames = cards.minGames || 20
  const tile = `${panel} min-w-0`
  return (
    <div className="grid gap-4">
      {cards.staples?.length > 0 && (
        <p className="text-sm">
          <span className="text-xs uppercase tracking-wider text-text-muted mr-2">Staples</span>
          {cards.staples.map((c, i) => (
            <span key={c.name}>
              {i > 0 && <span className="text-text-muted"> · </span>}
              <Link to={`/card/${encodeURIComponent(c.name)}`} className="hover:text-secondary">{c.name}</Link>
              <span className="text-text-muted"> {c.share}%</span>
            </span>
          ))}
        </p>
      )}
      <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(min(100%,300px),1fr))]">
        {(cards.spotlights || []).map((t) => (
          <div key={t.kind} className={tile}>
            <p className="text-xs uppercase tracking-wider text-text-muted mb-2.5">{t.label}</p>
            <Link to={`/card/${encodeURIComponent(t.name)}`} className="font-display text-xl hover:text-secondary">{t.name}</Link>
            <p className="mt-1 text-sm text-text-muted">{t.detail}</p>
          </div>
        ))}
        {s && (
          <div className={`${tile} border-secondary/40`}>
            <p className="text-xs uppercase tracking-wider text-text-muted mb-2.5">Sleeper pick</p>
            <Link to={`/card/${encodeURIComponent(s.name)}`} className="font-display text-2xl text-secondary hover:underline">{s.name}</Link>
            <p className="mt-1 text-sm">
              Wins {s.winRate}% of games it&apos;s played in{' '}
              <span className="text-text-muted">but is in only {s.share}% of decks ({s.games} games)</span>
            </p>
            <p className="text-xs text-text-muted mt-2">A winning card few people run: under {cards.maxSleeperShare || 10}% of decks, {minGames}+ games.</p>
          </div>
        )}
      </div>
      {!top && (
        <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(min(100%,300px),1fr))]">
          <CardList title="Rising" cards={cards.rising} />
          <CardList title="Falling" cards={cards.falling} />
        </div>
      )}
    </div>
  )
}

function CounterPicks({ counters }) {
  if (!counters?.length) return null
  return (
    <div className={`${panel} grid gap-3 mb-4`}>
      <p className="text-xs uppercase tracking-wider text-text-muted">Counter picks for S tier</p>
      {counters.map((c) => (
        <div key={c.target} className="grid grid-cols-[1fr_auto] gap-3 items-start border-b border-border last:border-0 pb-3 last:pb-0">
          <div className="min-w-0 text-sm">
            <div>Into <b>{c.target}</b>, play <b className="text-secondary">{c.counter}</b></div>
            {c.targetElsewhere != null && (
              <p className="text-text-muted mt-1">
                {c.target} wins {c.targetElsewhere}% against everything else but only {c.targetVsCounter}% into {c.counter}.
              </p>
            )}
            {c.why && (
              <p className="mt-1.5">
                <span className="inline-block text-[11px] uppercase tracking-wider text-secondary border border-secondary/50 rounded px-1.5 mr-1.5">Why</span>
                {c.why}
              </p>
            )}
            {c.signals?.length > 0 && (
              <ul className="mt-1.5 pl-5 list-disc text-xs text-text-muted grid gap-0.5">
                {c.signals.map((sig) => <li key={sig}>{sig}</li>)}
              </ul>
            )}
          </div>
          <div className="text-right">
            <span className="font-mono" style={{ color: UP }}>{c.winRate}%</span>
            <div className="text-xs text-text-muted">{c.games} games</div>
          </div>
        </div>
      ))}
      <p className="text-xs text-text-muted">
        The &quot;Why&quot; is worked out from these ranked games: game length, who went first, mana curve, element pair and the cards winning decks ran more often. Totals only, never a deck list.
      </p>
    </div>
  )
}

const ELEMENT_ORDER = ['Air', 'Earth', 'Fire', 'Water']

// Each day averaged with the day before and after, so quiet days don't spike the lines.
function smooth(values) {
  return values.map((_, i) => {
    const near = values.slice(Math.max(0, i - 1), i + 2).filter((v) => v != null)
    return near.length ? near.reduce((a, b) => a + b, 0) / near.length : null
  })
}

function ElementTrend({ trend, label = 'Element share of ranked decks by day' }) {
  const days = trend?.days || []
  const lines = Object.fromEntries(ELEMENT_ORDER.map((e) => [e, smooth(trend?.series?.[e] || [])]))
  const all = ELEMENT_ORDER.flatMap((e) => lines[e]).filter((v) => v != null)
  if (days.length < 2 || all.length < 2) {
    return <div className={`${panel} text-sm text-text-muted`}>Not enough ranked games this period for a daily trend.</div>
  }
  const W = 640, H = 200, L = 34, R = 14, T = 12, B = 26
  const lo = Math.floor(Math.min(...all) / 10) * 10
  const hi = Math.max(lo + 10, Math.ceil(Math.max(...all) / 10) * 10)
  const X = (i) => L + i * (W - L - R) / (days.length - 1)
  const Y = (v) => T + (hi - v) / (hi - lo) * (H - T - B)
  const ticks = []
  for (let v = lo; v <= hi; v += 10) ticks.push(v)
  const path = (vals) => {
    let d = ''
    let pen = false
    vals.forEach((v, i) => {
      if (v == null) { pen = false; return }
      d += `${pen ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`
      pen = true
    })
    return d
  }
  const dayLabel = (iso, i) => {
    const [, m, d] = iso.split('-').map(Number)
    return i === 0 ? `${new Date(2000, m - 1, 1).toLocaleString('en-US', { month: 'short' })} ${d}` : String(d)
  }
  return (
    <div className={panel}>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto block" role="img" aria-label={label}>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="#30363d" />
            <text x={L - 6} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#8b949e">{v}%</text>
          </g>
        ))}
        {days.map((day, i) => (i % 2 ? null : (
          <text key={day} x={X(i)} y={H - 6} fontSize="11" fill="#8b949e"
                textAnchor={i === 0 ? 'start' : i === days.length - 1 ? 'end' : 'middle'}>{dayLabel(day, i)}</text>
        )))}
        {ELEMENT_ORDER.map((e) => <path key={e} d={path(lines[e])} fill="none" stroke={ELEMENT_COLORS[e]} strokeWidth="2" />)}
      </svg>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm mt-2.5">
        {ELEMENT_ORDER.filter((e) => trend.share?.[e] != null).map((e) => {
          const change = trend.change?.[e]
          return (
            <span key={e}>
              <span style={{ color: ELEMENT_COLORS[e] }}>●</span> {e} <b className="font-mono font-medium">{trend.share[e]}%</b>
              {change != null && (
                <span className="font-mono text-xs ml-1" style={{ color: change >= 0 ? UP : DOWN }}>{change >= 0 ? '+' : ''}{change}</span>
              )}
            </span>
          )
        })}
      </div>
    </div>
  )
}

function VsLadderList({ title, rows }) {
  return (
    <div className={panel}>
      <p className="text-xs uppercase tracking-wider text-text-muted mb-2.5">{title}</p>
      {rows?.length ? (
        <ul className="grid gap-2">
          {rows.map((x) => (
            <li key={x.avatar} className="text-sm">
              <div>{x.avatar}</div>
              <div className="text-xs text-text-muted">
                {x.top8} of {x.top8Total} Top 8 decks ({x.top8Share}%) · {x.rankedShare}% of ranked decks
              </div>
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-text-muted">No big gap this period.</p>}
    </div>
  )
}

function TournamentVsLadder({ data }) {
  if (!data?.available) return null
  return (
    <Section title="Tournament vs ladder" sub="Avatars whose share of Top 8 decks this period is far from their share of Summit ranked decks.">
      <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(min(100%,300px),1fr))]">
        <VsLadderList title="Wins Top 8s, rare on the ladder" rows={data.tournament} />
        <VsLadderList title="Ladder favorite, missing from Top 8s" rows={data.ladder} />
      </div>
    </Section>
  )
}

function Matchups({ matchups, empty = 'Not enough ranked games between the top Avatars for matchups this period.' }) {
  const names = matchups?.archetypes || []
  const cells = matchups?.cells || []
  const callouts = useMemo(() => {
    const list = []
    names.forEach((row, i) => names.forEach((col, j) => {
      const c = cells[i]?.[j]
      if (c && c.winRate != null) list.push({ row, col, ...c })
    }))
    if (!list.length) return []
    const best = list.reduce((a, b) => (b.winRate > a.winRate ? b : a))
    const even = list.reduce((a, b) => (Math.abs(b.winRate - 50) < Math.abs(a.winRate - 50) ? b : a))
    return [
      { title: 'Most lopsided', text: `${best.row.avatar} beats ${best.col.avatar} ${best.winRate}% of the time.` },
      { title: 'Closest to even', text: `${even.row.avatar} vs ${even.col.avatar} sits at ${even.winRate}%.` },
    ]
  }, [names, cells])

  const hasNumbers = cells.some((row) => row.some((c) => c && c.winRate != null))
  if (names.length < 2 || !hasNumbers) {
    return <div className={`${panel} text-sm text-text-muted`}>{empty}</div>
  }
  return (
    <>
      <div className={`${panel} overflow-x-auto`}>
        <table className="border-separate [border-spacing:3px] text-sm tabular-nums min-w-[520px]">
          <thead>
            <tr>
              <th />
              {names.map((n) => (
                <th key={`${n.avatar}|${n.elements}`} className="text-xs font-medium text-text-muted px-1.5 py-1 text-center">
                  vs <RowName row={n} /><div><ElementPair pair={pairFor(n)} /></div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {names.map((n, i) => (
              <tr key={`${n.avatar}|${n.elements}`}>
                <th className="text-xs font-medium text-text-muted px-1.5 py-1 text-left whitespace-nowrap">
                  <RowName row={n} /> <ElementPair pair={pairFor(n)} />
                </th>
                {names.map((_, j) => {
                  const c = cells[i]?.[j]
                  const v = c?.winRate ?? null
                  return (
                    <td key={j} className="text-center px-1.5 py-2 rounded font-mono" style={cellStyle(v)}
                        title={c ? `${c.games} games` : undefined}>
                      {v == null ? '—' : `${v}%`}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {callouts.length > 0 && (
        <div className="grid gap-3 mt-3 grid-cols-[repeat(auto-fit,minmax(min(100%,230px),1fr))]">
          {callouts.map((c) => (
            <div key={c.title} className="border-l-[3px] border-secondary pl-3 py-1">
              <b className="block text-sm">{c.title}</b>
              <span className="text-sm text-text-muted">{c.text}</span>
            </div>
          ))}
        </div>
      )}
    </>
  )
}

function Tournaments({ events }) {
  if (!events?.length) {
    return <div className={`${panel} text-sm text-text-muted`}>No Top 8 events were added for this period.</div>
  }
  return (
    <div className={`${panel} grid`}>
      {events.map((e) => (
        <div key={e.folder} className="grid grid-cols-[1fr_auto] gap-2.5 items-center py-2.5 border-b border-border last:border-0">
          <div className="min-w-0">
            <div className="font-semibold">{e.name}</div>
            <div className="text-sm text-text-muted">
              {e.players ? `${e.players} decks · ` : ''}{e.date}
              {e.winnerAvatar && <> · {e.winnerAvatar} <ElementPair pair={e.winnerElements} /> won</>}
            </div>
          </div>
          <Link to={`/top-8/${encodeURIComponent(e.folder)}`} className="text-primary text-sm hover:underline">Top 8 lists</Link>
        </div>
      ))}
    </div>
  )
}

function DeckToTry({ deck }) {
  if (!deck) return <div className={`${panel} text-sm text-text-muted`}>No public Top 8 list this period.</div>
  return (
    <div className={panel}>
      <p className="text-xs uppercase tracking-wider text-text-muted mb-2.5">
        {deck.avatar} · <ElementPair pair={deck.elements} />
      </p>
      <p className="font-semibold">{deck.deckName || `${deck.avatar} deck`}</p>
      <p className="text-sm text-text-muted mb-3">
        {ordinal(deck.placement)} place{deck.player ? ` by ${deck.player}` : ''}, {deck.event}
      </p>
      <div className="flex gap-2 flex-wrap">
        <TryDeckButton deckId={deck.deckId} avatarName={deck.avatar} />
        <Link to={`/deck-rec/${encodeURIComponent(deck.deckId)}`}
              className="text-sm px-4 py-2 rounded border border-border hover:border-secondary">
          View list
        </Link>
      </div>
    </div>
  )
}

function ordinal(n) {
  const s = ['th', 'st', 'nd', 'rd'], v = n % 100
  return n + (s[(v - 20) % 10] || s[v] || s[0])
}

function DiscordDmToggle() {
  const { user } = useAuth()
  const [dm, setDm] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (user) getMetaReportDm().then(setDm).catch(() => setDm({ canDm: false, subscribed: false }))
  }, [user])

  const toggle = async () => {
    setBusy(true)
    setError('')
    try {
      setDm(await setMetaReportDm(!dm.subscribed))
    } catch (err) {
      setError(err.message || 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const next = encodeURIComponent(window.location.pathname)
  let control
  if (user === false) {
    control = (
      <a href={`/auth/discord?next=${next}`}
         className="bg-[#5865F2] hover:bg-[#4752C4] text-white font-medium text-sm px-4 py-2 rounded">
        Log in with Discord
      </a>
    )
  } else if (!dm) {
    control = <Spinner />
  } else if (!dm.canDm) {
    control = <p className="text-sm text-text-muted">You&apos;re logged in with Google. Log in with Discord to get DMs.</p>
  } else {
    control = (
      <button type="button" role="switch" aria-checked={dm.subscribed} onClick={toggle} disabled={busy}
              className="flex items-center gap-2.5 text-sm disabled:opacity-60">
        <span className={`relative w-10 h-6 rounded-full transition-colors ${dm.subscribed ? 'bg-secondary' : 'bg-border'}`}>
          <span className={`absolute top-1 w-4 h-4 rounded-full bg-white transition-all ${dm.subscribed ? 'left-5' : 'left-1'}`} />
        </span>
        {dm.subscribed ? 'DMs on' : 'DMs off'}
      </button>
    )
  }

  return (
    <div className={`${panel} flex flex-wrap gap-3 items-center justify-between`}>
      <div className="min-w-0">
        <p className="font-semibold">Get each report as a Discord DM</p>
        <p className="text-sm text-text-muted">The Summit bot messages you when a new report comes out, twice a month.</p>
        {error && <p className="text-sm text-accent-red mt-1" role="alert">{error}</p>}
      </div>
      {control}
    </div>
  )
}

const FORMAT_LABELS = { constructed: 'Constructed', limited: 'Limited' }

function FormatTabs({ format, onChange }) {
  return (
    <div className="flex gap-1 border-b border-border mt-4" role="tablist" aria-label="Constructed or Limited">
      {Object.entries(FORMAT_LABELS).map(([key, label]) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={format === key}
          onClick={() => onChange(key)}
          className={`px-4 py-2 -mb-px text-sm font-semibold border-b-2 ${format === key ? 'border-secondary text-secondary' : 'border-transparent text-text-muted hover:text-text-primary'}`}
        >
          {label}
        </button>
      ))}
    </div>
  )
}

function StatTile({ label, value, note }) {
  return (
    <div className={`${panel} min-w-0`}>
      <p className="text-xs uppercase tracking-wider text-text-muted">{label}</p>
      <p className="font-display text-3xl text-text-primary tabular-nums leading-tight mt-1">{value ?? '—'}</p>
      {note && <p className="text-xs text-text-muted mt-1">{note}</p>}
    </div>
  )
}

function LimitedAvatars({ avatars }) {
  if (!avatars?.length) return <div className={`${panel} text-sm text-text-muted`}>No Avatar had enough Limited games this period.</div>
  return (
    <div className={`${panel} overflow-x-auto`}>
      <table className="w-full text-sm tabular-nums">
        <thead>
          <tr className="text-xs uppercase tracking-wider text-text-muted text-left">
            <th className="py-1.5 pr-3 font-medium">Avatar</th>
            <th className="py-1.5 px-2 font-medium text-right">Decks</th>
            <th className="py-1.5 px-2 font-medium text-right">Share</th>
            <th className="py-1.5 pl-2 font-medium text-right">Win rate</th>
          </tr>
        </thead>
        <tbody>
          {avatars.map((a) => (
            <tr key={a.avatar} className="border-t border-border">
              <td className="py-2 pr-3">{a.avatar}</td>
              <td className="py-2 px-2 text-right font-mono">{a.games}</td>
              <td className="py-2 px-2 text-right font-mono">
                {a.share}%
                {a.shareChange ? <span className="ml-1.5 text-[11px]" style={{ color: a.shareChange > 0 ? UP : DOWN }}>{a.shareChange > 0 ? '+' : ''}{a.shareChange}</span> : null}
              </td>
              <td className="py-2 pl-2 text-right font-mono">{a.winRate}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function LimitedCardList({ title, cards, empty, detail }) {
  return (
    <div className={panel}>
      <p className="text-xs uppercase tracking-wider text-text-muted mb-2.5">{title}</p>
      {cards?.length ? (
        <ol className="grid gap-2">
          {cards.map((c, i) => (
            <li key={c.name} className="grid grid-cols-[22px_1fr] gap-2 items-baseline text-sm">
              <span className="font-mono text-text-muted text-xs">{i + 1}</span>
              <div className="min-w-0">
                <Link to={`/card/${encodeURIComponent(c.name)}`} className="hover:text-secondary">{c.name}</Link>
                <div className="text-xs text-text-muted">{detail(c)}</div>
              </div>
            </li>
          ))}
        </ol>
      ) : <p className="text-sm text-text-muted">{empty}</p>}
    </div>
  )
}

function PsoLimitedCards({ cards }) {
  const pct = (part) => (part?.winRate == null ? '–' : `${Number(part.winRate).toFixed(1)}%`)
  return (
    <div className={`${panel} overflow-x-auto`}>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs uppercase tracking-wider text-text-muted text-left">
            <th className="py-1.5 pr-3 font-normal">Card</th>
            <th className="py-1.5 px-2 font-normal text-right">In deck</th>
            <th className="py-1.5 px-2 font-normal text-right">Drawn</th>
            <th className="py-1.5 px-2 font-normal text-right">Played</th>
            <th className="py-1.5 pl-2 font-normal text-right">Games</th>
          </tr>
        </thead>
        <tbody>
          {cards.map((c) => (
            <tr key={c.card} className="border-t border-border">
              <td className="py-1.5 pr-3"><Link to={`/card/${encodeURIComponent(c.card)}`} className="hover:text-secondary">{c.card}</Link></td>
              <td className="py-1.5 px-2 text-right font-mono tabular-nums">{pct(c.included)}</td>
              <td className="py-1.5 px-2 text-right font-mono tabular-nums">{pct(c.drawn)}</td>
              <td className="py-1.5 px-2 text-right font-mono tabular-nums">{pct(c.played)}</td>
              <td className="py-1.5 pl-2 text-right font-mono tabular-nums text-text-muted">{c.included?.games ?? '–'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ElementShare({ share }) {
  const rows = ELEMENT_ORDER.filter((e) => share?.[e] != null)
  if (!rows.length) return <div className={`${panel} text-sm text-text-muted`}>No Limited decks were saved.</div>
  return (
    <div className={`${panel} grid gap-2.5`}>
      {rows.map((e) => (
        <div key={e} className="grid grid-cols-[60px_1fr_52px] gap-3 items-center text-sm">
          <span style={{ color: ELEMENT_COLORS[e] }}>{e}</span>
          <div className="h-2.5 rounded bg-bg-raised overflow-hidden">
            <div className="h-full rounded" style={{ width: `${Math.min(100, share[e])}%`, background: ELEMENT_COLORS[e] }} />
          </div>
          <span className="font-mono tabular-nums text-right">{share[e]}%</span>
        </div>
      ))}
    </div>
  )
}

function LimitedReport({ limited, loading, failed }) {
  if (failed) return <div className={`${panel} mt-6 text-text-muted`}>Couldn&apos;t load Limited stats. Try again in a moment.</div>
  if (loading || !limited) return <Spinner className="py-20" />
  const allTime = limited.range === 'all'
  if (!limited.available) {
    return (
      <div className={`${panel} mt-6 text-text-muted`}>
        {allTime ? 'No Limited games yet' : "No Limited games were played in this report's two weeks"}{limited.format ? ` in ${limited.format}` : ''}.
      </div>
    )
  }
  const ranked = limited.ranked || {}
  const archetypes = ranked.archetypes || []
  const avatarRanked = limited.avatarRanked || {}
  const avatarTiers = avatarRanked.archetypes || []
  const sum = limited.summary || {}
  const def = limited.definition || {}
  const cards = limited.cards || {}
  const where = allTime ? 'yet' : 'this period'
  const moves = allTime ? '' : ' Arrows show the move since the two weeks before.'
  return (
    <div className="grid gap-9 mt-6">
      <div className="border border-secondary/45 bg-secondary/[0.06] rounded-lg px-4 py-3 text-sm -mb-3">
        <b className="text-secondary">{limited.label}{limited.format ? ` · ${limited.format}` : ' · every format'}.</b>{' '}
        Only Limited games: league runs, Limited brackets and Play Sorcery Online event tables{allTime && limited.from ? `, ${limited.from} to ${limited.through}` : ''}. Totals only; no deck lists or player names.
      </div>

      <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(min(100%,150px),1fr))]">
        <StatTile label="Limited games" value={(sum.games || 0).toLocaleString()} note={`${(sum.decksRead || 0).toLocaleString()} decks read`} />
        <StatTile label="Players" value={(sum.players || 0).toLocaleString()} />
        <StatTile label="Average game" value={sum.avgMinutes != null ? `${sum.avgMinutes} min` : null} />
        <StatTile label="Going first wins" value={sum.firstWinRate != null ? `${sum.firstWinRate}%` : null}
                  note={sum.firstGames ? `${sum.firstGames.toLocaleString()} games with turn order` : 'No turn order saved'} />
      </div>

      <Section title="Avatar tiers" sub={`Each Avatar, placed by win rate and how often it's played in Limited. An Avatar needs ${def.minGames || 8}+ decks to show.${moves}`}>
        {avatarTiers.length ? <Tiers archetypes={avatarTiers} /> : <div className={`${panel} text-sm text-text-muted`}>No Avatar has enough Limited games {where}.</div>}
      </Section>

      <Section title="Colour map" sub="Play rate across, win rate up, for each colour pair (a deck's top two elements) in Limited.">
        {archetypes.length
          ? <MetaMap key={`limited-${limited.range}-${limited.format || ''}`} archetypes={archetypes} fluid noun="deck" pickLabel="Colours" />
          : <div className={`${panel} text-sm text-text-muted`}>Not enough Limited games for the map {where}.</div>}
      </Section>

      <Section title="Colour tiers" sub={`Each colour pair, placed by win rate and how often it's drafted. A pair needs ${def.minGames || 8}+ decks to show.${moves}`}>
        {archetypes.length ? <Tiers archetypes={archetypes} /> : <div className={`${panel} text-sm text-text-muted`}>Not enough Limited games {where}.</div>}
      </Section>

      {ranked.elementTrend ? (
        <Section title="Element trend" sub="Share of Limited decks using each element, day by day across the two weeks, smoothed over three days. Two-colour decks count for both. The number after each element is its share for the period and its change since the two weeks before.">
          <ElementTrend trend={ranked.elementTrend} label="Element share of Limited decks by day" />
        </Section>
      ) : (
        <Section title="Elements" sub="Share of Limited decks using each element. Two-colour decks count for both, so the bars add up to more than 100%.">
          <ElementShare share={ranked.elementShare} />
        </Section>
      )}

      <Section title="What beats what" sub={`The six most-played Avatars and colour pairs, row against column, in Limited games. Cells under ${ranked.matchups?.minGames || 6} games stay blank.`}>
        <div className="grid gap-5">
          <Matchups matchups={avatarRanked.matchups} empty={`Not enough Limited games between the top Avatars for matchups ${where}.`} />
          <Matchups matchups={ranked.matchups} empty={`Not enough Limited games between the top colour pairs for matchups ${where}.`} />
        </div>
      </Section>

      <Section title="Cards" sub={`From the Spellbooks of Limited decks. Win rate is how often a deck running the card won; it needs ${cards.minDecks || def.minCardDecks || 8}+ decks.`}>
        <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(min(100%,300px),1fr))]">
          <LimitedCardList title="Most drafted" cards={cards.mostPlayed} empty="No Limited decks were saved."
                           detail={(c) => `in ${c.share}% of decks · ${c.decks} decks`} />
          <LimitedCardList title="Best win rate" cards={cards.bestWinRate} empty="No card was in enough decks yet."
                           detail={(c) => `${c.winRate}% wins · ${c.decks} decks`} />
        </div>
      </Section>

      {limited.psoCards?.cards?.length > 0 && (
        <Section title="Card win rates on Play Sorcery Online"
                 sub={`All-time Limited card stats from Play Sorcery Online (${limited.psoCards.label}${limited.psoCards.games ? `, ${limited.psoCards.games} games` : ''}, through ${limited.psoCards.releasedThrough || 'the latest release'}), saved at each data release. Win rate when the card was in the deck, drawn, or played; blank under 20 player games.`}>
          <PsoLimitedCards cards={limited.psoCards.cards} />
        </Section>
      )}

      <Section title="Avatars" sub={`Every Avatar with ${def.minGames || 8}+ Limited decks, most played first.`}>
        <LimitedAvatars avatars={limited.avatars} />
      </Section>
    </div>
  )
}

function discordSummary(report) {
  const lines = [`**Summit Meta Report** (${report.period?.label})`]
  ;(report.story || []).forEach((s, i) => lines.push(`${i + 1}. ${s.headline}`))
  lines.push(new URL(`/meta-report/${report.slug}`, window.location.origin).toString())
  return lines.join('\n')
}

export default function MetaReport() {
  const { slug } = useParams()
  const navigate = useNavigate()
  const [reports, setReports] = useState(null)
  const [report, setReport] = useState(null)
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(false)
  const [mapHistory, setMapHistory] = useState(null)
  const [searchParams, setSearchParams] = useSearchParams()
  const wantsView = ['top', 'even'].includes(searchParams.get('view')) ? searchParams.get('view') : 'all'
  const format = searchParams.get('format') === 'limited' ? 'limited' : 'constructed'
  const isLimited = format === 'limited'
  const mapView = wantsView
  const limitedRange = /^\d{4}-\d{2}-[ab]$/.test(searchParams.get('range') || '') ? searchParams.get('range') : 'all'
  const limitedFormat = (searchParams.get('fmt') || '').slice(0, 40)
  const [limited, setLimited] = useState(null)
  const [limitedFailed, setLimitedFailed] = useState(false)

  usePageTitle(report ? `Meta Report: ${report.period?.label}` : 'Meta Report')

  useEffect(() => {
    listMetaReports()
      .then((res) => setReports(res.reports || []))
      .catch(() => setReports([]))
  }, [])

  const current = slug || reports?.[0]?.slug
  const pageViews = useViewCount('meta_report', current)

  useEffect(() => {
    if (!current) return
    let cancelled = false
    setError(null)
    getMetaReport(current)
      .then((res) => { if (!cancelled) setReport(res) })
      .catch((err) => { if (!cancelled) { setReport(null); setError(err) } })
    return () => { cancelled = true }
  }, [current])

  // Earlier reports' dots for the meta map's trails and Play button (saved totals only).
  useEffect(() => {
    if (!current) return undefined
    let cancelled = false
    setMapHistory(null)
    getMetaMapHistory(current, mapView)
      .then((res) => { if (!cancelled) setMapHistory(res?.reports || null) })
      .catch(() => { if (!cancelled) setMapHistory(null) })
    return () => { cancelled = true }
  }, [current, mapView])

  // Limited tab: All time or one period, one format or all; worked out on the server.
  useEffect(() => {
    if (!isLimited) return undefined
    let cancelled = false
    setLimited(null)
    setLimitedFailed(false)
    getLimitedStats(limitedRange, limitedFormat)
      .then((res) => { if (!cancelled) setLimited(res) })
      .catch(() => { if (!cancelled) setLimitedFailed(true) })
    return () => { cancelled = true }
  }, [isLimited, limitedRange, limitedFormat])

  const copySummary = useCallback(async () => {
    if (!report) return
    try {
      await navigator.clipboard.writeText(discordSummary(report))
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      window.prompt('Copy this summary:', discordSummary(report))
    }
  }, [report])

  const views = ['all', ...['top', 'even'].filter((v) => report?.[v]?.available)]
  const view = views.includes(wantsView) ? wantsView : 'all'
  const isTop = view === 'top'
  const isEven = view === 'even'
  const limitedQuery = () => {
    const q = new URLSearchParams({ format: 'limited' })
    if (limitedRange !== 'all') q.set('range', limitedRange)
    if (limitedFormat) q.set('fmt', limitedFormat)
    return `?${q}`
  }
  const viewQuery = isLimited ? limitedQuery() : view === 'all' ? '' : `?view=${view}`
  const ranked = (view === 'all' ? report?.ranked : report?.[view]?.ranked) || {}
  const topDef = report?.top?.definition || {}
  const evenDef = report?.even?.definition || {}
  const archetypes = ranked.archetypes || []
  const setView = (v) => {
    const next = new URLSearchParams(searchParams)
    if (v === 'all') next.delete('view')
    else next.set('view', v)
    setSearchParams(next, { replace: true })
  }
  const setFormat = (f) => {
    const next = new URLSearchParams(searchParams)
    if (f === 'limited') next.set('format', 'limited')
    else { next.delete('format'); next.delete('range'); next.delete('fmt') }
    setSearchParams(next, { replace: true })
  }
  const setLimitedParam = (key, value) => {
    const next = new URLSearchParams(searchParams)
    if (value && value !== 'all') next.set(key, value)
    else next.delete(key)
    setSearchParams(next, { replace: true })
  }
  const limitedSummary = limited?.summary
  const limitedFormats = limited?.formats || []
  const loading = reports === null || (current && !report && !error)

  return (
    <div className="max-w-6xl mx-auto">
      <header className="pt-2 pb-3">
        <h1 className="font-display text-secondary text-3xl md:text-4xl">Meta Report</h1>
        {pageViews != null && <ViewCount count={pageViews} className="mt-1" title="Views of this report. Each visitor counts once a day." />}
        <p className="text-text-muted mt-1 max-w-prose">
          What the Summit is playing and winning with. A new report comes out every two weeks, on the 1st and 15th of each month at 00:01 UTC (the evening before in the US).
        </p>
      </header>

      {reports && reports.length > 0 && (
        <div className="md:sticky md:top-16 z-20 bg-bg-base/95 backdrop-blur-sm border border-border rounded-lg px-4 py-2.5">
          <div className="flex flex-wrap gap-x-4 gap-y-2 items-center">
            {isLimited ? (
              <>
                <div>
                  <label htmlFor="limited-range" className="block text-[11px] uppercase tracking-wider text-text-muted mb-0.5">Games from</label>
                  <select id="limited-range" value={limitedRange} onChange={(e) => setLimitedParam('range', e.target.value)}
                          className="bg-bg-surface border border-border rounded px-3 py-2 text-sm max-w-full">
                    <option value="all">All time</option>
                    {reports.map((r) => <option key={r.slug} value={r.slug}>{r.label}</option>)}
                  </select>
                </div>
                <div>
                  <label htmlFor="limited-format" className="block text-[11px] uppercase tracking-wider text-text-muted mb-0.5">Format</label>
                  <select id="limited-format" value={limitedFormat} onChange={(e) => setLimitedParam('fmt', e.target.value)}
                          className="bg-bg-surface border border-border rounded px-3 py-2 text-sm max-w-full">
                    <option value="">All formats</option>
                    {limitedFormat && !limitedFormats.some((f) => f.format === limitedFormat) && <option value={limitedFormat}>{limitedFormat}</option>}
                    {limitedFormats.map((f) => <option key={f.format} value={f.format}>{`${f.format} (${f.games.toLocaleString()})`}</option>)}
                  </select>
                </div>
              </>
            ) : (
            <div>
              <label htmlFor="meta-period" className="block text-[11px] uppercase tracking-wider text-text-muted mb-0.5">Report</label>
              <select
                id="meta-period"
                value={current || ''}
                onChange={(e) => navigate(`/meta-report/${e.target.value}${isLimited ? '?format=limited' : wantsView === 'all' ? '' : `?view=${wantsView}`}`)}
                className="bg-bg-surface border border-border rounded px-3 py-2 text-sm max-w-full"
              >
                {reports.map((r) => (
                  <option key={r.slug} value={r.slug}>{`${r.publishLabel} report · covers ${r.label}`}</option>
                ))}
              </select>
            </div>
            )}
            {!isLimited && views.length > 1 && <ViewToggle view={view} views={views} onChange={setView} />}
            {isLimited && limited && (
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-text-muted flex-1 min-w-[200px]">
                <span><b className="text-text-primary tabular-nums">{(limitedSummary?.games || 0).toLocaleString()}</b> Limited games</span>
                <span><b className="text-text-primary tabular-nums">{(limitedSummary?.players || 0).toLocaleString()}</b> players</span>
              </div>
            )}
            {report && !isLimited && (
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-text-muted flex-1 min-w-[200px]">
                <span><b className="text-text-primary tabular-nums">{(ranked.rankedGames || 0).toLocaleString()}</b> {isTop ? 'ranked games with a top player' : isEven ? 'evenly matched ranked games' : 'ranked games'}</span>
                <span><b className="text-text-primary">{report.tournaments?.events?.length || 0}</b> Top 8 events</span>
              </div>
            )}
            {report && (
              <div className="flex gap-2 flex-wrap">
                <ShareLinkButton
                  path={isLimited ? `/meta-report${viewQuery}` : `/meta-report/${report.slug}${viewQuery}`}
                  nativeShare
                  shareTitle={isLimited ? `Summit Limited Meta Report: ${limited?.label || 'All time'}${limitedFormat ? ` · ${limitedFormat}` : ''}` : `Summit Meta Report: ${report.period?.label}`}
                  shareText={report.story?.[0]?.headline}
                  hint="Share this report"
                  className="bg-secondary hover:bg-secondary/80 text-black font-medium text-sm px-4 py-2"
                />
                {!isLimited && <button type="button" onClick={copySummary}
                        className="text-sm px-4 py-2 rounded border border-border hover:border-secondary">
                  {copied ? 'Copied' : 'Copy for Discord'}
                </button>}
              </div>
            )}
          </div>
        </div>
      )}

      {reports && reports.length > 0 && <FormatTabs format={format} onChange={setFormat} />}

      {isLimited && reports?.length ? (
        <>
          <LimitedReport limited={limited} loading={!limited && !limitedFailed} failed={limitedFailed} />
          <div className="mt-9"><DiscordDmToggle /></div>
        </>
      ) : loading ? (
        <Spinner className="py-20" />
      ) : !reports?.length ? (
        <div className={`${panel} mt-6 text-text-muted`}>The first Meta Report hasn&apos;t been published yet. Check back on the 1st or 15th.</div>
      ) : error ? (
        <div className={`${panel} mt-6 text-text-muted`}>
          {error.status === 404 ? "That report doesn't exist." : "Couldn't load this report. Try again in a moment."}
        </div>
      ) : (
        <div className="grid gap-9 mt-6">
          {isTop && (
            <div className="border border-secondary/45 bg-secondary/[0.06] rounded-lg px-4 py-3 text-sm -mb-3">
              <b className="text-secondary">Top players view.</b>{' '}
              Only games played by each Avatar&apos;s {topDef.perAvatar || 10} highest rated players on its season ladder ({topDef.minGames || 8}+ games on it) at the end of this period. It shows what an Avatar does in skilled hands. An Avatar needs {topDef.minPlayers || 5}+ top players and {topDef.minAvatarGames || 40}+ games to appear. Matchups and counter picks only use games where both players are top players. Staples, spotlights and the tournament sections are the same in every view.
            </div>
          )}
          {isEven && (
            <div className="border border-secondary/45 bg-secondary/[0.06] rounded-lg px-4 py-3 text-sm -mb-3">
              <b className="text-secondary">Evenly matched view.</b>{' '}
              Only games where the two players&apos; ratings were within {evenDef.gap || 100} points of each other before the game ({(ranked.evenGames || 0).toLocaleString()} of {(ranked.allGames || 0).toLocaleString()} ranked games). It shows how an Avatar does when skill is equal, so Avatars that mostly beat lower rated players stop looking stronger than they are. An Avatar needs {evenDef.minAvatarGames || 40}+ evenly matched games to appear. Staples, spotlights and the tournament sections are the same in every view.
            </div>
          )}
          <Section title="The story this period" sub={view !== 'all' ? 'Written for the All players view.' : undefined}>
            <div className={panel}><Story story={report.story} /></div>
          </Section>

          <Section title={<>Meta map<TopTag view={view} /></>} sub={`Play rate across, win rate up. Top right is the deck to beat; top left is the sleeper nobody's on yet.${mapHistory?.length > 1 ? ' Trails show where each Avatar sat in earlier reports; press Play to watch the meta move.' : ''}`}>
            <MetaMap key={view} archetypes={archetypes} fluid history={mapHistory?.length && mapHistory[mapHistory.length - 1]?.slug === report.slug ? mapHistory : null} />
          </Section>

          <Section title={<>Tiers<TopTag view={view} /></>} sub={isTop ? "Each Avatar, placed by win rate and how much it's played by top players. The player count is how many different top players' games feed it. Arrows show the move since the last report's Top players view." : isEven ? "Each Avatar, placed by win rate and how much it's played in evenly matched ranked games. Arrows show the move since the last report's Evenly matched view." : "Each Avatar, placed by win rate and how much it's played in ranked. Arrows show the move since the last report."}>
            {archetypes.length ? <Tiers archetypes={archetypes} /> : <div className={`${panel} text-sm text-text-muted`}>Not enough ranked games this period.</div>}
          </Section>

          <Section title="Staples and spotlights" sub={`The cards everyone runs, plus three spotlights that change every report, from Play Sorcery Online's ranked games. Win rates need ${report.cards?.minGames || 20}+ games.${report.cards?.mode === 'top' ? '' : ' Rising and Falling compare with the last report.'}${view !== 'all' ? ' The same in every view: card data covers every PSO ranked game.' : ''}`}>
            <Cards cards={report.cards} />
          </Section>

          <Section title={<>Element trend<TopTag view={view} /></>} sub="Share of Summit ranked decks using each element, day by day across this report's two weeks, smoothed over three days. Two-element decks count for both, so the lines add up to more than 100%. The number after each element is its share for the whole period and its change since the last report.">
            <ElementTrend trend={ranked.elementTrend} />
          </Section>

          <Section title={<>What beats what<TopTag view={view} /></>} sub={`The six most-played Avatars, row against column, in Summit ranked games${isTop ? ' where both players are top players' : isEven ? ' between players rated within 100 points' : ''}. Totals only; cells under ${ranked.matchups?.minGames || 10} games stay blank.`}>
            <CounterPicks counters={ranked.counters} />
            <Matchups matchups={ranked.matchups} />
            <DeckTypeMatchups key={view} data={ranked.deckTypes} />
          </Section>

          <div className="grid gap-5 grid-cols-[repeat(auto-fit,minmax(min(100%,460px),1fr))]">
            <Section title="Tournament corner" sub="Top 8 events from this period. Deck lists come from the Top 8 page only.">
              <Tournaments events={report.tournaments?.events} />
            </Section>
            <Section title="Deck to try" sub="A public Top 8 list from an archetype on the rise, ready to test on Play Sorcery Online.">
              <DeckToTry deck={report.tournaments?.deckToTry} />
            </Section>
          </div>

          <TournamentVsLadder data={report.tournaments?.vsLadder} />

          <DiscordDmToggle />

          <Section title="How this report is made">
            <ul className={`${panel} text-sm text-text-muted grid gap-1.5 list-disc pl-8`}>
              <li>Each report covers half a month and comes out as soon as that half ends, in step with the two-week batches of ranked card data on Card Win Rates. The report on the 15th covers the 1st to 14th; the report on the 1st covers the 15th to the end of the month before. Reports come out at 00:01 UTC, which is 8:01 PM Eastern the evening before (7:01 PM in winter).</li>
              <li>Ranked games count toward totals only. No ranked deck lists or player names appear in a report.</li>
              <li>Deck lists come only from public Top 8 events.</li>
              <li>Small samples are hidden: an Avatar needs 20 games (or 1% of decks) for the tiers, matchups and counter picks need 10, and card win rates need 20. In Your deck&apos;s matchups, a deck type (or deck type and Avatar) needs as many games as an Avatar does for the tiers, and each opponent needs 10.</li>
              <li>The Top players view uses each Avatar&apos;s 10 highest rated players on its season ladder (8+ games on it) at the end of the period, from the rating saved with every ranked game. It only exists for seasons with Avatar ladders, needs 5 different top players and 40 games per Avatar, never names players and drops card names from counter picks.</li>
              <li>The Evenly matched view uses only games where both players&apos; ratings before the game were within 100 points (the same ratings as the Avatar pages; a rating still provisional then doesn&apos;t count). An Avatar needs 40 evenly matched games, and card names are dropped from counter picks.</li>
              <li>The Limited tab uses only Limited games (league runs, Limited brackets and Play Sorcery Online event tables), All time or any two weeks, in one format or all of them, with Avatar and colour pair tiers. An Avatar or colour pair needs 8 decks, a matchup 6 games and a card win rate 8 decks. It stops at the latest data release, like the rest of the report. The format comes from the cards: a deck with nearly every card from one set is that set&apos;s draft, a mix is Cube, and a game with no deck saved is Unknown.</li>
              <li>Counter pick explanations use game length, who went first, mana curve, element pairs and how often winning decks ran a card. A card is only named when 10 or more winning decks ran it.</li>
            </ul>
          </Section>
        </div>
      )}
    </div>
  )
}
