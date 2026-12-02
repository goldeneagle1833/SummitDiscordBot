import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  assignPaperResult,
  awardEventAvatarBadges,
  clearPaperResult,
  previewEventAvatarBadges,
  undoEventAvatarBadges,
} from '@/api/paperFinishes'
import { resetEventAvatarBadgesCache, FoilCard } from '@/components/player/EventAvatarBadges'
import { resetPaperFinishesCache } from '@/components/player/PaperFinishes'
import PlayerPicker from '@/components/admin/PlayerPicker'

const NO_ACCOUNT = {
  unmatched: 'No Summit account found',
  ambiguous: 'Name matches more than one account',
  short_name: 'Name too short to match on its own',
  shared_uploader: 'Deck posted by an organiser',
  nobody: 'Set to nobody',
}

// Missing the winning record rule: listed, never ticked or awarded.
const losing = (a) => a.eligible === false
const canGet = (a) => !!a.player && !losing(a)

// One tickable row: an avatar plus the player holding it there.
const rowKey = (a) => `${a.avatar}|${a.player?.user_id ?? ''}`
const eligibleOf = (res) => [...(res?.avatars || []), ...(res?.others || [])].filter(canGet)
const wasAwarded = (res, a) => (res?.awarded || []).some(
  (b) => b.avatar === a.avatar && String(b.user_id) === String(a.player?.user_id),
)

function record(a) {
  if (a.wins == null) return null
  return `${a.wins}-${a.losses}${a.draws ? `-${a.draws}` : ''}`
}

/**
 * Admin only, from an event's Top 8 page: shows who is the best finisher on
 * each avatar in the whole field, then awards "Top <avatar>" badges to those
 * with a Summit account. Awarding again replaces the event's badges.
 */
