import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import PlayerPicker from '@/components/admin/PlayerPicker'
import {
  getPaperFinishesReview,
  linkPaperName,
  rejectPaperName,
  unlinkPaperName,
  assignPaperResult,
  clearPaperResult,
  setPaperEventBadges,
  addManualPaperResult,
  updateManualPaperResult,
  deleteManualPaperResult,
  importBadgeOnlyEvent,
  updateBadgeOnlyEvent,
  deleteBadgeOnlyEvent,
  reviewSorceryName,
  getAvatarBadgeRecordCheck,
  getManualFoils,
  addManualFoil,
  deleteManualFoil,
} from '@/api/paperFinishes'
import { resetEventAvatarBadgesCache, FoilAvatar } from '@/components/player/EventAvatarBadges'
import { resetPaperFinishesCache } from '@/components/player/PaperFinishes'

/**
 * Admin page for the paper tournament badges: how every top cut result on
 * the Top 8 page matched a Summit player, with the calls an admin can make.
 */

const STATUS_TEXT = {
  auto: 'Same name',
  linked: 'Linked by admin',
  claimed: 'Linked by player',
  assigned: 'Given by admin',
  nobody: 'Not a Summit player',
  shared_uploader: 'Deck posted by someone else',
  ambiguous: 'Name shared by several players',
  short_name: 'Name too short to link on its own',
  unmatched: 'No Summit player',
}

const NEEDS_LOOK = new Set(['shared_uploader', 'ambiguous', 'short_name'])

const TABS = [
  { id: 'look', label: 'Needs a look' },
  { id: 'matched', label: 'Badges given' },
  { id: 'none', label: 'No match' },
  { id: 'events', label: 'Events' },
  { id: 'manual', label: 'Added by hand' },
  { id: 'nodecks', label: 'No deck lists' },
  { id: 'accounts', label: 'Linked accounts' },  // count shown = waiting for approval
  { id: 'handfoils', label: 'Foils by hand' },
  { id: 'foils', label: 'Foil record check' },
]

const CUTS = [2, 4, 8, 16, 32, 64, 128]

const PLACES = [
  [1, 'Winner'],
  [2, 'Finalist'],
  [4, 'Top 4'],
  [8, 'Top 8'],
  [16, 'Top 16'],
  [32, 'Top 32'],
  [64, 'Top 64'],
]

const EMPTY_FORM = { player: null, event: '', event_date: '', place: 1, avatar: '' }

function tabFor(row) {
  if (['auto', 'linked', 'claimed', 'assigned'].includes(row.status)) return 'matched'
  if (NEEDS_LOOK.has(row.status) || (row.status === 'unmatched' && row.candidates.length)) return 'look'
  return 'none'
}

function PaperName({ row }) {
  const name = row.names[0] || row.posted_by || 'Unknown'
  return (
    <div className="min-w-0">
      <div className="font-semibold text-text-primary break-words">{name}</div>
      <div className="text-xs text-text-muted">
        {row.name_source === 'registration' ? 'Registered name' : `Deck posted by ${row.posted_by || 'unknown'}`}
      </div>
    </div>
  )
}

/**
 * Where an event's name goes: its Top 8 page, or for a badges-only event
 * (not on the Top 8 page) its sorcerytcg.com page in a new tab.
 */
function EventLink({ event, className, children }) {
  if (event.badge_only) {
    return (
      <a href={event.event_url} target="_blank" rel="noopener noreferrer" className={className}>
        {children}
        <span className="ml-1.5 text-[10px] uppercase tracking-wide text-text-muted" title="No deck lists. Gives badges only, not listed on the Top 8 page.">
          No decks
        </span>
      </a>
    )
  }
  return (
    <Link to={`/top-8/${encodeURIComponent(event.folder)}`} className={className}>
      {children}
    </Link>
  )
}

