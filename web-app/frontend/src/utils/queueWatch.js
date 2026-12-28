/**
 * Watching for a match after joining a queue from the website.
 *
 * Joining (the "Play this deck" box) calls startQueueWatch(); QueueMatchWatcher
 * (mounted once in the site layout) then checks the queue every few seconds,
 * even after the box is closed or the player moves to another page, and alerts
 * them when they're paired.
 *
 * Browsers only let a page open a tab right after a click, so the game tab is
 * opened at the Join click on Play Sorcery Online's home page, and sent to the
 * player's game (already seated) once paired. If that tab was closed (or the page was
 * reloaded), the watcher tries to open one and falls back to a banner + browser
 * notification the player can click.
 */

const WATCH_KEY = 'summit_queue_watch'
const ALERTED_KEY = 'summit_queue_alerted'
const TAB_KEY = 'summit_queue_tab'
export const QUEUE_WATCH_EVENT = 'summit-queue-watch'

// Extra time after the chosen wait, so a pairing made at the last second still alerts
const GRACE_MS = 5 * 60 * 1000

export const PSO_HOME = 'https://playsorceryonline.com/'
// PSO serves games from both domains (PSO, 2026-12-25)
const PSO_HOSTS = ['playsorceryonline.com', 'playsorcery.online']

/** True for an https link on Play Sorcery Online (either domain). */
export function isPsoGameUrl(url) {
  try {
    const { protocol, hostname } = new URL(url)
    const host = hostname.toLowerCase()
    return protocol === 'https:' && PSO_HOSTS.some((h) => host === h || host.endsWith(`.${h}`))
  } catch {
    return false
  }
}

/**
 * The name of the tab opened at Join. Each join gets its own name, so joining
 * again never takes over a tab that still has a game in it (PSO's test). Kept
 * in localStorage so the "Open your game" link still reuses that tab after a
 * reload, when the page no longer has its handle.
 */
export function queueTabName() {
  return localStorage.getItem(TAB_KEY) || 'summit_match'
}

let waitingTab = null
let audioContext = null

function readJson(key) {
  try {
    return JSON.parse(localStorage.getItem(key) || 'null')
  } catch {
    return null
  }
}

export function queueWatch() {
  const watch = readJson(WATCH_KEY)
  if (!watch || !watch.until || watch.until < Date.now()) return null
  return watch
}

function announce() {
  window.dispatchEvent(new Event(QUEUE_WATCH_EVENT))
}

/**
 * Call from the Join click (it needs the click to open a tab, ask for
 * notifications and allow sound).
 */
export function prepareQueueAlerts() {
  if (!waitingTab || waitingTab.closed) {
    // No "noopener": the site keeps the tab's handle to send it to the game.
    const name = `summit_match_${Date.now()}`
    const tab = window.open(PSO_HOME, name)
    if (tab) {
      waitingTab = tab
      localStorage.setItem(TAB_KEY, name)
    }
  }
  try {
    if (typeof Notification !== 'undefined' && Notification.permission === 'default') {
      Notification.requestPermission().catch(() => {})
    }
  } catch {
    // Old Safari: requestPermission takes a callback; skip.
  }
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext
    if (Ctx && !audioContext) audioContext = new Ctx()
    audioContext?.resume?.()
  } catch {
    audioContext = null
  }
}

/** The join went through: keep checking for a match. */
export function startQueueWatch(durationMinutes) {
  localStorage.setItem(WATCH_KEY, JSON.stringify({
    until: Date.now() + durationMinutes * 60 * 1000 + GRACE_MS,
  }))
  announce()
}

/**
 * Left the queue or the join failed (closeTab: the Play Sorcery Online tab we
 * opened is closed again), or the wait ran out (the tab is left as it is).
 */
export function stopQueueWatch({ closeTab = false } = {}) {
  localStorage.removeItem(WATCH_KEY)
  if (closeTab && waitingTab && !waitingTab.closed) {
    try { waitingTab.close() } catch { /* already gone */ }
  }
  waitingTab = null
  announce()
}

