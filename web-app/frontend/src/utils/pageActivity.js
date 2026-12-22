// Page activity tracking: how long people stay on each page, how far they
// scroll, where they go next (or whether they leave), and where they click.
// Sent to /api/analytics/page-visit; read on Admin > Page Activity.
//
// Never tracked: admin/mod, checkout, orders, account and setup pages, pages
// shown inside a frame (the admin heat map preview), and anything typed into
// a field. A click keeps its position and a short label (link/button text).

export const EXCLUDED_PREFIXES = [
  '/admin', '/mod-tools', '/store/checkout', '/store/orders', '/store/success',
  '/store/cancelled', '/coaching/partner-setup', '/me', '/find', '/auth',
  '/mcp', '/year-in-review', '/explorer-series/admin',
]
const SEND_AFTER_CLICKS = 50
const CLICKABLE = 'a,button,[role="button"],[role="tab"],[role="link"],[role="radio"],[role="checkbox"],[role="menuitem"],[role="option"],input,select,textarea,label,summary'

export function isExcluded(path) {
  return EXCLUDED_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`))
}

/** Page name: the path, plus the store tab (?storefront=) on /store. */
export function pageKey(pathname, search = '') {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname
  if (path === '/store') {
    const sf = new URLSearchParams(search).get('storefront')
    if (sf && /^[A-Za-z0-9_-]{1,40}$/.test(sf)) return `/store?storefront=${sf}`
  }
  return path
}

export function deviceFor(width) {
  if (width < 640) return 'phone'
  if (width < 1024) return 'tablet'
  return 'desktop'
}

const squash = (text, max = 60) => String(text || '').replace(/\s+/g, ' ').trim().slice(0, max)

/** What was clicked, in a few words. Never a field's value. */
export function clickLabel(target) {
  const el = target?.closest?.(CLICKABLE)
  if (!el || el.closest('[data-no-track]')) return ''
  const tag = el.tagName.toLowerCase()
  if (tag === 'input' || tag === 'select' || tag === 'textarea') {
    const name = el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.name || el.type || ''
    return squash(`${tag === 'input' ? el.type || 'input' : tag} field${name ? `: ${name}` : ''}`)
  }
  const text = squash(el.getAttribute('aria-label') || el.textContent)
  if (text) return text
  if (tag === 'a' && el.getAttribute('href')) {
    try { return squash(`link to ${new URL(el.href, window.location.origin).pathname}`) } catch { /* ignore */ }
  }
  return `(${tag})`
}

function newId() {
  return (crypto.randomUUID?.() || `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`).replace(/[^A-Za-z0-9_-]/g, '')
}

function post(body) {
  const json = JSON.stringify(body)
  try {
    if (navigator.sendBeacon && navigator.sendBeacon('/api/analytics/page-visit', new Blob([json], { type: 'application/json' }))) return
  } catch { /* fall through */ }
  fetch('/api/analytics/page-visit', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: json, keepalive: true }).catch(() => {})
}

/**
 * One tracker per tab. setPage() on every route change; it listens for clicks,
 * scrolling and the tab being hidden or closed by itself.
 */
export function createPageActivityTracker({ sid, send = post, now = () => Date.now(), win = window, doc = document } = {}) {
  let visit = null
  let listening = false

  const visibleNow = () => doc.visibilityState !== 'hidden'

  const seconds = () => {
    if (!visit) return 0
    const running = visit.visibleSince != null ? now() - visit.visibleSince : 0
    return Math.round((visit.visibleMs + running) / 1000)
  }

  const flush = (extra = {}) => {
    if (!visit) return
    send({
      visit_id: visit.id, sid, page: visit.page, device: visit.device,
      seconds: seconds(), scroll_pct: visit.maxScroll, clicks: visit.clicks, ...extra,
    })
    visit.clicks = []
  }

  const trackScroll = () => {
    if (!visit) return
    const el = doc.documentElement
    const height = Math.max(el.scrollHeight, 1)
    const seen = Math.min(100, Math.round(((win.scrollY || 0) + win.innerHeight) / height * 100))
    if (seen > visit.maxScroll) visit.maxScroll = seen
  }

  const onClick = (e) => {
    if (!visit || typeof e.pageX !== 'number') return
    const el = doc.documentElement
    const vw = el.clientWidth || win.innerWidth
    visit.clicks.push({
      x: Math.round(e.pageX - vw / 2), vw, y: Math.round(e.pageY),
      h: el.scrollHeight, label: clickLabel(e.target),
    })
    if (visit.clicks.length >= SEND_AFTER_CLICKS) flush()
  }

  const onVisibility = () => {
    if (!visit) return
    if (visibleNow()) {
      if (visit.visibleSince == null) visit.visibleSince = now()
    } else {
      if (visit.visibleSince != null) {
        visit.visibleMs += now() - visit.visibleSince
        visit.visibleSince = null
      }
      // Hidden or closed: counts as leaving the site unless they come back and move on
      flush({ left_site: true })
    }
  }

  const onPageHide = () => {
    if (visit && visit.visibleSince != null) {
      visit.visibleMs += now() - visit.visibleSince
      visit.visibleSince = null
    }
    flush({ left_site: true })
  }

  let scrollQueued = false
  const onScroll = () => {
    if (scrollQueued) return
    scrollQueued = true
    ;(win.requestAnimationFrame || ((f) => setTimeout(f, 100)))(() => { scrollQueued = false; trackScroll() })
  }

  const listen = () => {
    if (listening) return
    listening = true
    doc.addEventListener('click', onClick, true)
    doc.addEventListener('visibilitychange', onVisibility)
    win.addEventListener('pagehide', onPageHide)
    win.addEventListener('scroll', onScroll, { passive: true })
  }

  return {
    setPage(page) {
      if (visit && visit.page === page) return
      if (visit) flush({ next_page: page })
      visit = null
      if (isExcluded(page.split('?')[0])) return
      listen()
      visit = {
        id: newId(), page, device: deviceFor(win.innerWidth), maxScroll: 0, clicks: [],
        visibleMs: 0, visibleSince: visibleNow() ? now() : null,
      }
      trackScroll()
    },
    stop() {
      if (!listening) return
      doc.removeEventListener('click', onClick, true)
      doc.removeEventListener('visibilitychange', onVisibility)
      win.removeEventListener('pagehide', onPageHide)
      win.removeEventListener('scroll', onScroll)
      listening = false
      visit = null
    },
    _visit: () => visit,
  }
}