export default function AwardAvatarBadgesModal({ folder, onClose }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  // Avatars ticked to receive a badge. Events have different prize rules, so
  // the admin picks; starts as what is awarded now, or every eligible avatar.
  const [picked, setPicked] = useState(new Set())

  const resetPicked = (res) => {
    const best = (res?.avatars || []).filter(canGet)
    const everyone = [...best, ...(res?.others || []).filter(canGet)]
    const current = res?.awarded || []
    setPicked(new Set(
      current.length
        ? everyone
          .filter((a) => current.some((b) => b.avatar === a.avatar && String(b.user_id) === String(a.player.user_id)))
          .map(rowKey)
        : best.map(rowKey),
    ))
  }

  const load = () => {
    setError(null)
    previewEventAvatarBadges(folder)
      .then((res) => { setData(res); resetPicked(res) })
      .catch((err) => setError(err.message || 'Could not load the event'))
  }

  useEffect(load, [folder])

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose])

  const run = async (action) => {
    setBusy(true)
    setError(null)
    try {
      if (action === 'award') {
        const res = await awardEventAvatarBadges(
          folder,
          eligible.filter((a) => picked.has(rowKey(a))).map((a) => ({ avatar: a.avatar, user_id: a.player.user_id })),
        )
        setData(res)
        resetPicked(res)
        setDone(`${res.awarded.length} badge${res.awarded.length === 1 ? '' : 's'} awarded.`)
      } else {
        const res = await undoEventAvatarBadges(folder)
        setDone(`${res.removed} badge${res.removed === 1 ? '' : 's'} removed.`)
        load()
      }
      resetEventAvatarBadgesCache()
    } catch (err) {
      setError(err.message || 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  // Change which Summit profile a result belongs to (the same per-result pick
  // as Set profile on the Top 8 table). A badge already awarded on that row
  // moves with it straight away, and the Discord foil role follows.
  const changeProfile = async (a, player) => {
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      const moving = wasAwarded(data, a)
      const keep = picked.has(rowKey(a))
      if (player === null) await clearPaperResult(folder, a.deck_id)
      else await assignPaperResult(folder, a.deck_id, player.user_id)
      resetPaperFinishesCache()
      const res = await previewEventAvatarBadges(folder)
      const row = [...res.avatars, ...(res.others || [])].find((x) => x.deck_id === a.deck_id && x.avatar === a.avatar)
      const next = new Set(picked)
      next.delete(rowKey(a))
      if (row && canGet(row) && (keep || moving)) next.add(rowKey(row))
      const name = row?.player?.name || player?.display_name || 'automatic match'
      if (moving) {
        const saved = await awardEventAvatarBadges(
          folder,
          eligibleOf(res).filter((x) => next.has(rowKey(x))).map((x) => ({ avatar: x.avatar, user_id: x.player.user_id })),
        )
        resetEventAvatarBadgesCache()
        setData(saved)
        resetPicked(saved)
        setDone(row && canGet(row)
          ? `${a.avatar} badge moved to ${name}.`
          : `${a.avatar} badge taken back: ${row?.player ? `${name} has no winning record` : 'no Summit profile on that result now'}.`)
      } else {
        setData(res)
        setPicked(next)
        setDone(`${a.avatar} result now goes to ${name}.${row && canGet(row) ? ' Tick it and press Award to give the badge.' : ''}`)
      }
    } catch (err) {
      setError(err.message || 'Could not change the profile')
    } finally {
      setBusy(false)
    }
  }

  const winners = data?.avatars?.filter(canGet) || []
  const awarded = data?.awarded || []
  const others = data?.others || []
  const eligible = [...winners, ...others.filter(canGet)]
  const chosen = eligible.filter((a) => picked.has(rowKey(a)))
  const toggle = (key) => setPicked((prev) => {
    const next = new Set(prev)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    return next
  })
  const allPicked = eligible.length > 0 && chosen.length === eligible.length

  const renderRow = (a, label) => {
    const isAwarded = awarded.some((b) => b.avatar === a.avatar && String(b.user_id) === String(a.player?.user_id))
    const key = rowKey(a)
    return (
      <li key={`${key}|${a.place}`} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 px-3 py-2 text-sm">
        <label className={`flex items-center gap-2 min-w-[8rem] ${canGet(a) ? 'cursor-pointer' : 'opacity-60'}`}>
          <input
            type="checkbox"
            className="h-4 w-4 accent-secondary"
            checked={canGet(a) && picked.has(key)}
            disabled={!canGet(a) || busy}
            onChange={() => toggle(key)}
            aria-label={label}
          />
          <strong className="text-text-primary">{a.avatar}</strong>
        </label>
        <span className="flex-1 min-w-[10rem]">
          {a.player ? (
            <Link to={`/player/${a.player.user_id}`} className="text-secondary hover:underline">
              {a.player.name}
            </Link>
          ) : (
            <span className="text-text-muted">
              {a.paper_name || 'Unknown'} · {NO_ACCOUNT[a.status] || 'No Summit account'}
            </span>
          )}
          {isAwarded && !losing(a) && <span className="ml-2 text-xs text-green-400">awarded</span>}
          {a.deck_id && (
            <span className="ml-2 inline-flex items-center gap-2 align-middle">
              <PlayerPicker
                label={a.player ? 'Change' : 'Set profile'}
                buttonClassName="text-xs !py-0.5"
                onPick={(p) => changeProfile(a, p)}
              />
              {['assigned', 'nobody'].includes(a.status) && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => changeProfile(a, null)}
                  className="text-xs text-text-muted hover:text-text-primary underline"
                  title="Remove the admin pick and go back to matching by name"
                >
                  Use name match
                </button>
              )}
            </span>
          )}
          {losing(a) && (
            <span className="block text-xs text-amber-400">
              No winning record, so no badge{isAwarded ? ' (awarded before this rule: award again to take it back)' : ''}
            </span>
          )}
        </span>
        <span className="text-xs text-text-muted tabular-nums">
          {[`#${a.place}`, a.finish, record(a), `${a.avatar_players} on it`].filter(Boolean).join(' · ')}
        </span>
      </li>
    )
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-label="Award top avatar badges"
        className="bg-bg-surface border border-border rounded-lg w-full max-w-2xl max-h-[90vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-5 border-b border-border">
          <h3 className="text-lg font-semibold text-text-primary flex items-center gap-2">
            <FoilCard size={20} id="modal" /> Top avatar badges
          </h3>
          <p className="text-xs text-text-muted mt-1">
            The best finisher on each avatar earns <strong className="text-text-secondary">Top &lt;avatar&gt; · {data?.event || 'this event'}</strong> on
            their Summit profile, if they had a winning record (more wins than losses). Players without a Summit account or a
            winning record get nothing, and nobody else moves up to take their avatar.
          </p>
        </div>

        <div className="p-5 overflow-y-auto flex-1 space-y-3">
          {!data && !error && <p className="text-sm text-text-muted text-center py-6">Loading...</p>}
          {error && <p className="text-sm text-accent-red">{error}</p>}
          {done && <p className="text-sm text-green-400">{done}</p>}

          {data && (
            <>
              <p className="text-xs text-text-muted">
                {data.source === 'standings'
                  ? `Whole field: ${data.field_size} players, from the imported match history (Top 8 in page order).`
                  : 'No match history imported, so only the Top 8 decks count. Import Match History first to include the whole field.'}
                {awarded.length > 0 && ` ${awarded.length} badge${awarded.length === 1 ? ' is' : 's are'} awarded now.`}
              </p>
              {eligible.length > 1 && (
                <div className="flex items-center justify-between text-xs text-text-muted">
                  <span>Tick who gets a badge at this event. Unticked players get none.</span>
                  <button
                    type="button"
                    onClick={() => setPicked(new Set(allPicked ? [] : eligible.map(rowKey)))}
                    className="text-secondary hover:underline"
                  >
                    {allPicked ? 'Untick all' : 'Tick all'}
                  </button>
                </div>
              )}
              {data.avatars.length === 0 ? (
                <p className="text-sm text-text-muted">No decks with an avatar in this event.</p>
              ) : (
                <ul className="divide-y divide-border border border-border rounded-lg">
                  {data.avatars.map((a) => renderRow(a, `Give the ${a.avatar} badge`))}
                </ul>
              )}
              {others.length > 0 && (
                <>
                  <p className="text-xs text-text-muted pt-1">
                    Rest of the Top 8: tick these when the event gave the prize to more than one player per avatar (for example the whole Top 4).
                  </p>
                  <ul className="divide-y divide-border border border-border rounded-lg">
                    {others.map((a) => renderRow(a, `Give ${a.player?.name || a.paper_name || 'this player'} a ${a.avatar} badge`))}
                  </ul>
                </>
              )}
              {[...data.avatars, ...others].some((a) => !a.player) && (
                <p className="text-xs text-text-muted">
                  To give a badge to someone listed without an account, press Set profile on their row and pick their Summit profile.
                </p>
              )}
            </>
          )}
        </div>

        <div className="p-4 border-t border-border flex flex-wrap justify-end gap-2">
          {awarded.length > 0 && (
            <button
              onClick={() => run('undo')}
              disabled={busy}
              className="px-4 py-2 text-sm rounded border border-accent-red/40 text-accent-red hover:bg-accent-red/10 disabled:opacity-50"
            >
              Undo badges
            </button>
          )}
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm rounded border border-border text-text-muted hover:text-text-primary"
          >
            Close
          </button>
          <button
            onClick={() => run('award')}
            disabled={busy || !chosen.length}
            className="px-4 py-2 text-sm rounded bg-secondary text-black font-semibold hover:opacity-90 disabled:opacity-50"
          >
            {busy ? 'Working...' : `${awarded.length ? 'Award again' : 'Award'} ${chosen.length} badge${chosen.length === 1 ? '' : 's'}`}
          </button>
        </div>
      </div>
    </div>
  )
}
