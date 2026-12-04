// Anonymous website analytics (PostHog): pageviews, clicks, sessions and
// session replay. Off unless the server has POSTHOG_PROJECT_TOKEN set.
//
// Privacy: no cookies or localStorage (memory persistence), no identify, no
// person profiles. Replay masks every typed value, blocks anything marked
// `ph-no-capture` (private Card Stats, ranked deck links, admin controls) and
// never runs on private pages (admin, mod tools, store checkout and orders,
// account settings, forms, location sharing) or for staff accounts. How many
// visits get recorded is set by the sampling rate in PostHog's replay settings.
import { get } from '../api/client'

// Pages that are never recorded (prefix match on the path).
export const NO_REPLAY_PATHS = [
  '/admin',
  '/mod-tools',
  '/me',
  '/login',
  '/store/checkout',
  '/store/orders',
  '/store/success',
  '/store/cancelled',
  '/store/apply',
  '/feedback',
  '/season-feedback',
  '/articles/new',
  '/articles/mine',
  '/explorer/apply',
  '/find',
  '/deck-snapshot',
  '/deck-stats',
  '/creator',
  '/brackets/manage',
]

export function replayAllowed(pathname, user) {
  if (user && (user.is_admin || user.is_moderator || user.is_store_admin || user.is_store_staff)) return false
  const path = (pathname || '/').toLowerCase()
  if (/^\/articles\/[^/]+\/edit/.test(path)) return false
  if (/\/admin(\/|$)/.test(path)) return false // Explorer Series admin pages too
  return !NO_REPLAY_PATHS.some((p) => path === p || path.startsWith(`${p}/`))
}

let started = false
let posthog = null
// user: undefined until the login check finishes, so staff are never recorded
let wanted = { pathname: typeof window !== 'undefined' ? window.location.pathname : '/', user: undefined }

function applyReplay() {
  if (!posthog) return
  try {
    const allow = wanted.user !== undefined && replayAllowed(wanted.pathname, wanted.user)
    const on = posthog.sessionRecordingStarted?.()
    if (allow && !on) posthog.startSessionRecording() // PostHog's sampling still applies
    else if (!allow && on) posthog.stopSessionRecording()
  } catch {
    // analytics must never break the site
  }
}

/**
 * Call on every route change and when the login check finishes.
 * user: undefined while still checking, null when logged out.
 */
export function updateReplay(pathname, user) {
  wanted = { pathname, user }
  applyReplay()
}

export async function startAnalytics() {
  if (started || typeof window === 'undefined') return
  started = true
  try {
    const cfg = await get('/api/analytics-config')
    if (!cfg?.posthog_token) return
    const { default: ph } = await import('posthog-js')
    ph.init(cfg.posthog_token, {
      api_host: cfg.posthog_host,
      persistence: 'memory',
      person_profiles: 'never',
      capture_pageview: 'history_change', // SPA route changes count as pageviews
      capture_pageleave: true,
      autocapture: true,
      advanced_disable_feature_flags: true,
      // Recording starts only from applyReplay(), after the page check
      disable_session_recording: true,
      session_recording: {
        maskAllInputs: true,
        maskTextSelector: '.ph-mask, [data-ph-mask]',
        blockSelector: '.ph-no-capture, [data-ph-no-capture]',
        recordHeaders: false,
        recordBody: false,
      },
    })
    posthog = ph
    applyReplay()
  } catch {
    // analytics must never break the site
  }
}