function ResultRow({ row, act }) {
  const paperName = row.names[0] || ''
  const btn = 'px-2.5 py-1 rounded-lg border text-sm'
  return (
    <li className="grid grid-cols-1 md:grid-cols-[7rem_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.6fr)] gap-x-4 gap-y-2 px-4 py-3 items-center">
      <div className="text-sm">
        <strong className="text-text-primary">{row.label}</strong>
        <div className="text-xs text-text-muted">{row.avatar}</div>
      </div>
      <div className="min-w-0">
        <EventLink event={row} className="text-sm text-text-primary hover:text-secondary">
          {row.event}
        </EventLink>
        <div className="text-xs text-text-muted">{row.event_date_display}</div>
      </div>
      <PaperName row={row} />
      <div className="flex flex-wrap items-center gap-2">
        {row.player && (
          <span className="text-sm">
            <Link to={`/player/${row.player.user_id}`} className="font-semibold text-secondary hover:underline">
              {row.player.name}
            </Link>
            <span className="text-text-muted"> · {STATUS_TEXT[row.status]}</span>
            {!row.earns_badge && <span className="text-text-muted"> (event switched off)</span>}
          </span>
        )}
        {!row.player && <span className="text-sm text-text-muted">{STATUS_TEXT[row.status]}</span>}

        {(row.status === 'auto' || row.status === 'claimed') && (
          <button type="button" className={`${btn} border-accent-red/50 hover:border-accent-red`} onClick={() => act(() => rejectPaperName(paperName, row.player.user_id))}>
            Not them
          </button>
        )}
        {row.status === 'linked' && (
          <button type="button" className={`${btn} border-border hover:border-accent-red`} onClick={() => act(() => unlinkPaperName(row.name_key, row.player.user_id))}>
            Unlink
          </button>
        )}
        {(row.status === 'assigned' || row.status === 'nobody') && (
          <button type="button" className={`${btn} border-border hover:border-accent-red`} onClick={() => act(() => clearPaperResult(row.folder, row.deck_id))}>
            Undo
          </button>
        )}

        {!row.player && row.status !== 'nobody' && (
          <>
            {row.status !== 'shared_uploader' && row.candidates.map((c) => (
              <span key={c.user_id} className="inline-flex items-center gap-1">
                <button type="button" className={`${btn} border-secondary/50 hover:border-secondary`} onClick={() => act(() => linkPaperName(paperName, c.user_id))}>
                  Link {c.name}
                </button>
                <button type="button" title={`${paperName} is not ${c.name}`} className={`${btn} border-border hover:border-accent-red`} onClick={() => act(() => rejectPaperName(paperName, c.user_id))}>
                  ✕
                </button>
              </span>
            ))}
            {row.status === 'shared_uploader' ? (
              <PlayerPicker label="Give to player" onPick={(p) => act(() => assignPaperResult(row.folder, row.deck_id, p.user_id))} />
            ) : (
              paperName && <PlayerPicker label="Link to player" onPick={(p) => act(() => linkPaperName(paperName, p.user_id))} />
            )}
            {row.deck_id && (
              <button type="button" className={`${btn} border-border hover:border-text-muted text-text-muted`} onClick={() => act(() => assignPaperResult(row.folder, row.deck_id, ''))}>
                Nobody
              </button>
            )}
          </>
        )}
      </div>
    </li>
  )
}

/**
 * Results for events that are not on the Top 8 page: pick a player, type the
 * event, pick a placement (Winner unless changed). Each shows on the
 * player's profile like an imported finish, and can be edited or removed.
 */
