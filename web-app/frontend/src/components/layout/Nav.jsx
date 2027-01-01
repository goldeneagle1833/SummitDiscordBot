import { reviewYearFor } from '@/utils/yearReviewWindow'
import { useState, useEffect, useRef } from 'react'
import { Link, useLocation } from 'react-router-dom'
import useDeckBuilderPilot from '@/hooks/useDeckBuilderPilot'
import useTokenCreatorPilot from '@/hooks/useTokenCreatorPilot'
import useGuildsPilot from '@/hooks/useGuildsPilot'
import { useAuth } from '@/context/AuthContext'
import { getStreamerBanner } from '@/api/streamers'
import { getNavChecks } from '@/api/nav'
import usePolling from '@/hooks/usePolling'
import { DECK_URL_PLACEHOLDER } from '@/utils/deckLinks'
import { STORE_LIVE } from '@/utils/store'
import SocialLinks from '@/components/layout/SocialLinks'
import SiteSearch from '@/components/search/SiteSearch'
import useNewContent from '@/hooks/useNewContent'
import { ES_BASE, ES_PATHS } from '@/utils/explorerSite'
import { dismissArrival, pageKeyForPath } from '@/utils/newContent'
import WhatsNewBar from '@/components/layout/WhatsNewBar'
import NewFeatureBar from '@/components/layout/NewFeatureBar'
import BottomTabBar from '@/components/layout/BottomTabBar'

// Discord, Patreon and Reddit live in SocialLinks as icons, and the logo is
// the Home link, so none of them are text options here.
// About stays reachable from the footer and the Help tabs, and Avatar Top 16
// from the Avatars page toggle, so neither is a top bar option (Bruce, 2026-10-16)

// Always first on the top bar, in this order; links a user adds follow them.
// Top 8 Decks and Deck Rec are locked on the top bar so both are one click
// away (Bruce, 2026-12-23). Deck Archetypes came off it (Bruce, 2026-11-10);
// it stays in the menu and can still be added back through Customize.
export const PERMANENT_LINKS = ['Top 8 Decks', 'Sorcery Deck Rec', 'Avatars', 'Feedback']
// Locked links that sit at the end of the top bar (just before Store) instead
// of first. Feedback came back on the top bar for everyone (Bruce, 2026-11-20).
const TRAILING_LINKS = ['Feedback']
const DROPPED_FROM_TOP_BAR = ['Deck Archetypes']
// Marks saved prefs made after that change, so the link is dropped from
// older saves only once and a person can add it back
const PREFS_VERSION_MARK = '__v2'

// Same order as the hamburger menu; the top bar shows added links in this order
export const ALL_NAV_OPTIONS = [
  { to: '/deck-rec', label: 'Sorcery Deck Rec', barLabel: 'Deck Rec', wideOnly: true },
  { to: '/top-8', label: 'Top 8 Decks', wideOnly: true },
  { to: '/deck-builder', label: 'Deck Visualizer' },
  { to: '/deck-archetypes', label: 'Deck Archetypes' },
  { to: '/avatars', label: 'Avatars' },
  { to: '/meta-report', label: 'Meta Report' },
  { to: '/elements', label: 'Element Winrates' },
  { to: '/card-stats', label: 'Card Stats' },
  { to: '/articles', label: 'Player Articles' },
  { to: '/standings', label: 'Event Standings' },
  { to: '/elo', label: 'Rating Leaderboards' },
  { to: '/brackets', label: 'Season Top Cut' },
  { to: '/match-history', label: 'Match History' },
  { to: '/rumble', label: 'Rumble' },
  { to: '/fun-stats', label: 'Fun Stats' },
  { to: ES_BASE, label: 'Explorer Series' },
  { to: '/life-counter', label: 'Life Counter' },
  { to: '/help', label: 'Help' },
  { to: '/new-features', label: 'New Features' },
  { to: '/feedback', label: 'Feedback' },
  { to: '/community', label: 'Community' },
  { to: '/groups', label: 'Groups' },
]

const DEFAULT_NAV_LABELS = PERMANENT_LINKS
// Saved prefs from before a link was renamed
const RENAMED_LABELS = {
  Brackets: 'Season Top Cut', 'Avatar Winrates': 'Avatars',
  // Merged into one Card Stats page (2026-11-03)
  'Card Win Rates': 'Card Stats', 'Popular Cards': 'Card Stats',
  // The Explorer Series moved to its own mini-site (2026-11-11)
  'Community Series': 'Explorer Series',
}

export function normalizeLabels(labels) {
  let out = labels.map((l) => RENAMED_LABELS[l] || l)
  // Older saves held these because they used to be locked on the top bar
  if (!out.includes(PREFS_VERSION_MARK)) {
    out = [...out.filter((l) => !DROPPED_FROM_TOP_BAR.includes(l)), PREFS_VERSION_MARK]
  }
  return [...new Set(out)]
}
const STORAGE_KEY = 'summit-nav-prefs'

function getNavPrefs() {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (stored) return normalizeLabels(JSON.parse(stored))
  } catch {}
  return null
}

function saveNavPrefs(labels) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(labels))
}

// Thin line between top bar links (desktop/tablet only, like the links)
// ``wide``: for links that only fit from lg up (tablets have them in the menu)
function NavDivider({ wide }) {
  return <span aria-hidden="true" className={`hidden ${wide ? 'lg:block' : 'md:block'} w-px h-4 bg-white/15 shrink-0`} />
}

