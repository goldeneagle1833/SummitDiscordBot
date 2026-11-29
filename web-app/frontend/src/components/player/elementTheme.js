/**
 * Profile themes from the player's favorite elements (Profile showcase).
 * No pick = no theme: every helper returns nothing and the profile looks
 * exactly as before. One element tints the hero card in its color; two to
 * four share the card, each glowing from its own side.
 */
export const ELEMENT_IMG = '/static/images/elements/'

export const ELEMENT_THEMES = {
  Air: { color: '#b9c9f2', glow: '185, 201, 242', file: 'wind.png', word: 'Air' },
  Earth: { color: '#c4924f', glow: '196, 146, 79', file: 'earth.png', word: 'Earth' },
  Fire: { color: '#ef6a3e', glow: '239, 106, 62', file: 'fire.png', word: 'Fire' },
  Water: { color: '#4f9be8', glow: '79, 155, 232', file: 'water.png', word: 'Water' },
}
export const ELEMENT_ORDER = ['Air', 'Earth', 'Fire', 'Water']

// Where each element's glow sits on the hero card, by how many are picked
const GLOW_SPOTS = {
  1: ['0% 0%'],
  2: ['0% 0%', '100% 100%'],
  3: ['0% 0%', '100% 0%', '50% 100%'],
  4: ['0% 0%', '100% 0%', '0% 100%', '100% 100%'],
}

export function themeElements(elements) {
  return ELEMENT_ORDER.filter((e) => elements?.includes(e))
}

/** Inline style for the hero card, or undefined with no elements. */
export function heroThemeStyle(elements) {
  const picked = themeElements(elements)
  if (!picked.length) return undefined
  const spots = GLOW_SPOTS[picked.length]
  const glows = picked.map((e, i) => (
    `radial-gradient(ellipse 70% 90% at ${spots[i]}, rgba(${ELEMENT_THEMES[e].glow}, ${picked.length === 1 ? 0.34 : 0.28}), transparent 70%) padding-box`
  ))
  if (picked.length === 1) {
    // A second, fainter glow so a single element fills the card
    glows.push(`radial-gradient(ellipse 60% 80% at 100% 100%, rgba(${ELEMENT_THEMES[picked[0]].glow}, 0.16), transparent 70%) padding-box`)
  }
  const colors = picked.map((e) => ELEMENT_THEMES[e].color)
  const borderColors = colors.length === 1 ? [colors[0], `${colors[0]}55`, colors[0]] : colors
  return {
    // Glows over the normal card color inside, the elements' colors on the border
    background: `${glows.join(', ')}, linear-gradient(#161b22, #161b22) padding-box,`
      + ` linear-gradient(120deg, ${borderColors.join(', ')}) border-box`,
    borderColor: 'transparent',
    boxShadow: `0 0 42px -14px rgba(${ELEMENT_THEMES[picked[0]].glow}, 0.55)`,
  }
}

/** The ring around the profile picture in the elements' colors. */
export function pictureRingStyle(elements) {
  const picked = themeElements(elements)
  if (!picked.length) return undefined
  const colors = picked.map((e) => ELEMENT_THEMES[e].color)
  const ring = colors.length === 1 ? `${colors[0]}, ${colors[0]}` : `${colors.join(', ')}, ${colors[0]}`
  return {
    background: `conic-gradient(from 210deg, ${ring})`,
    boxShadow: `0 0 18px rgba(${ELEMENT_THEMES[picked[0]].glow}, 0.45)`,
  }
}

/** The color for small accents (tab underline): the first picked element. */
export function accentColor(elements) {
  const picked = themeElements(elements)
  return picked.length ? ELEMENT_THEMES[picked[0]].color : null
}
