import { useState } from 'react'
import { removePlayer, removeMatch, resetElo, renamePlayer, deleteAccount, recalculateRatings, getSeasonTicket, giveSeasonTicket } from '@/api/admin'
import RatingStatsModal from './RatingStatsModal'
import DecayPauseModal from './DecayPauseModal'

export default function AdminControls({ playerId, playerName, onAction }) {
  const [modal, setModal] = useState(null)
  const [matchId, setMatchId] = useState('')
  const [eloValue, setEloValue] = useState('1500')
  const [newName, setNewName] = useState(playerName || '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const [statsOpen, setStatsOpen] = useState(false)
  const [notice, setNotice] = useState(null)
  const [ticket, setTicket] = useState(null)
  const [decayOpen, setDecayOpen] = useState(false)

  const close = () => { setModal(null); setError(null) }

  const doAction = async (fn) => {
    setSaving(true); setError(null)
    try {
      await fn()
      close()
      onAction?.()
    } catch (err) {
      setError(err.message || 'Action failed')
    } finally {
      setSaving(false)
    }
  }

  const handleRemovePlayer = () => {
    if (!confirm(`Remove player "${playerName}" from the leaderboard? This cannot be undone.`)) return
    doAction(() => removePlayer(playerId))
  }

  const handleDeleteAccount = () => {
    if (!confirm(`DELETE ACCOUNT for "${playerName}"? This will permanently remove ALL data (ratings, matches, profile, etc). This cannot be undone.`)) return
    if (!confirm(`Are you absolutely sure? Type the player name to confirm.\n\nThis will delete: "${playerName}"`)) return
    doAction(() => deleteAccount(playerId))
  }

  const handleRemoveMatch = () => {
    if (!matchId.trim()) { setError('Enter a match ID.'); return }
    doAction(() => removeMatch(matchId.trim()))
  }

  const handleResetElo = () => {
    const elo = parseInt(eloValue)
    if (isNaN(elo) || elo < 0 || elo > 5000) { setError('Rating must be 0-5000.'); return }
    doAction(() => resetElo(playerId, elo))
  }

  const handleRecalculate = async () => {
    if (!confirm('Recalculate the season and lifetime ratings from every match and admin set? Ratings and per-game +/- can change for any player. Takes a few seconds.')) return
    setNotice({ text: 'Recalculating...', ok: true })
    try {
      const res = await recalculateRatings()
      setNotice({ text: res.message || 'Recalculated', ok: true })
      onAction?.()
    } catch (err) {
      setNotice({ text: err.message || 'Recalculation failed', ok: false })
    }
  }

  const openTicket = async () => {
    setTicket(null); setError(null); setModal('ticket')
    try {
      setTicket(await getSeasonTicket(playerId))
    } catch (err) {
      setTicket({ failed: true })
      setError(err.message || 'Could not check the ticket role')
    }
  }

  const handleGiveTicket = async () => {
    setSaving(true); setError(null)
    try {
      const res = await giveSeasonTicket(playerId)
      close()
      setNotice({ text: res.message || 'Ticket given', ok: true })
      onAction?.()
    } catch (err) {
      setError(err.message || 'Could not give the ticket')
    } finally {
      setSaving(false)
    }
  }

  const handleRename = () => {
    const trimmed = newName.trim()
    if (!trimmed || trimmed.length > 100) { setError('Name must be 1-100 characters.'); return }
    doAction(() => renamePlayer(playerId, trimmed))
  }

  return (
    <>
      <div className="rounded-lg p-4 mb-4" style={{ background: 'rgba(248,81,73,0.08)', border: '1px solid rgba(248,81,73,0.3)' }}>
        <h3 className="text-sm font-semibold text-accent-red mb-3">Admin Controls</h3>
        <div className="flex flex-wrap gap-2">
          <button onClick={handleRemovePlayer} className="px-3 py-1.5 text-xs bg-accent-red/20 text-accent-red border border-accent-red/30 rounded hover:bg-accent-red/30">
            Remove Player
          </button>
          <button onClick={() => { setMatchId(''); setModal('removeMatch') }} className="px-3 py-1.5 text-xs bg-accent-red/20 text-accent-red border border-accent-red/30 rounded hover:bg-accent-red/30">
            Remove Match
          </button>
          <button onClick={() => { setEloValue('1500'); setModal('resetElo') }} className="px-3 py-1.5 text-xs bg-bg-raised border border-border rounded text-text-muted hover:text-text-primary">
            Set Rating
          </button>
          <button onClick={() => setStatsOpen(true)} className="px-3 py-1.5 text-xs bg-bg-raised border border-border rounded text-text-muted hover:text-text-primary">
            Rating Stats
          </button>
          <button onClick={openTicket} className="px-3 py-1.5 text-xs bg-bg-raised border border-border rounded text-text-muted hover:text-text-primary">
            Give Season Ticket
          </button>
          <button onClick={() => setDecayOpen(true)} className="px-3 py-1.5 text-xs bg-bg-raised border border-border rounded text-text-muted hover:text-text-primary">
            Pause Decay
          </button>
          <button onClick={handleRecalculate} className="px-3 py-1.5 text-xs bg-bg-raised border border-border rounded text-text-muted hover:text-text-primary">
            Recalculate Season
          </button>
          <button onClick={() => { setNewName(playerName || ''); setModal('rename') }} className="px-3 py-1.5 text-xs bg-bg-raised border border-border rounded text-text-muted hover:text-text-primary">
            Rename Player
          </button>
          <button onClick={handleDeleteAccount} className="px-3 py-1.5 text-xs bg-accent-red/20 text-accent-red border border-accent-red/30 rounded hover:bg-accent-red/30">
            Delete Account
          </button>
        </div>
        {notice && (
          <p className={`text-xs mt-2 ${notice.ok ? 'text-accent-green' : 'text-accent-red'}`}>{notice.text}</p>
        )}
      </div>

      {statsOpen && (
        <RatingStatsModal playerId={playerId} onClose={() => setStatsOpen(false)} onChanged={onAction} />
      )}

      {decayOpen && (
        <DecayPauseModal playerId={playerId} playerName={playerName} onClose={() => setDecayOpen(false)} onChanged={onAction} />
      )}

      {modal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={close}>
          <div className="bg-bg-surface border border-border rounded-lg p-6 w-full max-w-sm mx-4" onClick={(e) => e.stopPropagation()}>
            {modal === 'removeMatch' && (
              <>
                <h3 className="text-lg font-semibold text-text-primary mb-4">Remove Match</h3>
                <input
                  type="text"
                  value={matchId}
                  onChange={(e) => setMatchId(e.target.value)}
                  placeholder="Match ID"
                  className="w-full bg-bg-raised border border-border rounded px-3 py-2 text-sm mb-2"
                  autoFocus
                />
                <p className="text-xs text-text-muted mb-4">This will reverse rating changes from this match.</p>
              </>
            )}
            {modal === 'resetElo' && (
              <>
                <h3 className="text-lg font-semibold text-text-primary mb-4">Set Rating</h3>
                <input
                  type="number"
                  value={eloValue}
                  onChange={(e) => setEloValue(e.target.value)}
                  min={0} max={5000}
                  className="w-full bg-bg-raised border border-border rounded px-3 py-2 text-sm mb-3"
                  autoFocus
                />
              </>
            )}
            {modal === 'ticket' && (
              <>
                <h3 className="text-lg font-semibold text-text-primary mb-2">Give Season Ticket</h3>
                {!ticket && <p className="text-sm text-text-muted mb-4">Checking Discord...</p>}
                {ticket && !ticket.failed && (
                  <div className="text-sm text-text-secondary mb-4 space-y-2">
                    {ticket.has_ticket ? (
                      <p><span className="font-semibold text-text-primary">{playerName}</span> already has <span className="font-semibold text-text-primary">{ticket.role_name}</span>.</p>
                    ) : !ticket.in_server ? (
                      <p className="text-accent-red">{playerName} isn't in the Summit Discord server, so the role can't be given.</p>
                    ) : (
                      <>
                        <p>Gives <span className="font-semibold text-text-primary">{playerName}</span> the <span className="font-semibold text-text-primary">{ticket.role_name}</span> role.</p>
                        <p className="text-text-muted">Their rating, RD and record stay exactly as they are. The late-ticket 1500 cap is skipped, now and on any Recalculate Season.</p>
                      </>
                    )}
                    {ticket.capped_earlier && (
                      <p className="text-yellow-400 text-xs">They were already capped earlier this season ({ticket.earlier_details}). That earlier change stays.</p>
                    )}
                  </div>
                )}
              </>
            )}
            {modal === 'rename' && (
              <>
                <h3 className="text-lg font-semibold text-text-primary mb-4">Rename Player</h3>
                <input
                  type="text"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="New player name"
                  className="w-full bg-bg-raised border border-border rounded px-3 py-2 text-sm mb-4"
                  autoFocus
                />
              </>
            )}
            {error && <p className="text-xs text-accent-red mb-3">{error}</p>}
            <div className="flex justify-end gap-2">
              <button onClick={close} className="px-3 py-1.5 text-sm bg-bg-raised border border-border rounded hover:border-secondary">Cancel</button>
              <button
                onClick={modal === 'removeMatch' ? handleRemoveMatch : modal === 'resetElo' ? handleResetElo : modal === 'ticket' ? handleGiveTicket : handleRename}
                disabled={saving || (modal === 'ticket' && (!ticket || ticket.failed || ticket.has_ticket || !ticket.in_server))}
                className={`px-3 py-1.5 text-sm rounded hover:opacity-90 disabled:opacity-40 ${
                  modal === 'removeMatch' ? 'bg-accent-red text-white' : 'bg-secondary text-black'
                }`}
              >
                {saving ? 'Processing...' : modal === 'ticket' ? 'Give ticket' : 'Confirm'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
