// Anonymous website analytics (PostHog): pageviews, clicks and sessions.
// Off unless the server has POSTHOG_PROJECT_TOKEN set. No cookies or
// localStorage (memory persistence), no identify, no session recording, and
// typed text is never captured, so no consent banner is needed.
import { get } from '../api/client'

let started = false

export async function startAnalytics() {
  if (started || typeof window === 'undefined') return
  started = true
  try {
    const cfg = await get('/api/analytics-config')
    if (!cfg?.posthog_token) return
    const { default: posthog } = await import('posthog-js')
    posthog.init(cfg.posthog_token, {
      api_host: cfg.posthog_host,
      persistence: 'memory',
      person_profiles: 'never',
      capture_pageview: 'history_change', // SPA route changes count as pageviews
      capture_pageleave: true,
      autocapture: true,
      disable_session_recording: true,
      advanced_disable_flags: true,
    })
  } catch {
    // analytics must never break the site
  }
}
