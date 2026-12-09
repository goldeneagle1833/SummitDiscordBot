/*
 * Summit Token Creator: everything that decides how a token looks.
 *
 * PROOF OF CONCEPT. The frame, colours and text layout
 * here are PLACEHOLDERS until Summit's own are designed. To swap one in:
 *   - a new format  -> add an entry to FORMATS (its `layout` names a draw
 *                      function in drawToken.js, or add one there)
 *   - frame artwork -> put a PNG in /static/images/token-creator/ and set
 *                      `overlay` on the format; it is drawn over the art
 *   - colours       -> FRAME_COLORS / ELEMENTS below
 *   - text layout   -> TEXT_LAYOUT (positions/sizes per format)
 *
 * Nothing here is Sorcery: Contested Realm artwork. Threshold symbols are left
 * out until Summit's own are designed.
 */

// Poker size with bleed at 300 dpi (same template as the printed tokens).
// Portrait size; landscape cards swap the two (drawToken cardDims).
export const CARD_W = 816
export const CARD_H = 1110
// Keep text inside this line (print safe area)
export const SAFE = { left: 66, top: 66, right: CARD_W - 66, bottom: CARD_H - 66 }

export const FONTS = {
  title: '"Fantaisie Artistique", "Almendra", Georgia, serif',
  body: '"EB Garamond", Georgia, serif',
  bodyBold: '"EB Garamond SemiBold", "EB Garamond", Georgia, serif',
  number: '"Cinzel", Georgia, serif',
}

// Font files the canvas needs before it can draw text (self-hosted; Cinzel and
// EB Garamond are OFL; Fantaisie Artistique is the printed tokens' title font)
export const FONT_FACES = [
  { family: 'Fantaisie Artistique', src: '/static/fonts/FantaisieArtistique.woff2', weight: '400' },
  { family: 'EB Garamond', src: '/static/fonts/EBGaramond-Medium.woff2', weight: '500' },
  { family: 'EB Garamond SemiBold', src: '/static/fonts/EBGaramond-SemiBold.woff2', weight: '600' },
  { family: 'Cinzel', src: '/static/fonts/Cinzel.woff2', weight: '400 900' },
]

export const FORMATS = [
  {
    id: 'full-art',
    label: 'Full art',
    hint: 'Art fills the card, name on a dark fade',
    layout: 'fullArt',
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

// Element colours match the site; used to tint the player's logo when asked
export const ELEMENTS = [
  { id: 'none', label: 'None', color: '#ece8dc' },
  { id: 'air', label: 'Air', color: '#dfe4ec' },
  { id: 'earth', label: 'Earth', color: '#a8682c' },
  { id: 'fire', label: 'Fire', color: '#d63428' },
  { id: 'water', label: 'Water', color: '#2f7fd8' },
]

// PLACEHOLDER text layout (canvas pixels). The name and text sit in the
// bottom quarter of the card (Bruce 2026-12-09).
export const TEXT_LAYOUT = {
  // portrait 816 x 1110: bottom quarter starts at y 832
  fullArt: {
    fadeTop: 700,
    name: { y: 884, size: 104 },
    typeLine: { y: 946, size: 26 },
    divider: { y: 974, half: 150 },
    rules: { y: 1008, size: 36, lineGap: 1.15, width: 520, maxLines: 1 },
    power: { y: 165, inset: 175, size: 112, markWidth: 190 },
    credit: { y1: 990, y2: 1014 },
  },
  // landscape 1110 x 816 (site tokens): bottom quarter starts at y 612
  fullArtLandscape: {
    fadeTop: 470,
    name: { y: 650, size: 76 },
    typeLine: { y: 696, size: 22 },
    divider: { y: 716, half: 150 },
    rules: { y: 738, size: 28, lineGap: 1.15, width: 640, maxLines: 1 },
    power: { y: 160, inset: 170, size: 104, markWidth: 176 },
    credit: { y1: 704, y2: 728 },
  },
}

export const DEFAULT_TOKEN = {
  format: 'full-art',
  orientation: 'portrait', // or 'landscape' (site tokens)
  frameColor: 'night',
  element: 'none',
  name: 'Token',
  typeLine: 'A Summit community token',
  rules: '',
  power: '1',
  showPower: true,
  powerSide: 'right',
  // logo behind the power (player uploads it)
  logoSize: 100,
  logoOpacity: 70,
  logoTint: false,
  artist: '',
  // art edit
  zoom: 1,
  offsetX: 0,
  offsetY: 0,
  brightness: 100,
  flip: false,
}

export const byId = (list, id) => list.find((x) => x.id === id) || list[0]
