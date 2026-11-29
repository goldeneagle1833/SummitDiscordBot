/**
 * Favorite elements (Profile showcase) color the ring around the player's
 * picture, on the profile and the leaderboards: one solid arc per element.
 * No pick = no theme: the helpers return nothing and the gold ring stays.
 */
export const ELEMENT_IMG = '/static/images/elements/'

export const ELEMENT_THEMES = {
  Air: { color: '#7fe3ff', glow: '127, 227, 255', file: 'wind.png', word: 'Air' },
  Earth: { color: '#a8682c', glow: '168, 104, 44', file: 'earth.png', word: 'Earth' },
  Fire: { color: '#ff3d2e', glow: '255, 61, 46', file: 'fire.png', word: 'Fire' },
  Water: { color: '#2f6bff', glow: '47, 107, 255', file: 'water.png', word: 'Water' },
}
export const ELEMENT_ORDER = ['Air', 'Earth', 'Fire', 'Water']

export function themeElements(elements) {
  return ELEMENT_ORDER.filter((e) => elements?.includes(e))
}

/** Color stops giving each color an equal, solid block (a small blend between). */
function segments(colors, unit) {
  const full = unit === 'deg' ? 360 : 100
  const step = full / colors.length
  const blend = Math.min(step / 8, unit === 'deg' ? 6 : 2)
  return colors.map((c, i) => {
    const start = i === 0 ? 0 : i * step + blend
    const end = i === colors.length - 1 ? full : (i + 1) * step - blend
    return `${c} ${start}${unit} ${end}${unit}`
  }).join(', ')
}

/** The ring around the profile picture in the elements' colors. */
export function pictureRingStyle(elements) {
  const picked = themeElements(elements)
  if (!picked.length) return undefined
  const colors = picked.map((e) => ELEMENT_THEMES[e].color)
  // One solid arc per element, so each color reads on its own
  return {
    background: colors.length === 1 ? colors[0] : `conic-gradient(from -45deg, ${segments(colors, 'deg')})`,
  }
}
