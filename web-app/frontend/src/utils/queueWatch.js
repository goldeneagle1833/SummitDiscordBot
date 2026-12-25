/**
 * Watching for a match after joining a queue from the website.
 *
 * Joining (the "Play this deck" box) calls startQueueWatch(); QueueMatchWatcher
 * (mounted once in the site layout) then checks the queue every few seconds,
 * even after the box is closed or the player moves to another page, and alerts
 * them when they're paired.
 *
 * Browsers only let a page open a tab right after a click, so the game tab is
 * opened at the Join click as a "Waiting for your match" tab, and sent to the
 * Play Sorcery Online game once paired. If that tab was closed (or the page was
 * reloaded), the watcher tries to open one and falls back to a banner + browser
 * notification the player can click.
 */

const WATCH_KEY = 'summit_queue_watch'
const ALERTED_KEY = 'summit_queue_alerted'
export const QUEUE_WATCH_EVENT = 'summit-queue-watch'

// Extra time after the chosen wait, so a pairing made at the last second still alerts
const GRACE_MS = 5 * 60 * 1000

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

const WAITING_PAGE = `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Waiting for your match · Sorcerers Summit</title></head>
<body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#0D1117;color:#e6edf3;font-family:system-ui,sans-serif;text-align:center;padding:24px">
<div><h1 style="color:#FFD700;font-size:22px;margin:0 0 12px">Waiting for your match</h1>
<p style="margin:0;color:#9da7b3;max-width:340px;line-height:1.5">Keep this tab open.
When you're paired it turns into your Play Sorcery Online game, already seated.</p></div>
</body></html>`

function writeWaitingPage(tab, heading, text) {
  try {
    tab.document.open()
    tab.document.write(
      heading
        ? WAITING_PAGE.replace('Waiting for your match</h1>', `${heading}</h1>`)
          .replace(/<p([^>]*)>[\s\S]*<\/p>/, `<p$1>${text}</p>`)
        : WAITING_PAGE,
    )
    tab.document.close()
  } catch {
    // Some browsers don't allow writing to the new tab; it just stays blank.
  }
}

/**
 * Call from the Join click (it needs the click to open a tab, ask for
 * notifications and allow sound).
 */
export function prepareQueueAlerts() {
  if (!waitingTab || waitingTab.closed) {
    const tab = window.open('', 'summit_match')
    if (tab) {
      writeWaitingPage(tab)
      waitingTab = tab
      window.focus()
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

/** Left the queue, the join failed, or the wait ran out. */
export function stopQueueWatch({ closeTab = false, reason = '' } = {}) {
  localStorage.removeItem(WATCH_KEY)
  if (waitingTab && !waitingTab.closed) {
    if (closeTab) waitingTab.close()
    else if (reason) writeWaitingPage(waitingTab, 'No match this time', reason)
  }
  if (closeTab || reason) waitingTab = null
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
  if (waitingTab && !waitingTab.closed) {
    try {
      waitingTab.location.replace(result.game_url)
      waitingTab.focus?.()
      opened = true
    } catch {
      opened = false
    }
  }
  if (!opened) {
    const tab = window.open(result.game_url, 'summit_match')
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
        if (!opened) window.open(result.game_url, 'summit_match')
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
