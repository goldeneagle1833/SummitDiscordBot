// Loose player "circuits" for Explorer applications: groups of nearby states
// whose events are likely to draw the same players. Not formal boundaries;
// a state can sit in two regions (Montana is Northwest and Upper Plains).
export const REGIONS = [
  { id: 'northwest', label: 'Northwest', states: ['WA', 'OR', 'ID', 'MT'] },
  { id: 'west', label: 'West', states: ['CA', 'NV', 'AZ', 'NM'] },
  { id: 'mountains', label: 'Mountains', states: ['UT', 'CO', 'WY'] },
  { id: 'great-lakes', label: 'Great Lakes', states: ['MN', 'WI', 'IL', 'IN', 'MI'] },
  { id: 'upper-plains', label: 'Upper Plains', states: ['MT', 'ND', 'SD'] },
  { id: 'lower-plains', label: 'Lower Plains', states: ['IA', 'NE', 'KS', 'OK', 'MO', 'AR'] },
  { id: 'heartland', label: 'Heartland', states: ['KY', 'OH', 'PA', 'WV'] },
  { id: 'midatlantic', label: 'Midatlantic', states: ['VA', 'MD', 'NJ', 'NY', 'CT'] },
  { id: 'south', label: 'South', states: ['TN', 'MS', 'AL', 'TX', 'LA'] },
  { id: 'southeast', label: 'Southeast', states: ['GA', 'NC', 'SC', 'FL'] },
  { id: 'northeast', label: 'Northeast', states: ['ME', 'NH', 'MA', 'VT'] },
]

// Catch-alls so every application lands somewhere.
export const OTHER_US = { id: 'other-us', label: 'Other US', states: [] }
export const OUTSIDE_US = { id: 'outside-us', label: 'Outside US', states: [] }

// Country is typed freely, so compare letters only ("U.S" -> "us") and allow
// small typos of "United States". Matches services/us_states.py.
const US_KEYS = new Set([
  '', 'us', 'usa', 'unitedstates', 'unitedstatesofamerica', 'america', 'theus', 'theusa',
  'theunitedstates', 'usofa', 'unitedstate', 'unitedstatesamerica', 'americausa', 'usamerica',
])

export function isUsCountry(country) {
  const key = (country || '').toLowerCase().replace(/[^a-z]/g, '')
  return US_KEYS.has(key) || /^(unitedstat|unitesstat|untiedstat|unitedsat)/.test(key)
}

/** The region ids an application belongs to (usually one). */
export function regionIdsOf(application) {
  if (!isUsCountry(application.country)) return [OUTSIDE_US.id]
  const state = (application.state || '').trim().toUpperCase()
  const ids = REGIONS.filter((r) => r.states.includes(state)).map((r) => r.id)
  return ids.length ? ids : [OTHER_US.id]
}

const LABELS = Object.fromEntries([...REGIONS, OTHER_US, OUTSIDE_US].map((r) => [r.id, r.label]))

export function regionLabel(id) {
  return LABELS[id] || id
}

/** Every region, with how many of these applications fall in it. */
export function regionOptions(applications) {
  const counts = new Map()
  applications.forEach((a) => regionIdsOf(a).forEach((id) => counts.set(id, (counts.get(id) || 0) + 1)))
  return [...REGIONS, OTHER_US, OUTSIDE_US]
    .filter((r) => r.states.length || counts.get(r.id))
    .map((r) => ({ ...r, count: counts.get(r.id) || 0 }))
}
