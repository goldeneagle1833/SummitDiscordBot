import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import CollapsibleSection from './CollapsibleSection'
import { getPlayerPaperEvents } from '@/api/paperFinishes'

/**
 * The paper / sorcerytcg.com events a player played: every event imported
 * to the Top 8 page (or for badges only) where their linked Sorcery TCG name,
 * or an admin's link, puts them in the standings. Shown on the Overview tab;
 * the owner with none yet gets a nudge to link their account.
 */

const SHOWN = 8

function finish(e) {
  if (e.label) return e.label
  return `#${e.place}`
}

function EventName({ e }) {
  const cls = 'text-sm font-semibold text-text-primary hover:text-secondary break-words'
  if (e.badge_only) {
    return (
      <a href={e.event_url} target="_blank" rel="noopener noreferrer" className={cls}>
        {e.event} <span className="text-text-muted">↗</span>
      </a>
    )
  }
  return <Link to={`/top-8/${encodeURIComponent(e.folder)}`} className={cls}>{e.event}</Link>
}

export function usePaperEvents(playerId, reloadKey = 0) {
  const [events, setEvents] = useState(null)
  useEffect(() => {
    let active = true
    getPlayerPaperEvents(playerId)
      .then((res) => active && setEvents(res?.events || []))
      .catch(() => active && setEvents([]))
    return () => { active = false }
  }, [playerId, reloadKey])
  return events
}

export default function PaperEvents({ events, isOwner = false, onLink }) {
  const [all, setAll] = useState(false)
  if (!events) return null
  if (events.length === 0) {
    if (!isOwner) return null
    return (
      <CollapsibleSection title="Paper events">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-text-muted max-w-md">
            Link your Sorcery TCG account and your results from sorcerytcg.com events show here, with your placings as badges.
          </p>
          <button
            type="button"
            onClick={onLink}
            className="px-4 h-10 rounded-lg text-sm font-semibold border border-secondary text-secondary hover:bg-secondary hover:text-black"
          >
            Link Sorcery TCG account
          </button>
        </div>
      </CollapsibleSection>
    )
  }
  const rows = all ? events : events.slice(0, SHOWN)
  return (
    <CollapsibleSection title={`Paper events (${events.length})`}>
      <ul className="divide-y divide-border -my-2">
        {rows.map((e) => (
          <li key={e.folder} className="py-2.5 grid grid-cols-[4.5rem_minmax(0,1fr)_auto] gap-3 items-center">
            <span className={`text-sm font-bold ${e.place === 1 ? 'text-secondary' : e.top_cut ? 'text-text-primary' : 'text-text-muted'}`}>
              {finish(e)}
            </span>
            <span className="min-w-0">
              <EventName e={e} />
              <span className="block text-xs text-text-muted">
                {[e.event_date_display, e.players ? `${e.players} players` : null, e.avatar].filter(Boolean).join(' · ')}
              </span>
            </span>
            <span className="text-sm tabular-nums text-text-muted">
              {e.wins != null ? `${e.wins}-${e.losses}${e.draws ? `-${e.draws}` : ''}` : ''}
            </span>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap justify-between gap-3 mt-3">
        {events.length > SHOWN ? (
          <button type="button" onClick={() => setAll((v) => !v)} className="text-sm font-semibold text-secondary hover:underline">
            {all ? 'Show fewer' : `Show all ${events.length}`}
          </button>
        ) : <span />}
        {isOwner && (
          <button type="button" onClick={onLink} className="text-sm text-text-muted hover:text-secondary">
            Missing an event? Link another name
          </button>
        )}
      </div>
    </CollapsibleSection>
  )
}