function ConfirmMatchModal({ confirmation, onClose, onConfirmed }) {
  const [deckUrl, setDeckUrl] = useState('')
  const [matchComment, setMatchComment] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)

  const youWon = confirmation.winner_discord_id === confirmation.opponent_discord_id

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  const handleSubmit = async () => {
    setSaving(true)
    setError(null)
    try {
      const res = await fetch(`/api/match-report/confirm/${confirmation.id}`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ deck_url: deckUrl.trim() || undefined, match_comment: matchComment.trim() || undefined }),
      })
      const data = await res.json()
      if (data.success) {
        onConfirmed()
      } else {
        setError(data.error?.message || 'Failed to confirm')
      }
    } catch {
      setError('Network error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="bg-bg-surface border border-border rounded-lg w-full max-w-md mx-4" onClick={(e) => e.stopPropagation()}>
        <div className="p-6">
          <h3 className="text-lg font-semibold text-text-primary mb-4">Confirm Match</h3>

          {/* Game stats */}
          <div className="bg-bg-elevated rounded-lg p-4 mb-4 space-y-2">
            <div className="flex justify-between text-sm">
              <span className="text-text-muted">Reported by</span>
              <span className="text-white font-medium">{confirmation.submitter_display_name || 'Unknown'}</span>
            </div>
            <div className="flex justify-between text-sm">
              <span className="text-text-muted">Result</span>
              <span className={`font-medium ${youWon ? 'text-green-400' : 'text-red-400'}`}>
                {youWon ? 'You won' : 'You lost'}
              </span>
            </div>
            <div className="flex justify-between text-sm">
              <span className="text-text-muted">Final life</span>
              <span className="text-white">{confirmation.final_life_winner} - {confirmation.final_life_loser}</span>
            </div>
            {confirmation.match_type && (
              <div className="flex justify-between text-sm">
                <span className="text-text-muted">Type</span>
                <span className="text-white capitalize">{confirmation.match_type}</span>
              </div>
            )}
            {confirmation.went_first && (
              <div className="flex justify-between text-sm">
                <span className="text-text-muted">First player</span>
                <span className="text-white capitalize">{confirmation.went_first}</span>
              </div>
            )}
          </div>

          {/* Deck URL input */}
          <div className="mb-4">
            <label className="text-xs text-text-muted block mb-1">Your Deck URL (optional)</label>
            <input
              type="url"
              value={deckUrl}
              onChange={(e) => setDeckUrl(e.target.value)}
              placeholder={DECK_URL_PLACEHOLDER}
              className="w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm"
            />
          </div>

          {/* Match Comments */}
          <div className="mb-4">
            <label className="text-xs text-text-muted block mb-1">Match Comments (optional)</label>
            <textarea
              value={matchComment}
              onChange={(e) => setMatchComment(e.target.value)}
              placeholder="Any notes about the match?"
              rows={2}
              className="w-full bg-bg-elevated border border-border rounded px-3 py-2 text-sm resize-none"
            />
          </div>

          {error && <p className="text-xs text-red-400 mb-3">{error}</p>}

          <div className="flex justify-end gap-2">
            <button
              onClick={onClose}
              className="px-3 py-1.5 text-sm bg-bg-elevated border border-border rounded hover:border-secondary transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={handleSubmit}
              disabled={saving}
              className="px-3 py-1.5 text-sm bg-green-600 text-white rounded hover:bg-green-500 transition-colors disabled:opacity-40"
            >
              {saving ? 'Confirming...' : 'Confirm Match'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

// One background check for the whole top bar. Logged in: a single
// /api/nav/checks call brings match reports waiting on you, site
// notifications and the "someone is live" dot (it used to be three separate
// polls). Logged out: just the live dot, less often. Both only run while the
// tab is visible, and slow right down when nobody has touched the page for
// 10 minutes. Coming back to the tab refreshes straight away.
export const NAV_CHECK_MS = 60 * 1000
export const BANNER_CHECK_MS = 3 * 60 * 1000

function useNavChecks(user, loading) {
  const [streamer, setStreamer] = useState(null)
  const [confirmations, setConfirmations] = useState([])
  const [storeNotifs, setStoreNotifs] = useState([])
  const userId = (user && (user.user_id || user.id)) || null

  const refresh = () => {
    if (userId) {
      return getNavChecks()
        .then((d) => {
          setConfirmations(d.pending_confirmations || [])
          setStoreNotifs(d.notifications || [])
          setStreamer(d.streamer || null)
        })
        .catch(() => {})
    }
    return getStreamerBanner()
      .then((data) => setStreamer(data.is_live ? data.streamer : null))
      .catch(() => setStreamer(null))
  }

  useEffect(() => {
    if (!userId) { setConfirmations([]); setStoreNotifs([]) }
  }, [userId])

  usePolling(refresh, userId ? NAV_CHECK_MS : BANNER_CHECK_MS, {
    enabled: !loading,
    idleMs: 10 * 60 * 1000,
    idleIntervalMs: 10 * 60 * 1000,
    deps: [userId],
  })

  return { streamer, confirmations, storeNotifs, setStoreNotifs, refresh }
}

function NotificationBell({ user, checks }) {
  const [count, setCount] = useState(0)
  const [open, setOpen] = useState(false)
  const { confirmations, storeNotifs, setStoreNotifs, refresh: fetchPending } = checks
  const [acting, setActing] = useState({})
  const [feedback, setFeedback] = useState({})
  const [confirmModal, setConfirmModal] = useState(null)
  const ref = useRef(null)

  useEffect(() => {
    setCount(confirmations.length + storeNotifs.length)
  }, [confirmations, storeNotifs])

  useEffect(() => {
    if (!open) return
    const handleClick = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('click', handleClick)
    return () => document.removeEventListener('click', handleClick)
  }, [open])

  const handleDeny = async (id) => {
    setActing((prev) => ({ ...prev, [id]: true }))
    try {
      const res = await fetch(`/api/match-report/deny/${id}`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      const data = await res.json()
      if (data.success) {
        setFeedback((prev) => ({ ...prev, [id]: 'denied' }))
        setTimeout(() => fetchPending(), 1200)
      } else {
        setFeedback((prev) => ({ ...prev, [id]: data.error?.message || 'Failed' }))
      }
    } catch {
      setFeedback((prev) => ({ ...prev, [id]: 'Error denying' }))
    } finally {
      setActing((prev) => ({ ...prev, [id]: false }))
    }
  }

  if (!user || count === 0) return null

  const formatTime = (expiresAt) => {
    const remaining = expiresAt - Math.floor(Date.now() / 1000)
    if (remaining <= 0) return 'expired'
    const h = Math.floor(remaining / 3600)
    if (h > 24) return `${Math.floor(h / 24)}d`
    if (h > 0) return `${h}h`
    return `${Math.floor((remaining % 3600) / 60)}m`
  }

  return (
    <>
      <div className="relative" ref={ref}>
        <button
          className="relative flex items-center justify-center w-10 h-10 rounded hover:bg-white/10 transition-colors"
          onClick={(e) => { e.stopPropagation(); setOpen(!open) }}
          aria-label="Notifications"
        >
          <svg width="24" height="24" viewBox="0 0 24 24" className="w-6 h-6">
            <path fill={count > 0 ? '#ef4444' : 'white'} d="M12 2C11.4477 2 11 2.44772 11 3V3.17071C8.83481 3.58254 7.17254 5.24481 6.76071 7.41L6 11.5L4.5 13V15H19.5V13L18 11.5L17.2393 7.41C16.8275 5.24481 15.1652 3.58254 13 3.17071V3C13 2.44772 12.5523 2 12 2Z" />
            <path fill={count > 0 ? '#ef4444' : 'white'} d="M10 17C10 18.1046 10.8954 19 12 19C13.1046 19 14 18.1046 14 17H10Z" />
          </svg>
          <span className="absolute -top-1 -right-1 w-5 h-5 bg-red-600 text-white text-xs font-bold rounded-full flex items-center justify-center">
            {count > 9 ? '9+' : count}
          </span>
        </button>
        {open && (
          <div className="absolute right-0 top-full mt-2 w-80 max-h-96 bg-bg-elevated shadow-xl rounded-lg overflow-hidden z-[1001] border border-secondary/30">
            {/* Site notifications: store orders and Explorer application decisions */}
            {storeNotifs.length > 0 && (
              <>
                <div className="bg-primary/20 px-4 py-3 border-b border-white/10">
                  <h3 className="text-sm font-bold text-white uppercase tracking-wide">
                    {storeNotifs.every((n) => n.type?.startsWith('order_')) ? 'Orders' : 'Updates'}
                  </h3>
                </div>
                <div>
                  {storeNotifs.map((n) => (
                    <div key={`store-${n.id}`} className="px-4 py-3 border-b border-white/5 flex items-start justify-between gap-2">
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-semibold text-white">{n.title}</p>
                        <p className="text-xs text-text-muted mt-0.5">{n.body}</p>
                        {n.type === 'explorer_application' && (
                          <Link
                            to={ES_PATHS.host}
                            onClick={() => setOpen(false)}
                            className="inline-block text-xs text-primary hover:underline mt-1"
                          >
                            View your application
                          </Link>
                        )}
                      </div>
                      <button
                        onClick={async () => {
                          await fetch(`/api/store/notifications/${n.id}/dismiss`, {
                            method: 'POST', credentials: 'include',
                          })
                          setStoreNotifs((prev) => prev.filter((x) => x.id !== n.id))
                        }}
                        className="text-xs text-text-muted hover:text-white shrink-0"
                        aria-label="Dismiss"
                      >
                        &times;
                      </button>
                    </div>
                  ))}
                </div>
              </>
            )}
            <div className="bg-secondary/20 px-4 py-3 border-b border-white/10">
              <h3 className="text-sm font-bold text-white uppercase tracking-wide">Match Confirmations</h3>
            </div>
            <div className="overflow-y-auto max-h-80">
              {confirmations.length === 0 ? (
                <div className="p-6 text-center text-text-muted text-sm">No pending confirmations</div>
              ) : (
                confirmations.map((conf) => {
                  const youWon = conf.winner_discord_id === conf.opponent_discord_id
                  const fb = feedback[conf.id]
                  return (
                    <div
                      key={conf.id}
                      className="px-4 py-3 border-b border-white/5"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex-1 min-w-0">
                          <p className="text-sm font-semibold text-white truncate">{conf.submitter_display_name || 'Unknown'}</p>
                          <p className={`text-xs font-medium mt-0.5 ${youWon ? 'text-green-400' : 'text-red-400'}`}>
                            {youWon ? 'You won' : 'You lost'}
                          </p>
                          <p className="text-xs text-text-muted mt-1">Final: {conf.final_life_winner} - {conf.final_life_loser}</p>
                        </div>
                        <span className="text-xs px-2 py-0.5 bg-yellow-500/20 text-yellow-400 rounded-full whitespace-nowrap">
                          {formatTime(conf.expires_at)}
                        </span>
                      </div>
                      {/* Confirm / Deny actions */}
                      {fb === 'confirmed' ? (
                        <p className="text-xs text-green-400 mt-2 font-medium">Confirmed!</p>
                      ) : fb === 'denied' ? (
                        <p className="text-xs text-red-400 mt-2 font-medium">Denied</p>
                      ) : fb ? (
                        <p className="text-xs text-red-400 mt-2">{fb}</p>
                      ) : (
                        <div className="flex gap-2 mt-2">
                          <button
                            onClick={() => { setConfirmModal(conf); setOpen(false) }}
                            className="flex-1 px-3 py-1.5 text-xs font-medium bg-green-600/80 text-white rounded hover:bg-green-600 transition-colors"
                          >
                            Confirm
                          </button>
                          <button
                            onClick={() => handleDeny(conf.id)}
                            disabled={acting[conf.id]}
                            className="flex-1 px-3 py-1.5 text-xs font-medium bg-red-600/80 text-white rounded hover:bg-red-600 transition-colors disabled:opacity-40"
                          >
                            {acting[conf.id] ? '...' : 'Deny'}
                          </button>
                        </div>
                      )}
                    </div>
                  )
                })
              )}
            </div>
          </div>
        )}
      </div>

      {/* Confirm match modal */}
      {confirmModal && (
        <ConfirmMatchModal
          confirmation={confirmModal}
          onClose={() => setConfirmModal(null)}
          onConfirmed={() => {
            setFeedback((prev) => ({ ...prev, [confirmModal.id]: 'confirmed' }))
            setConfirmModal(null)
            setTimeout(() => fetchPending(), 1200)
          }}
        />
      )}
    </>
  )
}

function NavCustomizeModal({ activeLabels, onSave, onClose, hideGuilds = false }) {
  const [selected, setSelected] = useState(new Set(activeLabels))

  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  const toggle = (label) => {
    if (PERMANENT_LINKS.includes(label)) return
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(label)) next.delete(label)
      else next.add(label)
      return next
    })
  }

  const handleSave = () => {
    const labels = ALL_NAV_OPTIONS
      .map((opt) => opt.label)
      .filter((l) => selected.has(l))
    onSave(labels)
    onClose()
  }

  const handleReset = () => {
    setSelected(new Set(DEFAULT_NAV_LABELS))
  }

  return (
    <div className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="bg-bg-surface border border-border rounded-lg w-full max-w-sm mx-4" onClick={(e) => e.stopPropagation()}>
        <div className="p-6">
          <h3 className="text-lg font-semibold text-text-primary mb-1">Customize Nav Bar</h3>
          <p className="text-xs text-text-muted mb-4">Choose which links appear in your navigation bar.</p>

          <div className="space-y-1 max-h-72 overflow-y-auto">
            {ALL_NAV_OPTIONS.filter((opt) => !(hideGuilds && opt.to === '/groups')).map(({ label }) => {
              const isPermanent = PERMANENT_LINKS.includes(label)
              const isActive = isPermanent || selected.has(label)
              return (
                <label
                  key={label}
                  className={`flex items-center gap-3 px-3 py-2 rounded cursor-pointer transition-colors ${
                    isPermanent ? 'opacity-50 cursor-not-allowed' : 'hover:bg-white/5'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={isActive}
                    disabled={isPermanent}
                    onChange={() => toggle(label)}
                    className="accent-secondary w-4 h-4"
                  />
                  <span className="text-sm text-text">{label}</span>
                  {isPermanent && <span className="text-xs text-text-muted ml-auto">Required</span>}
                </label>
              )
            })}
          </div>

          <div className="flex justify-between mt-4">
            <button
              onClick={handleReset}
              className="px-3 py-1.5 text-xs text-text-muted hover:text-text transition-colors"
            >
              Reset to Default
            </button>
            <div className="flex gap-2">
              <button
                onClick={onClose}
                className="px-3 py-1.5 text-sm bg-bg-elevated border border-border rounded hover:border-secondary transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleSave}
                className="px-3 py-1.5 text-sm bg-secondary text-white rounded hover:bg-secondary/80 transition-colors"
              >
                Save
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function LiveIndicator({ streamer }) {
  if (!streamer) return null

  return (
    <a
      href={streamer.stream_url}
      target="_blank"
      rel="noopener noreferrer"
      className="flex items-center gap-1.5 text-sm text-text hover:text-secondary transition-colors"
      title={streamer.stream_title || `${streamer.display_name} is live`}
    >
      <span className="relative flex h-2.5 w-2.5">
        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-red-500 opacity-75" />
        <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-red-500" />
      </span>
      <span className="hidden sm:inline font-medium">{streamer.display_name}</span>
    </a>
  )
}

// Search from any page: an icon on the top bar that drops the site search
// box down, with matching decks listed first
function NavSearch() {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const { pathname } = useLocation()

  useEffect(() => setOpen(false), [pathname])

  useEffect(() => {
    if (!open) return undefined
    const onDown = (e) => { if (!ref.current?.contains(e.target)) setOpen(false) }
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div ref={ref} className="shrink-0">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-center justify-center w-9 h-9 rounded hover:bg-white/10 transition-colors text-secondary"
        aria-label="Search"
        aria-expanded={open}
        title="Search"
      >
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
          <circle cx="11" cy="11" r="7" />
          <path d="M20 20l-4-4" />
        </svg>
      </button>
      {open && (
        <div className="fixed left-2 right-2 top-[68px] sm:left-auto sm:right-6 sm:w-[460px] z-[1050] bg-bg-base border border-border rounded-lg shadow-harsh p-2">
          <SiteSearch className="relative w-full" decksFirst autoFocus onNavigate={() => setOpen(false)} />
        </div>
      )}
    </div>
  )
}

export default function Nav() {
  const builderOn = useDeckBuilderPilot()
  const tokenOn = useTokenCreatorPilot()
  const guildsOn = useGuildsPilot()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [customizeOpen, setCustomizeOpen] = useState(false)
  const [navLabels, setNavLabels] = useState(() => getNavPrefs() || DEFAULT_NAV_LABELS)
  const { user, loading } = useAuth()
  const location = useLocation()
  const navChecks = useNavChecks(user, loading)
  // New-content dots: pages with something this person hasn't opened yet
  const newKeys = useNewContent(user, location.pathname)
  const isNew = (to) => newKeys.has(pageKeyForPath(to))
  const storeShown = STORE_LIVE || !!user?.is_store_admin
  // Store sits in the menu only on phones (top bar from md up)
  const menuHasNew = [...newKeys].some((k) => k !== 'store')
  const menuStoreNew = storeShown && newKeys.has('store')
  // The "What's new" bar shows for one visit: leaving the page closes it
  const currentKey = pageKeyForPath(location.pathname)
  const prevKeyRef = useRef(currentKey)
  useEffect(() => {
    if (prevKeyRef.current && prevKeyRef.current !== currentKey) dismissArrival(prevKeyRef.current)
    prevKeyRef.current = currentKey
  }, [currentKey])

  // Sync nav prefs from server when user logs in
  useEffect(() => {
    if (!user) return
    fetch('/api/nav-prefs', { credentials: 'include' })
      .then((r) => r.ok ? r.json() : null)
      .then((data) => {
        if (data?.labels) {
          const labels = normalizeLabels(data.labels)
          setNavLabels(labels)
          saveNavPrefs(labels)
        }
      })
      .catch(() => {})
  }, [user])

  // Permanent links always come first, even if missing from saved prefs
  const findLink = (label) => ALL_NAV_OPTIONS.find((opt) => opt.label === label)
  const activeNavLinks = [
    ...PERMANENT_LINKS.filter((label) => !TRAILING_LINKS.includes(label)).map(findLink),
    ...ALL_NAV_OPTIONS.filter((opt) =>
      navLabels.includes(opt.label) && !PERMANENT_LINKS.includes(opt.label) && (guildsOn || opt.to !== '/groups')
    ),
    ...TRAILING_LINKS.map(findLink),
  ]

  const handleSavePrefs = (picked) => {
    const labels = [...picked, PREFS_VERSION_MARK]
    setNavLabels(labels)
    saveNavPrefs(labels)
    // Save to server if logged in
    if (user) {
      fetch('/api/nav-prefs', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ labels }),
      }).catch(() => {})
    }
  }

  const close = () => setSidebarOpen(false)

  return (
    <>
      {/* Backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-[900]"
          onClick={close}
        />
      )}

      <nav className="bg-bg-surface border-b border-border sticky top-0 z-[1000]">
        <div className="max-w-content mx-auto px-4 flex items-center h-16">
          {/* Left: Hamburger (mobile only) + Brand */}
          <div className="flex items-center gap-4 shrink-0">
            {/* Phones open the menu from the bottom tab bar instead */}
            <button
              className="relative hidden md:flex items-center justify-center w-10 h-10 rounded hover:bg-white/10 transition-colors"
              onClick={() => setSidebarOpen(!sidebarOpen)}
              aria-label={menuHasNew || menuStoreNew ? 'Toggle menu (new content)' : 'Toggle menu'}
            >
              <span className="text-2xl font-bold leading-none text-white">☰</span>
              {(menuHasNew || menuStoreNew) && (
                <NewDot className={`absolute top-0.5 right-0 ring-2 ring-bg-surface ${menuHasNew ? '' : 'md:hidden'}`} />
              )}
            </button>
            <Link to="/" className="flex items-center gap-2.5 whitespace-nowrap font-display text-lg md:text-xl text-secondary hover:text-text transition-colors">
              <img src="/static/images/favicon-32.png" alt="" width={28} height={28} className="w-7 h-7 rounded" />
              Sorcerers Summit
            </Link>
          </div>

          {/* Right */}
          <div className="flex items-center gap-3 flex-1 min-w-0 justify-end">
            <LiveIndicator streamer={navChecks.streamer} />
            <NavSearch />

            {/* Nav links - visible on desktop, with a light divider between each */}
            {activeNavLinks.map(({ to, href, label, barLabel, wideOnly }, i) => [
              // A divider sits between two links that are both showing
              i > 0 && <NavDivider key={`${label}-divider`} wide={activeNavLinks[i - 1].wideOnly} />,
              href ? (
                <a
                  key={label}
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="hidden md:inline-block whitespace-nowrap text-sm xl:text-base text-text hover:text-secondary font-medium transition-colors"
                >
                  {label}
                </a>
              ) : (
                <Link
                  key={label}
                  to={to}
                  className={`hidden ${wideOnly ? 'lg:inline-flex' : 'md:inline-flex'} items-center whitespace-nowrap text-sm xl:text-base font-medium transition-colors ${
                    location.pathname === to ? 'text-secondary' : 'text-text hover:text-secondary'
                  }`}
                >
                  {barLabel || label}
                  {isNew(to) && <NewDot className="ml-1.5" />}
                </Link>
              ),
            ])}

            {/* Store sits on the top bar for everyone, after the other links;
                it isn't a Customize option (Bruce, 2026-10-23) */}
            {storeShown && activeNavLinks.length > 0 && <NavDivider />}
            {storeShown && (
              <Link
                to="/store"
                className={`hidden md:inline-flex items-center whitespace-nowrap text-sm xl:text-base font-medium transition-colors ${
                  location.pathname === '/store' ? 'text-secondary' : 'text-text hover:text-secondary'
                }`}
              >
                Store
                {isNew('/store') && <NewDot className="ml-1.5" />}
              </Link>
            )}

            <SocialLinks labels={['Discord', 'Patreon']} className="hidden lg:flex" />

            {/* Customize nav pencil icon - only when logged in */}
            {user && (
              <button
                onClick={() => setCustomizeOpen(true)}
                className="hidden md:flex items-center justify-center w-8 h-8 rounded hover:bg-white/10 transition-colors"
                aria-label="Customize navigation"
                title="Customize nav bar"
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="text-text-muted hover:text-secondary">
                  <path d="M17 3a2.828 2.828 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z" />
                </svg>
              </button>
            )}

            {/* Notification bell - single instance, always visible */}
            <NotificationBell user={user} checks={navChecks} />

            {/* Mobile life counter */}
            <Link
              to="/life-counter"
              className="flex md:hidden items-center justify-center w-10 h-10 rounded hover:bg-white/10 transition-colors"
              aria-label="Life Counter"
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" className="w-6 h-6">
                <circle cx="7" cy="6" r="2.5" fill="white" />
                <path d="M7 10C4.5 10 2.5 11.5 2.5 13.5V17H11.5V13.5C11.5 11.5 9.5 10 7 10Z" fill="white" />
                <circle cx="17" cy="6" r="2.5" fill="white" />
                <path d="M17 10C14.5 10 12.5 11.5 12.5 13.5V17H21.5V13.5C21.5 11.5 19.5 10 17 10Z" fill="white" />
              </svg>
            </Link>

            {/* Desktop auth */}
            {!loading && (
              <div className="hidden md:flex items-center gap-3">
                {user ? (
                  <UserMenu user={user} />
                ) : (
                  <Link
                    to={loginLink()}
                    className="text-sm bg-brand-blue text-white hover:bg-brand-blue-light px-4 py-1.5 rounded-soft transition-colors"
                  >
                    Login
                  </Link>
                )}
              </div>
            )}
          </div>
        </div>
      </nav>

      <BottomTabBar
        onOpenMenu={() => setSidebarOpen((open) => !open)}
        menuOpen={sidebarOpen}
        isNew={isNew}
        menuHasNew={menuHasNew || menuStoreNew}
      />

      <NewFeatureBar user={user} pathname={location.pathname} />
      <WhatsNewBar pageKey={currentKey} pathname={location.pathname} />

      {/* Sidebar */}
      <aside
        className={`fixed top-0 left-0 h-full w-72 bg-bg-surface border-r border-border z-[950] transform transition-transform duration-300 overflow-y-auto ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="p-4 border-b border-border flex items-center justify-between">
          <Link to="/" className="flex items-center gap-2.5 font-display text-lg text-secondary" onClick={close}>
            <img src="/static/images/favicon-32.png" alt="" width={28} height={28} className="w-7 h-7 rounded" />
            Sorcerers Summit
          </Link>
          <button className="p-1 text-text-muted hover:text-text" onClick={close}>
            <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        {/* Account - on desktop this lives in the username menu instead */}
        <div className="border-b border-border md:hidden">
          {!loading && (
            user ? (
              <>
                <Link
                  to={`/player/${user.user_id}`}
                  className="block px-4 py-3 text-primary hover:bg-secondary/10 transition-colors font-semibold"
                  onClick={close}
                >
                  {user.username}
                </Link>
                {(STORE_LIVE || user.is_store_admin || user.is_store_staff) && (
                  <SidebarLink to="/store/orders" label="My orders" location={location} onClick={close} />
                )}
                {builderOn && <SidebarLink to="/deck-builder/new" label="Create deck" location={location} onClick={close} />}
                {tokenOn && <SidebarLink to="/token-creator" label="Token creator" location={location} onClick={close} />}
                <SidebarLink to="/articles/mine" label="My articles" location={location} onClick={close} />
                {(reviewYearFor() != null || user.is_admin) && (
                  <SidebarLink to="/year-in-review" label="My Year in Review" location={location} onClick={close} />
                )}
                <a
                  href="/api/logout"
                  className="block px-4 py-3 text-text-muted hover:bg-accent-red/10 hover:text-accent-red transition-colors text-sm"
                  onClick={(e) => {
                    e.preventDefault()
                    fetch('/api/logout', { credentials: 'include' })
                      .then(() => { close(); window.location.reload() })
                  }}
                >
                  Logout
                </a>
              </>
            ) : (
              <Link
                to={loginLink()}
                className="block mx-4 my-3 text-center bg-brand-blue text-white hover:bg-brand-blue-light px-3 py-2 rounded-soft transition-colors font-medium"
                onClick={close}
              >
                Login
              </Link>
            )
          )}
        </div>

        {/* Staff tools */}
        {(user?.is_admin || user?.is_moderator || user?.is_explorer_admin || user?.is_store_admin || user?.is_store_staff || user?.is_article_reviewer) && (
          <div className="border-b border-border">
            {user?.is_admin && (
              <Link
                to="/admin"
                className={`block px-4 py-3 transition-colors font-medium ${
                  location.pathname === '/admin' ? 'text-accent-red bg-accent-red/10' : 'text-accent-red hover:bg-accent-red/10'
                }`}
                onClick={close}
              >
                Admin
              </Link>
            )}
            {/* Explorer admin pages live on the Explorer Series site now */}
            {(user?.is_explorer_admin || user?.is_admin) && (
              <SidebarLink
                to={ES_PATHS.admin}
                label="Explorer Series admin ↗"
                location={location}
                onClick={close}
              />
            )}
            {(user?.is_store_admin || user?.is_store_staff) && (
              <SidebarLink to="/admin/store" label="Store Admin" location={location} onClick={close} />
            )}
            {(user?.is_article_reviewer || user?.is_admin) && (
              <SidebarLink to="/admin/articles" label="Article Review" location={location} onClick={close} />
            )}
            {(user?.is_moderator || user?.is_admin) && (
              <SidebarLink to="/mod-tools" label="Mod Tools" location={location} onClick={close} />
            )}
          </div>
        )}

        <div className="pb-4">
          {/* Sections and links ordered by page views (last 90 days, Oct 2026) */}
          <SidebarHeading label="Decks" />
          <SidebarLink to="/deck-rec" dot={isNew('/deck-rec')} label="Sorcery Deck Rec" location={location} onClick={close} />
          <SidebarLink to="/top-8" dot={isNew('/top-8')} label="Top 8 Decks" location={location} onClick={close} />
          <SidebarLink to="/deck-builder" dot={isNew('/deck-builder')} label="Deck Visualizer" location={location} onClick={close} />
          <SidebarLink to="/deck-archetypes" dot={isNew('/deck-archetypes')} label="Deck Archetypes" location={location} onClick={close} />

          <SidebarHeading label="Meta & Stats" />
          <SidebarLink to="/avatars" dot={isNew('/avatars')} label="Avatars" location={location} onClick={close} match={['/avatars', '/avatars/top-players']} />
          <SidebarLink to="/meta-report" dot={isNew('/meta-report')} label="Meta Report" location={location} onClick={close} />
          <SidebarLink to="/elements" dot={isNew('/elements')} label="Element Winrates" location={location} onClick={close} />
          <SidebarLink to="/card-stats" dot={isNew('/card-stats')} label="Card Stats" location={location} onClick={close} />
          <SidebarLink to="/articles" dot={isNew('/articles')} label="Player Articles" location={location} onClick={close} match={['/articles', '/articles/mine', '/articles/new']} />

          <SidebarHeading label="Summit Ranked" />
          <SidebarLink to="/standings" dot={isNew('/standings')} label="Event Standings" location={location} onClick={close} />
          <SidebarLink to="/elo" dot={isNew('/elo')} label="Rating Leaderboards" location={location} onClick={close} />
          <SidebarLink to="/brackets" dot={isNew('/brackets')} label="Season Top Cut" location={location} onClick={close} />
          <SidebarLink to="/match-history" dot={isNew('/match-history')} label="Match History" location={location} onClick={close} />
          <SidebarLink to="/rumble" dot={isNew('/rumble')} label="Rumble" location={location} onClick={close} />
          <SidebarLink to="/fun-stats" dot={isNew('/fun-stats')} label="Fun Stats" location={location} onClick={close} />
          {/* Open in December and January only */}
          {(reviewYearFor() != null || user?.is_admin) && (
            <SidebarLink to="/year-in-review" dot={isNew('/year-in-review')} label="Year in Review" location={location} onClick={close} />
          )}

          <SidebarHeading label="Events" />
          {/* Its own mini-site with its own menu; this is just the way in */}
          <SidebarLink to={ES_BASE} dot={isNew(ES_BASE)} label="Explorer Series ↗" location={location} onClick={close} />

          <SidebarHeading label="Tools" />
          <SidebarLink to="/life-counter" dot={isNew('/life-counter')} label="Life Counter" location={location} onClick={close} />
          <SidebarLink to="/help" dot={isNew('/help')} label="Help" location={location} onClick={close} match={['/help', '/about', '/summit-format', '/contact']} />
          <SidebarLink to="/new-features" dot={isNew('/new-features')} label="New Features" location={location} onClick={close} />

          <SidebarHeading label="Community" />
          {guildsOn && <SidebarLink to="/groups" dot={isNew('/groups')} label="Groups" location={location} onClick={close} match={['/groups', '/groups']} />}
          <SidebarLink to="/community" dot={isNew('/community')} label="Community Links" location={location} onClick={close} />
          {/* Own link again (lost when it was folded into Help on 2026-10-15) */}
          <SidebarLink to="/feedback" dot={isNew('/feedback')} label="Feedback" location={location} onClick={close} />
          {/* Phones only: from md up Store is on the top bar */}
          {(STORE_LIVE || user?.is_store_admin) && (
            <div className="md:hidden">
              <SidebarLink to="/store" dot={isNew('/store')} label="Store" location={location} onClick={close} />
            </div>
          )}
          <SocialLinks className="px-2 pt-2" />
        </div>
      </aside>

      {/* Nav customize modal */}
      {customizeOpen && (
        <NavCustomizeModal
          activeLabels={navLabels}
          onSave={handleSavePrefs}
          onClose={() => setCustomizeOpen(false)}
          hideGuilds={!guildsOn}
        />
      )}
    </>
  )
}

// Account menu behind the username in the top bar
function UserMenu({ user }) {
  const builderOn = useDeckBuilderPilot()
  const tokenOn = useTokenCreatorPilot()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)

  useEffect(() => {
    if (!open) return
    const onPointer = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false)
    }
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const itemCls = 'block w-full text-left px-4 py-2.5 text-sm hover:bg-secondary/10 hover:text-secondary transition-colors'
  const close = () => setOpen(false)

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        className="flex items-center gap-1 text-primary font-semibold hover:text-primary-light transition-colors"
      >
        {user.username}
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true" className={`transition-transform ${open ? 'rotate-180' : ''}`}>
          <path d="M4 6l4 4 4-4" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open && (
        <div role="menu" className="absolute right-0 mt-2 w-48 bg-bg-surface border border-border rounded-lg shadow-harsh py-1 z-[960]">
          <Link role="menuitem" to={`/player/${user.user_id}`} className={itemCls} onClick={close}>
            My profile
          </Link>
          {builderOn && (
            <Link role="menuitem" to="/deck-builder/new" className={itemCls} onClick={close}>
              Create deck
            </Link>
          )}
          {tokenOn && (
            <Link role="menuitem" to="/token-creator" className={itemCls} onClick={close}>
              Token creator
            </Link>
          )}
          {(STORE_LIVE || user.is_store_admin || user.is_store_staff) && (
            <Link role="menuitem" to="/store/orders" className={itemCls} onClick={close}>
              My orders
            </Link>
          )}
          <Link role="menuitem" to="/articles/mine" className={itemCls} onClick={close}>
            My articles
          </Link>
          {(reviewYearFor() != null || user.is_admin) && (
            <Link role="menuitem" to="/year-in-review" className={itemCls} onClick={close}>
              My Year in Review
            </Link>
          )}
          {(user.is_store_admin || user.is_store_staff) && (
            <Link role="menuitem" to="/admin/store" className={itemCls} onClick={close}>
              Store Admin
            </Link>
          )}
          {(user.is_moderator || user.is_admin) && (
            <Link role="menuitem" to="/mod-tools" className={itemCls} onClick={close}>
              Mod Tools
            </Link>
          )}
          <button
            type="button"
            role="menuitem"
            className={`${itemCls} text-text-muted hover:!text-accent-red border-t border-border mt-1`}
            onClick={() => {
              fetch('/api/logout', { credentials: 'include' })
                .then(() => window.location.reload())
            }}
          >
            Logout
          </button>
        </div>
      )}
    </div>
  )
}

// Small white dot: this page has something new the person hasn't opened yet
function NewDot({ className = '' }) {
  return (
    <span
      className={`inline-block w-2 h-2 rounded-full bg-white shadow-[0_0_4px_rgba(255,255,255,0.6)] shrink-0 ${className}`}
      title="New since your last visit"
      aria-label="new"
      role="img"
    />
  )
}

function SidebarHeading({ label }) {
  return (
    <div className="px-4 pt-4 pb-1">
      <span className="text-xs font-bold text-text-muted uppercase tracking-wider">{label}</span>
    </div>
  )
}

function SidebarLink({ to, label, location, onClick, match, dot }) {
  const active = (match || [to]).includes(location.pathname)
  return (
    <Link
      to={to}
      className={`block px-4 py-3 transition-colors font-medium ${
        active
          ? 'text-secondary bg-secondary/10'
          : 'text-text hover:bg-secondary/10 hover:text-secondary'
      }`}
      onClick={onClick}
    >
      {label}
      {dot && <NewDot className="ml-2 align-middle" />}
    </Link>
  )
}

function SidebarExternal({ href, label }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="block px-4 py-3 text-text hover:bg-secondary/10 hover:text-secondary transition-colors font-medium"
    >
      {label}
    </a>
  )
}

// On the login page itself, keep its own next= instead of wrapping it again.
function loginLink() {
  if (window.location.pathname === '/login') return `/login${window.location.search}`
  return `/login?next=${encodeURIComponent(window.location.href)}`
}
