/**
 * Filters for the Matches tab: game type (ranked, unranked, Dragonlord Only or casual), opponent, result, my avatar, opponent
 * avatar, play/draw and (when the viewer may see the player's Card Stats) a card
 * the player played, from saved Play Sorcery Online card data. The server applies them before paging and sends back the record
 * for what is left, shown as a one-line summary.
 */
import { useEffect, useState } from 'react'

const SELECT_CLASS = 'h-11 w-full min-w-0 rounded-lg border border-border bg-bg-raised px-3 text-sm text-text-primary'

function withCurrent(list, value, label = value) {
  if (!value || list.some((o) => o.value === value)) return list
  return [{ value, label }, ...list]
}

export default function MatchFilters({ filters = {}, data, onChange, locked = {} }) {
  const options = data?.options || {}
  // locked: filters a page always applies (the player avatar page's avatar).
  // Their dropdowns are hidden, they don't count as "active" and Clear keeps them.
  const isLocked = (key) => Boolean(locked[key])
  const emit = (next) => onChange({ ...next, ...locked })
  const set = (key, value, extra = {}) => {
    const next = { ...filters, ...extra, [key]: value }
    Object.keys(next).forEach((k) => { if (!next[k]) delete next[k] })
    emit(next)
  }

  const opponents = withCurrent(
    (options.opponents || []).map((o) => ({ value: o.id, label: `${o.name} (${o.games})` })),
    filters.opponent,
    filters.opponentName,
  )
  const avatars = withCurrent((options.avatars || []).map((a) => ({ value: a, label: a })), filters.avatar)
  const oppAvatars = withCurrent((options.opponent_avatars || []).map((a) => ({ value: a, label: a })), filters.opponent_avatar)

  const cards = options.cards
  const active = ['game_type', 'opponent', 'result', 'avatar', 'opponent_avatar', 'play_draw', 'card'].some((k) => filters[k] && !isLocked(k))
  if (!active && !(options.opponents || []).length) return null
  const columns = 6 + (cards ? 1 : 0) - (isLocked('avatar') ? 1 : 0)
  const LG_COLS = { 5: 'lg:grid-cols-5', 6: 'lg:grid-cols-6', 7: 'lg:grid-cols-7' }
  const ranked = data?.ranked || { wins: 0, losses: 0 }
  const casual = data?.casual || { wins: 0, losses: 0 }
  const unranked = data?.unranked || { wins: 0, losses: 0 }
  const dragonlord = data?.dragonlord || { wins: 0, losses: 0 }
  const type = filters.game_type || ''
  const showRecord = (key, r) => type === key || (type === '' && r.wins + r.losses > 0)
  const precon = data?.precon
  const record = (r) => {
    const total = r.wins + r.losses
    const rate = total ? Math.round((r.wins / total) * 1000) / 10 : 0
    return `${r.wins}W - ${r.losses}L${total ? ` (${rate}%)` : ''}`
  }

  return (
    <div className="bg-bg-surface border border-border rounded-lg p-4 space-y-3">
      <div className={`grid grid-cols-2 gap-3 ${LG_COLS[columns]}`}>
        <label className="flex flex-col gap-1 text-xs text-text-muted">
          Type
          <select value={filters.game_type || ''} onChange={(e) => set('game_type', e.target.value)} className={SELECT_CLASS}>
            <option value="">All games</option>
            <option value="ranked">Ranked</option>
            <option value="unranked">Unranked</option>
            <option value="dragonlord">Dragonlord Only</option>
            <option value="casual">Casual</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-text-muted">
          Opponent
          <select
            value={filters.opponent || ''}
            onChange={(e) => set('opponent', e.target.value, {
              opponentName: e.target.selectedOptions[0]?.text.replace(/ \(\d+\)$/, '') || '',
            })}
            className={SELECT_CLASS}
          >
            <option value="">All opponents</option>
            {opponents.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-text-muted">
          Result
          <select value={filters.result || ''} onChange={(e) => set('result', e.target.value)} className={SELECT_CLASS}>
            <option value="">Wins and losses</option>
            <option value="win">Wins</option>
            <option value="loss">Losses</option>
          </select>
        </label>
        {!isLocked('avatar') && (
          <label className="flex flex-col gap-1 text-xs text-text-muted">
            Avatar
            <select value={filters.avatar || ''} onChange={(e) => set('avatar', e.target.value)} className={SELECT_CLASS}>
              <option value="">All avatars</option>
              {avatars.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
        )}
        <label className="flex flex-col gap-1 text-xs text-text-muted">
          Opp. Avatar
          <select value={filters.opponent_avatar || ''} onChange={(e) => set('opponent_avatar', e.target.value)} className={SELECT_CLASS}>
            <option value="">All avatars</option>
            {oppAvatars.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-text-muted">
          Play/Draw
          <select value={filters.play_draw || ''} onChange={(e) => set('play_draw', e.target.value)} className={SELECT_CLASS}>
            <option value="">Play and draw</option>
            <option value="play">On the play</option>
            <option value="draw">On the draw</option>
          </select>
        </label>
        {cards && (
          <CardFilter cards={cards} value={filters.card || ''} onPick={(name) => set('card', name)} />
        )}
      </div>
      {filters.card && (
        <p className="text-xs text-text-muted">
          Card played only counts games with card data from Play Sorcery Online
          {options.card_games != null ? ` (${options.card_games} game${options.card_games === 1 ? '' : 's'} in this period)` : ''}.
        </p>
      )}
      {active && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <p className="text-text-primary" data-testid="filter-record">
            {(type === '' || type === 'ranked') && (
              <><span className="text-text-muted">Ranked:</span> {record(ranked)}</>
            )}
            {showRecord('unranked', unranked) && (
              <><span className={`text-text-muted ${type === 'unranked' ? '' : 'ml-3'}`}>Unranked:</span> {record(unranked)}</>
            )}
            {showRecord('dragonlord', dragonlord) && (
              <><span className={`text-text-muted ${type === 'dragonlord' ? '' : 'ml-3'}`}>Dragonlord Only:</span> {record(dragonlord)}</>
            )}
            {showRecord('casual', casual) && (
              <><span className={`text-text-muted ${type === 'casual' ? '' : 'ml-3'}`}>Casual:</span> {record(casual)}</>
            )}
            {precon && precon.wins + precon.losses > 0 && (
              <><span className="text-text-muted ml-3">Precon:</span> {record(precon)}</>
            )}
          </p>
          <button
            type="button"
            onClick={() => emit({})}
            className="h-9 px-3 rounded-lg border border-border text-xs text-text-muted hover:border-secondary hover:text-secondary"
          >
            Clear filters
          </button>
        </div>
      )}
    </div>
  )
}

/**
 * Type-ahead card picker. Picking a card from the list applies the filter;
 * emptying the box clears it.
 */
function CardFilter({ cards, value, onPick }) {
  const [text, setText] = useState(value)
  useEffect(() => { setText(value) }, [value])
  const byName = new Map(cards.map((c) => [c.name.toLowerCase(), c.name]))

  const change = (next) => {
    setText(next)
    const match = byName.get(next.trim().toLowerCase())
    if (match && match !== value) onPick(match)
    else if (!next.trim() && value) onPick('')
  }

  return (
    <div className="flex flex-col gap-1 text-xs text-text-muted">
      <label htmlFor="match-filter-card">Card played</label>
      <input
        id="match-filter-card"
        type="search"
        list="match-filter-cards"
        value={text}
        onChange={(e) => change(e.target.value)}
        onBlur={() => { if (!byName.has(text.trim().toLowerCase())) setText(value) }}
        placeholder={cards.length ? 'Any card' : 'No card data yet'}
        disabled={!cards.length && !value}
        autoComplete="off"
        className={`${SELECT_CLASS} placeholder:text-text-primary disabled:opacity-60`}
      />
      <datalist id="match-filter-cards">
        {cards.map((c) => (
          <option key={c.name} value={c.name}>{`${c.games} game${c.games === 1 ? '' : 's'}`}</option>
        ))}
      </datalist>
    </div>
  )
}

/** Match History subtitle when the list holds games that never move a rating. */
export function unratedGamesNote(matchFilters) {
  const games = (r) => (r ? r.wins + r.losses : 0)
  const names = [
    ['casual', 'Casual'],
    ['unranked', 'Unranked'],
  ].filter(([key]) => games(matchFilters?.[key]) > 0).map(([, name]) => name)
  const notes = []
  if (names.length) notes.push(`${names.join(' and ')} games do not affect ratings.`)
  if (games(matchFilters?.dragonlord) > 0) notes.push('Dragonlord Only games count only for the Dragonlord ladder.')
  return notes.length ? notes.join(' ') : undefined
}