export function alreadyAlerted(resultId) {
  return Boolean(resultId) && localStorage.getItem(ALERTED_KEY) === resultId
}

function playChime() {
  if (!audioContext) return
  try {
    const now = audioContext.currentTime
    ;[660, 880, 1320].forEach((freq, i) => {
      const osc = audioContext.createOscillator()
      const gain = audioContext.createGain()
      osc.type = 'sine'
      osc.frequency.value = freq
      const start = now + i * 0.18
      gain.gain.setValueAtTime(0.0001, start)
      gain.gain.exponentialRampToValueAtTime(0.25, start + 0.02)
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.35)
      osc.connect(gain).connect(audioContext.destination)
      osc.start(start)
      osc.stop(start + 0.4)
    })
  } catch {
    // Sound is a bonus; ignore failures.
  }
}

let titleTimer = null
function flashTitle(text) {
  if (titleTimer) return
  const original = document.title
  let on = false
  titleTimer = setInterval(() => {
    on = !on
    document.title = on ? text : original
  }, 1000)
  const stop = () => {
    clearInterval(titleTimer)
    titleTimer = null
    document.title = original
    window.removeEventListener('focus', stop)
    document.removeEventListener('visibilitychange', onVisible)
  }
  const onVisible = () => { if (document.visibilityState === 'visible') stop() }
  window.addEventListener('focus', stop)
  document.addEventListener('visibilitychange', onVisible)
}

/**
 * Paired: open the game, play a sound, show a browser notification and flash
 * the tab title. Returns true when the game tab was opened.
 */
export function alertMatch(result) {
  localStorage.setItem(ALERTED_KEY, result.id || result.game_url)
  localStorage.removeItem(WATCH_KEY)

  let opened = false
  const safe = isPsoGameUrl(result.game_url)
  if (safe && waitingTab && !waitingTab.closed) {
    try {
      waitingTab.location.replace(result.game_url)
      waitingTab.focus?.()
      opened = true
    } catch {
      opened = false
    }
  }
  if (safe && !opened) {
    // After a reload the page has no handle; the tab's name still finds it
    const tab = window.open(result.game_url, queueTabName())
    opened = Boolean(tab)
  }
  waitingTab = null

  playChime()
  const opponent = result.opponent_name ? ` vs ${result.opponent_name}` : ''
  flashTitle(`Match found${opponent}!`)
  try {
    if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      const note = new Notification(`Match found${opponent}!`, {
        body: opened ? 'Your Play Sorcery Online game is open.' : 'Tap to open your Play Sorcery Online game.',
        tag: 'summit-match',
      })
      note.onclick = () => {
        if (!opened && safe) window.open(result.game_url, queueTabName())
        window.focus()
        note.close()
      }
    }
  } catch {
    // Notifications not allowed here (some phones); the banner still shows.
  }
  announce()
  return opened
}

/**
 * Calls `onTick` every `ms`, also while the page is in a background tab.
 * Chrome slows repeating timers in background tabs to once a minute, and the
 * Join tab puts this page in the background. Timers inside a Web Worker are
 * not slowed that way, so a tiny worker sends the ticks. Falls back to a
 * normal timer where workers aren't available. Returns a stop function.
 */
export function startTicker(onTick, ms) {
  if (typeof Worker !== 'undefined' && typeof Blob !== 'undefined' && typeof URL?.createObjectURL === 'function') {
    try {
      const source = `setInterval(function () { postMessage(0) }, ${Number(ms)})`
      const url = URL.createObjectURL(new Blob([source], { type: 'text/javascript' }))
      const worker = new Worker(url)
      worker.onmessage = () => onTick()
      return () => {
        worker.terminate()
        URL.revokeObjectURL(url)
      }
    } catch {
      // Blocked by the browser: fall back to a normal timer
    }
  }
  const timer = setInterval(onTick, ms)
  return () => clearInterval(timer)
}
