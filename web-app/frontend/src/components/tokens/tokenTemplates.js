/*
 * Summit Token Creator: everything that decides how a token looks.
 *
 * PROOF OF CONCEPT. The formats, colours, threshold symbols and text layout
 * here are PLACEHOLDERS until Summit's own are designed. To swap one in:
 *   - a new format  -> add an entry to FORMATS (its `layout` names a draw
 *                      function in drawToken.js, or add one there)
 *   - frame artwork -> put a PNG in /static/images/token-creator/ and set
 *                      `overlay` on the format; it is drawn over the art
 *   - colours       -> FRAME_COLORS / ELEMENTS below
 *   - threshold     -> THRESHOLD_SYMBOLS (an image `src` wins over the
 *                      placeholder drawing)
 *   - text layout   -> TEXT_LAYOUT (positions/sizes per format)
 *
 * Nothing here is Sorcery: Contested Realm artwork. The element symbols are
 * simple shapes drawn in code (drop, flame, mountain, wind) as stand-ins.
 */

// Poker size with bleed at 300 dpi (same template as the printed tokens)
export const CARD_W = 816
export const CARD_H = 1110
// Keep text inside this line (print safe area)
export const SAFE = { left: 66, top: 66, right: CARD_W - 66, bottom: CARD_H - 66 }

export const FONTS = {
  title: '"Almendra", Georgia, serif',
  body: '"EB Garamond", Georgia, serif',
  bodyBold: '"EB Garamond SemiBold", "EB Garamond", Georgia, serif',
  number: '"Cinzel", Georgia, serif',
}

// Font files the canvas needs before it can draw text (self-hosted, OFL)
export const FONT_FACES = [
  { family: 'Almendra', src: '/static/fonts/Almendra-Bold.ttf', weight: '700' },
  { family: 'EB Garamond', src: '/static/fonts/EBGaramond-Medium.woff2', weight: '500' },
  { family: 'EB Garamond SemiBold', src: '/static/fonts/EBGaramond-SemiBold.woff2', weight: '600' },
  { family: 'Cinzel', src: '/static/fonts/Cinzel.woff2', weight: '400 900' },
]

export const SUMMIT_MARK = '/static/images/token-creator/summit-mark.png'

export const FORMATS = [
  {
    id: 'full-art',
    label: 'Full art',
    hint: 'Art fills the card, name on a dark fade',
    layout: 'fullArt',
    overlay: null,
  },
  {
    id: 'window',
    label: 'Arched window',
    hint: 'Coloured card with the art in an arch',
    layout: 'window',
    overlay: null,
  },
  {
    id: 'side-band',
    label: 'Side band',
    hint: 'Full art with the name down a coloured band',
    layout: 'sideBand',
    overlay: null,
  },
]

// Frame colour: the fade / panel / band colour. `ink` is the text colour on it.
export const FRAME_COLORS = [
  { id: 'night', label: 'Night', fill: '#0e1428', ink: '#f4eede' },
  { id: 'parchment', label: 'Parchment', fill: '#e8dcc0', ink: '#2a2116' },
  { id: 'ember', label: 'Ember', fill: '#3a1410', ink: '#f6e6d2' },
  { id: 'forest', label: 'Forest', fill: '#13261a', ink: '#eef0dc' },
  { id: 'stone', label: 'Stone', fill: '#2c2f36', ink: '#eceae4' },
]

// Element colours match the site; `null` = no element (cream mark)
export const ELEMENTS = [
  { id: 'none', label: 'None', color: '#ece8dc' },
  { id: 'air', label: 'Air', color: '#dfe4ec' },
  { id: 'earth', label: 'Earth', color: '#a8682c' },
  { id: 'fire', label: 'Fire', color: '#d63428' },
  { id: 'water', label: 'Water', color: '#2f7fd8' },
]

// PLACEHOLDER threshold symbols, drawn in code. Set `src` to an image path
// when Summit's own symbols are ready.
export const THRESHOLD_SYMBOLS = {
  air: { shape: 'wind', color: '#dfe4ec', src: null },
  earth: { shape: 'mountain', color: '#a8682c', src: null },
  fire: { shape: 'flame', color: '#d63428', src: null },
  water: { shape: 'drop', color: '#2f7fd8', src: null },
}

// PLACEHOLDER text layout (canvas pixels on the 816 x 1110 card)
export const TEXT_LAYOUT = {
  fullArt: {
    name: { y: 830, size: 112 },
    typeLine: { y: 906, size: 28 },
    divider: { y: 940, half: 158 },
    rules: { y: 980, size: 40, lineGap: 1.15, width: 560, maxLines: 2 },
    power: { y: 165, inset: 175, size: 112, markWidth: 190 },
    credit: { y1: CARD_H - 66 - 52, y2: CARD_H - 66 - 28 },
  },
  window: {
    arch: { x: 84, y: 84, w: CARD_W - 168, h: 600 },
    name: { y: 772, size: 84 },
    typeLine: { y: 830, size: 26 },
    divider: { y: 860, half: 200 },
    rules: { y: 900, size: 34, lineGap: 1.18, width: 600, maxLines: 3 },
    power: { y: 160, inset: 170, size: 100, markWidth: 170 },
    credit: { y1: CARD_H - 66 - 44, y2: CARD_H - 66 - 20 },
  },
  sideBand: {
    band: { x: 0, w: 150 },
    name: { size: 96 },
    typeLine: { size: 26 },
    rules: { y: 960, size: 36, lineGap: 1.15, width: 560, maxLines: 3 },
    power: { y: 165, inset: 170, size: 104, markWidth: 176 },
    credit: { y1: CARD_H - 66 - 52, y2: CARD_H - 66 - 28 },
  },
}

export const DEFAULT_TOKEN = {
  format: 'full-art',
  frameColor: 'night',
  element: 'none',
  name: 'Token',
  typeLine: 'A Summit community token',
  rules: '',
  power: '1',
  showPower: true,
  powerSide: 'right',
  artist: '',
  threshold: { air: 0, earth: 0, fire: 0, water: 0 },
  // art edit
  zoom: 1,
  offsetX: 0,
  offsetY: 0,
  brightness: 100,
  flip: false,
}

export const byId = (list, id) => list.find((x) => x.id === id) || list[0]