function ManualResults({ rows, act, busy }) {
  const [form, setForm] = useState(EMPTY_FORM)
  const [editing, setEditing] = useState(null)
  const [formError, setFormError] = useState(null)
  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }))
  const input = 'h-10 w-full rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary'

  const reset = () => {
    setForm(EMPTY_FORM)
    setEditing(null)
    setFormError(null)
  }

  const save = async (e) => {
    e.preventDefault()
    if (!form.player) return setFormError('Pick a player first.')
    if (!form.event.trim()) return setFormError('Type the event name.')
    const body = {
      user_id: form.player.user_id,
      event: form.event.trim(),
      event_date: form.event_date || null,
      place: Number(form.place),
      avatar: form.avatar.trim() || null,
    }
    const ok = await act(() => (editing ? updateManualPaperResult(editing, body) : addManualPaperResult(body)))
    if (ok) reset()
  }

  const edit = (row) => {
    setEditing(row.manual_id)
    setFormError(null)
    setForm({
      player: row.player,
      event: row.event,
      event_date: row.event_date || '',
      place: row.place,
      avatar: row.avatar || '',
    })
  }

  return (
    <div className="space-y-4">
      <form onSubmit={save} className="bg-bg-surface border border-border rounded-xl p-4 space-y-3" aria-label="Add a result by hand">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-semibold text-text-primary">{editing ? 'Edit result' : 'Add a result by hand'}</h2>
          <p className="text-xs text-text-muted">For events that are not on the Top 8 page. Shows on the player's profile like the others.</p>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1.6fr)_10rem_9rem_minmax(0,1fr)] gap-3 items-end">
          <div className="space-y-1">
            <span className="block text-xs text-text-muted">Player</span>
            <div className="flex flex-wrap items-center gap-2 min-h-10">
              {form.player && <strong className="text-secondary text-sm" data-testid="manual-player">{form.player.name}</strong>}
              <PlayerPicker
                label={form.player ? 'Change' : 'Choose player'}
                onPick={(p) => setForm((f) => ({ ...f, player: { user_id: p.user_id, name: p.display_name } }))}
              />
            </div>
          </div>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Event name</span>
            <input value={form.event} onChange={set('event')} maxLength={120} placeholder="e.g. Store Championship" className={input} />
          </label>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Date</span>
            <input type="date" value={form.event_date} onChange={set('event_date')} className={input} />
          </label>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Placement</span>
            <select value={form.place} onChange={set('place')} className={input}>
              {PLACES.map(([place, label]) => (
                <option key={place} value={place}>{label}</option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Avatar (optional)</span>
            <input value={form.avatar} onChange={set('avatar')} maxLength={60} placeholder="e.g. Druid" className={input} />
          </label>
        </div>
        {formError && <p className="text-accent-red text-sm">{formError}</p>}
        <div className="flex gap-2">
          <button type="submit" disabled={busy} className="px-4 h-10 rounded-lg text-sm font-semibold bg-secondary text-black disabled:opacity-60">
            {editing ? 'Save changes' : 'Add result'}
          </button>
          {(editing || form.player || form.event) && (
            <button type="button" onClick={reset} className="px-4 h-10 rounded-lg text-sm border border-border hover:border-text-muted">
              Cancel
            </button>
          )}
        </div>
      </form>

      <ul className={`bg-bg-surface border border-border rounded-xl divide-y divide-border ${busy ? 'opacity-60' : ''}`}>
        {rows.length === 0 && <li className="px-4 py-6 text-sm text-text-muted">No results added by hand yet.</li>}
        {rows.map((row) => (
          <li key={row.manual_id} className="grid grid-cols-1 md:grid-cols-[7rem_minmax(0,1.6fr)_minmax(0,1fr)_auto] gap-x-4 gap-y-2 px-4 py-3 items-center">
            <div className="text-sm">
              <strong className="text-text-primary">{row.label}</strong>
              <div className="text-xs text-text-muted">{row.avatar}</div>
            </div>
            <div className="min-w-0">
              <div className="text-sm text-text-primary break-words">{row.event}</div>
              <div className="text-xs text-text-muted">{row.event_date_display || 'No date'}</div>
            </div>
            <div className="text-sm min-w-0">
              <Link to={`/player/${row.player.user_id}`} className="font-semibold text-secondary hover:underline">
                {row.player.name}
              </Link>
              {row.set_by && <div className="text-xs text-text-muted">Added by {row.set_by}</div>}
            </div>
            <div className="flex gap-2">
              <button type="button" className="px-2.5 py-1 rounded-lg border border-border hover:border-secondary text-sm" onClick={() => edit(row)}>
                Edit
              </button>
              <button
                type="button"
                className="px-2.5 py-1 rounded-lg border border-border hover:border-accent-red text-sm"
                onClick={() => {
                  if (window.confirm(`Remove ${row.label} · ${row.event} from ${row.player.name}?`)) {
                    act(() => deleteManualPaperResult(row.manual_id))
                    if (editing === row.manual_id) reset()
                  }
                }}
              >
                Remove
              </button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * sorcerytcg.com events whose players posted no deck lists: paste the event
 * link and its standings are read for profile badges only. They are never
 * listed on the Top 8 page, Deck Archetypes, Popular Cards or anywhere else;
 * their top cut shows in the other tabs here like any event.
 */
function NoDeckEvents({ rows, act, busy }) {
  const [url, setUrl] = useState('')
  const [name, setName] = useState('')
  const [cut, setCut] = useState('auto')
  const [notice, setNotice] = useState(null)
  const [formError, setFormError] = useState(null)
  const [editing, setEditing] = useState(null)
  const input = 'h-10 w-full rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary'
  const btn = 'px-2.5 py-1 rounded-lg border text-sm'

  const save = async (e) => {
    e.preventDefault()
    setNotice(null)
    if (!/sorcerytcg\.com\/events\//i.test(url)) return setFormError('Paste a sorcerytcg.com event link, like https://sorcerytcg.com/events/...')
    setFormError(null)
    let result = null
    const ok = await act(async () => {
      result = await importBadgeOnlyEvent({ event_url: url.trim(), name: name.trim() || undefined, top_cut: cut })
    })
    if (ok && result) {
      setNotice(`${result.updated ? 'Updated' : 'Added'} ${result.name}: ${result.players} players, top ${result.top_cut} get badges.`)
      setUrl('')
      setName('')
      setCut('auto')
    }
  }

  const saveEdit = async (e) => {
    e.preventDefault()
    const ok = await act(() =>
      updateBadgeOnlyEvent(editing.event_id, {
        name: editing.name.trim(),
        event_date: editing.event_date || null,
        top_cut: Number(editing.top_cut),
      }),
    )
    if (ok) setEditing(null)
  }

  return (
    <div className="space-y-4">
      <form onSubmit={save} className="bg-bg-surface border border-border rounded-xl p-4 space-y-3" aria-label="Add an event with no deck lists">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-semibold text-text-primary">Add a sorcerytcg.com event with no deck lists</h2>
          <p className="text-xs text-text-muted">Badges only: the event is not listed on the Top 8 page or anywhere else.</p>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-[minmax(0,2fr)_minmax(0,1.3fr)_10rem] gap-3 items-end">
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Event link</span>
            <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://sorcerytcg.com/events/..." className={input} />
          </label>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Name (optional)</span>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Uses the event's own name" className={input} />
          </label>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Badges for</span>
            <select value={cut} onChange={(e) => setCut(e.target.value)} className={input}>
              <option value="auto">Event's top cut</option>
              {CUTS.map((c) => (
                <option key={c} value={c}>Top {c}</option>
              ))}
            </select>
          </label>
        </div>
        {formError && <p className="text-accent-red text-sm">{formError}</p>}
        {notice && <p className="text-secondary text-sm" role="status">{notice}</p>}
        <button type="submit" disabled={busy} className="px-4 h-10 rounded-lg text-sm font-semibold bg-secondary text-black disabled:opacity-60">
          {busy ? 'Reading standings...' : 'Add event'}
        </button>
      </form>

      <ul className={`bg-bg-surface border border-border rounded-xl divide-y divide-border ${busy ? 'opacity-60' : ''}`}>
        {rows.length === 0 && <li className="px-4 py-6 text-sm text-text-muted">No events without deck lists yet.</li>}
        {rows.map((row) =>
          editing?.event_id === row.event_id ? (
            <li key={row.event_id} className="px-4 py-3">
              <form onSubmit={saveEdit} className="grid grid-cols-1 sm:grid-cols-[minmax(0,2fr)_10rem_9rem_auto] gap-3 items-end" aria-label={`Edit ${row.name}`}>
                <label className="space-y-1">
                  <span className="block text-xs text-text-muted">Name</span>
                  <input value={editing.name} maxLength={120} onChange={(e) => setEditing((x) => ({ ...x, name: e.target.value }))} className={input} />
                </label>
                <label className="space-y-1">
                  <span className="block text-xs text-text-muted">Date</span>
                  <input type="date" value={editing.event_date || ''} onChange={(e) => setEditing((x) => ({ ...x, event_date: e.target.value }))} className={input} />
                </label>
                <label className="space-y-1">
                  <span className="block text-xs text-text-muted">Badges for</span>
                  <select value={editing.top_cut} onChange={(e) => setEditing((x) => ({ ...x, top_cut: e.target.value }))} className={input}>
                    {CUTS.map((c) => (
                      <option key={c} value={c}>Top {c}</option>
                    ))}
                  </select>
                </label>
                <div className="flex gap-2">
                  <button type="submit" disabled={busy} className="px-4 h-10 rounded-lg text-sm font-semibold bg-secondary text-black disabled:opacity-60">Save</button>
                  <button type="button" onClick={() => setEditing(null)} className="px-4 h-10 rounded-lg text-sm border border-border hover:border-text-muted">Cancel</button>
                </div>
              </form>
            </li>
          ) : (
            <li key={row.event_id} className="grid grid-cols-1 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1.6fr)_auto] gap-x-4 gap-y-2 px-4 py-3 items-center">
              <div className="min-w-0">
                <a href={row.event_url} target="_blank" rel="noopener noreferrer" className="font-semibold text-text-primary hover:text-secondary break-words">
                  {row.name}
                </a>
                <div className="text-xs text-text-muted">
                  {[row.event_date_display || 'No date', `${row.players} players`, `Top ${row.top_cut} get badges`].join(' · ')}
                </div>
              </div>
              <div className="text-xs text-text-muted min-w-0 break-words">
                {row.top_cut_names.map((n, i) => `${i + 1}. ${n}`).join('  ')}
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={`${btn} border-border hover:border-secondary`} onClick={() => setEditing({ ...row })}>
                  Edit
                </button>
                <button
                  type="button"
                  disabled={busy}
                  title="Read the standings from sorcerytcg.com again"
                  className={`${btn} border-border hover:border-secondary`}
                  onClick={() => act(() => importBadgeOnlyEvent({ event_url: row.event_url }))}
                >
                  Re-sync
                </button>
                <button
                  type="button"
                  className={`${btn} border-border hover:border-accent-red`}
                  onClick={() => {
                    if (window.confirm(`Remove ${row.name}? Its badges come off every profile.`)) act(() => deleteBadgeOnlyEvent(row.event_id))
                  }}
                >
                  Remove
                </button>
              </div>
            </li>
          ),
        )}
      </ul>
    </div>
  )
}

/**
 * Sorcery TCG names players asked to link to their profile. Every one waits
 * here for an admin. A warning shows when the name is already tied to
 * another Summit player; approving gives it to the new player and turns the
 * other link down.
 */
const HOW = {
  linked: 'already has this name linked',
  admin: 'was linked to this name by an admin',
  results: 'already gets these results by name',
  requested: 'has also asked for this name',
}

function AccountRow({ row, act }) {
  const btn = 'px-2.5 py-1 rounded-lg border text-sm'
  const reject = (verb) => {
    const note = window.prompt(`${verb} "${row.sorcery_name}" for ${row.player.name}? Add a note for them (optional):`, '')
    if (note !== null) act(() => reviewSorceryName(row.name_key, row.player.user_id, 'reject', note))
  }
  return (
    <li className="px-4 py-3 space-y-2">
      <div className="grid grid-cols-1 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1.2fr)_minmax(0,1fr)_auto] gap-x-4 gap-y-1 items-center">
        <div className="font-semibold text-text-primary break-words">{row.sorcery_name}</div>
        <Link to={`/player/${row.player.user_id}`} className="text-sm font-semibold text-secondary hover:underline">
          {row.player.name}
        </Link>
        <div className="text-xs text-text-muted">
          {row.status === 'approved'
            ? `${row.results} top cut result${row.results === 1 ? '' : 's'} · ${row.events} event${row.events === 1 ? '' : 's'}`
            : `${row.events} event${row.events === 1 ? '' : 's'} under this name`}
          {' · '}{(row.set_at || '').slice(0, 10)}
          {row.status === 'rejected' && row.note && <span className="block">Note: {row.note}</span>}
        </div>
        <div className="flex flex-wrap gap-2">
          {row.status === 'pending' && (
            <>
              <button type="button" className={`${btn} bg-secondary text-black border-secondary font-semibold`} onClick={() => act(() => reviewSorceryName(row.name_key, row.player.user_id, 'approve'))}>
                Approve
              </button>
              <button type="button" className={`${btn} border-border hover:border-accent-red`} onClick={() => reject('Turn down')}>
                Reject
              </button>
            </>
          )}
          {row.status === 'approved' && (
            <button type="button" className={`${btn} border-border hover:border-accent-red`} onClick={() => reject('Remove')}>
              Remove
            </button>
          )}
          {row.status === 'rejected' && (
            <button type="button" className={`${btn} border-border hover:border-secondary`} onClick={() => act(() => reviewSorceryName(row.name_key, row.player.user_id, 'approve'))}>
              Approve after all
            </button>
          )}
        </div>
      </div>
      {row.conflicts?.length > 0 && (
        <div role="alert" className="rounded-lg border-2 border-accent-red bg-accent-red/20 px-3 py-2 text-sm text-text-primary">
          <strong className="text-accent-red">⚠ Already tied to another profile: </strong>
          {row.conflicts.map((c, i) => (
            <span key={c.user_id}>
              {i > 0 && '; '}
              <Link to={`/player/${c.user_id}`} className="font-semibold text-secondary hover:underline">{c.name}</Link>{' '}
              {c.how.map((h) => HOW[h] || h).join(' and ')}
            </span>
          ))}
          . Approving gives the name to {row.player.name} and turns the other link down.
        </div>
      )}
    </li>
  )
}

function LinkedAccounts({ rows, act, busy }) {
  const [showDone, setShowDone] = useState(false)
  const pending = rows.filter((r) => r.status === 'pending')
  const approved = rows.filter((r) => r.status === 'approved')
  const rejected = rows.filter((r) => r.status === 'rejected')
  const list = (items, empty) => (
    <ul className={`bg-bg-surface border border-border rounded-xl divide-y divide-border ${busy ? 'opacity-60' : ''}`}>
      {items.length === 0 && <li className="px-4 py-6 text-sm text-text-muted">{empty}</li>}
      {items.map((row) => <AccountRow key={`${row.name_key}-${row.user_id}`} row={row} act={act} />)}
    </ul>
  )
  return (
    <div className="space-y-5">
      <p className="text-sm text-text-muted max-w-3xl">
        Players ask to link the name they play under on sorcerytcg.com (profile settings, or "Link this event" on an
        event page). Nothing counts until you approve it. A red warning means the name is already tied to another
        Summit player. The player gets a Discord DM either way.
      </p>
      <section className="space-y-2">
        <h2 className="text-sm font-bold uppercase tracking-wider text-text-muted">Waiting for approval ({pending.length})</h2>
        {list(pending, 'Nothing waiting.')}
      </section>
      <section className="space-y-2">
        <h2 className="text-sm font-bold uppercase tracking-wider text-text-muted">Approved ({approved.length})</h2>
        {list(approved, 'No approved names yet.')}
      </section>
      {rejected.length > 0 && (
        <section className="space-y-2">
          <button type="button" onClick={() => setShowDone((v) => !v)} className="text-sm font-bold uppercase tracking-wider text-text-muted hover:text-text-primary">
            {showDone ? '▾' : '▸'} Turned down ({rejected.length})
          </button>
          {showDone && list(rejected, '')}
        </section>
      )}
    </div>
  )
}

const EMPTY_FOIL = { player: null, avatar: '', event_folder: '', event: '', event_date: '' }

// Rainbow foils (Top <avatar> badges) an admin gives by hand, outside the
// best-finisher award on an event's Top 8 page. They skip the winning record
// rule, show on the profile like any other foil, and the bot gives the
// matching Rainbow Foil Discord role.
function HandFoils({ playerQuery, eventQuery }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [form, setForm] = useState(EMPTY_FOIL)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  const [confirming, setConfirming] = useState(null)

  const load = useCallback(() => {
    getManualFoils()
      .then((res) => setData(res))
      .catch((e) => setError(e.message || 'Could not load hand-given foils'))
  }, [])
  useEffect(load, [load])

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))
  const ready = form.player && form.avatar && (form.event.trim() || form.event_folder)
  // Picking a Top 8 event fills in its name and date (both can still be edited).
  const pickEvent = (e) => {
    const folder = e.target.value
    const ev = (data?.events || []).find((x) => x.folder === folder)
    setForm((f) => ({
      ...f,
      event_folder: folder,
      event: ev ? ev.name : f.event,
      event_date: ev?.event_date && /^\d{4}-\d{2}-\d{2}$/.test(ev.event_date) ? ev.event_date : (ev ? '' : f.event_date),
    }))
  }

  const give = async (e) => {
    e.preventDefault()
    if (!ready) return
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      const res = await addManualFoil({
        user_id: form.player.user_id,
        avatar: form.avatar,
        event: form.event.trim(),
        event_date: form.event_date || null,
        event_folder: form.event_folder || null,
      })
      resetEventAvatarBadgesCache()
      setDone(`Gave ${res.foil.player.name} Top ${res.foil.avatar} · ${res.foil.event}.`)
      setForm(EMPTY_FOIL)
      load()
    } catch (err) {
      setError(err.message || 'Could not give the foil')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (foil) => {
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      await deleteManualFoil(foil.folder)
      resetEventAvatarBadgesCache()
      setDone(`Took back ${foil.player.name}'s Top ${foil.avatar} · ${foil.event}.`)
      setConfirming(null)
      load()
    } catch (err) {
      setError(err.message || 'Could not take the foil back')
    } finally {
      setBusy(false)
    }
  }

  const input = 'h-10 w-full rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary'
  const player = playerQuery.trim().toLowerCase()
  const event = eventQuery.trim().toLowerCase()
  const shown = (data?.foils || []).filter((f) =>
    (!event || (f.event || '').toLowerCase().includes(event))
    && (!player || (f.player?.name || '').toLowerCase().includes(player)))

  return (
    <div className="space-y-4">
      <form onSubmit={give} className="bg-bg-surface border border-border rounded-xl p-4 space-y-3">
        <h2 className="font-semibold text-text-primary">Give a rainbow foil by hand</h2>
        <p className="text-xs text-text-muted max-w-3xl">
          For a foil the event's Top 8 page can't give: an event that isn't imported, a prize given by the organiser, or a
          correction. It shows on the player's profile as Top &lt;avatar&gt; · &lt;event&gt; and the bot gives them the
          Rainbow Foil Discord role. Hand-given foils skip the winning record rule: it's your call.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="space-y-1">
            <span className="block text-xs text-text-muted">Summit player</span>
            <div className="flex flex-wrap items-center gap-2 min-h-10">
              {form.player && <strong className="text-secondary">{form.player.display_name}</strong>}
              <PlayerPicker
                label={form.player ? 'Change' : 'Pick player'}
                onPick={(p) => setForm((f) => ({ ...f, player: p }))}
              />
            </div>
          </div>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Avatar</span>
            <select value={form.avatar} onChange={set('avatar')} className={input} aria-label="Avatar">
              <option value="">Pick an avatar...</option>
              {(data?.avatars || []).map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="block text-xs text-text-muted">Top 8 event (optional: links the foil to that event's page)</span>
            <select value={form.event_folder} onChange={pickEvent} className={input} aria-label="Top 8 event">
              <option value="">Not a Top 8 event</option>
              {(data?.events || []).map((ev) => (
                <option key={ev.folder} value={ev.folder}>{ev.name}{ev.event_date ? ` (${ev.event_date})` : ''}</option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Event (or what it's for)</span>
            <input value={form.event} onChange={set('event')} maxLength={120} placeholder="e.g. Avatar of the Realm 2026" className={input} aria-label="Event" />
          </label>
          <label className="space-y-1">
            <span className="block text-xs text-text-muted">Date (optional)</span>
            <input type="date" value={form.event_date} onChange={set('event_date')} className={input} aria-label="Date" />
          </label>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-3">
          {done && <span className="text-sm text-green-400 mr-auto">{done}</span>}
          {error && <span className="text-sm text-accent-red mr-auto">{error}</span>}
          <button
            type="submit"
            disabled={!ready || busy}
            className="px-4 h-10 rounded-lg text-sm font-semibold bg-secondary text-black hover:opacity-90 disabled:opacity-50"
          >
            {busy ? 'Working...' : 'Give foil'}
          </button>
        </div>
      </form>

      <ul className="bg-bg-surface border border-border rounded-xl divide-y divide-border">
        {!data && !error && <li className="px-4 py-6 text-sm text-text-muted">Loading...</li>}
        {data && shown.length === 0 && (
          <li className="px-4 py-6 text-sm text-text-muted">
            {data.foils.length ? 'Nothing matches your search.' : 'No foils given by hand yet.'}
          </li>
        )}
        {shown.map((f) => (
          <li key={f.folder} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
            <span className="foil-chip inline-flex items-center gap-2 px-2.5 py-1 rounded-full">
              <FoilAvatar avatar={f.avatar} size={22} id={`hand-${f.folder}`} />
              <strong className="foil-text">Top {f.avatar}</strong>
            </span>
            <div className="flex-1 min-w-[12rem]">
              <Link to={`/player/${f.player.user_id}`} className="font-semibold text-secondary hover:underline">
                {f.player.name}
              </Link>
              <div className="text-xs text-text-muted">
                {f.event_folder ? (
                  <Link to={`/top-8/${encodeURIComponent(f.event_folder)}`} className="text-text-primary hover:text-secondary">{f.event}</Link>
                ) : f.event}
                {[f.event_date_display, 'given by hand'].filter(Boolean).map((t) => ` · ${t}`).join('')}
              </div>
            </div>
            {confirming === f.folder ? (
              <span className="flex items-center gap-2">
                <span className="text-xs text-text-muted">Also removes their Discord foil role.</span>
                <button type="button" disabled={busy} onClick={() => remove(f)} className="px-3 h-8 rounded-lg text-xs font-semibold border border-accent-red/50 text-accent-red hover:bg-accent-red/10">
                  Take back
                </button>
                <button type="button" onClick={() => setConfirming(null)} className="text-xs text-text-muted hover:text-text-primary">Keep</button>
              </span>
            ) : (
              <button type="button" disabled={busy} onClick={() => setConfirming(f.folder)} className="px-3 h-8 rounded-lg text-xs border border-border text-text-muted hover:text-accent-red hover:border-accent-red/50">
                Remove
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

// Top avatar (rainbow foil) badges awarded before the winning record rule
// whose player did not have one. Review only: to take one back, open the
// event's Top 8 page, Award top avatar badges, and award again.
function FoilRecordCheck({ eventQuery, playerQuery }) {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    getAvatarBadgeRecordCheck()
      .then((res) => setRows(res.badges || []))
      .catch((e) => setError(e.message || 'Could not load the check'))
  }, [])

  if (error) return <p className="text-accent-red text-sm">{error}</p>
  if (!rows) return <p className="text-text-muted text-sm">Checking awarded foils...</p>

  const event = eventQuery.trim().toLowerCase()
  const player = playerQuery.trim().toLowerCase()
  const shown = rows.filter((b) =>
    (!event || (b.event || '').toLowerCase().includes(event))
    && (!player || (b.player?.name || '').toLowerCase().includes(player)))
  const record = (b) => `${b.wins}-${b.losses}-${b.draws || 0}`

  return (
    <div className="space-y-3">
      <p className="text-sm text-text-muted max-w-3xl">
        Top avatar badges (the rainbow foil prize) now need a winning record at the event: more wins than losses.
        These were awarded before that rule to players without one. Nothing here is removed automatically. To take
        one back, open the event, press Award top avatar badges and award again (losing records can no longer be
        ticked). Taking a badge back also makes the bot remove that player's Rainbow Foil Discord role.
      </p>
      <ul className="bg-bg-surface border border-border rounded-xl divide-y divide-border">
        {shown.length === 0 && (
          <li className="px-4 py-6 text-sm text-text-muted">
            {rows.length ? 'Nothing matches your search.' : 'Every awarded foil has a winning record.'}
          </li>
        )}
        {shown.map((b) => (
          <li key={`${b.folder}|${b.avatar}|${b.user_id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-sm">
            <div className="flex-1 min-w-[12rem]">
              <Link to={`/player/${b.player.user_id}`} className="font-semibold text-secondary hover:underline">
                {b.player.name}
              </Link>
              <span className="text-text-muted"> · Top {b.avatar}</span>
            </div>
            <Link to={`/top-8/${encodeURIComponent(b.folder)}`} className="min-w-[12rem] text-text-primary hover:text-secondary">
              {b.event}
              {b.event_date_display && <span className="text-text-muted text-xs"> · {b.event_date_display}</span>}
            </Link>
            <span className="tabular-nums text-amber-400 font-semibold">{record(b)}</span>
            <span className="text-xs text-text-muted tabular-nums">
              {[b.place && `#${b.place}`, b.avatar_players && `${b.avatar_players} on ${b.avatar}`].filter(Boolean).join(' · ')}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export default function PaperBadges() {
  usePageTitle('Paper Tournament Badges')
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  // ?tab=accounts (from the link request DM) opens that tab
  const [tab, setTab] = useState(() => {
    const t = new URLSearchParams(window.location.search).get('tab')
    return TABS.some((x) => x.id === t) ? t : 'look'
  })
  const [busy, setBusy] = useState(false)
  const [playerQuery, setPlayerQuery] = useState('')
  const [eventQuery, setEventQuery] = useState('')

  const load = useCallback(() => {
    getPaperFinishesReview()
      .then((res) => {
        setData(res)
        setError(null)
      })
      .catch((e) => setError(e.message))
  }, [])

  useEffect(load, [load])

  const act = async (call) => {
    setBusy(true)
    try {
      await call()
      resetPaperFinishesCache()
      load()
      setError(null)
      return true
    } catch (e) {
      setError(e.message)
      return false
    } finally {
      setBusy(false)
    }
  }

  const groups = useMemo(() => {
    const out = { look: [], matched: [], none: [] }
    for (const row of data?.results || []) out[tabFor(row)].push(row)
    // Name calls first; decks an organiser posted for everyone come last.
    out.look.sort((a, b) => (a.status === 'shared_uploader') - (b.status === 'shared_uploader'))
    return out
  }, [data])

  // The search boxes narrow every tab: player against the paper names, who
  // posted the deck and the Summit player (matched or suggested); event
  // against the event's name.
  const filtered = useMemo(() => {
    const player = playerQuery.trim().toLowerCase()
    const event = eventQuery.trim().toLowerCase()
    const eventHit = (name) => !event || (name || '').toLowerCase().includes(event)
    const playerHit = (row) =>
      !player ||
      [...row.names, row.posted_by, row.player?.name, ...row.candidates.map((c) => c.name)]
        .some((n) => (n || '').toLowerCase().includes(player))
    const keep = (rows) => rows.filter((row) => eventHit(row.event) && playerHit(row))
    return {
      look: keep(groups.look),
      matched: keep(groups.matched),
      none: keep(groups.none),
      events: (data?.events || []).filter((ev) => eventHit(ev.name)),
      manual: (data?.manual || []).filter((m) => eventHit(m.event) && (!player || (m.player?.name || '').toLowerCase().includes(player))),
      accounts: (data?.accounts || []).filter(
        (a) => !player || [a.sorcery_name, a.player?.name].some((n) => (n || '').toLowerCase().includes(player)),
      ),
      nodecks: (data?.badge_only || []).filter(
        (ev) => eventHit(ev.name) && (!player || ev.top_cut_names.some((n) => (n || '').toLowerCase().includes(player))),
      ),
    }
  }, [groups, data, playerQuery, eventQuery])
  const searching = Boolean(playerQuery.trim() || eventQuery.trim())

  if (error && !data) return <p className="text-accent-red">{error}</p>
  if (!data) return <p className="text-text-muted">Loading results...</p>

  const given = groups.matched.filter((r) => r.earns_badge).length
  const waitingLinks = (data.accounts || []).filter((a) => a.status === 'pending').length

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <Link to="/admin" className="text-sm text-text-muted hover:text-text-primary">← Admin</Link>
        <div className="flex flex-wrap items-center justify-between gap-3 mt-1">
          <h1 className="text-2xl font-display text-secondary">Paper Tournament Badges</h1>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setTab('handfoils')}
              className="px-4 h-10 rounded-lg text-sm font-semibold border border-secondary text-secondary hover:bg-secondary hover:text-black"
            >
              + Give a rainbow foil
            </button>
            <button
              type="button"
              onClick={() => setTab('manual')}
              className="px-4 h-10 rounded-lg text-sm font-semibold border border-secondary text-secondary hover:bg-secondary hover:text-black"
            >
              + Add a result by hand
            </button>
          </div>
        </div>
        <p className="text-sm text-text-muted mt-1 max-w-3xl">
          Every top cut on the Top 8 page, matched to Summit players by name. A matched player gets a badge on their
          profile (Winner, Finalist, Top 4, Top 8) from the order of the event's Top 8 list, so reorder an event there
          if a finish is wrong. Events with no deck lists can be added from sorcerytcg.com under No deck lists: they
          give badges the same way but are not listed anywhere.
        </p>
      </div>

      <div className="grid grid-cols-3 gap-2 sm:gap-3">
        {[
          [given, 'Badges on profiles'],
          [groups.look.length, 'Need a look'],
          [groups.none.length, 'No Summit match'],
        ].map(([value, label]) => (
          <div key={label} className="bg-bg-surface border border-border rounded-xl p-3 sm:p-4">
            <div className="text-2xl sm:text-3xl font-bold text-text-primary tabular-nums">{value}</div>
            <div className="text-xs sm:text-sm text-text-muted">{label}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 sm:gap-3">
        <input
          type="search"
          value={playerQuery}
          onChange={(e) => setPlayerQuery(e.target.value)}
          placeholder="Search player name..."
          aria-label="Search player name"
          className="h-10 rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
        />
        <input
          type="search"
          value={eventQuery}
          onChange={(e) => setEventQuery(e.target.value)}
          placeholder="Search event name..."
          aria-label="Search event name"
          className="h-10 rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary"
        />
      </div>

      <div className="flex flex-wrap gap-2" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`px-4 h-10 rounded-lg text-sm font-semibold border ${tab === t.id ? 'bg-secondary text-black border-secondary' : 'border-border text-text-primary hover:border-secondary'}`}
          >
            {t.label}
            {t.id === 'foils' || t.id === 'handfoils' ? null : t.id === 'accounts' ? (
              waitingLinks > 0 && <span className="ml-1.5 inline-flex min-w-5 h-5 px-1.5 items-center justify-center rounded-full bg-accent-red text-white text-xs">{waitingLinks}</span>
            ) : ((t.id !== 'events' && t.id !== 'manual' && t.id !== 'nodecks') || searching || (t.id !== 'events' && filtered[t.id].length > 0)) && <span className="ml-1.5 opacity-70">{filtered[t.id].length}</span>}
          </button>
        ))}
      </div>

      {error && <p className="text-accent-red text-sm">{error}</p>}

      {tab === 'handfoils' && <HandFoils eventQuery={eventQuery} playerQuery={playerQuery} />}

      {tab === 'foils' && <FoilRecordCheck eventQuery={eventQuery} playerQuery={playerQuery} />}

      {!['events', 'manual', 'nodecks', 'accounts', 'foils', 'handfoils'].includes(tab) && (
        <ul className={`bg-bg-surface border border-border rounded-xl divide-y divide-border ${busy ? 'opacity-60' : ''}`}>
          {filtered[tab].length === 0 && (
            <li className="px-4 py-6 text-sm text-text-muted">{searching ? 'Nothing matches your search.' : 'Nothing here.'}</li>
          )}
          {filtered[tab].map((row) => (
            <ResultRow key={`${row.folder}-${row.place}`} row={row} act={act} />
          ))}
        </ul>
      )}

      {tab === 'manual' && <ManualResults rows={filtered.manual} act={act} busy={busy} />}

      {tab === 'nodecks' && <NoDeckEvents rows={filtered.nodecks} act={act} busy={busy} />}

      {tab === 'accounts' && <LinkedAccounts rows={filtered.accounts} act={act} busy={busy} />}

      {tab === 'events' && (
        <ul className="bg-bg-surface border border-border rounded-xl divide-y divide-border">
          {filtered.events.length === 0 && (
            <li className="px-4 py-6 text-sm text-text-muted">Nothing matches your search.</li>
          )}
          {filtered.events.map((ev) => (
            <li key={ev.folder} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <div className="flex-1 min-w-[14rem]">
                <EventLink event={ev} className="font-semibold text-text-primary hover:text-secondary">
                  {ev.name}
                </EventLink>
                <div className="text-xs text-text-muted">
                  {[ev.event_date_display, ev.has_pairings ? 'Registered names' : 'Deck owner names', !ev.default_on && 'Off by default (Summit or TTS event)'].filter(Boolean).join(' · ')}
                </div>
              </div>
              <label className="inline-flex items-center gap-2 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={ev.awards_badges}
                  disabled={busy}
                  onChange={(e) => act(() => setPaperEventBadges(ev.folder, e.target.checked))}
                  className="h-4 w-4 accent-secondary"
                />
                Gives badges
              </label>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
