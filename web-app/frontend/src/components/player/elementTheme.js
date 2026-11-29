/**
 * Profile themes from the player's favorite elements (Profile showcase).
 * No pick = no theme: every helper returns nothing and the profile looks
 * exactly as before. One element tints the hero card in its color; two to
 * four share the card, each glowing from its own side.
 */
export const ELEMENT_IMG = '/static/images/elements/'

export const ELEMENT_THEMES = {
  Air: { color: '#7fe3ff', glow: '127, 227, 255', file: 'wind.png', word: 'Air' },
  Earth: { color: '#a8682c', glow: '168, 104, 44', file: 'earth.png', word: 'Earth' },
  Fire: { color: '#ff3d2e', glow: '255, 61, 46', file: 'fire.png', word: 'Fire' },
  Water: { color: '#2f6bff', glow: '47, 107, 255', file: 'water.png', word: 'Water' },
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

/** Inline style for the hero card, or undefined with no elements. */
export function heroThemeStyle(elements) {
  const picked = themeElements(elements)
  if (!picked.length) return undefined
  const spots = GLOW_SPOTS[picked.length]
  const glows = picked.map((e, i) => (
    `radial-gradient(ellipse 70% 90% at ${spots[i]}, rgba(${ELEMENT_THEMES[e].glow}, ${picked.length === 1 ? 0.42 : 0.36}), transparent 70%) padding-box`
  ))
  if (picked.length === 1) {
    // A second, fainter glow so a single element fills the card
    glows.push(`radial-gradient(ellipse 60% 80% at 100% 100%, rgba(${ELEMENT_THEMES[picked[0]].glow}, 0.22), transparent 70%) padding-box`)
  }
  const colors = picked.map((e) => ELEMENT_THEMES[e].color)
  const borderColors = colors.length === 1 ? [colors[0], `${colors[0]}55`, colors[0]] : colors
  return {
    // A solid band across the top (one block of color per element), glows
    // over the normal card color inside, the elements' colors on the border
    background: `linear-gradient(90deg, ${segments(colors, '%')}) top / 100% 6px no-repeat border-box,`
      + ` ${glows.join(', ')}, linear-gradient(#161b22, #161b22) padding-box,`
      + ` linear-gradient(120deg, ${borderColors.join(', ')}) border-box`,
    borderColor: 'transparent',
    borderWidth: '2px',
    boxShadow: `0 0 48px -12px rgba(${ELEMENT_THEMES[picked[0]].glow}, 0.6)`,
  }
}

/** The ring around the profile picture in the elements' colors. */
export function pictureRingStyle(elements) {
  const picked = themeElements(elements)
  if (!picked.length) return undefined
  const colors = picked.map((e) => ELEMENT_THEMES[e].color)
  // One solid arc per element, so each color reads on its own
  return {
    background: colors.length === 1 ? colors[0] : `conic-gradient(from -45deg, ${segments(colors, 'deg')})`,
    boxShadow: `0 0 14px rgba(${ELEMENT_THEMES[picked[0]].glow}, 0.55)`,
  }
}

/** The color for small accents (tab underline): the first picked element. */
export function accentColor(elements) {
  const picked = themeElements(elements)
  return picked.length ? ELEMENT_THEMES[picked[0]].color : null
}
