// Shared labels for coaching services and coaches

export const DELIVERY_LABELS = {
  written: 'Written',
  replay: 'Replay review',
  video: 'Personalized video',
  live: 'Live (voice)',
}

/** "Live (voice) · 60 min" / "Written · done within 3 days" / "" */
export function serviceSummary(o) {
  const parts = []
  if (o.delivery && DELIVERY_LABELS[o.delivery]) parts.push(DELIVERY_LABELS[o.delivery])
  if (o.duration_minutes) parts.push(`${o.duration_minutes} min`)
  if (o.turnaround_days) parts.push(`done within ${o.turnaround_days} day${o.turnaround_days === 1 ? '' : 's'}`)
  return parts.join(' · ')
}

/** "★ 4.8 (12)" or "" */
export function ratingLabel(rating) {
  if (!rating || !rating.count) return ''
  return `★ ${Number(rating.avg).toFixed(1)} (${rating.count})`
}
