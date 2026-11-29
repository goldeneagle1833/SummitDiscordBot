/**
 * Favorite elements (Profile showcase) color the ring around the player's
 * picture, on the profile and the leaderboards, as an element foil ring.
 * No pick = the API sends ring_elements (featured deck, else recent games);
 * no elements at all = the helpers return nothing and the gold ring stays.
 */
export const ELEMENT_IMG = '/static/images/elements/'

export const ELEMENT_THEMES = {
  // foil: light, base and deep shades the sheen runs through (like the rainbow foil badges)
  // Air is white/silver (Bruce: the light blue read as Water)
  Air: { color: '#dfe4ec', glow: '223, 228, 236', file: 'wind.png', word: 'Air', foil: ['#ffffff', '#cfd5de', '#7d8796'] },
  Earth: { color: '#a8682c', glow: '168, 104, 44', file: 'earth.png', word: 'Earth', foil: ['#f0cf9e', '#a8682c', '#5e3410'] },
  Fire: { color: '#ff3d2e', glow: '255, 61, 46', file: 'fire.png', word: 'Fire', foil: ['#ffd27a', '#ff3d2e', '#a8120a'] },
  Water: { color: '#2f6bff', glow: '47, 107, 255', file: 'water.png', word: 'Water', foil: ['#bfe0ff', '#2f6bff', '#16348f'] },
}
export const ELEMENT_ORDER = ['Air', 'Earth', 'Fire', 'Water']

export function themeElements(elements) {
  return ELEMENT_ORDER.filter((e) => elements?.includes(e))
}

// Add this class with pictureRingStyle: it draws and turns the foil (index.css)
export const ELEMENT_FOIL_CLASS = 'element-foil'

/**
 * The ring around the profile picture: a foil of the elements' shades, like
 * the rainbow foil badges but in the player's elements. Every picked color is
 * always on the ring; the ring turns very slowly (one turn in about 5 minutes).
 */
export function pictureRingStyle(elements) {
  const picked = themeElements(elements)
  if (!picked.length) return undefined
  const stops = picked.length === 1
    ? (() => {
        const [light, base, deep] = ELEMENT_THEMES[picked[0]].foil
        return [light, base, deep, base, '#ffffff', base, deep, base]
      })()
    : picked.flatMap((e) => {
        const [light, base, deep] = ELEMENT_THEMES[e].foil
        return [light, base, deep, base]
      })
  return { '--element-foil': `conic-gradient(${[...stops, stops[0]].join(', ')})` }
}
