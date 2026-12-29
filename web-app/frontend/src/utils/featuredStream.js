// The live stream promoted by the banner at the top of the home page.
// Set FEATURED_STREAM to null (or let the time pass) to hide the banner:
// it shows a countdown before `start`, a LIVE state for `liveHours` after,
// and disappears on its own once that window is over.
export const FEATURED_STREAM = {
  id: 'season8-finals',
  kicker: "Sorcerer's Summit",
  title: 'Season 8 Finals',
  start: '2027-01-03T14:00:00-05:00', // Sunday, January 3, 2:00 PM Eastern
  liveHours: 4,
  format: 'Best of 3',
  url: 'https://youtube.com/live/Mi_pGFsfhHY',
  left: {
    name: 'Yellow Knight',
    avatar: 'Pathfinder',
    // Where the character's head is on the card image (0-1), so it can be centered
    focus: { x: 0.44, y: 0.27 },
    blurb: 'Sam McKinnon paints the cards, then beats you with them. Over 1,000 ranked games played.',
  },
  right: {
    name: 'Sirmurrmurr',
    avatar: 'Druid',
    focus: { x: 0.49, y: 0.26 },
    blurb: 'One of the best deck brewers in the community, and every list he tunes becomes a problem.',
  },
}

/** 'upcoming' | 'live' | 'over' for a stream at time `now` (ms). */
export function streamPhase(stream, now = Date.now()) {
  if (!stream) return 'over'
  const start = new Date(stream.start).getTime()
  if (Number.isNaN(start)) return 'over'
  if (now < start) return 'upcoming'
  if (now < start + (stream.liveHours ?? 4) * 3600 * 1000) return 'live'
  return 'over'
}

/** Days / hours / minutes / seconds left until `start` (all zero once past). */
export function countdownParts(start, now = Date.now()) {
  let s = Math.max(0, Math.floor((new Date(start).getTime() - now) / 1000))
  const days = Math.floor(s / 86400); s -= days * 86400
  const hours = Math.floor(s / 3600); s -= hours * 3600
  const mins = Math.floor(s / 60)
  return { days, hours, mins, secs: s - mins * 60 }
}

/** "Sunday, January 3 · 2:00 PM EST" in Eastern time, where the event is set. */
export function streamDateText(start) {
  const d = new Date(start)
  const day = d.toLocaleDateString('en-US', {
    weekday: 'long', month: 'long', day: 'numeric', timeZone: 'America/New_York',
  })
  const time = d.toLocaleTimeString('en-US', {
    hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York', timeZoneName: 'short',
  })
  return `${day} · ${time}`
}
